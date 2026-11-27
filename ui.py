VELTRON_LOGO_SVG = """
<svg width="34" height="34" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
  <rect width="64" height="64" rx="14" fill="#05070B" stroke="#14263A" stroke-width="1.5"/>
  <line x1="19" y1="12" x2="19" y2="38" stroke="#008CFF" stroke-width="2.5" stroke-linecap="round"/>
  <rect x="15" y="17" width="8" height="15" rx="1.5" fill="#008CFF"/>
  <line x1="32" y1="28" x2="32" y2="52" stroke="#00A3FF" stroke-width="2.5" stroke-linecap="round"/>
  <path d="M26 32H38L32 46L26 32Z" fill="#00A3FF"/>
  <line x1="45" y1="12" x2="45" y2="38" stroke="#00A3FF" stroke-width="2.5" stroke-linecap="round"/>
  <rect x="41" y="17" width="8" height="15" rx="1.5" fill="#00A3FF"/>
</svg>
"""

COMMON_CSS = """
:root {
  --bg:#000000; --sec:#05070B; --card:#090D14; --elev:#0D1420;
  --blue:#00A3FF; --eblue:#008CFF; --ok:#00E5A0; --bad:#FF4565; --warn:#FFB547;
  --txt:#F5F9FF; --muted:#8493A8; --bdr:#14263A;
}
* { box-sizing:border-box; margin:0; padding:0; font-family:Inter,system-ui,-apple-system,sans-serif; }
body { background:var(--bg); color:var(--txt); min-height:100vh; }
.topbar { display:flex; align-items:center; justify-content:space-between; padding:14px 24px; background:var(--sec); border-bottom:1px solid var(--bdr); }
.brand { display:flex; align-items:center; gap:10px; font-weight:800; letter-spacing:2px; }
.container { max-width:1280px; margin:0 auto; padding:24px; }
.grid { display:grid; gap:16px; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); }
.card { background:var(--card); border:1px solid var(--bdr); border-radius:12px; padding:18px; }
.label { font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:1px; }
.val { font-size:24px; font-weight:700; margin-top:6px; }
.btn { background:var(--blue); color:#000; border:none; padding:10px 16px; border-radius:8px; font-weight:700; cursor:pointer; }
.btn-danger { background:var(--bad); color:#fff; }
.btn-ghost { background:var(--elev); color:var(--txt); border:1px solid var(--bdr); }
input { width:100%; background:var(--sec); border:1px solid var(--bdr); color:var(--txt); padding:10px 12px; border-radius:8px; margin-top:6px; }
.hidden { display:none; }
pre { background:var(--sec); border:1px solid var(--bdr); padding:12px; border-radius:8px; overflow:auto; font-size:12px; color:var(--muted); }
"""


def render_user_app() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>VELTRON — AI Automated Trading Platform</title>
<style>{COMMON_CSS}</style>
</head>
<body>
<header class="topbar">
  <div class="brand">{VELTRON_LOGO_SVG}<span>VELTRON</span></div>
  <div id="userControls" class="hidden" style="display:flex;gap:10px;align-items:center;">
    <span id="userEmail" style="color:var(--muted);font-size:13px;"></span>
    <button class="btn btn-ghost" onclick="logout()">Logout</button>
  </div>
</header>

<div class="container">
  <div id="authView" class="card" style="max-width:440px;margin:40px auto;">
    <h2 style="margin-bottom:6px;">Access VELTRON</h2>
    <p style="color:var(--muted);font-size:14px;margin-bottom:16px;">AI-Powered Multi-User Automated Trading</p>
    <div style="display:flex;gap:8px;margin-bottom:16px;">
      <button class="btn" style="flex:1" onclick="setMode('login')">Login</button>
      <button class="btn btn-ghost" style="flex:1" onclick="setMode('register')">Register</button>
    </div>
    <div id="nameWrap" class="hidden" style="margin-bottom:12px;">
      <label class="label">Full Name</label><input id="fullName" placeholder="Alex Mercer"/>
    </div>
    <div style="margin-bottom:12px;">
      <label class="label">Email</label><input id="email" type="email" placeholder="trader@domain.com"/>
    </div>
    <div style="margin-bottom:16px;">
      <label class="label">Password</label><input id="password" type="password" placeholder="Minimum 10 characters"/>
    </div>
    <button class="btn" style="width:100%" onclick="submitAuth()">Continue</button>
    <p id="authMsg" style="color:var(--bad);font-size:13px;margin-top:10px;"></p>
  </div>

  <div id="dashView" class="hidden">
    <div class="grid" style="margin-bottom:16px;">
      <div class="card"><div class="label">Balance</div><div id="bal" class="val">$0.00</div></div>
      <div class="card"><div class="label">Equity</div><div id="eq" class="val">$0.00</div></div>
      <div class="card"><div class="label">Bot Status</div><div id="botStatus" class="val" style="color:var(--blue);font-size:18px;">STOPPED</div></div>
      <div class="card"><div class="label">MT5 Connection</div><div id="mt5Conn" class="val" style="font-size:16px;color:var(--warn);">NOT CONNECTED</div></div>
    </div>

    <div class="card" style="margin-bottom:16px;border-color:#00A3FF33;">
      <div class="label">Live Bot Telemetry</div>
      <p id="botNote" style="margin-top:8px;color:var(--txt);font-size:14px;">No active bot cycle yet.</p>
      <p id="bridgeTokenWrap" style="margin-top:8px;color:var(--muted);font-size:12px;"></p>
    </div>

    <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(340px,1fr));">
      <div class="card">
        <h3 style="margin-bottom:12px;">Exness MetaTrader 5 Setup</h3>
        <label class="label">MT5 Login</label><input id="mt5Login" type="number" placeholder="12345678"/>
        <label class="label" style="margin-top:10px;display:block;">MT5 Password (AES-256-GCM Encrypted)</label><input id="mt5Pass" type="password"/>
        <label class="label" style="margin-top:10px;display:block;">Exness Server</label><input id="mt5Server" placeholder="Exness-MT5Trial7"/>
        <label class="label" style="margin-top:10px;display:block;">Windows Terminal Path</label><input id="termDir" value="C:\\VeltronTerminals\\account_1"/>
        <div style="display:flex;gap:10px;margin-top:14px;">
          <button class="btn" onclick="connectMT5()">Save & Verify</button>
          <button id="toggleAutoBtn" class="btn btn-ghost" onclick="toggleAutomation()">Enable Bot</button>
        </div>
        <p id="mt5Msg" style="font-size:13px;color:var(--muted);margin-top:10px;"></p>
      </div>

      <div class="card">
        <h3 style="margin-bottom:12px;">VELTRON Intelligence (OpenRouter AI)</h3>
        <div id="aiChat" style="height:210px;overflow-y:auto;background:var(--sec);border:1px solid var(--bdr);border-radius:8px;padding:12px;margin-bottom:10px;font-size:13px;"></div>
        <div style="display:flex;gap:8px;">
          <input id="aiPrompt" placeholder="Ask about XAUUSD setup, risk limits, or bot status..." style="margin-top:0;"/>
          <button class="btn" onclick="askAI()">Ask</button>
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:16px;">
      <h3 style="margin-bottom:10px;">Execution & Risk Decisions</h3>
      <pre id="execLog">[]</pre>
    </div>
  </div>
</div>

<script>
let mode = 'login';
function setMode(m) {{ mode = m; document.getElementById('nameWrap').classList.toggle('hidden', m === 'login'); }}
async function submitAuth() {{
  const endpoint = mode === 'login' ? '/api/auth/login' : '/api/auth/register';
  const r = await fetch(endpoint, {{
    method:'POST', headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{email:email.value, password:password.value, full_name:fullName.value || 'Trader'}})
  }});
  const d = await r.json();
  if(!r.ok) {{ authMsg.innerText = d.detail || 'Authentication failed'; return; }}
  loadDashboard();
}}
async function loadDashboard() {{
  const r = await fetch('/api/dashboard');
  if(!r.ok) return;
  const d = await r.json();
  authView.classList.add('hidden'); dashView.classList.remove('hidden'); userControls.classList.remove('hidden');
  userEmail.innerText = d.email;
  if(d.account) {{
    bal.innerText = d.account.currency + ' ' + d.account.balance;
    eq.innerText = d.account.currency + ' ' + d.account.equity;
    botStatus.innerText = d.account.bot_status;
    mt5Conn.innerText = d.account.connection_status;
    botNote.innerText = d.account.last_bot_note || 'Waiting for next evaluation cycle.';
    bridgeTokenWrap.innerText = 'Windows Bridge Token (keep secret): ' + d.account.bridge_token;
    toggleAutoBtn.innerText = d.account.automation_enabled ? 'Stop Bot' : 'Enable Bot';
  }}
  execLog.innerText = JSON.stringify(d.orders || [], null, 2);
}}
async function connectMT5() {{
  const r = await fetch('/api/broker/connect', {{
    method:'POST', headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{mt5_login:Number(mt5Login.value), mt5_password:mt5Pass.value, mt5_server:mt5Server.value, terminal_dir:termDir.value}})
  }});
  const d = await r.json();
  mt5Msg.innerText = d.message || d.detail || JSON.stringify(d);
  loadDashboard();
}}
async function toggleAutomation() {{ await fetch('/api/broker/toggle-automation', {{method:'POST'}}); loadDashboard(); }}
async function askAI() {{
  const q = aiPrompt.value; if(!q) return;
  aiChat.innerHTML += `<div style="margin-bottom:8px;color:var(--blue)"><b>You:</b> ${{q}}</div>`;
  aiPrompt.value = '';
  const r = await fetch('/api/ai/chat', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{message:q}})}});
  const d = await r.json();
  aiChat.innerHTML += `<div style="margin-bottom:10px;"><b>VELTRON AI:</b> ${{d.reply || d.detail}}</div>`;
  aiChat.scrollTop = aiChat.scrollHeight;
}}
async function logout() {{ await fetch('/api/auth/logout', {{method:'POST'}}); location.reload(); }}
loadDashboard();
setInterval(loadDashboard, 15000);
</script>
</body>
</html>"""


def render_hidden_admin() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>VELTRON // Admin Control</title>
<style>{COMMON_CSS}</style>
</head>
<body>
<header class="topbar">
  <div class="brand">{VELTRON_LOGO_SVG}<span>VELTRON <span style="color:var(--blue)">ADMIN</span></span></div>
  <button id="adminLogoutBtn" class="btn btn-ghost hidden" onclick="adminLogout()">Lock Admin</button>
</header>
<div class="container">
  <div id="adminLogin" class="card" style="max-width:400px;margin:60px auto;">
    <h3 style="margin-bottom:8px;">Restricted Control Plane</h3>
    <p style="color:var(--muted);font-size:13px;margin-bottom:14px;">Enter ADMIN_PASSWORD</p>
    <input id="adminPass" type="password" placeholder="ADMIN_PASSWORD"/>
    <button class="btn" style="width:100%;margin-top:14px;" onclick="loginAdmin()">Unlock /admin</button>
    <p id="adminErr" style="color:var(--bad);font-size:13px;margin-top:10px;"></p>
  </div>
  <div id="adminDash" class="hidden">
    <div class="grid" style="margin-bottom:16px;">
      <div class="card">
        <div class="label">Global Emergency Kill Switch</div>
        <div id="killState" class="val" style="font-size:20px;margin-bottom:12px;">SAFE</div>
        <button class="btn btn-danger" onclick="toggleKillSwitch()">Toggle Kill Switch</button>
      </div>
      <div class="card">
        <div class="label">OpenRouter Model</div>
        <input id="aiModel" value="openai/gpt-4o-mini"/>
        <button class="btn" style="margin-top:10px;" onclick="saveModel()">Save Model</button>
      </div>
      <div class="card"><div class="label">Users</div><div id="userCount" class="val">0</div></div>
      <div class="card"><div class="label">Brokers</div><div id="brokerCount" class="val">0</div></div>
    </div>
    <div class="card" style="margin-bottom:16px;"><h3 style="margin-bottom:10px;">Accounts & Workers</h3><pre id="adminOverview"></pre></div>
    <div class="card"><h3 style="margin-bottom:10px;">Audit Logs</h3><pre id="auditLogs"></pre></div>
  </div>
</div>
<script>
async function loginAdmin() {{
  const r = await fetch('/api/admin/login', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{password:adminPass.value}})}});
  const d = await r.json();
  if(!r.ok) {{ adminErr.innerText = d.detail || 'Denied'; return; }}
  loadAdmin();
}}
async function loadAdmin() {{
  const r = await fetch('/api/admin/overview');
  if(!r.ok) return;
  const d = await r.json();
  adminLogin.classList.add('hidden'); adminDash.classList.remove('hidden'); adminLogoutBtn.classList.remove('hidden');
  killState.innerText = d.kill_switch ? 'ACTIVE (ALL ENTRIES BLOCKED)' : 'INACTIVE';
  killState.style.color = d.kill_switch ? 'var(--bad)' : 'var(--ok)';
  aiModel.value = d.ai_model;
  userCount.innerText = d.users.length; brokerCount.innerText = d.brokers.length;
  adminOverview.innerText = JSON.stringify({{users:d.users, brokers:d.brokers}}, null, 2);
  auditLogs.innerText = JSON.stringify(d.audit_logs, null, 2);
}}
async function toggleKillSwitch() {{ await fetch('/api/admin/kill-switch', {{method:'POST'}}); loadAdmin(); }}
async function saveModel() {{ await fetch('/api/admin/ai-model', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{model:aiModel.value}})}}); loadAdmin(); }}
async function adminLogout() {{ await fetch('/api/admin/logout', {{method:'POST'}}); location.reload(); }}
loadAdmin();
</script>
</body>
</html>"""