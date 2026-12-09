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


def _three_candle_strength(window: pd.DataFrame, direction: str, atr: float) -> Dict:
    """Evaluate average quality over three candles; no single-candle pass is required."""
    if len(window) != 3 or atr <= 0:
        return {"passes": False, "avg_body_ratio": 0.0, "avg_close_strength": 0.0,
                "avg_opposing_wick_ratio": 1.0, "directional_candles": 0,
                "net_move_atr": 0.0, "candle_metrics": []}
    metrics = []
    directional_candles = 0
    for _, candle in window.iterrows():
        span = max(float(candle.high) - float(candle.low), 1e-12)
        body_ratio = abs(float(candle.close) - float(candle.open)) / span
        if direction == "BUY":
            close_strength = (float(candle.close) - float(candle.low)) / span
            opposing_wick = (min(float(candle.open), float(candle.close)) - float(candle.low)) / span
            directional = float(candle.close) > float(candle.open)
        else:
            close_strength = (float(candle.high) - float(candle.close)) / span
            opposing_wick = (float(candle.high) - max(float(candle.open), float(candle.close))) / span
            directional = float(candle.close) < float(candle.open)
        directional_candles += int(directional)
        metrics.append({"body_ratio": body_ratio, "close_strength": close_strength,
                        "opposing_wick_ratio": opposing_wick, "directional": directional})
    avg_body = sum(x["body_ratio"] for x in metrics) / 3
    avg_close = sum(x["close_strength"] for x in metrics) / 3
    avg_opposing = sum(x["opposing_wick_ratio"] for x in metrics) / 3
    first_close, last_close = float(window.iloc[0].close), float(window.iloc[-1].close)
    net_move = last_close - first_close if direction == "BUY" else first_close - last_close
    net_move_atr = net_move / atr
    passed = (avg_body >= float(os.getenv("SP2L_AVG_BODY_RATIO_MIN", "0.35")) and
              avg_close >= float(os.getenv("SP2L_AVG_CLOSE_STRENGTH_MIN", "0.62")) and
              avg_opposing <= float(os.getenv("SP2L_AVG_OPPOSING_WICK_MAX", "0.45")) and
              directional_candles >= int(os.getenv("SP2L_MIN_DIRECTIONAL_CANDLES", "2")) and
              net_move_atr >= float(os.getenv("SP2L_MIN_THREE_CANDLE_MOVE_ATR", "0.20")))
    return {"passes": passed, "avg_body_ratio": round(avg_body, 3),
            "avg_close_strength": round(avg_close, 3),
            "avg_opposing_wick_ratio": round(avg_opposing, 3),
            "directional_candles": directional_candles, "net_move_atr": round(net_move_atr, 3),
            "candle_metrics": [{k: (round(v, 3) if isinstance(v, float) else v)
                                for k, v in x.items()} for x in metrics]}


def sp2l_signal(m1: pd.DataFrame, point: float = 0.01,
                diagnostics: Optional[Dict] = None) -> Optional[Dict]:
    def reject(reason: str):
        if diagnostics is not None:
            diagnostics.setdefault("SP2L", {}).setdefault(reason, 0)
            diagnostics["SP2L"][reason] += 1
        return None
    """SP2L runs exclusively on closed M1 candles. No M5 data is fetched,
    consulted, or allowed to confirm/veto an SP2L setup.

    Search recent closed M1 candles for the configured first-to-third P-Gap
    proxy and a directional follow-through/key-bar. Three-candle strength is
    assessed by average metrics. P-Gap geometry remains an explicit research
    proxy pending the instructor's exact formula.
    """
    if len(m1) < 40:
        return reject("INSUFFICIENT_M1_HISTORY")
    d = m1.reset_index(drop=True)
    atr = _atr(d)
    if atr <= 0:
        return reject("INVALID_ATR")
    trend = _trend(d.iloc[:-3], 12)
    gap_min = float(os.getenv("SP2L_MIN_PGAP_ATR", "0.05")) * atr

    # Inspect recent three-candle windows; P-Gap is measured candle 1 to candle 3.
    # Candle 2 is the impulse and candle 3 is the follow-through/key bar.
    sequence = None
    direction = None
    gap = 0.0
    for end in range(len(d) - 1, max(1, len(d) - 9), -1):
        gap_bar_idx = end - 1
        prior_idx = gap_bar_idx - 1
        if prior_idx < 0:
            continue
        a, b, follow = d.iloc[prior_idx], d.iloc[gap_bar_idx], d.iloc[end]
        if trend == "UP":
            candidate_gap = _gap_up(a, follow)
            follow_ok = float(follow.close) > float(follow.open) and float(follow.close) > float(b.close)
            if candidate_gap >= gap_min and float(b.close) > float(b.open) and follow_ok:
                direction, gap = "BUY", candidate_gap
        elif trend == "DOWN":
            candidate_gap = _gap_down(a, follow)
            follow_ok = float(follow.close) < float(follow.open) and float(follow.close) < float(b.close)
            if candidate_gap >= gap_min and float(b.close) < float(b.open) and follow_ok:
                direction, gap = "SELL", candidate_gap
        if direction:
            sequence = d.iloc[prior_idx:end + 1].copy()
            break
    if not direction or sequence is None or len(sequence) != 3:
        return reject("NO_TREND_ALIGNED_THREE_CANDLE_PGAP_FOLLOW_THROUGH")

    strength = _three_candle_strength(sequence, direction, atr)
    if not strength["passes"]:
        return reject("THREE_CANDLE_AVERAGE_STRENGTH_FAILED")

    last = d.iloc[-1]
    recent = d.tail(8)
    if direction == "BUY":
        impulse_origin = float(recent.low.min())
        entry = float(last.high)
        stop = impulse_origin - 0.1 * atr
        target = entry + (entry-stop)
        correction_seen = bool((recent.low.iloc[-3:] < recent.low.iloc[-4:-1].values).any())
    else:
        impulse_origin = float(recent.high.max())
        entry = float(last.low)
        stop = impulse_origin + 0.1 * atr
        target = entry - (stop-entry)
        correction_seen = bool((recent.high.iloc[-3:] > recent.high.iloc[-4:-1].values).any())
    if not correction_seen:
        return reject("NO_POST_IMPULSE_CORRECTION")
    if (direction == "BUY" and stop >= entry) or (direction == "SELL" and stop <= entry):
        return reject("INVALID_STRUCTURAL_STOP")
    return {
        "engine": "SP2L", "direction": direction, "timeframe": "M1",
        "signal_time": last.time.isoformat(), "entry_reference": entry,
        "stop": stop, "tp1_1r": target, "risk_distance": abs(entry-stop),
        "spike_trend_m1": trend, "pgap_proxy": gap,
        "three_candle_strength": strength,
        "round_levels": detect_round_levels(float(last.close), point),
        "status": "SHADOW_CANDIDATE",
        "assumptions": ["P-Gap proxy = adjacent-candle gap", "Follow Through/Key Bar is approximated by next closed candle",
                        "Three-candle strength thresholds are configurable research defaults",
                        "AB=CD/correction heuristic not fully verified", "1R TP1; no live order or Telegram alert"],
    }


def pro_btb_signal(m5: pd.DataFrame, point: float = 0.01,
                   diagnostics: Optional[Dict] = None) -> Optional[Dict]:
    def reject(reason: str):
        if diagnostics is not None:
            diagnostics.setdefault("PRO_BTB", {}).setdefault(reason, 0)
            diagnostics["PRO_BTB"][reason] += 1
        return None
    """Context breakout -> retest candidate on M5, shadow-only.

    Context lookback and retest tolerance are research defaults, not fixed rules
    from the instructor. The C-to-H location is intentionally not fabricated.
    """
    if len(m5) < 50:
        return reject("INSUFFICIENT_M5_HISTORY")
    d = m5.reset_index(drop=True)
    last = d.iloc[-1]
    prior = d.iloc[-2]
    lookback = int(os.getenv("PRO_BTB_CONTEXT_BARS", "24"))
    context = d.iloc[-(lookback+2):-2]
    if len(context) < lookback:
        return reject("INSUFFICIENT_CONTEXT")
    high, low = float(context.high.max()), float(context.low.min())
    atr = _atr(d)
    if atr <= 0:
        return reject("INVALID_ATR")
    trend = _trend(d.iloc[:-1], 12)
    tol = float(os.getenv("PRO_BTB_RETEST_ATR", "0.15")) * atr
    direction = None
    level = None
    if prior.close > high and last.low <= high + tol and last.close >= high and trend != "DOWN":
        direction, level = "BUY", high
    elif prior.close < low and last.high >= low - tol and last.close <= low and trend != "UP":
        direction, level = "SELL", low
    if not direction:
        return reject("NO_BREAKOUT_RETEST_CONFIRMATION_ON_LATEST_CLOSED_BAR")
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


def resolve_telegram_chat_id(token: str, fallback: str) -> str:
    """Use the same private-/start destination discovery as the working Kronos engine."""
    base = "https://api.telegram.org/bot" + token
    try:
        me = requests.get(base + "/getMe", timeout=15).json()
        if not me.get("ok"):
            raise RuntimeError("Telegram getMe failed: " + str(me))
        updates = requests.get(
            base + "/getUpdates",
            params={"limit": 100, "allowed_updates": '["message"]'},
            timeout=15,
        ).json()
        if updates.get("ok"):
            starts = [
                str(item["message"]["chat"]["id"])
                for item in updates.get("result", [])
                if item.get("message", {}).get("chat", {}).get("type") == "private"
                and item.get("message", {}).get("text", "").strip().startswith("/start")
            ]
            if starts:
                print("Telegram destination resolved from latest private /start.")
                return starts[-1]
    except Exception as exc:
        print("Telegram chat discovery unavailable; using configured chat id: " + str(exc))
    return str(fallback).strip()


def run_shadow() -> Dict:
    key = os.environ["TWELVEDATA_API_KEY"]
    symbol = os.getenv("GOLD_SYMBOL", "XAU/USD")
    point = float(os.getenv("GOLD_POINT_SIZE", "0.01"))
    m1 = fetch_ohlc(symbol, "1min", 240, key)
    # SP2L is M1-only. M5 is fetched solely for the separate Pro BTB engine.
    m5 = fetch_ohlc(symbol, "5min", 120, key)
    signals = []
    diagnostics: Dict = {}
    s = sp2l_signal(m1, point, diagnostics)
    p = pro_btb_signal(m5, point, diagnostics)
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
    if token and chat_id:
        chat_id = resolve_telegram_chat_id(token, chat_id)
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
            + f"\nورود مرجع: {entry:.3f}\nحد ضرر: {stop:.3f}\nهدف: {target:.3f}"
            + f"\nریسک به بازده تقریبی: 1:{rr:.2f}"
            + f"\nزمان کندل: {item['signal_time']}"
            + "\n⚠️ فقط جهت تست دمو؛ قوانین و پارامترها هنوز در مرحله ارزیابی‌اند. سفارش خودکار ارسال نشده است."
        )
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data={"chat_id": chat_id, "text": message},
                timeout=25,
            )
            result = response.json()
            if response.ok and result.get("ok"):
                sent.add(key_id)
                telegram_results.append({"engine": item["engine"], "signal_time": item["signal_time"],
                                         "direction": item["direction"], "message_id": result["result"]["message_id"],
                                         "status": "sent"})
            else:
                # Do not fail market analysis because Telegram rejects a message.
                # Keep the alert key unsent so the next run can retry after config is fixed.
                detail = result.get("description", response.text[:500]) if isinstance(result, dict) else response.text[:500]
                print(f"TELEGRAM_SEND_FAILED engine={item['engine']} status={response.status_code} detail={detail}")
                telegram_results.append({"engine": item["engine"], "signal_time": item["signal_time"],
                                         "direction": item["direction"], "status": "failed",
                                         "http_status": response.status_code, "detail": detail})
        except requests.RequestException as exc:
            print(f"TELEGRAM_SEND_EXCEPTION engine={item['engine']} error={exc}")
            telegram_results.append({"engine": item["engine"], "signal_time": item["signal_time"],
                                     "direction": item["direction"], "status": "failed",
                                     "detail": str(exc)[:500]})
    old["sent_alerts"] = list(sent)[-2000:]
    old["last_run_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
    STATE_PATH.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    OUTPUT_PATH.write_text(json.dumps({"signals": signals, "telegram_sent": telegram_results,
                                       "diagnostics": diagnostics, "run_utc": old["last_run_utc"]}, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(json.dumps({"new_candidates": len(new_candidates), "telegram_sent": len(telegram_results),
                      "signals": signals, "diagnostics": diagnostics}, ensure_ascii=False))
    return {"signals": signals, "telegram_sent": telegram_results}


if __name__ == "__main__":
    run_shadow()
