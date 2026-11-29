import os
import sys
import requests
import pandas as pd
from datetime import datetime, timedelta, timezone

API_KEY = os.environ["TWELVEDATA_API_KEY"]
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
SYMBOL = os.getenv("GOLD_SYMBOL", "XAU/USD")
INTERVAL = "5min"
LOOKBACK = 400
PRED_LEN = 12

def get_candles():
    url = "https://api.twelvedata.com/time_series"
    r = requests.get(url, params={
        "symbol": SYMBOL, "interval": INTERVAL, "outputsize": LOOKBACK,
        "apikey": API_KEY, "format": "JSON", "timezone": "UTC"
    }, timeout=30)
    r.raise_for_status()
    payload = r.json()
    if "values" not in payload:
        raise RuntimeError("Twelve Data: " + str(payload.get("message", payload)))
    df = pd.DataFrame(payload["values"])
    df = df.rename(columns={"datetime": "timestamps"})
    for c in ["open", "high", "low", "close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["volume"] = pd.to_numeric(df.get("volume", 0), errors="coerce").fillna(0)
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["timestamps"] = pd.to_datetime(df["timestamps"], utc=True).dt.tz_convert(None)
    df = df.sort_values("timestamps").reset_index(drop=True)
    if len(df) < LOOKBACK:
        raise RuntimeError(f"Only {len(df)} candles received; need {LOOKBACK}.")
    return df.tail(LOOKBACK).copy()

def telegram(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    r = requests.post(url, data={"chat_id": CHAT_ID, "text": text}, timeout=25)
    r.raise_for_status()
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError("Telegram error: " + str(data))

def main():
    # Use the original Kronos implementation from its official public repository.
    from model import Kronos, KronosTokenizer, KronosPredictor

    df = get_candles()
    x = df[["open", "high", "low", "close", "volume"]].copy()
    x["amount"] = x["volume"] * x[["open", "high", "low", "close"]].mean(axis=1)
    x_ts = df["timestamps"]
    last_ts = pd.Timestamp(x_ts.iloc[-1])
    y_ts = pd.date_range(last_ts + pd.Timedelta(minutes=5), periods=PRED_LEN, freq="5min")

    tokenizer = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
    model = Kronos.from_pretrained("NeoQuasar/Kronos-small")
    predictor = KronosPredictor(model, tokenizer, device="cpu", max_context=512)
    forecast = predictor.predict(
        df=x, x_timestamp=x_ts, y_timestamp=y_ts, pred_len=PRED_LEN,
        T=1.0, top_p=0.9, sample_count=1, verbose=False
    )

    current = float(df["close"].iloc[-1])
    predicted = float(forecast["close"].iloc[-1])
    pct = (predicted - current) / current * 100
    direction = "صعودی 🟢" if pct > 0 else "نزولی 🔴" if pct < 0 else "خنثی 🟡"
    high = float(forecast["high"].max())
    low = float(forecast["low"].min())
    candle_time = df["timestamps"].iloc[-1].strftime("%Y-%m-%d %H:%M UTC")

    msg = (
        "🤖 KRONOS GOLD AI | پیش‌بینی XAUUSD\n"
        f"زمان آخرین کندل: {candle_time}\n"
        f"قیمت فعلی: {current:.2f}\n"
        f"قیمت پیش‌بینی‌شده در ۶۰ دقیقه: {predicted:.2f}\n"
        f"تغییر برآوردی: {pct:+.3f}%\n"
        f"جهت مدل: {direction}\n"
        f"بازه High/Low پیش‌بینی: {high:.2f} / {low:.2f}\n"
        "⚠️ خروجی مدل آماری است، تضمین سیگنال یا توصیه خریدوفروش نیست. سفارش خودکار ارسال نمی‌شود."
    )
    telegram(msg)
    print(msg)

if __name__ == "__main__":
    main()
