import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone


def run_worker_action(payload: dict) -> dict:
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return {
            "ok": False,
            "status": "NOT_CONFIGURED",
            "error": "MetaTrader5 package requires 64-bit Windows. Use windows_bridge_agent.py on your Windows MT5 machine to connect to Render/Railway.",
        }

    terminal_exe = os.path.join(payload["terminal_dir"], "terminal64.exe")
    if not os.path.exists(terminal_exe):
        return {"ok": False, "status": "TERMINAL_MISSING", "error": f"terminal64.exe not found in {payload['terminal_dir']}"}

    ok = mt5.initialize(
        terminal_exe,
        login=int(payload["login"]),
        password=payload["password"],
        server=payload["server"],
        timeout=60000,
        portable=True,
    )
    if not ok:
        return {"ok": False, "status": "CONNECTION_FAILED", "error": str(mt5.last_error())}

    try:
        term = mt5.terminal_info()
        acct = mt5.account_info()
        if term is None or acct is None:
            return {"ok": False, "status": "INFO_UNAVAILABLE", "error": str(mt5.last_error())}

        if int(acct.login) != int(payload["login"]) or acct.server != payload["server"]:
            return {"ok": False, "status": "IDENTITY_MISMATCH", "error": "MT5 account identity mismatch"}

        if os.path.normcase(os.path.abspath(term.data_path)) != os.path.normcase(os.path.abspath(payload["terminal_dir"])):
            return {"ok": False, "status": "ISOLATION_VIOLATION", "error": "Terminal data_path mismatch"}

        action = payload["action"]
        if action == "verify_and_sync":
            symbol = payload.get("symbol", "XAUUSD")
            mt5.symbol_select(symbol, True)
            info = mt5.symbol_info(symbol)
            tick = mt5.symbol_info_tick(symbol)
            r_m5 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 0, 100)
            r_m15 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 0, 100)
            r_h1 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, 100)
            return {
                "ok": True,
                "status": "CONNECTED" if term.connected else "DISCONNECTED",
                "account": {
                    "login": acct.login,
                    "server": acct.server,
                    "balance": str(acct.balance),
                    "equity": str(acct.equity),
                    "margin_free": str(acct.margin_free),
                    "currency": acct.currency,
                    "trade_allowed": bool(term.trade_allowed and acct.trade_allowed and acct.trade_expert),
                },
                "symbol_info": info._asdict() if info else None,
                "tick": tick._asdict() if tick else None,
                "candles": {
                    "M5": [dict(zip(r_m5.dtype.names, map(float, r))) for r in r_m5] if r_m5 is not None else [],
                    "M15": [dict(zip(r_m15.dtype.names, map(float, r))) for r in r_m15] if r_m15 is not None else [],
                    "H1": [dict(zip(r_h1.dtype.names, map(float, r))) for r in r_h1] if r_h1 is not None else [],
                },
                "positions": [p._asdict() for p in (mt5.positions_get() or ())],
            }

        if action == "send_order":
            side = payload["side"]
            symbol = payload["symbol"]
            mt5.symbol_select(symbol, True)
            tick = mt5.symbol_info_tick(symbol)
            order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
            price = tick.ask if side == "BUY" else tick.bid
            req = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": float(payload["volume"]),
                "type": order_type,
                "price": float(price),
                "sl": float(payload["stop_loss"]),
                "tp": float(payload["take_profit"]),
                "deviation": 20,
                "magic": 202611,
                "comment": payload["client_order_id"][:31],
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            check = mt5.order_check(req)
            if check is None or check.retcode != 0:
                return {"ok": False, "status": "ORDER_CHECK_FAILED", "error": getattr(check, "comment", str(mt5.last_error()))}
            res = mt5.order_send(req)
            if res is None:
                return {"ok": False, "status": "TIMEOUT_RECONCILE", "error": str(mt5.last_error())}
            return {
                "ok": res.retcode == mt5.TRADE_RETCODE_DONE,
                "status": "FILLED" if res.retcode == mt5.TRADE_RETCODE_DONE else "REJECTED",
                "retcode": res.retcode,
                "order": res.order,
                "deal": res.deal,
                "price": res.price,
                "comment": res.comment,
            }

        if action == "reconcile":
            now = datetime.now(timezone.utc)
            return {
                "ok": True,
                "positions": [p._asdict() for p in (mt5.positions_get() or ())],
                "deals": [d._asdict() for d in (mt5.history_deals_get(now - timedelta(hours=24), now) or ())],
            }

        return {"ok": False, "status": "UNKNOWN_ACTION"}
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdin", action="store_true")
    parser.parse_args()
    print(json.dumps(run_worker_action(json.loads(sys.stdin.read())), default=str))