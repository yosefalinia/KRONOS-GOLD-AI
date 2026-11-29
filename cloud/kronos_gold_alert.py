import os
import requests
import pandas as pd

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
    df = pd.DataFrame(payload["values"]).rename(columns={"datetime": "timestamps"})
    for c in ["open", "high", "low", "close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    else:
        df["volume"] = 0.0
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["timestamps"] = pd.to_datetime(df["timestamps"], utc=True).dt.tz_convert(None)
    df = df.sort_values("timestamps").reset_index(drop=True)
    if len(df) < LOOKBACK:
        raise RuntimeError(f"Only {len(df)} candles received; need {LOOKBACK}.")
    return df.tail(LOOKBACK).copy()

def telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    r = requests.post(url, data={"chat_id": CHAT_ID, "text": message}, timeout=25)
    try:
        data = r.json()
    except ValueError:
        data = {"description": r.text[:1000]}
    if r.status_code != 200 or not data.get("ok"):
        raise RuntimeError(
            f"Telegram API error (HTTP {r.status_code}): "
            + str(data.get("description", data))
        )

def main():
    from model import Kronos, KronosTokenizer, KronosPredictor

    df = get_candles()
    x = df[["open", "high", "low", "close", "volume"]].copy()
    x["amount"] = x["volume"] * x[["open", "high", "low", "close"]].mean(axis=1)
    x_ts = df["timestamps"]
    last_ts = pd.Timestamp(x_ts.iloc[-1])
    # Kronos calc_time_stamps expects a pandas Series (with .dt), not a DatetimeIndex.
    y_ts = pd.Series(pd.date_range(last_ts + pd.Timedelta(minutes=5), periods=PRED_LEN, freq="5min"))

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
    high, low = float(forecast["high"].max()), float(forecast["low"].min())
    candle_time = df["timestamps"].iloc[-1].strftime("%Y-%m-%d %H:%M UTC")
    message = (
        "🤖 KRONOS GOLD AI | پیش‌بینی XAUUSD\n"
        f"زمان آخرین کندل: {candle_time}\n"
        f"قیمت فعلی: {current:.2f}\n"
        f"قیمت پیش‌بینی‌شده در ۶۰ دقیقه: {predicted:.2f}\n"
        f"تغییر برآوردی: {pct:+.3f}%\n"
        f"جهت مدل: {direction}\n"
        f"بازه High/Low پیش‌بینی: {high:.2f} / {low:.2f}\n"
        "⚠️ خروجی مدل آماری است، تضمین سیگنال یا توصیه خریدوفروش نیست. سفارش خودکار ارسال نمی‌شود."
    )
    telegram(message)
    print(message)

if __name__ == "__main__":
    main()
