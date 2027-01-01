"""Read-only, authenticated dashboard for paper-trading records."""
import os
import secrets
from datetime import date, datetime
from decimal import Decimal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from config import settings
from storage.state import Store

app = FastAPI(
    title="CRT-TBS Paper Dashboard",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
security = HTTPBasic(auto_error=False)


def require_dashboard_login(credentials: HTTPBasicCredentials = Depends(security)):
    username = os.getenv("DASHBOARD_USERNAME", "")
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if not username or not password:
        raise HTTPException(
            status_code=503,
            detail="Set DASHBOARD_USERNAME and DASHBOARD_PASSWORD before exposing the dashboard.",
        )
    valid_user = credentials is not None and secrets.compare_digest(
        credentials.username, username
    )
    valid_password = credentials is not None and secrets.compare_digest(
        credentials.password, password
    )
    if not (valid_user and valid_password):
        raise HTTPException(
            status_code=401,
            detail="Dashboard login required",
            headers={"WWW-Authenticate": 'Basic realm="CRT-TBS Paper Dashboard"'},
        )
    return True


def _json_safe(value):
    """Convert Mongo/BSON values into JSON-safe values without leaking internals."""
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items() if key != "_id"}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def dashboard_data(store):
    return _json_safe(store.dashboard_snapshot(limit=200))


PAGE = r"""
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#101827">
<title>CRT-TBS | Paper Dashboard</title>
<style>
:root{color-scheme:dark;--bg:#0b1220;--panel:#121d2e;--line:#26364c;--muted:#9aabc0;--text:#edf4ff;--green:#43d6a0;--red:#ff7d87;--amber:#f3c66b;--blue:#7db7ff}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(circle at 80% 0,#1b2c46 0,transparent 34%),var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1280px;margin:auto;padding:24px}header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:22px}
h1{font-size:25px;margin:0;letter-spacing:.2px}.sub{color:var(--muted);margin-top:4px}.pill{border:1px solid #22634f;background:#12382f;color:#8df0c8;padding:7px 11px;border-radius:30px;font-weight:700;font-size:12px}
.actions{display:flex;gap:10px;align-items:center}button{background:#233650;color:var(--text);border:1px solid #3a5271;border-radius:9px;padding:9px 13px;cursor:pointer}
.safety{background:#17263a;border:1px solid #304863;border-radius:12px;padding:13px 16px;margin-bottom:18px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}.safety strong{color:var(--green)}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:18px}.card,.panel{background:linear-gradient(160deg,#152338,#111b2b);border:1px solid var(--line);border-radius:14px;padding:16px;min-width:0}
.metric{font-size:27px;font-weight:750;margin-top:5px}.muted{color:var(--muted)}.small{font-size:12px}
.panel{margin-bottom:16px}.panel-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}
h2{font-size:16px;margin:0}.tabs{display:flex;gap:7px;flex-wrap:wrap;margin:12px 0}.tab{background:#101a29;border-color:var(--line);color:var(--muted)}.tab.active{background:#24466b;color:#fff;border-color:#4b83bd}
.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:13px}th,td{text-align:left;padding:10px 11px;border-bottom:1px solid #24344a}th{color:var(--muted);font-weight:600}td{color:#e4edf9}.empty{padding:26px;text-align:center;color:var(--muted)}
.good{color:var(--green)}.bad{color:var(--red)}.warn{color:var(--amber)}.status{font-size:11px;border-radius:20px;padding:4px 8px;background:#26364b;color:#dce9fa}
.pnl-grid{display:flex;gap:10px;flex-wrap:wrap}.pnl{border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-width:150px}.pnl b{display:block;font-size:18px;margin-top:4px}
footer{color:var(--muted);font-size:12px;padding:6px 2px 20px}.error{color:var(--red);padding:14px}
@media(max-width:800px){main{padding:15px}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}.metric{font-size:23px}}
@media(max-width:430px){.cards{grid-template-columns:1fr 1fr}.card{padding:12px}.metric{font-size:21px}h1{font-size:21px}}
</style>
</head>
<body><main>
<header><div><h1>CRT-TBS <span style="color:#7db7ff">Paper Monitor</span></h1><div class="sub">Delta Exchange India · Research and simulation only</div></div><div class="actions"><span class="pill">● PAPER MODE</span><button id="refresh">Refresh</button></div></header>
<div class="safety"><strong>LIVE TRADING DISABLED</strong><span class="muted">Read-only dashboard · no exchange orders · public market-data strategy journal</span></div>
<section class="cards">
<div class="card"><div class="muted">Pending orders</div><div class="metric" id="pendingCount">—</div><div class="small muted">Waiting for simulated entry</div></div>
<div class="card"><div class="muted">Open positions</div><div class="metric" id="openCount">—</div><div class="small muted">Paper positions only</div></div>
<div class="card"><div class="muted">Closed trades</div><div class="metric" id="closedCount">—</div><div class="small muted">Saved trade journal</div></div>
<div class="card"><div class="muted">Manual review</div><div class="metric warn" id="reviewCount">—</div><div class="small muted">Ambiguous candle outcomes</div></div>
</section>
<section class="cards">
<div class="card"><div class="muted">CRT setups detected</div><div class="metric" id="crtCount">—</div><div class="small muted">Strategy observations</div></div>
<div class="card"><div class="muted">TBS candidates</div><div class="metric" id="tbsCount">—</div><div class="small muted">15M and 5M sweeps</div></div>
<div class="card"><div class="muted">Model #1 candidates</div><div class="metric" id="model1Count">—</div><div class="small muted">Primary 15M signals</div></div>
<div class="card"><div class="muted">Entry stages tracked</div><div class="metric" id="entryStateCount">—</div><div class="small muted">15M → 5M fallback lifecycle</div></div>
<div class="card"><div class="muted">Sizing previews</div><div class="metric" id="sizingCount">—</div><div class="small muted">No position created</div></div>
</section>
<section class="panel"><div class="panel-head"><h2>Realized paper performance</h2><span class="muted small" id="updated">Waiting for data…</span></div><div class="pnl-grid" id="pnlGrid"><div class="muted">No closed trades recorded yet.</div></div></section>
<section class="panel"><div class="panel-head"><h2>Trade activity</h2><span class="muted small">Latest 200 records per section</span></div>
<nav class="tabs">
<button class="tab active" data-tab="pending_orders">Pending orders</button><button class="tab" data-tab="open_positions">Open positions</button><button class="tab" data-tab="closed_trades">Closed trades</button><button class="tab" data-tab="manual_review">Manual review</button><button class="tab" data-tab="crt_setups">CRT setups</button><button class="tab" data-tab="tbs_candidates">TBS candidates</button><button class="tab" data-tab="model1_candidates">Model #1</button><button class="tab" data-tab="model1_diagnostics">Model #1 diagnostics</button><button class="tab" data-tab="entry_states">Entry stages</button><button class="tab" data-tab="sizing_candidates">Sizing previews</button>
</nav><div class="table-wrap" id="tableArea"></div></section>
<footer>Values are simulated estimates. Fees use the conservative taker-fee assumption recorded by the paper engine. Missing candle data can delay position resolution; the dashboard does not invent fills or exits.</footer>
</main>
<script>
const labels={pending_orders:"Pending orders",open_positions:"Open positions",closed_trades:"Closed trades",manual_review:"Manual review",crt_setups:"CRT setups",tbs_candidates:"TBS candidates",model1_candidates:"Model #1 candidates",model1_diagnostics:"Model #1 diagnostics",entry_states:"Entry stages",sizing_candidates:"Sizing previews"};
let snapshot=null,activeTab="pending_orders";
const esc=v=>String(v??"—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const num=v=>v===null||v===undefined?"—":Number(v).toLocaleString(undefined,{maximumFractionDigits:8});
function status(v){return '<span class="status">'+esc(v||"unknown")+'</span>'}
function renderPnl(rows){const grid=document.getElementById("pnlGrid");const entries=Object.entries(rows||{});if(!entries.length){grid.innerHTML='<div class="muted">No closed trades recorded yet.</div>';return}
grid.innerHTML=entries.map(([currency,x])=>'<div class="pnl"><span class="muted small">'+esc(currency)+' · '+num(x.trades)+' trades</span><b class="'+(x.net_pnl>=0?"good":"bad")+'">'+(x.net_pnl>0?"+":"")+num(x.net_pnl)+' '+esc(currency)+'</b><div class="small muted">Gross '+num(x.gross_pnl)+' · Fees '+num(x.fees)+'</div><div class="small muted">Wins '+num(x.wins)+' · Losses '+num(x.losses)+'</div></div>').join("")}
function columns(tab){return {
pending_orders:[["symbol","Market"],["direction","Side"],["entry_price","Limit entry"],["stop_price","Stop"],["target_price","Target"],["quantity","Qty"],["status","Status"],["last_evaluated_candle_time","Last checked"]],
open_positions:[["symbol","Market"],["direction","Side"],["fill_price","Entry"],["stop_price","Stop"],["target_price","Target"],["quantity","Qty"],["fill_time","Filled at"],["status","Status"]],
closed_trades:[["symbol","Market"],["side","Side"],["entry","Entry"],["exit","Exit"],["exit_reason","Exit reason"],["gross_pnl","Gross PnL"],["total_fees","Fees"],["net_pnl","Net PnL"],["pnl_currency","Currency"]],
manual_review:[["symbol","Market"],["direction","Side"],["fill_price","Entry"],["stop_price","Stop"],["target_price","Target"],["resolution_reason","Review reason"],["last_evaluated_candle_time","Last checked"]],
crt_setups:[["symbol","Market"],["direction","Bias"],["crt_high","CRT high"],["crt_low","CRT low"],["equilibrium","Midpoint"],["active_from","Active from"],["active_until","Expires"],["status","Status"]],
tbs_candidates:[["symbol","Market"],["timeframe","TF"],["direction","Bias"],["time","Candle time"],["high","TBS high"],["low","TBS low"],["close","Close"],["status","Status"]],
model1_candidates:[["symbol","Market"],["direction","Bias"],["source_timeframe","TF"],["tbs_time","TBS time"],["confirmation_time","Confirmed at"],["entry_reference","Entry"],["stop_reference","Stop"],["target_reference","Target"],["rr","R:R"],["status","Status"]],
model1_diagnostics:[["symbol","Market"],["direction","Bias"],["tbs_time","TBS time"],["status","Result"],["reason","Reason"],["confirmation_candles_evaluated","15M candles checked"],["best_confirmation_close","Best close"],["best_rr","Best R:R"],["five_minute_fallback_status","5M fallback"]],
entry_states:[["setup_id","CRT setup"],["direction","Bias"],["stage","Current stage"],["stage_activated_at","Stage activated"],["traded","Trade locked"],["events","State events"]],
sizing_candidates:[["symbol","Market"],["source_timeframe","TF"],["confirmation_time","Signal time"],["risk_sizing.status","Sizing"],["risk_sizing.quantity","Qty"],["risk_sizing.estimated_total_risk","Est. risk"],["paper_position_created","Position created"]]
}[tab]}
function valueAt(row,path){return path.split(".").reduce((value,key)=>value==null?undefined:value[key],row)}
function renderTable(){const rows=snapshot?.[activeTab]||[],cols=columns(activeTab),area=document.getElementById("tableArea");if(!rows.length){area.innerHTML='<div class="empty">No '+labels[activeTab].toLowerCase()+' recorded yet. The scan may not have detected one during the available active window.</div>';return}
area.innerHTML='<table><thead><tr>'+cols.map(c=>'<th>'+c[1]+'</th>').join("")+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+cols.map(([k])=>{const value=valueAt(r,k);return '<td>'+((k.includes("pnl")||k==="total_fees"||k==="rr"||k.endsWith("estimated_total_risk"))?'<span class="'+(Number(value)>=0?"good":"bad")+'">'+num(value)+'</span>':(k==="status"||k==="risk_sizing.status"?status(value):(typeof value==="boolean"?String(value):esc(value))))+'</td>'}).join("")+'</tr>').join("")+'</tbody></table>'}
async function load(){const button=document.getElementById("refresh");button.disabled=true;try{const response=await fetch("/api/dashboard",{headers:{Accept:"application/json"},cache:"no-store"});if(!response.ok)throw new Error(response.status===401?"Login required":("Dashboard API returned "+response.status));snapshot=await response.json();const s=snapshot.summary||{};document.getElementById("pendingCount").textContent=num(s.pending_count);document.getElementById("openCount").textContent=num(s.open_count);document.getElementById("closedCount").textContent=num(s.closed_count);document.getElementById("reviewCount").textContent=num(s.manual_review_count);document.getElementById("crtCount").textContent=num(s.crt_setup_count);document.getElementById("tbsCount").textContent=num(s.tbs_candidate_count);document.getElementById("model1Count").textContent=num(s.model1_candidate_count);document.getElementById("entryStateCount").textContent=num(s.entry_state_count);document.getElementById("sizingCount").textContent=num(s.sizing_candidate_count);renderPnl(s.pnl_by_currency);document.getElementById("updated").textContent="Updated "+new Date().toLocaleTimeString();renderTable()}catch(e){document.getElementById("tableArea").innerHTML='<div class="error">'+esc(e.message)+'</div>'}finally{button.disabled=false}}
document.querySelectorAll("[data-tab]").forEach(b=>b.addEventListener("click",()=>{activeTab=b.dataset.tab;document.querySelectorAll("[data-tab]").forEach(x=>x.classList.toggle("active",x===b));renderTable()}));
document.getElementById("refresh").addEventListener("click",load);load();setInterval(load,30000);
</script></body></html>
"""


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_dashboard_login)])
def dashboard_home():
    return PAGE


@app.get("/health")
def health_check():
    """Unauthenticated liveness endpoint for the hosting platform."""
    return {"status": "healthy", "service": "paper-dashboard", "mode": "paper", "live_trading_enabled": False}


@app.get("/api/health", dependencies=[Depends(require_dashboard_login)])
def dashboard_health():
    return {"status": "ok", "mode": "paper", "live_trading_enabled": False}


@app.get("/api/dashboard", dependencies=[Depends(require_dashboard_login)])
def dashboard_api():
    if not settings.mongodb_uri:
        raise HTTPException(status_code=503, detail="MongoDB is not configured.")
    store = Store(settings.mongodb_uri, settings.mongodb_database)
    try:
        store.ping()
        return dashboard_data(store)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Dashboard data store is unavailable.") from exc
    finally:
        store.close()
