import os, time, threading, sqlite3, uuid
from datetime import datetime, timezone, date
from pathlib import Path
from typing import Optional

import ccxt
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE.parent / ".env")

DB_PATH = BASE.parent / "bot.sqlite3"
POLL_SECONDS = max(3, int(os.getenv("POLL_SECONDS", "5")))
TRADE_USDT = float(os.getenv("TRADE_USDT", "5"))
STARTING_DEMO = float(os.getenv("STARTING_DEMO_USDT", "25"))
MAX_POSITIONS = int(os.getenv("MAX_OPEN_POSITIONS", "2"))
DAILY_LOSS_LIMIT = float(os.getenv("DAILY_LOSS_LIMIT_USDT", "1.25"))
FEE = float(os.getenv("TAKER_FEE_RATE", "0.001"))
SYMBOLS = [s.strip() for s in os.getenv("SYMBOLS", "BTC/USDT,ETH/USDT,BNB/USDT,SOL/USDT").split(",") if s.strip()]

app = FastAPI(title="Binance Spot Demo / Live-Ready Bot")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

def db():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS state (
            id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL, running INTEGER NOT NULL,
            live_enabled INTEGER NOT NULL, demo_cash REAL NOT NULL, realized REAL NOT NULL,
            updated REAL NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS trades (
            id TEXT PRIMARY KEY, symbol TEXT, side TEXT, qty REAL, price REAL,
            fee REAL, pnl REAL, status TEXT, mode TEXT, created REAL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS positions (
            symbol TEXT PRIMARY KEY, qty REAL, entry REAL, cost REAL, opened REAL)""")
        c.execute("INSERT OR IGNORE INTO state VALUES (1,'DEMO',0,0,?,0,?)", (STARTING_DEMO, time.time()))

init_db()
exchange = ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "spot"}})
worker_lock = threading.Lock()
worker_thread: Optional[threading.Thread] = None
stop_event = threading.Event()

def state():
    with db() as c:
        return dict(c.execute("SELECT * FROM state WHERE id=1").fetchone())

def update_state(**kwargs):
    if not kwargs: return
    fields = ", ".join(f"{k}=?" for k in kwargs)
    with db() as c:
        c.execute(f"UPDATE state SET {fields}, updated=? WHERE id=1",
                  (*kwargs.values(), time.time()))

def live_exchange():
    key, secret = os.getenv("BINANCE_API_KEY", ""), os.getenv("BINANCE_SECRET", "")
    if not key or not secret:
        raise RuntimeError("Binance API credentials are not configured in the private .env file.")
    ex = ccxt.binance({"apiKey": key, "secret": secret, "enableRateLimit": True,
                       "options": {"defaultType": "spot"}})
    return ex

def ticker(symbol):
    t = exchange.fetch_ticker(symbol)
    return float(t["last"]), float(t.get("bid") or t["last"]), float(t.get("ask") or t["last"])

def daily_realized():
    start = datetime.combine(date.today(), datetime.min.time()).replace(tzinfo=timezone.utc).timestamp()
    with db() as c:
        r = c.execute("SELECT COALESCE(SUM(pnl),0) AS p FROM trades WHERE created>=? AND mode=? AND status='CLOSED'",
                      (start, state()["mode"])).fetchone()
    return float(r["p"])

def open_positions():
    with db() as c:
        return [dict(x) for x in c.execute("SELECT * FROM positions").fetchall()]

def record_trade(symbol, side, qty, price, fee, pnl, status, mode):
    with db() as c:
        c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (str(uuid.uuid4())[:12], symbol, side, qty, price, fee, pnl, status, mode, time.time()))

def execute_buy(symbol, price, mode):
    s = state()
    if len(open_positions()) >= MAX_POSITIONS: return
    spend = TRADE_USDT
    if mode == "DEMO":
        if s["demo_cash"] < spend: return
        qty = (spend * (1-FEE)) / price
        fee = spend * FEE
        with db() as c:
            c.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?,?,?)", (symbol, qty, price, spend, time.time()))
        update_state(demo_cash=s["demo_cash"]-spend)
        record_trade(symbol, "BUY", qty, price, fee, 0, "OPEN", mode)
    else:
        ex = live_exchange()
        # Exchange filters and precision are applied by CCXT; cost is checked first.
        balance = ex.fetch_balance()
        free = float(balance.get("USDT", {}).get("free", 0) or 0)
        if free < spend: return
        market = ex.market(symbol)
        min_cost = (market.get("limits", {}).get("cost", {}) or {}).get("min")
        if min_cost and spend < float(min_cost): return
        order = ex.create_order(symbol, "market", "buy", None, None, {"quoteOrderQty": str(spend)})
        filled = float(order.get("filled") or 0)
        avg = float(order.get("average") or price)
        if filled <= 0: return
        cost = float(order.get("cost") or spend)
        fee = sum(float(f.get("cost") or 0) for f in (order.get("fees") or []))
        with db() as c:
            c.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?,?,?)", (symbol, filled, avg, cost, time.time()))
        record_trade(symbol, "BUY", filled, avg, fee, 0, "OPEN", mode)

def execute_sell(pos, price, mode):
    symbol, qty, entry, cost = pos["symbol"], float(pos["qty"]), float(pos["entry"]), float(pos["cost"])
    if mode == "DEMO":
        gross = qty * price
        fee = gross * FEE
        net = gross - fee
        pnl = net - cost
        with db() as c:
            c.execute("DELETE FROM positions WHERE symbol=?", (symbol,))
        s = state()
        update_state(demo_cash=s["demo_cash"] + net, realized=s["realized"] + pnl)
        record_trade(symbol, "SELL", qty, price, fee, pnl, "CLOSED", mode)
    else:
        ex = live_exchange()
        qty_precise = float(ex.amount_to_precision(symbol, qty))
        order = ex.create_order(symbol, "market", "sell", qty_precise)
        filled = float(order.get("filled") or 0)
        avg = float(order.get("average") or price)
        if filled <= 0: return
        gross = float(order.get("cost") or filled * avg)
        fee = sum(float(f.get("cost") or 0) for f in (order.get("fees") or []))
        pnl = gross - fee - cost
        with db() as c:
            c.execute("DELETE FROM positions WHERE symbol=?", (symbol,))
        record_trade(symbol, "SELL", filled, avg, fee, pnl, "CLOSED", mode)

def scan_loop():
    while not stop_event.is_set():
        s = state()
        if not s["running"]:
            stop_event.wait(1); continue
        mode = s["mode"]
        try:
            if mode == "LIVE" and not (s["live_enabled"] and os.getenv("LIVE_TRADING_ENABLED","false").lower()=="true"):
                stop_event.wait(POLL_SECONDS); continue
            if daily_realized() <= -DAILY_LOSS_LIMIT:
                update_state(running=0)
                continue
            prices = {}
            for sym in SYMBOLS:
                try: prices[sym] = ticker(sym)[0]
                except Exception: pass
            for pos in open_positions():
                p = prices.get(pos["symbol"])
                if p is None: continue
                # Illustrative exit rule: +0.6% target / -0.8% stop, fees included in P&L.
                change = p / float(pos["entry"]) - 1
                if change >= 0.006 or change <= -0.008:
                    execute_sell(pos, p, mode)
            if len(open_positions()) < MAX_POSITIONS:
                # Basic demo signal: buy only after a short pullback from the latest observed price.
                # No predictive edge is claimed; a production strategy needs validated historical tests.
                for sym, p in prices.items():
                    with db() as c:
                        exists = c.execute("SELECT 1 FROM positions WHERE symbol=?", (sym,)).fetchone()
                        recent = c.execute("SELECT price FROM trades WHERE symbol=? AND side='BUY' ORDER BY created DESC LIMIT 1", (sym,)).fetchone()
                    if exists: continue
            if not recent or p < float(recent["price"]) * 0.998:                        execute_buy(sym, p, mode)
                                     
                    execute_buy       (sym, p, mode)
        except Exception as e:
            print("BOT LOOP ERROR:", str(e))
        stop_event.wait(POLL_SECONDS)

def ensure_worker():
    global worker_thread
    with worker_lock:
        if worker_thread is None or not worker_thread.is_alive():
            stop_event.clear()
            worker_thread = threading.Thread(target=scan_loop, daemon=True)
            worker_thread.start()

@app.on_event("startup")
def startup():
    ensure_worker()

@app.get("/", response_class=HTMLResponse)
def home():
    return (BASE / "static" / "index.html").read_text()

@app.get("/api/status")
def api_status():
    s = state()
    positions = open_positions()
    unreal = 0.0
    for p in positions:
        try: unreal += float(p["qty"]) * ticker(p["symbol"])[0] - float(p["cost"])
        except Exception: pass
    with db() as c:
        trades = [dict(x) for x in c.execute("SELECT * FROM trades ORDER BY created DESC LIMIT 50").fetchall()]
    return {"state": s, "positions": positions, "trades": trades, "unrealized": unreal,
            "daily_realized": daily_realized(), "symbols": SYMBOLS, "trade_usdt": TRADE_USDT,
            "risk": {"max_positions": MAX_POSITIONS, "daily_loss_limit": DAILY_LOSS_LIMIT},
            "live_configured": bool(os.getenv("BINANCE_API_KEY") and os.getenv("BINANCE_SECRET")),
            "live_env_enabled": os.getenv("LIVE_TRADING_ENABLED","false").lower()=="true"}

class Confirm(BaseModel):
    phrase: str = ""

@app.post("/api/start")
def start():
    s = state()
    if s["mode"] == "LIVE" and not (s["live_enabled"] and os.getenv("LIVE_TRADING_ENABLED","false").lower()=="true"):
        raise HTTPException(403, "Live mode is not fully enabled. Configure the private .env flag and confirm live mode.")
    update_state(running=1)
    return {"ok": True}

@app.post("/api/stop")
def stop():
    update_state(running=0)
    return {"ok": True}

@app.post("/api/emergency")
def emergency():
    update_state(running=0, live_enabled=0)
    return {"ok": True, "message": "Bot stopped. Open positions were not force-sold."}

@app.post("/api/mode/{mode}")
def set_mode(mode: str, confirm: Confirm):
    mode = mode.upper()
    if mode not in ("DEMO", "LIVE"): raise HTTPException(400, "Mode must be DEMO or LIVE")
    if mode == "LIVE":
        s = state()
        if confirm.phrase != "I ACCEPT LIVE RISK":
            raise HTTPException(400, "Type I ACCEPT LIVE RISK to confirm.")
        if os.getenv("LIVE_TRADING_ENABLED","false").lower() != "true":
            raise HTTPException(403, "Set LIVE_TRADING_ENABLED=true in the private .env file first.")
        if not os.getenv("BINANCE_API_KEY") or not os.getenv("BINANCE_SECRET"):
            raise HTTPException(403, "Binance Spot API credentials are missing.")
        # Validate authenticated access before enabling.
        try: live_exchange().fetch_balance()
        except Exception as e: raise HTTPException(400, f"Binance account check failed: {e}")
        update_state(mode="LIVE", live_enabled=1, running=0)
    else:
        update_state(mode="DEMO", live_enabled=0, running=0)
    return {"ok": True, "mode": mode}

@app.post("/api/reset-demo")
def reset_demo(confirm: Confirm):
    if confirm.phrase != "RESET DEMO": raise HTTPException(400, "Type RESET DEMO.")
    with db() as c:
        c.execute("DELETE FROM positions")
        c.execute("DELETE FROM trades WHERE mode='DEMO'")
    update_state(mode="DEMO", running=0, live_enabled=0, demo_cash=STARTING_DEMO, realized=0)
    return {"ok": True}

@app.get("/health")
def health(): return {"ok": True}
