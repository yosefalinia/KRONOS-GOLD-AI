import os
import json
from pathlib import Path
from datetime import timedelta

import requests
import pandas as pd

API_KEY = os.environ["TWELVEDATA_API_KEY"]
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
SYMBOL = os.getenv("GOLD_SYMBOL", "XAU/USD")

INTERVAL = "5min"
LOOKBACK = 400
PRED_LEN = 12                 # 60-minute forecast on M5
SCENARIO_COUNT = 5            # Five independent stochastic Kronos paths
MIN_VALIDATION_SAMPLES = 20
MIN_DIRECTION_ACCURACY = 0.55
MIN_SCENARIO_AGREEMENT = 0.80
MIN_MOVE_PCT = 0.05
STOP_ATR_MULTIPLIER = 1.20
MIN_REWARD_RISK = 1.50
STATE_FILE = Path(".kronos_state/state.json")


def load_state():
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not STATE_FILE.exists():
        return {
            "pending": [],
            "evaluations": [],
            "forecasted_candles": [],
            "last_signal_key": "",
            "startup_notice_sent": False,
            "last_validation_forecast_time": "",
        }
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        data.setdefault("pending", [])
        data.setdefault("evaluations", [])
        data.setdefault("forecasted_candles", [])
        data.setdefault("last_signal_key", "")
        data.setdefault("startup_notice_sent", False)
        data.setdefault("last_validation_forecast_time", "")
        return data
    except Exception:
        print("State file unreadable; starting a clean calibration history.")
        return {
            "pending": [], "evaluations": [], "forecasted_candles": [],
            "last_signal_key": "", "startup_notice_sent": False,
        }


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_candles():
    url = "https://api.twelvedata.com/time_series"
    response = requests.get(
        url,
        params={
            "symbol": SYMBOL,
            "interval": INTERVAL,
            "outputsize": LOOKBACK + 10,
            "apikey": API_KEY,
            "format": "JSON",
            "timezone": "UTC",
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if "values" not in payload:
        raise RuntimeError("Twelve Data: " + str(payload.get("message", payload)))

    df = pd.DataFrame(payload["values"]).rename(columns={"datetime": "timestamps"})
    required = ["timestamps", "open", "high", "low", "close"]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise RuntimeError("Missing Twelve Data columns: " + ", ".join(missing))

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    else:
        df["volume"] = 0.0

    df["timestamps"] = pd.to_datetime(df["timestamps"], utc=True, errors="coerce").dt.tz_convert(None)
    df = (
        df.dropna(subset=required)
          .drop_duplicates(subset=["timestamps"], keep="last")
          .sort_values("timestamps")
          .reset_index(drop=True)
    )

    # Do not feed an unfinished M5 candle to Kronos.
    now_utc = pd.Timestamp.now(tz="UTC").tz_localize(None)
    last_closed_bar_start = now_utc.floor("5min") - pd.Timedelta(minutes=5)
    df = df[df["timestamps"] <= last_closed_bar_start].reset_index(drop=True)

    # Reject malformed OHLC rows.
    valid = (
        (df["high"] >= df[["open", "close", "low"]].max(axis=1))
        & (df["low"] <= df[["open", "close", "high"]].min(axis=1))
        & (df[["open", "high", "low", "close"]] > 0).all(axis=1)
    )
    df = df[valid].reset_index(drop=True)

    if len(df) < LOOKBACK:
        raise RuntimeError(f"Only {len(df)} closed candles available; need {LOOKBACK}.")

    last_bar_age = now_utc - (df["timestamps"].iloc[-1] + pd.Timedelta(minutes=5))
    if last_bar_age > pd.Timedelta(minutes=20):
        raise RuntimeError(
            f"Market data is stale ({last_bar_age}); no signal will be generated."
        )

    return df.tail(LOOKBACK).copy()


def calculate_atr(df, period=14):
    previous_close = df["close"].shift(1)
    true_range = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - previous_close).abs(),
            (df["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    value = true_range.rolling(period).mean().iloc[-1]
    if pd.isna(value) or value <= 0:
        raise RuntimeError("ATR could not be calculated from the latest candles.")
    return float(value)


def update_validation(state, df):
    remaining = []
    latest_by_time = df.set_index("timestamps")
    for item in state["pending"]:
        target_time = pd.Timestamp(item["target_time"])
        eligible = latest_by_time[latest_by_time.index >= target_time]
        if eligible.empty:
            remaining.append(item)
            continue

        actual_close = float(eligible.iloc[0]["close"])
        actual_return = (actual_close / float(item["base_close"]) - 1.0) * 100.0
        predicted_direction = item["predicted_direction"]
        actual_direction = "UP" if actual_return > 0 else "DOWN" if actual_return < 0 else "FLAT"
        state["evaluations"].append({
            "predicted_direction": predicted_direction,
            "actual_direction": actual_direction,
            "predicted_return_pct": float(item["predicted_return_pct"]),
            "actual_return_pct": actual_return,
            "abs_error_pct": abs(actual_return - float(item["predicted_return_pct"])),
        })

    state["pending"] = remaining[-100:]
    state["evaluations"] = state["evaluations"][-100:]


def validation_stats(state):
    rows = state["evaluations"]
    directional = [r for r in rows if r["actual_direction"] != "FLAT"]
    if not directional:
        return len(rows), 0.0, None
    correct = sum(r["predicted_direction"] == r["actual_direction"] for r in directional)
    accuracy = correct / len(directional)
    mae = sum(r["abs_error_pct"] for r in rows) / len(rows) if rows else None
    return len(directional), accuracy, mae


def telegram(message):
    base = f"https://api.telegram.org/bot{BOT_TOKEN}"
    me_response = requests.get(f"{base}/getMe", timeout=20)
    me_data = me_response.json()
    if not me_response.ok or not me_data.get("ok"):
        raise RuntimeError("Telegram getMe failed: " + str(me_data.get("description", me_data)))
    bot_username = me_data["result"].get("username", "unknown")

    updates_response = requests.get(
        f"{base}/getUpdates",
        params={"limit": 100, "allowed_updates": '["message"]'},
        timeout=20,
    )
    updates_data = updates_response.json()
    target_chat_id = CHAT_ID
    if updates_response.ok and updates_data.get("ok"):
        private_starts = []
        for update in updates_data.get("result", []):
            msg = update.get("message", {})
            chat = msg.get("chat", {})
            if chat.get("type") == "private" and msg.get("text", "").strip().startswith("/start"):
                private_starts.append(chat.get("id"))
        if private_starts:
            target_chat_id = str(private_starts[-1])

    response = requests.post(
        f"{base}/sendMessage",
        data={"chat_id": target_chat_id, "text": message},
        timeout=25,
    )
    try:
        result = response.json()
    except ValueError:
        result = {"description": response.text[:1000]}
    if response.status_code != 200 or not result.get("ok"):
        raise RuntimeError(
            f"Telegram API error (HTTP {response.status_code}) for @{bot_username}: "
            + str(result.get("description", result))
        )


def main():
    from model import Kronos, KronosTokenizer, KronosPredictor

    state = load_state()
    df = get_candles()
    current = float(df["close"].iloc[-1])
    last_ts = pd.Timestamp(df["timestamps"].iloc[-1])
    candle_key = last_ts.strftime("%Y-%m-%dT%H:%M:%S")
    atr = calculate_atr(df)

    # Evaluate forecasts made at least 60 minutes ago before adding today's forecast.
    update_validation(state, df)
    validation_count, direction_accuracy, forecast_mae = validation_stats(state)

    x = df[["open", "high", "low", "close", "volume"]].copy()
    x["amount"] = x["volume"] * x[["open", "high", "low", "close"]].mean(axis=1)
    x_ts = df["timestamps"].reset_index(drop=True)
    y_ts = pd.Series(
        pd.date_range(
            last_ts + pd.Timedelta(minutes=5),
            periods=PRED_LEN,
            freq="5min",
        )
    )

    tokenizer = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
    model = Kronos.from_pretrained("NeoQuasar/Kronos-small")
    predictor = KronosPredictor(model, tokenizer, device="cpu", max_context=512)

    # Repeated independent draws: unlike sample_count averaging, this preserves
    # separate forecast paths so disagreement can be measured.
    paths = []
    for index in range(SCENARIO_COUNT):
        forecast = predictor.predict(
            df=x,
            x_timestamp=x_ts,
            y_timestamp=y_ts,
            pred_len=PRED_LEN,
            T=1.0,
            top_p=0.9,
            sample_count=1,
            verbose=False,
        )
        if forecast is None or len(forecast) != PRED_LEN:
            raise RuntimeError(f"Kronos returned an invalid forecast path #{index + 1}.")
        if not {"high", "low", "close"}.issubset(forecast.columns):
            raise RuntimeError("Kronos forecast is missing high/low/close columns.")
        paths.append(forecast.reset_index(drop=True))

    terminal_returns = [
        (float(path["close"].iloc[-1]) / current - 1.0) * 100.0
        for path in paths
    ]
    median_return = float(pd.Series(terminal_returns).median())
    positive_votes = sum(value > 0 for value in terminal_returns)
    negative_votes = sum(value < 0 for value in terminal_returns)
    agreement = max(positive_votes, negative_votes) / SCENARIO_COUNT
    predicted_direction = "UP" if median_return > 0 else "DOWN" if median_return < 0 else "FLAT"

    # Record only non-overlapping hourly forecasts for honest validation.
    last_validation_time = state.get("last_validation_forecast_time", "")
    can_record_validation = (
        not last_validation_time
        or last_ts - pd.Timestamp(last_validation_time) >= pd.Timedelta(minutes=60)
    )
    if can_record_validation:
        state["pending"].append({
            "base_time": candle_key,
            "target_time": (last_ts + pd.Timedelta(minutes=60)).isoformat(),
            "base_close": current,
            "predicted_return_pct": median_return,
            "predicted_direction": predicted_direction,
        })
        state["last_validation_forecast_time"] = candle_key
        state["pending"] = state["pending"][-100:]

    # The model must first demonstrate a minimum rolling directional edge.
    calibrated = (
        validation_count >= MIN_VALIDATION_SAMPLES
        and direction_accuracy >= MIN_DIRECTION_ACCURACY
    )

    signal = "WAIT"
    entry = current
    stop = None
    target = None
    reward_risk = None
    min_move_pct = max(MIN_MOVE_PCT, (0.35 * atr / current) * 100.0)

    if calibrated and agreement >= MIN_SCENARIO_AGREEMENT:
        if positive_votes >= 4 and median_return >= min_move_pct:
            projected_target = float(pd.Series([float(p["high"].max()) for p in paths]).median())
            candidate_stop = current - STOP_ATR_MULTIPLIER * atr
            risk = current - candidate_stop
            reward = projected_target - current
            rr = reward / risk if risk > 0 else 0.0
            if reward > 0 and rr >= MIN_REWARD_RISK:
                signal, stop, target, reward_risk = "BUY", candidate_stop, projected_target, rr

        elif negative_votes >= 4 and median_return <= -min_move_pct:
            projected_target = float(pd.Series([float(p["low"].min()) for p in paths]).median())
            candidate_stop = current + STOP_ATR_MULTIPLIER * atr
            risk = candidate_stop - current
            reward = current - projected_target
            rr = reward / risk if risk > 0 else 0.0
            if reward > 0 and rr >= MIN_REWARD_RISK:
                signal, stop, target, reward_risk = "SELL", candidate_stop, projected_target, rr

    # Do not send duplicate alerts for the same closed candle and direction.
    signal_key = f"{candle_key}:{signal}"
    if signal in ("BUY", "SELL") and state.get("last_signal_key") != signal_key:
        emoji = "🟢" if signal == "BUY" else "🔴"
        message = (
            f"🤖 KRONOS GOLD AI | {emoji} {signal}\n"
            f"نماد: XAUUSD | تایم‌فریم: M5\n"
            f"زمان کندل مبنا: {last_ts.strftime('%Y-%m-%d %H:%M')} UTC\n"
            f"ورود مرجع: {entry:.2f}\n"
            f"حد ضرر مدل‌محور: {stop:.2f}\n"
            f"هدف پیش‌بینی‌شده: {target:.2f}\n"
            f"نسبت سود به زیان تخمینی: 1:{reward_risk:.2f}\n"
            f"افق پیش‌بینی: ۶۰ دقیقه\n"
            f"توافق مسیرهای Kronos: {agreement * 100:.0f}% ({SCENARIO_COUNT} مسیر)\n"
            f"دقت جهت در ارزیابی زنده: {direction_accuracy * 100:.1f}% "
            f"بر اساس {validation_count} نمونه\n"
            f"ATR(14): {atr:.2f}\n\n"
            "منطق: پیش‌بینی مستقل Kronos؛ بدون ICT/SMC.\n"
            "این سیگنال آزمایشی است؛ سفارش خودکار ثبت نمی‌شود."
        )
        telegram(message)
        state["last_signal_key"] = signal_key
        print(message)
    elif not state.get("startup_notice_sent"):
        telegram(
            "🤖 KRONOS GOLD AI فعال شد.\n"
            "موتور پیش‌بینی مستقل Kronos در حال ارزیابی زنده است.\n"
            f"برای جلوگیری از سیگنال‌سازی بدون شواهد، ابتدا {MIN_VALIDATION_SAMPLES} "
            "پیش‌بینی باید با قیمت واقعی آینده سنجیده شود.\n"
            "در این مرحله سفارش خودکار یا سیگنال معاملاتی ارسال نمی‌شود."
        )
        state["startup_notice_sent"] = True

    print(
        f"candle={candle_key} current={current:.2f} "
        f"median_return={median_return:+.4f}% agreement={agreement:.0%} "
        f"validation_n={validation_count} accuracy={direction_accuracy:.3f} "
        f"MAE={forecast_mae} signal={signal}"
    )
    save_state(state)


if __name__ == "__main__":
    main()
