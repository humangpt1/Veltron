import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from database import (
    AuditLog, BotStatus, BrokerAccount, DailyRiskSnapshot,
    ExecutionCommand, ExecutionState, SystemSetting
)
from strategy_risk_ai import ai_assess_setup_sync, evaluate_xauusd_strategy, is_london_session, validate_risk


class VeltronBotRunner:
    def __init__(self, SessionLocal, openrouter_key: str, run_local_worker_fn, cipher) -> None:
        self.SessionLocal = SessionLocal
        self.openrouter_key = openrouter_key
        self.run_local_worker_fn = run_local_worker_fn
        self.cipher = cipher
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="veltron-bot-runner")
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception as exc:
                print(f"[VELTRON BOT ERROR] {exc}", flush=True)
            time.sleep(30)

    def _tick(self) -> None:
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            ks_row = db.get(SystemSetting, "kill_switch")
            ai_row = db.get(SystemSetting, "ai_config")
            kill_switch = ks_row.value_json.get("active", False) if ks_row else False
            ai_model = ai_row.value_json.get("model", "openai/gpt-4o-mini") if ai_row else "openai/gpt-4o-mini"

            accounts = db.query(BrokerAccount).filter(BrokerAccount.automation_enabled == True).all()  # noqa: E712
            for acct in accounts:
                if kill_switch:
                    acct.bot_status = BotStatus.MANUAL_PAUSE
                    acct.last_bot_note = "Blocked by Global Kill Switch."
                    continue

                if acct.reconciliation_required:
                    acct.bot_status = BotStatus.RECONCILIATION_REQUIRED
                    acct.last_bot_note = "Paused pending MT5 order reconciliation."
                    continue

                # If running directly on Windows without remote bridge, sync locally
                if sys.platform == "win32" and (
                    not acct.last_heartbeat or (now - acct.last_heartbeat) > timedelta(seconds=25)
                ):
                    res = self.run_local_worker_fn({
                        "action": "verify_and_sync",
                        "login": acct.mt5_login,
                        "password": self.cipher.decrypt(acct.encrypted_password),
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
                        acct.last_heartbeat = now
                        acct.last_error = None
                    else:
                        acct.connection_status = res.get("status", "ERROR")
                        acct.last_error = res.get("error")

                # Verify fresh broker/bridge heartbeat (<= 90s)
                if not acct.last_heartbeat or (now - acct.last_heartbeat) > timedelta(seconds=90) or not acct.latest_market_json:
                    acct.bot_status = BotStatus.WAITING_FOR_MT5_BRIDGE
                    acct.last_bot_note = "Waiting for live MT5 terminal sync (Windows Bridge or local Windows MT5)."
                    continue

                if not is_london_session(now):
                    acct.bot_status = BotStatus.OUTSIDE_SESSION
                    acct.last_bot_note = "Monitoring XAUUSD — outside configured London session (08:00-16:00 Europe/London)."
                    continue

                acct.bot_status = BotStatus.RUNNING
                mkt = acct.latest_market_json
                candles = mkt.get("candles", {})
                setup = evaluate_xauusd_strategy(
                    candles.get("H1", []),
                    candles.get("M15", []),
                    candles.get("M5", []),
                )
                if setup.get("signal") == "NONE":
                    acct.last_bot_note = f"London session active. No CHoCH+POC setup ({setup.get('reason', 'awaiting trigger')})."
                    continue

                # Call VELTRON Intelligence (OpenRouter)
                assessment = ai_assess_setup_sync(self.openrouter_key, ai_model, setup)
                if assessment.decision != "APPROVE_FOR_RISK_CHECK":
                    cmd = ExecutionCommand(
                        client_order_id=f"VLT-{uuid.uuid4().hex[:16]}",
                        user_id=acct.user_id,
                        broker_account_id=acct.id,
                        symbol="XAUUSD",
                        side=setup["signal"],
                        volume=Decimal("0"),
                        entry_price=Decimal(str(setup["entry"])),
                        stop_loss=Decimal(str(setup["stop_loss"])),
                        take_profit=Decimal(str(setup["take_profit"])),
                        state=ExecutionState.AI_REJECTED,
                        ai_explanation=assessment.explanation,
                        reason="AI rejected setup",
                    )
                    db.add(cmd)
                    acct.last_bot_note = f"AI rejected {setup['signal']}: {assessment.explanation}"
                    continue

                # Independent Risk Engine (mandatory, never bypassed)
                today = date.today()
                snap = db.query(DailyRiskSnapshot).filter_by(broker_account_id=acct.id, trading_date=today).first()
                if not snap:
                    snap = DailyRiskSnapshot(
                        broker_account_id=acct.id,
                        trading_date=today,
                        starting_equity=acct.equity,
                    )
                    db.add(snap)
                    db.flush()

                sym = mkt.get("symbol_info") or {}
                risk = validate_risk(
                    equity=acct.equity,
                    daily_pnl=snap.realised_pnl + snap.unrealised_pnl,
                    daily_start_equity=snap.starting_equity,
                    consecutive_losses=snap.consecutive_losses,
                    entry=Decimal(str(setup["entry"])),
                    sl=Decimal(str(setup["stop_loss"])),
                    tp=Decimal(str(setup["take_profit"])),
                    tick_size=Decimal(str(sym.get("trade_tick_size", "0.01"))),
                    tick_value=Decimal(str(sym.get("trade_tick_value_loss", "1.0"))),
                    vol_min=Decimal(str(sym.get("volume_min", "0.01"))),
                    vol_max=Decimal(str(sym.get("volume_max", "50.0"))),
                    vol_step=Decimal(str(sym.get("volume_step", "0.01"))),
                    spread_points=int(sym.get("spread", 999)),
                    kill_switch=kill_switch,
                    reconciliation_required=acct.reconciliation_required,
                    broker_healthy=(acct.connection_status == "CONNECTED"),
                )

                cid = f"VLT-{uuid.uuid4().hex[:16]}"
                if not risk.approved:
                    db.add(ExecutionCommand(
                        client_order_id=cid,
                        user_id=acct.user_id,
                        broker_account_id=acct.id,
                        symbol="XAUUSD",
                        side=setup["signal"],
                        volume=Decimal("0"),
                        entry_price=Decimal(str(setup["entry"])),
                        stop_loss=Decimal(str(setup["stop_loss"])),
                        take_profit=Decimal(str(setup["take_profit"])),
                        state=ExecutionState.RISK_REJECTED,
                        ai_explanation=assessment.explanation,
                        reason=", ".join(risk.reasons),
                    ))
                    acct.last_bot_note = f"Risk blocked {setup['signal']}: {', '.join(risk.reasons)}"
                    continue

                cmd = ExecutionCommand(
                    client_order_id=cid,
                    user_id=acct.user_id,
                    broker_account_id=acct.id,
                    symbol="XAUUSD",
                    side=setup["signal"],
                    volume=risk.volume,
                    entry_price=Decimal(str(setup["entry"])),
                    stop_loss=Decimal(str(setup["stop_loss"])),
                    take_profit=Decimal(str(setup["take_profit"])),
                    state=ExecutionState.APPROVED_QUEUED_FOR_MT5,
                    ai_explanation=assessment.explanation,
                    reason="Approved by AI + Independent Risk Engine",
                )
                db.add(cmd)
                db.add(AuditLog(actor="BOT_RUNNER", action="ORDER_APPROVED", details={"client_order_id": cid, "lots": str(risk.volume)}))
                acct.last_bot_note = f"Approved {setup['signal']} {risk.volume} lots — queued for MT5 execution."

            db.commit()