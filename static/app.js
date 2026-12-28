const $=id=>document.getElementById(id);
const money=n=>'$'+Number(n||0).toFixed(2);
async function post(url,body={}){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const j=await r.json();if(!r.ok)throw Error(j.detail||'Request failed');return j}
async function refresh(){try{const d=await (await fetch('/api/status')).json(),s=d.state;
$('mode').textContent=s.mode;$('cash').textContent=money(s.demo_cash);$('realized').textContent=money(s.realized);$('unreal').textContent=money(d.unrealized);$('daily').textContent=money(d.daily_realized);
$('status').textContent=(s.running?'RUNNING':'STOPPED')+' • '+s.mode+' • '+(s.live_enabled?'Live confirmation enabled':'Live confirmation off');
$('positions').innerHTML=d.positions.length?d.positions.map(p=>`<p><b>${p.symbol}</b> — ${Number(p.qty).toPrecision(6)} units at ${Number(p.entry).toFixed(6)} (cost ${money(p.cost)})</p>`).join(''):'<span class="empty">No open positions</span>';
$('trades').innerHTML=d.trades.map(t=>`<tr><td>${new Date(t.created*1000).toLocaleTimeString()}</td><td>${t.symbol}</td><td>${t.side}</td><td>${Number(t.price).toPrecision(7)}</td><td>${money(t.pnl)}</td><td>${t.status}</td></tr>`).join('');
$('config').textContent=`Pairs: ${d.symbols.join(', ')} · Trade size: ${money(d.trade_usdt)} · Max positions: ${d.risk.max_positions} · Daily loss stop: ${money(d.risk.daily_loss_limit)} · API credentials: ${d.live_configured?'present':'not configured'} · Live env flag: ${d.live_env_enabled?'ON':'OFF'}`;
}catch(e){$('status').textContent='Connection error: '+e.message}}
$('start').onclick=async()=>{try{await post('/api/start');refresh()}catch(e){alert(e.message)}};
$('stop').onclick=async()=>{await post('/api/stop');refresh()};
$('emergency').onclick=async()=>{if(confirm('Stop the bot and disable live mode? Existing positions will remain open.')){await post('/api/emergency');refresh()}};
$('live').onclick=async()=>{const phrase=prompt('To enable live mode, type exactly: I ACCEPT LIVE RISK');if(phrase===null)return;try{await post('/api/mode/LIVE',{phrase});alert('Live mode selected. Press Start only after reviewing the account and risk.');refresh()}catch(e){alert(e.message)}};
refresh();setInterval(refresh,4000);
