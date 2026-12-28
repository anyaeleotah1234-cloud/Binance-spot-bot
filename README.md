# Binance Spot Bot — Demo + Live-Ready Starter

Independent project. It does not modify any other bot or project.

## What it does
- Uses real public Binance Spot ticker data.
- Demo account starts with $25 virtual USDT.
- Default order size is $5; max two open positions.
- SQLite persistence for demo balance, positions and trade history.
- Mobile-first dashboard, Start / Stop / Emergency Stop.
- Live path is disabled by default and requires explicit configuration and confirmation.
- Basic experimental entry/exit logic only. This is **not** a proven arbitrage strategy.

## Important limitations
- This starter does not implement triangular arbitrage execution.
- The demo entry rule uses a simple observed-price pullback condition. It is not a claim of predictive edge.
- Binance market orders can slip; fees, minimum notional, precision, and account restrictions can change.
- The daily loss stop is based on realized closed-trade P&L. It does not guarantee a maximum loss during gaps, outages, or partial fills.
- Live mode can lose money. No return, daily trade count, or profit target is guaranteed.
- The dashboard is not protected by login. Do not expose it publicly without adding authentication and HTTPS.
- The app is a starter, not audited production software. Test with demo first.

## Run locally
Python 3.10+ recommended.

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux/Termux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000` on the same device. On a hosted server, use the HTTPS URL supplied by your host.

## Demo settings
The defaults are:
- $25 virtual balance
- $5 per buy
- max 2 open positions
- $1.25 daily realized-loss stop
- 5-second public market-data polling
- demo mode, live trading disabled

Edit `.env` and restart the app to change settings. Reset demo state by deleting `bot.sqlite3` while the app is stopped, or use the API:
`POST /api/reset-demo` with JSON `{"phrase":"RESET DEMO"}`.

## Live configuration (optional; off by default)
1. Create a Binance API key with **Spot trading only**.
2. Disable withdrawals. Restrict the key to your server IP if available.
3. Put credentials in `.env`, never in frontend code or chat:
   ```
   BINANCE_API_KEY=...
   BINANCE_SECRET=...
   LIVE_TRADING_ENABLED=true
   ```
4. Restart the backend. In the dashboard, choose Enable live mode and type the exact confirmation phrase.
5. Start only after verifying the Binance account, pair filters, balances, fees, and open orders.

Never paste API secrets, passwords, seed phrases, or private keys into ChatGPT. Keep `.env` out of version control.

## API
- `GET /api/status`
- `POST /api/start`
- `POST /api/stop`
- `POST /api/emergency`
- `POST /api/mode/DEMO` with `{"phrase":""}`
- `POST /api/mode/LIVE` with `{"phrase":"I ACCEPT LIVE RISK"}`
- `POST /api/reset-demo` with `{"phrase":"RESET DEMO"}`
- `GET /health`

## Before any live use
Run demo for several days, inspect every fill, compare modeled vs actual fee/slippage, add authentication, add exchange order reconciliation and partial-fill handling, add robust strategy backtesting, and independently review the code. Do not assume a profitable strategy from a successful demo run.
