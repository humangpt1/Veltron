import json
import subprocess
import sys
import time
import httpx

CLOUD_URL = "https://your-app.onrender.com"  # or your Railway URL
BRIDGE_TOKEN = "PASTE_BRIDGE_TOKEN_FROM_DASHBOARD"
MT5_LOGIN = 12345678
MT5_PASSWORD = "YOUR_EXNESS_MT5_PASSWORD"
MT5_SERVER = "Exness-MT5Trial7"
TERMINAL_DIR = r"C:\VeltronTerminals\account_1"


def call_local_worker(payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, "mt5_worker.py", "--stdin"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=70,
    )
    return json.loads(proc.stdout)


def main():
    print(f"VELTRON Windows MT5 Bridge starting -> {CLOUD_URL}")
    with httpx.Client(timeout=30.0) as client:
        while True:
            try:
                sync = call_local_worker({
                    "action": "verify_and_sync",
                    "login": MT5_LOGIN,
                    "password": MT5_PASSWORD,
                    "server": MT5_SERVER,
                    "terminal_dir": TERMINAL_DIR,
                    "symbol": "XAUUSD",
                })
                r = client.post(
                    f"{CLOUD_URL}/api/bridge/sync",
                    headers={"X-Bridge-Token": BRIDGE_TOKEN},
                    json=sync,
                )
                data = r.json()
                for cmd in data.get("pending_orders", []):
                    exec_res = call_local_worker({
                        "action": "send_order",
                        "login": MT5_LOGIN,
                        "password": MT5_PASSWORD,
                        "server": MT5_SERVER,
                        "terminal_dir": TERMINAL_DIR,
                        **cmd,
                    })
                    client.post(
                        f"{CLOUD_URL}/api/bridge/execution-result",
                        headers={"X-Bridge-Token": BRIDGE_TOKEN},
                        json={"client_order_id": cmd["client_order_id"], **exec_res},
                    )
            except Exception as exc:
                print("Bridge loop error:", exc)
            time.sleep(15)


if __name__ == "__main__":
    main()