#!/usr/bin/env python3
"""Build and send the 7-day shadow-test report for Kronos, SP2L and Pro BTB."""
import csv, io, json, os, sys, zipfile
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

OWNER, REPO = "yosefalinia", "KRONOS-GOLD-AI"
TOKEN = os.environ["GITHUB_TOKEN"]
BOT = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2022-11-28"}

def get(url, binary=False):
    req = Request(url, headers=HEADERS)
    with urlopen(req, timeout=40) as r:
        return r.read() if binary else json.loads(r.read().decode("utf-8"))

since = datetime.now(timezone.utc) - timedelta(days=7)
workflows = {
    "Kronos": "kronos-gold-alerts.yml",
    "Kronos V2": "kronos-gold-v2-shadow.yml",
    "SP2L + Pro BTB": "strategy-shadow-engines.yml",
}
lines = ["📊 گزارش هفت‌روزه آزمایش KRONOS GOLD AI", "بازه: " +
         since.strftime("%Y-%m-%d %H:%M UTC") + " تا " +
         datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), ""]
all_artifacts = []
for label, wf in workflows.items():
    data = get(f"{API}/actions/workflows/{wf}/runs?per_page=100")
    runs = [r for r in data.get("workflow_runs", [])
            if datetime.fromisoformat(r["created_at"].replace("Z","+00:00")) >= since]
    success = sum(r.get("conclusion") == "success" for r in runs)
    failed = sum(r.get("conclusion") == "failure" for r in runs)
    lines.append(f"{label}: {len(runs)} اجرا | موفق: {success} | ناموفق: {failed}")
    for run in runs:
        arts = get(f"{API}/actions/runs/{run['id']}/artifacts")
        for a in arts.get("artifacts", []):
            if not a.get("expired"):
                all_artifacts.append((label, run, a))
    lines.append("")

# Parse available signal journals/summary files; never infer missing outcomes.
stats = {"Kronos": {"signals":0,"wins":0,"losses":0,"open":0},
         "Kronos V2": {"signals":0,"wins":0,"losses":0,"open":0},
         "SP2L": {"signals":0,"wins":0,"losses":0,"open":0},
         "Pro BTB": {"signals":0,"wins":0,"losses":0,"open":0}}
seen = set()
for label, run, art in all_artifacts:
    key = (run["id"], art["id"])
    if key in seen: continue
    seen.add(key)
    try:
        raw = get(art["archive_download_url"], binary=True)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for name in z.namelist():
                content = z.read(name).decode("utf-8-sig", errors="replace")
                if name.endswith(".csv"):
                    for row in csv.DictReader(io.StringIO(content)):
                        engine = label
                        if label == "SP2L + Pro BTB":
                            engine = row.get("engine") or row.get("strategy") or ""
                            engine = "SP2L" if "SP2L" in engine.upper() else ("Pro BTB" if "BTB" in engine.upper() else "")
                        if engine in stats:
                            stats[engine]["signals"] += 1
                            status = (row.get("status") or "").upper()
                            if status == "WIN": stats[engine]["wins"] += 1
                            elif status == "LOSS": stats[engine]["losses"] += 1
                            elif status in ("OPEN","ACTIVE","PENDING"): stats[engine]["open"] += 1
                elif name.endswith(".json"):
                    obj = json.loads(content)
                    if isinstance(obj, dict):
                        # Kronos summary artifact has validated paper outcomes.
                        if label in ("Kronos","Kronos V2") and "closed_signals" in obj:
                            s = stats[label]
                            s["signals"] = max(s["signals"], int(obj.get("closed_signals",0)) + int(obj.get("open_signals",0)))
                            s["wins"] = max(s["wins"], int(obj.get("wins",0)))
                            s["losses"] = max(s["losses"], int(obj.get("losses",0)))
                            s["open"] = max(s["open"], int(obj.get("open_signals",0)))
                        # strategy journal may be a list or contain a signal list
                        rows = obj if isinstance(obj,list) else obj.get("signals",[]) if isinstance(obj,dict) else []
                        for row in rows:
                            if not isinstance(row,dict): continue
                            engine = str(row.get("engine",row.get("strategy",""))).upper()
                            target = "SP2L" if "SP2L" in engine else ("Pro BTB" if "BTB" in engine else "")
                            if target:
                                stats[target]["signals"] += 1
                                status = str(row.get("status","")).upper()
                                if status == "WIN": stats[target]["wins"] += 1
                                elif status == "LOSS": stats[target]["losses"] += 1
                                elif status in ("OPEN","ACTIVE","PENDING"): stats[target]["open"] += 1
    except Exception as e:
        print(f"Artifact parse warning {art.get('name')}: {e}", file=sys.stderr)

lines.append("نتایج ثبت‌شده:")
for engine, s in stats.items():
    decided = s["wins"] + s["losses"]
    rate = f"{100*s['wins']/decided:.1f}%" if decided else "نمونه کافی/نتیجه قطعی ثبت نشده"
    lines.append(f"• {engine}: سیگنال ثبت‌شده {s['signals']} | برد {s['wins']} | باخت {s['losses']} | باز {s['open']} | برد قطعی {rate}")
lines += ["", "توجه: گزارش فقط بر اساس ژورنال‌ها و آرتیفکت‌های موجود است. تعداد اجراها معادل تعداد سیگنال نیست؛ سیگنال‌های باز یا داده‌های فاقد نتیجه، برد/باخت محسوب نشده‌اند. برای ارزیابی قطعی، نتیجه‌های ناموجود یا نمونه کم باید جداگانه بررسی شوند."]
message = "\n".join(lines)
payload = json.dumps({"chat_id": CHAT, "text": message}).encode()
req = Request(f"https://api.telegram.org/bot{BOT}/sendMessage", data=payload,
              headers={"Content-Type":"application/json"})
with urlopen(req, timeout=30) as r:
    result = json.loads(r.read().decode())
if not result.get("ok"):
    raise RuntimeError("Telegram rejected report")
print(message)
