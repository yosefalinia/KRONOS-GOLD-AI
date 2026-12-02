"""Independent Pro BTB and SP2L signal engines. Telegram alerts only; no broker execution.
Signals are experimental research candidates and include their assumptions.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / ".strategy_state" / "strategy_shadow.json"
OUTPUT_PATH = ROOT / "strategy_shadow_signals.json"


def fetch_ohlc(symbol: str, interval: str, size: int, api_key: str) -> pd.DataFrame:
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={"symbol": symbol, "interval": interval, "outputsize": size + 5,
                "apikey": api_key, "format": "JSON", "timezone": "UTC"},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if "values" not in payload:
        raise RuntimeError(f"Twelve Data {interval}: {payload.get('message', payload)}")
    df = pd.DataFrame(payload["values"]).rename(columns={"datetime": "time"})
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = (df.dropna(subset=["time", "open", "high", "low", "close"])
            .drop_duplicates("time").sort_values("time").reset_index(drop=True))
    now = pd.Timestamp.now(tz="UTC")
    minutes = int(interval.replace("min", ""))
    df = df[df["time"] + pd.Timedelta(minutes=minutes) <= now]
    valid = ((df.high >= df[["open", "close", "low"]].max(axis=1)) &
             (df.low <= df[["open", "close", "high"]].min(axis=1)) &
             (df[["open", "high", "low", "close"]] > 0).all(axis=1))
    df = df[valid].tail(size).reset_index(drop=True)
    if len(df) < min(40, size):
        raise RuntimeError(f"Insufficient closed {interval} candles: {len(df)}")
    age = now - (df.time.iloc[-1] + pd.Timedelta(minutes=minutes))
    if age > pd.Timedelta(minutes=minutes * 4):
        raise RuntimeError(f"Stale {interval} data: {age}")
    return df


def _atr(df: pd.DataFrame, period: int = 14) -> float:
    pc = df.close.shift(1)
    tr = pd.concat([df.high-df.low, (df.high-pc).abs(), (df.low-pc).abs()], axis=1).max(axis=1)
    val = tr.rolling(period).mean().iloc[-1]
    return float(val) if pd.notna(val) and val > 0 else float((df.high-df.low).tail(period).mean())


def _level_distance(price: float, point: float, spacing_points: int) -> float:
    step = point * spacing_points
    return round(price / step) * step


def detect_round_levels(price: float, point: float = 0.01) -> List[Dict]:
    """Gold levels at 250/500/1000 broker points; point size is configurable."""
    levels = []
    for points in (250, 500, 1000):
        value = _level_distance(price, point, points)
        levels.append({"price": round(value, 6), "spacing_points": points,
                       "distance": abs(price-value)})
    return sorted(levels, key=lambda x: x["distance"])


def _trend(df: pd.DataFrame, n: int = 12) -> str:
    w = df.tail(n)
    up = (w.low.diff().dropna() > 0).sum()
    down = (w.high.diff().dropna() < 0).sum()
    if up >= max(4, n // 3) and w.close.iloc[-1] > w.close.iloc[0]:
        return "UP"
    if down >= max(4, n // 3) and w.close.iloc[-1] < w.close.iloc[0]:
        return "DOWN"
    return "RANGE"


def _gap_up(a: pd.Series, b: pd.Series) -> float:
    return max(0.0, float(b.low) - float(a.high))


def _gap_down(a: pd.Series, b: pd.Series) -> float:
    return max(0.0, float(a.low) - float(b.high))


def sp2l_signal(m1: pd.DataFrame, m5: pd.DataFrame, point: float = 0.01) -> Optional[Dict]:
    """M1 setup detection; M5 is recorded as context, never a hard veto.

    P-Gap is treated as an inter-candle price gap here as a configurable
    research proxy, not asserted as the instructor's complete mathematical rule.
    """
    if len(m1) < 40 or len(m5) < 20:
        return None
    d = m1.reset_index(drop=True)
    last = d.iloc[-1]
    prior = d.iloc[-2]
    atr = _atr(d)
    if atr <= 0:
        return None
    trend = _trend(d.iloc[:-2], 12)
    m5_trend = _trend(m5, 12)
    gap_min = float(os.getenv("SP2L_MIN_PGAP_ATR", "0.05")) * atr
    spike = None
    # Candidate spike: directional close and a P-Gap between adjacent closed bars.
    if trend == "UP":
        gap = _gap_up(prior, last)
        if gap >= gap_min and last.close > last.open:
            spike = "BUY"
    elif trend == "DOWN":
        gap = _gap_down(prior, last)
        if gap >= gap_min and last.close < last.open:
            spike = "SELL"
    if not spike:
        return None
    # A two-leg correction is only a shadow candidate; exact AB=CD tolerance is unverified.
    recent = d.tail(8)
    if spike == "BUY":
        impulse_origin = float(recent.low.min())
        entry = float(last.high)
        stop = impulse_origin - 0.1 * atr
        target = entry + (entry-stop)  # documented 1R research target
        correction_seen = bool((recent.low.iloc[-3:] < recent.low.iloc[-4:-1].values).any())
    else:
        impulse_origin = float(recent.high.max())
        entry = float(last.low)
        stop = impulse_origin + 0.1 * atr
        target = entry - (stop-entry)
        correction_seen = bool((recent.high.iloc[-3:] > recent.high.iloc[-4:-1].values).any())
    if not correction_seen or (spike == "BUY" and stop >= entry) or (spike == "SELL" and stop <= entry):
        return None
    return {
        "engine": "SP2L", "direction": spike, "timeframe": "M1", "helper_timeframe": "M5",
        "signal_time": last.time.isoformat(), "entry_reference": entry,
        "stop": stop, "tp1_1r": target, "risk_distance": abs(entry-stop),
        "spike_trend_m1": trend, "context_trend_m5": m5_trend,
        "m5_alignment": m5_trend == trend, "pgap_proxy": gap,
        "round_levels": detect_round_levels(float(last.close), point),
        "status": "SHADOW_CANDIDATE",
        "assumptions": ["P-Gap proxy = adjacent-candle gap", "AB=CD/correction heuristic not fully verified",
                        "1R TP1; no live order or Telegram alert"],
    }


def pro_btb_signal(m5: pd.DataFrame, point: float = 0.01) -> Optional[Dict]:
    """Context breakout -> retest candidate on M5, shadow-only.

    Context lookback and retest tolerance are research defaults, not fixed rules
    from the instructor. The C-to-H location is intentionally not fabricated.
    """
    if len(m5) < 50:
        return None
    d = m5.reset_index(drop=True)
    last = d.iloc[-1]
    prior = d.iloc[-2]
    lookback = int(os.getenv("PRO_BTB_CONTEXT_BARS", "24"))
    context = d.iloc[-(lookback+2):-2]
    if len(context) < lookback:
        return None
    high, low = float(context.high.max()), float(context.low.min())
    atr = _atr(d)
    if atr <= 0:
        return None
    trend = _trend(d.iloc[:-1], 12)
    tol = float(os.getenv("PRO_BTB_RETEST_ATR", "0.15")) * atr
    direction = None
    level = None
    if prior.close > high and last.low <= high + tol and last.close >= high and trend != "DOWN":
        direction, level = "BUY", high
    elif prior.close < low and last.high >= low - tol and last.close <= low and trend != "UP":
        direction, level = "SELL", low
    if not direction:
        return None
    if direction == "BUY":
        stop = min(float(last.low), level - 0.5*atr)
        risk = level-stop
        target = level + 2*risk
    else:
        stop = max(float(last.high), level + 0.5*atr)
        risk = stop-level
        target = level - 2*risk
    return {
        "engine": "PRO_BTB", "direction": direction, "timeframe": "M5",
        "signal_time": last.time.isoformat(), "context_type": "TRADING_RANGE",
        "context_high": high, "context_low": low, "broken_level": level,
        "entry_reference": level, "entry_method": "RETEST_CONFIRMATION",
        "entry_location": "EDGE_OF_BREAK",
        "stop": stop, "target_2r": target, "risk_distance": risk,
        "trend_context": trend, "status": "SHADOW_CANDIDATE",
        "unresolved": ["C-to-H entry geometry", "exact breakout candle criteria",
                       "exact stop-selection rule", "timeframe is configurable; M5 is research default"],
        "assumptions": [f"Context = prior {lookback} closed M5 bars", "retest tolerance = 0.15 ATR",
                        "Single entry method = confirmed retest at the broken edge",
                        "TP=2R research default; no live order or Telegram execution"],
    }


def run_shadow() -> Dict:
    key = os.environ["TWELVEDATA_API_KEY"]
    symbol = os.getenv("GOLD_SYMBOL", "XAU/USD")
    point = float(os.getenv("GOLD_POINT_SIZE", "0.01"))
    m1 = fetch_ohlc(symbol, "1min", 240, key)
    m5 = fetch_ohlc(symbol, "5min", 120, key)
    signals = []
    s = sp2l_signal(m1, m5, point)
    p = pro_btb_signal(m5, point)
    if s:
        signals.append(s)
    if p:
        signals.append(p)
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else {"signals": [], "sent_alerts": []}
    known = {x.get("engine")+":"+x.get("signal_time")+":"+x.get("direction") for x in old.get("signals", [])}
    sent = set(old.get("sent_alerts", []))
    new_candidates = []
    for item in signals:
        k = item["engine"]+":"+item["signal_time"]+":"+item["direction"]
        if k not in known:
            old.setdefault("signals", []).append(item)
            known.add(k)
        if k not in sent:
            new_candidates.append((k, item))
    old["signals"] = old.get("signals", [])[-1000:]

    # Telegram is used for final BUY/SELL candidates only. WAIT/debug stays in Actions logs.
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    telegram_results = []
    if new_candidates and (not token or not chat_id):
        raise RuntimeError("Telegram secrets missing: configure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    for key_id, item in new_candidates:
        entry = float(item["entry_reference"])
        stop = float(item["stop"])
        target = float(item.get("tp1_1r", item.get("target_2r")))
        rr = abs(target-entry) / max(abs(entry-stop), 1e-9)
        engine_fa = "اس‌پی‌تو‌ال" if item["engine"] == "SP2L" else "پرو بی‌تی‌بی"
        message = (
            f"🧪 سیگنال آزمایشی {engine_fa} | XAUUSD\n"
            f"جهت: {'خرید 🟢' if item['direction']=='BUY' else 'فروش 🔴'}\n"
            f"تایم‌فریم: {item['timeframe']}"
            + (f" | تایم کمکی: {item['helper_timeframe']}" if item.get("helper_timeframe") else "")
            + f"\nورود مرجع: {entry:.3f}\nحد ضرر: {stop:.3f}\nهدف: {target:.3f}"
            + f"\nریسک به بازده تقریبی: 1:{rr:.2f}"
            + f"\nزمان کندل: {item['signal_time']}"
            + "\n⚠️ فقط جهت تست دمو؛ قوانین و پارامترها هنوز در مرحله ارزیابی‌اند. سفارش خودکار ارسال نشده است."
        )
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": message},
            timeout=25,
        )
        response.raise_for_status()
        result = response.json()
        if not result.get("ok"):
            raise RuntimeError(f"Telegram send failed: {result}")
        sent.add(key_id)
        telegram_results.append({"engine": item["engine"], "signal_time": item["signal_time"],
                                 "direction": item["direction"], "message_id": result["result"]["message_id"]})
    old["sent_alerts"] = list(sent)[-2000:]
    old["last_run_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
    STATE_PATH.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    OUTPUT_PATH.write_text(json.dumps({"signals": signals, "telegram_sent": telegram_results,
                                       "run_utc": old["last_run_utc"]}, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(json.dumps({"new_candidates": len(new_candidates), "telegram_sent": len(telegram_results),
                      "signals": signals}, ensure_ascii=False))
    return {"signals": signals, "telegram_sent": telegram_results}


if __name__ == "__main__":
    run_shadow()
