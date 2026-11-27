import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime, timezone
from decimal import Decimal
from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from dotenv import load_dotenv
from flask import Flask, jsonify, make_response, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.middleware.proxy_fix import ProxyFix

from bot_runner import VeltronBotRunner
from database import (
    AuditLog, BotStatus, BrokerAccount, CredentialCipher,
    ExecutionCommand, ExecutionState, SystemSetting, User,
    get_or_create_persistent_keys, init_db
)
from strategy_risk_ai import call_openrouter_sync
from ui import render_hidden_admin, render_user_app

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
PORT = int(os.getenv("PORT", "5000"))

if not DATABASE_URL or not ADMIN_PASSWORD or not OPENROUTER_API_KEY:
    raise RuntimeError("Missing required .env variables: DATABASE_URL, ADMIN_PASSWORD, OPENROUTER_API_KEY")

engine, SessionLocal = init_db(DATABASE_URL)
keys = get_or_create_persistent_keys(SessionLocal)
cipher = CredentialCipher(keys["aes_key_b64"])
serializer = URLSafeTimedSerializer(keys["session_secret"])
ph = PasswordHasher()

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)


def get_setting(db, key: str, default: dict) -> dict:
    row = db.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key, value_json=default)
        db.add(row)
        db.commit()
    return row.value_json


def run_isolated_worker(payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, "mt5_worker.py", "--stdin"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=70,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"ok": False, "status": "WORKER_ERROR", "error": proc.stderr or "Worker error"}
    return json.loads(proc.stdout)


with SessionLocal() as db:
    get_setting(db, "kill_switch", {"active": False})
    get_setting(db, "ai_config", {"model": "openai/gpt-4o-mini"})

_bot_runner = VeltronBotRunner(SessionLocal, OPENROUTER_API_KEY, run_isolated_worker, cipher)
_bot_runner.start()


def auto_open_local_browser() -> None:
    if os.getenv("RENDER") or os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("VELTRON_NO_BROWSER") == "1":
        return
    url = f"http://127.0.0.1:{PORT}"
    for _ in range(25):
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=1) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.3)


def require_user(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = request.cookies.get("veltron_session")
        if not token:
            return jsonify({"detail": "Not authenticated"}), 401
        try:
            data = serializer.loads(token, max_age=86400 * 7)
        except BadSignature:
            return jsonify({"detail": "Session expired"}), 401
        with SessionLocal() as db:
            user = db.get(User, data["uid"])
            if not user or user.is_suspended:
                return jsonify({"detail": "Unauthorized"}), 401
            return fn(user, *args, **kwargs)
    return wrapper


def require_admin(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = request.cookies.get("veltron_admin")
        if not token:
            return jsonify({"detail": "Admin auth required"}), 401
        try:
            data = serializer.loads(token, max_age=3600 * 12)
            if not data.get("is_admin"):
                return jsonify({"detail": "Forbidden"}), 403
        except BadSignature:
            return jsonify({"detail": "Admin session expired"}), 401
        return fn(*args, **kwargs)
    return wrapper


@app.get("/health")
def health():
    return jsonify({"status": "ok", "time": datetime.now(timezone.utc).isoformat()})


@app.get("/")
def index():
    return render_user_app()


@app.get("/admin")
def hidden_admin():
    return render_hidden_admin()


@app.post("/api/auth/register")
def register():
    body = request.get_json(force=True)
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""
    full_name = (body.get("full_name") or "Trader").strip()
    if "@" not in email or len(password) < 10:
        return jsonify({"detail": "Valid email and password (min 10 chars) required"}), 400
    with SessionLocal() as db:
        if db.query(User).filter(User.email == email).first():
            return jsonify({"detail": "Email already registered"}), 409
        user = User(email=email, full_name=full_name, password_hash=ph.hash(password))
        db.add(user)
        db.commit()
        db.refresh(user)
        db.add(AuditLog(actor=email, action="USER_REGISTERED", details={"user_id": str(user.id)}))
        db.commit()
        resp = make_response(jsonify({"ok": True}))
        resp.set_cookie("veltron_session", serializer.dumps({"uid": str(user.id)}), httponly=True, samesite="Lax", secure=request.is_secure)
        return resp


@app.post("/api/auth/login")
def login():
    body = request.get_json(force=True)
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            return jsonify({"detail": "Invalid credentials"}), 401
        try:
            ph.verify(user.password_hash, password)
        except VerifyMismatchError:
            return jsonify({"detail": "Invalid credentials"}), 401
        resp = make_response(jsonify({"ok": True}))
        resp.set_cookie("veltron_session", serializer.dumps({"uid": str(user.id)}), httponly=True, samesite="Lax", secure=request.is_secure)
        return resp


@app.post("/api/auth/logout")
def logout():
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("veltron_session")
    return resp


@app.get("/api/dashboard")
@require_user
def dashboard(user: User):
    with SessionLocal() as db:
        acct = db.query(BrokerAccount).filter(BrokerAccount.user_id == user.id).first()
        orders = (
            db.query(ExecutionCommand)
            .filter(ExecutionCommand.user_id == user.id)
            .order_by(ExecutionCommand.created_at.desc())
            .limit(20)
            .all()
        )
        return jsonify({
            "email": user.email,
            "account": {
                "balance": str(acct.balance),
                "equity": str(acct.equity),
                "currency": acct.currency,
                "bot_status": acct.bot_status.value,
                "connection_status": acct.connection_status,
                "automation_enabled": acct.automation_enabled,
                "last_bot_note": acct.last_bot_note,
                "bridge_token": acct.bridge_token,
            } if acct else None,
            "orders": [
                {
                    "client_order_id": o.client_order_id,
                    "symbol": o.symbol,
                    "side": o.side,
                    "volume": str(o.volume),
                    "state": o.state.value,
                    "reason": o.reason,
                }
                for o in orders
            ],
        })


@app.post("/api/broker/connect")
@require_user
def connect_mt5(user: User):
    body = request.get_json(force=True)
    with SessionLocal() as db:
        acct = db.query(BrokerAccount).filter(BrokerAccount.user_id == user.id).first()
        enc = cipher.encrypt(body["mt5_password"])
        if acct is None:
            acct = BrokerAccount(
                user_id=user.id,
                mt5_login=int(body["mt5_login"]),
                mt5_server=body["mt5_server"].strip(),
                encrypted_password=enc,
                terminal_dir=body["terminal_dir"].strip(),
                bridge_token=secrets.token_urlsafe(32),
            )
            db.add(acct)
        else:
            acct.mt5_login = int(body["mt5_login"])
            acct.mt5_server = body["mt5_server"].strip()
            acct.encrypted_password = enc
            acct.terminal_dir = body["terminal_dir"].strip()
        db.commit()

        if sys.platform == "win32":
            res = run_isolated_worker({
                "action": "verify_and_sync",
                "login": acct.mt5_login,
                "password": body["mt5_password"],
                "server": acct.mt5_server,
                "terminal_dir": acct.terminal_dir,
                "symbol": "XAUUSD",
            })
            if res.get("ok"):
                info = res["account"]
                acct.balance = Decimal(info["balance"])
                acct.equity = Decimal(info["equity"])
                acct.margin_free = Decimal(info["margin_free"])
                acct.currency = info["currency"]
                acct.connection_status = res["status"]
                acct.latest_market_json = res
                acct.last_heartbeat = datetime.now(timezone.utc)
            else:
                acct.connection_status = res.get("status", "ERROR")
                acct.last_error = res.get("error")
            db.commit()
            return jsonify({"ok": res.get("ok", False), "message": res.get("error") or f"MT5 {acct.connection_status}"})

        acct.connection_status = "WAITING_FOR_WINDOWS_BRIDGE"
        db.commit()
        return jsonify({
            "ok": True,
            "message": "Credentials encrypted & saved. Run windows_bridge_agent.py on your Windows MT5 machine using your Bridge Token.",
        })


@app.post("/api/broker/toggle-automation")
@require_user
def toggle_automation(user: User):
    with SessionLocal() as db:
        acct = db.query(BrokerAccount).filter(BrokerAccount.user_id == user.id).first()
        if not acct:
            return jsonify({"detail": "Connect MT5 first"}), 404
        ks = get_setting(db, "kill_switch", {"active": False})
        if ks.get("active") and not acct.automation_enabled:
            return jsonify({"detail": "Global Kill Switch is active"}), 403
        acct.automation_enabled = not acct.automation_enabled
        acct.bot_status = BotStatus.RUNNING if acct.automation_enabled else BotStatus.STOPPED
        db.commit()
        return jsonify({"automation_enabled": acct.automation_enabled})


# === WINDOWS MT5 BRIDGE ENDPOINTS ===
@app.post("/api/bridge/sync")
def bridge_sync():
    token = request.headers.get("X-Bridge-Token", "")
    payload = request.get_json(force=True)
    with SessionLocal() as db:
        acct = db.query(BrokerAccount).filter(BrokerAccount.bridge_token == token).first()
        if not acct:
            return jsonify({"detail": "Invalid bridge token"}), 401
        if payload.get("ok"):
            info = payload["account"]
            acct.balance = Decimal(info["balance"])
            acct.equity = Decimal(info["equity"])
            acct.margin_free = Decimal(info["margin_free"])
            acct.currency = info["currency"]
            acct.connection_status = payload["status"]
            acct.latest_market_json = payload
            acct.last_heartbeat = datetime.now(timezone.utc)
        else:
            acct.connection_status = payload.get("status", "ERROR")
            acct.last_error = payload.get("error")

        queued = (
            db.query(ExecutionCommand)
            .filter_by(broker_account_id=acct.id, state=ExecutionState.APPROVED_QUEUED_FOR_MT5)
            .all()
        )
        out = []
        for cmd in queued:
            cmd.state = ExecutionState.SUBMITTED
            out.append({
                "client_order_id": cmd.client_order_id,
                "symbol": cmd.symbol,
                "side": cmd.side,
                "volume": str(cmd.volume),
                "stop_loss": str(cmd.stop_loss),
                "take_profit": str(cmd.take_profit),
            })
        db.commit()
        return jsonify({"ok": True, "pending_orders": out})


@app.post("/api/bridge/execution-result")
def bridge_exec_result():
    token = request.headers.get("X-Bridge-Token", "")
    payload = request.get_json(force=True)
    with SessionLocal() as db:
        acct = db.query(BrokerAccount).filter(BrokerAccount.bridge_token == token).first()
        if not acct:
            return jsonify({"detail": "Invalid bridge token"}), 401
        cmd = db.query(ExecutionCommand).filter_by(
            broker_account_id=acct.id, client_order_id=payload.get("client_order_id")
        ).first()
        if cmd:
            status = payload.get("status")
            if status == "TIMEOUT_RECONCILE":
                cmd.state = ExecutionState.RECONCILIATION_REQUIRED
                acct.reconciliation_required = True
            elif payload.get("ok"):
                cmd.state = ExecutionState.FILLED
                cmd.broker_ticket = payload.get("order") or payload.get("deal")
            else:
                cmd.state = ExecutionState.REJECTED
                cmd.reason = payload.get("error") or payload.get("comment")
            db.commit()
        return jsonify({"ok": True})


# === AI ASSISTANT ===
@app.post("/api/ai/chat")
@require_user
def ai_chat(user: User):
    body = request.get_json(force=True)
    msg = (body.get("message") or "").strip()
    if not msg:
        return jsonify({"detail": "Message required"}), 400
    with SessionLocal() as db:
        acct = db.query(BrokerAccount).filter(BrokerAccount.user_id == user.id).first()
        model = get_setting(db, "ai_config", {"model": "openai/gpt-4o-mini"})["model"]
        ks = get_setting(db, "kill_switch", {"active": False})["active"]
        ctx = {
            "email": user.email,
            "kill_switch": ks,
            "connection_status": acct.connection_status if acct else "NOT_CONNECTED",
            "bot_status": acct.bot_status.value if acct else "STOPPED",
            "bot_note": acct.last_bot_note if acct else None,
            "balance": str(acct.balance) if acct else "0.00",
            "equity": str(acct.equity) if acct else "0.00",
        }
    reply = call_openrouter_sync(
        OPENROUTER_API_KEY,
        model,
        "You are VELTRON INTELLIGENCE, a disciplined trading assistant. Only use verified data from the user context; never fabricate market prices or guarantee profits.",
        f"Context: {json.dumps(ctx)}\nQuestion: {msg}",
    )
    return jsonify({"reply": reply})


# === HIDDEN /admin API ===
@app.post("/api/admin/login")
def admin_login():
    body = request.get_json(force=True)
    if not hmac.compare_digest(body.get("password", ""), ADMIN_PASSWORD):
        return jsonify({"detail": "Invalid admin password"}), 401
    with SessionLocal() as db:
        db.add(AuditLog(actor="ADMIN", action="ADMIN_LOGIN", details={}))
        db.commit()
    resp = make_response(jsonify({"ok": True}))
    resp.set_cookie("veltron_admin", serializer.dumps({"is_admin": True}), httponly=True, samesite="Lax", secure=request.is_secure)
    return resp


@app.post("/api/admin/logout")
def admin_logout():
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("veltron_admin")
    return resp


@app.get("/api/admin/overview")
@require_admin
def admin_overview():
    with SessionLocal() as db:
        ks = get_setting(db, "kill_switch", {"active": False})["active"]
        model = get_setting(db, "ai_config", {"model": "openai/gpt-4o-mini"})["model"]
        users = [{"id": str(u.id), "email": u.email, "suspended": u.is_suspended} for u in db.query(User).all()]
        brokers = [
            {"login": b.mt5_login, "server": b.mt5_server, "status": b.connection_status, "bot": b.bot_status.value}
            for b in db.query(BrokerAccount).all()
        ]
        logs = [
            {"id": l.id, "actor": l.actor, "action": l.action, "details": l.details, "at": str(l.created_at)}
            for l in db.query(AuditLog).order_by(AuditLog.id.desc()).limit(30).all()
        ]
        return jsonify({"kill_switch": ks, "ai_model": model, "users": users, "brokers": brokers, "audit_logs": logs})


@app.post("/api/admin/kill-switch")
@require_admin
def toggle_kill_switch():
    with SessionLocal() as db:
        row = db.get(SystemSetting, "kill_switch")
        new_state = not row.value_json["active"]
        row.value_json = {"active": new_state}
        if new_state:
            db.query(BrokerAccount).update({BrokerAccount.automation_enabled: False, BrokerAccount.bot_status: BotStatus.MANUAL_PAUSE})
        db.add(AuditLog(actor="ADMIN", action="GLOBAL_KILL_SWITCH_TOGGLED", details={"active": new_state}))
        db.commit()
        return jsonify({"active": new_state})


@app.post("/api/admin/ai-model")
@require_admin
def update_ai_model():
    body = request.get_json(force=True)
    with SessionLocal() as db:
        row = db.get(SystemSetting, "ai_config")
        row.value_json = {"model": body["model"].strip()}
        db.add(AuditLog(actor="ADMIN", action="AI_MODEL_UPDATED", details={"model": body["model"].strip()}))
        db.commit()
        return jsonify({"ok": True})


if __name__ == "__main__":
    threading.Thread(target=auto_open_local_browser, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT, use_reloader=False)