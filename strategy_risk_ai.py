from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field, ValidationError


class AISetupAssessment(BaseModel):
    decision: Literal["APPROVE_FOR_RISK_CHECK", "REJECT"]
    direction: Literal["BUY", "SELL", "NONE"]
    setup_quality: Literal["HIGH", "MEDIUM", "LOW"]
    evidence: list[str] = Field(default_factory=list)
    missing_confirmations: list[str] = Field(default_factory=list)
    conflicting_conditions: list[str] = Field(default_factory=list)
    explanation: str


def ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def atr(candles: list[dict], period: int = 14) -> float:
    if len(candles) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h, l, prev_c = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    return sum(trs[-period:]) / period


def fixed_range_volume_profile(candles: list[dict], bins: int = 24) -> dict:
    if len(candles) < 10:
        return {"poc": 0.0, "vah": 0.0, "val": 0.0}
    lo = min(c["low"] for c in candles)
    hi = max(c["high"] for c in candles)
    if hi <= lo:
        return {"poc": lo, "vah": hi, "val": lo}
    step = (hi - lo) / bins
    vol_bins = [0.0] * bins
    for c in candles:
        mid = (c["high"] + c["low"] + c["close"]) / 3.0
        idx = min(bins - 1, max(0, int((mid - lo) / step)))
        vol_bins[idx] += float(c.get("tick_volume", 1.0))

    poc_idx = max(range(bins), key=lambda i: vol_bins[i])
    poc = lo + (poc_idx + 0.5) * step
    total_vol = sum(vol_bins) or 1.0
    acc = vol_bins[poc_idx]
    low_i, high_i = poc_idx, poc_idx
    while acc / total_vol < 0.70 and (low_i > 0 or high_i < bins - 1):
        left_v = vol_bins[low_i - 1] if low_i > 0 else -1
        right_v = vol_bins[high_i + 1] if high_i < bins - 1 else -1
        if right_v >= left_v and high_i < bins - 1:
            high_i += 1
            acc += vol_bins[high_i]
        elif low_i > 0:
            low_i -= 1
            acc += vol_bins[low_i]
        else:
            break
    return {
        "poc": round(poc, 2),
        "val": round(lo + low_i * step, 2),
        "vah": round(lo + (high_i + 1) * step, 2),
    }


def is_london_session(now_utc: datetime) -> bool:
    london_now = now_utc.astimezone(ZoneInfo("Europe/London"))
    return 8 <= london_now.hour < 16


def evaluate_xauusd_strategy(candles_h1: list[dict], candles_m15: list[dict], candles_m5: list[dict]) -> dict:
    if len(candles_h1) < 55 or len(candles_m15) < 55 or len(candles_m5) < 30:
        return {"signal": "NONE", "reason": "Insufficient completed candle history"}

    # Completed candles only (never look ahead into forming candle [-1])
    m15_c = candles_m15[:-1]
    m5_c = candles_m5[:-1]

    m15_closes = [c["close"] for c in m15_c]
    ema20 = ema(m15_closes, 20)[-1]
    ema50 = ema(m15_closes, 50)[-1]
    atr14 = atr(m15_c, 14)

    # Freeze Volume Profile before retracement
    vp = fixed_range_volume_profile(m15_c[-36:-3])
    last_m5 = m5_c[-1]
    prev_m5 = m5_c[-2]
    price = last_m5["close"]

    recent_high = max(c["high"] for c in m5_c[-10:-2])
    recent_low = min(c["low"] for c in m5_c[-10:-2])
    bullish_engulf = (
        last_m5["close"] > last_m5["open"]
        and prev_m5["close"] < prev_m5["open"]
        and last_m5["close"] > prev_m5["open"]
    )
    bearish_engulf = (
        last_m5["close"] < last_m5["open"]
        and prev_m5["close"] > prev_m5["open"]
        and last_m5["close"] < prev_m5["open"]
    )

    near_poc = abs(price - vp["poc"]) <= max(atr14 * 0.35, 0.5)
    signal, sl, tp = "NONE", 0.0, 0.0

    if ema20 > ema50 and price > ema20 and price > recent_high and near_poc and bullish_engulf:
        signal = "BUY"
        sl = round(min(c["low"] for c in m5_c[-4:]) - atr14 * 0.2, 2)
        tp = round(price + (price - sl) * 3.0, 2)
    elif ema20 < ema50 and price < ema20 and price < recent_low and near_poc and bearish_engulf:
        signal = "SELL"
        sl = round(max(c["high"] for c in m5_c[-4:]) + atr14 * 0.2, 2)
        tp = round(price - (sl - price) * 3.0, 2)

    return {
        "signal": signal,
        "entry": price,
        "stop_loss": sl,
        "take_profit": tp,
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "atr14": round(atr14, 2),
        "volume_profile": vp,
        "near_poc": near_poc,
        "bullish_engulfing": bullish_engulf,
        "bearish_engulfing": bearish_engulf,
    }


def call_openrouter_sync(api_key: str, model: str, system_prompt: str, user_prompt: str) -> str:
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is missing")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "VELTRON AI Trading Platform",
    }
    payload = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 900,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    with httpx.Client(timeout=25.0) as client:
        r = client.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def ai_assess_setup_sync(api_key: str, model: str, snapshot: dict) -> AISetupAssessment:
    sys_prompt = (
        "You are VELTRON INTELLIGENCE. Analyze ONLY the verified XAUUSD data provided. "
        "Reply with strict JSON ONLY containing keys: decision ('APPROVE_FOR_RISK_CHECK' or 'REJECT'), "
        "direction ('BUY','SELL','NONE'), setup_quality ('HIGH','MEDIUM','LOW'), "
        "evidence (list), missing_confirmations (list), conflicting_conditions (list), explanation (string)."
    )
    try:
        raw = call_openrouter_sync(api_key, model, sys_prompt, f"Verified market snapshot: {snapshot}")
        cleaned = raw.strip().removeprefix("```json").removesuffix("```").strip()
        return AISetupAssessment.model_validate_json(cleaned)
    except (ValidationError, Exception) as exc:
        return AISetupAssessment(
            decision="REJECT",
            direction="NONE",
            setup_quality="LOW",
            conflicting_conditions=[f"AI fail-safe triggered: {exc}"],
            explanation="AI service unavailable or malformed JSON; entry blocked safely.",
        )


@dataclass(frozen=True)
class RiskResult:
    approved: bool
    volume: Decimal
    reasons: list[str]


def validate_risk(
    *,
    equity: Decimal,
    daily_pnl: Decimal,
    daily_start_equity: Decimal,
    consecutive_losses: int,
    entry: Decimal,
    sl: Decimal,
    tp: Decimal,
    tick_size: Decimal,
    tick_value: Decimal,
    vol_min: Decimal,
    vol_max: Decimal,
    vol_step: Decimal,
    spread_points: int,
    kill_switch: bool,
    reconciliation_required: bool,
    broker_healthy: bool,
) -> RiskResult:
    reasons: list[str] = []
    if kill_switch:
        reasons.append("GLOBAL_KILL_SWITCH_ACTIVE")
    if reconciliation_required:
        reasons.append("RECONCILIATION_REQUIRED")
    if not broker_healthy:
        reasons.append("BROKER_CONNECTION_UNHEALTHY")
    if consecutive_losses >= 2:
        reasons.append("MAX_CONSECUTIVE_LOSSES_REACHED")
    if daily_start_equity > 0 and (-daily_pnl / daily_start_equity) >= Decimal("0.02"):
        reasons.append("DAILY_LOSS_LIMIT_2PCT_REACHED")
    if spread_points > 45:
        reasons.append("SPREAD_EXCEEDS_LIMIT")

    stop_dist = abs(entry - sl)
    tp_dist = abs(tp - entry)
    if stop_dist <= 0 or tp_dist <= 0 or (tp_dist / stop_dist) < Decimal("2.0"):
        reasons.append("REWARD_TO_RISK_BELOW_1_TO_2")
        return RiskResult(False, Decimal("0"), reasons)

    if tick_size <= 0 or tick_value <= 0 or vol_step <= 0:
        reasons.append("INVALID_BROKER_SPECS")
        return RiskResult(False, Decimal("0"), reasons)

    risk_usd = equity * Decimal("0.005")  # 0.5% risk per trade
    loss_per_lot = (stop_dist / tick_size) * tick_value
    raw_lots = risk_usd / loss_per_lot
    lots = min((raw_lots / vol_step).to_integral_value(rounding=ROUND_DOWN) * vol_step, vol_max)
    if lots < vol_min:
        reasons.append("CALCULATED_LOTS_BELOW_BROKER_MIN")

    return RiskResult(len(reasons) == 0, lots if not reasons else Decimal("0"), reasons)