import os, json
from pathlib import Path
import requests
import pandas as pd

API_KEY=os.environ["TWELVEDATA_API_KEY"]
BOT_TOKEN=os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID=os.environ["TELEGRAM_CHAT_ID"]
SYMBOL=os.getenv("GOLD_SYMBOL","XAU/USD")
LOOKBACK=400
HORIZONS={"15m":3,"30m":6,"60m":12}
SCENARIO_COUNT=5
MIN_VALIDATION_SAMPLES=30
MIN_DIRECTION_ACCURACY=0.52
MIN_AGREEMENT=0.60
MIN_MOVE_PCT=0.025
MIN_REWARD_RISK=1.20
STATE_FILE=Path(".kronos_v2_state/state.json")

class MarketClosedError(Exception):
    """Raised when XAU/USD has no sufficiently fresh closed candles."""


def fresh_state():
    return {"pending":[],"evaluations":{h:[] for h in HORIZONS},
            "last_forecast":{},"last_signal_key":"","signal_history":[],"startup_notice_sent":False,"market_status":"unknown"}

def load_state():
    STATE_FILE.parent.mkdir(parents=True,exist_ok=True)
    if not STATE_FILE.exists(): return fresh_state()
    try:
        s=json.loads(STATE_FILE.read_text(encoding="utf-8"))
        d=fresh_state()
        for k,v in d.items(): s.setdefault(k,v)
        for h in HORIZONS:
            s["evaluations"].setdefault(h,[])
        return s
    except Exception as e:
        print(f"V2 state reset: {e}")
        return fresh_state()

def save_state(s):
    STATE_FILE.parent.mkdir(parents=True,exist_ok=True)
    STATE_FILE.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding="utf-8")

def get_candles():
    r=requests.get("https://api.twelvedata.com/time_series",params={
        "symbol":SYMBOL,"interval":"5min","outputsize":LOOKBACK+10,
        "apikey":API_KEY,"format":"JSON","timezone":"UTC"},timeout=30)
    r.raise_for_status()
    p=r.json()
    if "values" not in p:
        detail=str(p.get("message",p))
        if "no data" in detail.lower() or "no values" in detail.lower():
            raise MarketClosedError("Twelve Data reports no current XAU/USD candles: "+detail)
        raise RuntimeError("Twelve Data: "+detail)
    d=pd.DataFrame(p["values"]).rename(columns={"datetime":"timestamps"})
    req=["timestamps","open","high","low","close"]
    if any(c not in d.columns for c in req): raise RuntimeError("Missing OHLC fields")
    for c in ["open","high","low","close"]: d[c]=pd.to_numeric(d[c],errors="coerce")
    d["volume"]=pd.to_numeric(d["volume"],errors="coerce").fillna(0.0) if "volume" in d else 0.0
    d["timestamps"]=pd.to_datetime(d["timestamps"],utc=True,errors="coerce").dt.tz_convert(None)
    d=d.dropna(subset=req).drop_duplicates("timestamps",keep="last").sort_values("timestamps").reset_index(drop=True)
    now=pd.Timestamp.now(tz="UTC").tz_localize(None)
    cutoff=now.floor("5min")-pd.Timedelta(minutes=5)
    d=d[d["timestamps"]<=cutoff].reset_index(drop=True)
    valid=(d["high"]>=d[["open","close","low"]].max(axis=1))&(d["low"]<=d[["open","close","high"]].min(axis=1))&(d[["open","high","low","close"]]>0).all(axis=1)
    d=d[valid].reset_index(drop=True)
    if len(d)==0: raise MarketClosedError("Twelve Data returned no candles; market may be closed")
    age=now-(d["timestamps"].iloc[-1]+pd.Timedelta(minutes=5))
    if age>pd.Timedelta(minutes=20):
        raise MarketClosedError(f"No fresh XAU/USD candles; latest candle age is {age}")
    if len(d)<LOOKBACK: raise RuntimeError(f"Only {len(d)} closed candles; need {LOOKBACK}")
    return d.tail(LOOKBACK).copy()

def send_telegram(message):
    base=f"https://api.telegram.org/bot{BOT_TOKEN}"
    me=requests.get(base+"/getMe",timeout=20).json()
    if not me.get("ok"): raise RuntimeError("Telegram getMe failed: "+str(me))
    updates=requests.get(base+"/getUpdates",params={"limit":100,"allowed_updates":'["message"]'},timeout=20).json()
    target=CHAT_ID
    if updates.get("ok"):
        starts=[str(u["message"]["chat"]["id"]) for u in updates.get("result",[])
          if u.get("message",{}).get("chat",{}).get("type")=="private"
          and u.get("message",{}).get("text","").strip().startswith("/start")]
        if starts: target=starts[-1]
    result=requests.post(base+"/sendMessage",data={"chat_id":target,"text":message,"parse_mode":"HTML","disable_web_page_preview":True},timeout=25).json()
    if not result.get("ok"): raise RuntimeError("Telegram send failed: "+str(result))

def update_validation(s,d):
    indexed=d.set_index("timestamps")
    keep=[]
    for item in s["pending"]:
        target_time=pd.Timestamp(item["target_time"])
        eligible=indexed[indexed.index>=target_time]
        if eligible.empty:
            keep.append(item); continue
        actual_time=eligible.index[0]
        # Do not score a forecast against a much later candle after a weekend,
        # holiday, or data outage. Such a sample is not a valid horizon test.
        if actual_time>target_time+pd.Timedelta(minutes=15):
            print(f"Discard expired {item['horizon']} forecast: target={target_time}, first_available={actual_time}")
            continue
        actual=float(eligible.iloc[0]["close"])
        ret=(actual/float(item["base_close"])-1)*100
        actual_dir="UP" if ret>0 else "DOWN" if ret<0 else "FLAT"
        h=item["horizon"]
        s["evaluations"][h].append({"predicted_direction":item["direction"],"actual_direction":actual_dir,
          "predicted_return_pct":float(item["predicted_return_pct"]),"actual_return_pct":ret,
          "abs_error_pct":abs(ret-float(item["predicted_return_pct"]))})
        s["evaluations"][h]=s["evaluations"][h][-300:]
    s["pending"]=keep[-300:]

def get_stats(rows):
    directional=[r for r in rows if r["actual_direction"]!="FLAT"]
    if not directional: return len(rows),0.0,None
    accuracy=sum(r["predicted_direction"]==r["actual_direction"] for r in directional)/len(directional)
    mae=sum(r["abs_error_pct"] for r in rows)/len(rows) if rows else None
    return len(directional),accuracy,mae

def main():
    s=load_state()
    try:
        d=get_candles()
    except MarketClosedError as e:
        # A closed market is a normal no-op, not a failed workflow. Preserve
        # state and wait for fresh candles before forecasting or scoring.
        print(f"MARKET_CLOSED_OR_STALE_DATA: {e}")
        if s.get("market_status") != "closed":
            notice = (
                "🟠 <b>KRONOS GOLD AI V2</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "⏸ <b>بازار طلا بسته است</b>\n\n"
                "داده تازه و معتبر XAU/USD دریافت نمی‌شود؛ پیش‌بینی و ارزیابی موقتاً متوقف شد.\n"
                "✅ داده نامعتبر وارد کالیبراسیون نمی‌شود.\n"
                "✅ پس از دریافت کندل تازه، موتور خودکار ادامه می‌دهد.\n\n"
                "<i>نسخه مستقل Kronos | بدون ICT/SMC | بدون معامله خودکار</i>"
            )
            send_telegram(notice)
            s["market_status"] = "closed"
            print("Market-closed Telegram notice sent.")
        save_state(s)
        return
    was_closed = s.get("market_status") == "closed"
    from model import Kronos,KronosTokenizer,KronosPredictor
    price=float(d["close"].iloc[-1])
    ts=pd.Timestamp(d["timestamps"].iloc[-1])
    key=ts.strftime("%Y-%m-%dT%H:%M:%S")
    update_validation(s,d)
    if was_closed:
        notice = (
            "🟢 <b>KRONOS GOLD AI V2</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "▶️ <b>بازار طلا بازگشایی شد</b>\n\n"
            "کندل تازه XAU/USD دریافت شد و ارزیابی Kronos ادامه پیدا می‌کند.\n"
            "✅ پیش‌بینی‌های جدید با داده معتبر انجام می‌شوند.\n"
            "✅ نمونه‌های منقضی‌شده تعطیلات وارد دقت‌سنجی نمی‌شوند.\n\n"
            "<i>نسخه مستقل Kronos | بدون ICT/SMC | بدون معامله خودکار</i>"
        )
        send_telegram(notice)
    s["market_status"] = "open"
    save_state(s)
    x=d[["open","high","low","close","volume"]].copy()
    x["amount"]=x["volume"]*x[["open","high","low","close"]].mean(axis=1)
    xt=d["timestamps"].reset_index(drop=True)
    tokenizer=KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
    model=Kronos.from_pretrained("NeoQuasar/Kronos-small")
    predictor=KronosPredictor(model,tokenizer,device="cpu",max_context=512)
    forecasts={}
    for h,n in HORIZONS.items():
        paths=[]
        for i in range(SCENARIO_COUNT):
            yt=pd.Series(pd.date_range(ts+pd.Timedelta(minutes=5),periods=n,freq="5min"))
            path=predictor.predict(df=x,x_timestamp=xt,y_timestamp=yt,pred_len=n,T=1.0,top_p=0.9,sample_count=1,verbose=False)
            if path is None or len(path)!=n or not {"high","low","close"}.issubset(path.columns):
                raise RuntimeError(f"Invalid Kronos path for {h}, sample {i+1}")
            paths.append(path.reset_index(drop=True))
        returns=[(float(p["close"].iloc[-1])/price-1)*100 for p in paths]
        med=float(pd.Series(returns).median())
        ups=sum(v>0 for v in returns); downs=sum(v<0 for v in returns)
        direction="UP" if med>0 else "DOWN" if med<0 else "FLAT"
        agreement=max(ups,downs)/SCENARIO_COUNT
        forecasts[h]={"paths":paths,"median_return":med,"direction":direction,"agreement":agreement}
        last=s["last_forecast"].get(h,"")
        due=not last or ts-pd.Timestamp(last)>=pd.Timedelta(minutes=n*5)
        if due:
            s["pending"].append({"horizon":h,"target_time":(ts+pd.Timedelta(minutes=n*5)).isoformat(),
              "base_close":price,"predicted_return_pct":med,"direction":direction})
            s["last_forecast"][h]=key
    s["pending"]=s["pending"][-300:]
    stats={h:get_stats(s["evaluations"][h]) for h in HORIZONS}
    calibrated=all(stats[h][0]>=MIN_VALIDATION_SAMPLES and stats[h][1]>=MIN_DIRECTION_ACCURACY for h in HORIZONS)
    directions=[forecasts[h]["direction"] for h in ("15m","30m","60m")]
    aligned=directions[0]==directions[1]==directions[2] and directions[0] in ("UP","DOWN")
    consensus=all(forecasts[h]["agreement"]>=MIN_AGREEMENT for h in HORIZONS)
    move=all(abs(forecasts[h]["median_return"])>=MIN_MOVE_PCT for h in ("15m","30m"))
    signal="WAIT"; entry=price; stop=target=rr=None
    if calibrated and aligned and consensus and move:
        if directions[0]=="UP":
            stop=float(pd.Series([float(p["low"].min()) for p in forecasts["60m"]["paths"]]).quantile(.20))
            target=float(pd.Series([float(p["high"].max()) for p in forecasts["60m"]["paths"]]).median())
            risk=entry-stop; reward=target-entry
            if risk>0 and reward>0 and reward/risk>=MIN_REWARD_RISK: signal,rr="BUY",reward/risk
        else:
            stop=float(pd.Series([float(p["high"].max()) for p in forecasts["60m"]["paths"]]).quantile(.80))
            target=float(pd.Series([float(p["low"].min()) for p in forecasts["60m"]["paths"]]).median())
            risk=stop-entry; reward=entry-target
            if risk>0 and reward>0 and reward/risk>=MIN_REWARD_RISK: signal,rr="SELL",reward/risk
    if not s["startup_notice_sent"]:
        send_telegram("🧪 <b>KRONOS GOLD AI V2</b>\n━━━━━━━━━━━━━━━━━━\n🟢 <b>موتور مستقل فعال شد</b>\n\nپیش‌بینی‌ها ابتدا در حالت Shadow ارزیابی می‌شوند.\nنسخه فعلی Kronos و ربات ICT مستقل و دست‌نخورده باقی می‌مانند.\n\n<i>بدون ICT/SMC | بدون معامله خودکار</i>")
        s["startup_notice_sent"]=True
    signal_key=f"{key}:{signal}"
    if signal in ("BUY","SELL") and s.get("last_signal_key")!=signal_key:
        msg=(f"🚀 <b>KRONOS GOLD AI V2 | {signal}</b>\n"
          f"━━━━━━━━━━━━━━━━━━\n"
          f"💱 <b>نماد:</b> XAU/USD | <b>مبنا:</b> M5\n"
          f"🕒 <b>زمان:</b> {ts:%Y-%m-%d %H:%M} UTC\n"
          f"🎯 <b>Entry:</b> {entry:.2f}\n"
          f"🛑 <b>حد ضرر مدل:</b> {stop:.2f}\n"
          f"🏁 <b>هدف مدل:</b> {target:.2f}\n"
          f"⚖️ <b>ریسک به بازده:</b> 1:{rr:.2f}\n"
          f"📊 <b>توافق مسیرها:</b> 15m={forecasts['15m']['agreement']:.0%} | 30m={forecasts['30m']['agreement']:.0%} | 60m={forecasts['60m']['agreement']:.0%}\n"
          f"🧪 <b>ارزیابی:</b> "+" | ".join(f"{h} n={stats[h][0]}, acc={stats[h][1]:.1%}" for h in HORIZONS)
          +"\n━━━━━━━━━━━━━━━━━━\n<i>فقط مدل Kronos؛ بدون ICT/SMC و بدون معامله خودکار. این هشدار توصیه مالی نیست.</i>")
        send_telegram(msg)
        s["last_signal_key"]=signal_key
        s.setdefault("signal_history",[]).append({
            "signal_key":signal_key,"signal_time":ts.isoformat(),"direction":signal,
            "entry":float(entry),"stop":float(stop),"target":float(target),
            "reward_risk":float(rr),"market_reference_price":float(price),
            "status":"SHADOW_ALERT_SENT","horizon_minutes":60,
            "validation":{h:{"samples":int(stats[h][0]),"accuracy":float(stats[h][1])} for h in HORIZONS},
            "forecast":{h:{"direction":forecasts[h]["direction"],
                "agreement":float(forecasts[h]["agreement"]),
                "median_return_pct":float(forecasts[h]["median_return"])} for h in HORIZONS}
        })
        s["signal_history"]=s["signal_history"][-1000:]
        print(msg)
    print("V2",key,"calibrated=",calibrated,"signal=",signal,
      "gates=",f"aligned={aligned}, consensus={consensus}, move={move}, rr={rr}",
      " | ".join(f"{h}: {forecasts[h]['direction']} agreement={forecasts[h]['agreement']:.0%} return={forecasts[h]['median_return']:+.4f}% n={stats[h][0]} acc={stats[h][1]:.3f}" for h in HORIZONS))
    save_state(s)

if __name__=="__main__":
    main()
