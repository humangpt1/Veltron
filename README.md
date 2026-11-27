# VELTRON — AI-Powered Multi-User Automated Trading Platform (Flask Edition)

VELTRON is a self-hosted Flask + PostgreSQL + OpenRouter AI trading platform built for Exness MetaTrader 5 accounts using a deterministic **XAUUSD London Session CHoCH + Fixed Range Volume Profile (POC)** strategy gated by an **Independent Risk Engine**.

## Architecture Overview
- **Flask Web + Bot Control Plane (`app.py`, `bot_runner.py`)**: Serves the user trading UI (`/`), hidden admin control plane (`/admin`), REST APIs, PostgreSQL persistence, OpenRouter AI setup gate, and deterministic risk engine.
- **Windows MT5 Execution (`mt5_worker.py`, `windows_bridge_agent.py`)**: Because `MetaTrader5` only runs on 64-bit Windows, Linux cloud deployments (Render/Railway) pair with `windows_bridge_agent.py` running on your Windows PC/VPS where your Exness MT5 terminal is installed.

## Environment Variables (`.env`)
Only 3 variables are required:
- `DATABASE_URL` — PostgreSQL connection string (`postgresql://...` or `postgres://...`)
- `ADMIN_PASSWORD` — Password used to unlock `/admin`
- `OPENROUTER_API_KEY` — Your OpenRouter API key

## 1. Run Locally
1. Create a PostgreSQL database named `veltron`.
2. Fill `.env` with your `DATABASE_URL`, `ADMIN_PASSWORD`, and `OPENROUTER_API_KEY`.
3. Install dependencies:
   ```bash
   pip install -r requirements.txt