# Rolling seven-day report: triggered on pipeline changes and daily schedule.
#!/usr/bin/env python3
"""Build a seven-day audit from unique recorded signals and workflow artifacts."""
import csv
import io
import json
import os
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

OWNER, REPO = "yosefalinia", "KRONOS-GOLD-AI"
TOKEN = os.environ["GITHUB_TOKEN"].strip()
BOT = os.environ["TELEGRAM_BOT_TOKEN"].strip()
CHAT = os.environ["TELEGRAM_CHAT_ID"].strip()
if not TOKEN:
    raise RuntimeError("GITHUB_TOKEN is empty; workflow must pass github.token.")
if not BOT or not CHAT:
    raise RuntimeError("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is empty.")
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2022-11-28"}

def get(url, binary=False):
    req = Request(url, headers=HEADERS)
    try:
        with urlopen(req, timeout=45) as response:
            raw = response.read()
            return raw if binary else json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        raise RuntimeError(f"GitHub API HTTP {exc.code} for {url}: {detail}") from exc

since = datetime.now(timezone.utc) - timedelta(days=7)
now = datetime.now(timezone.utc)
workflows = {
    "Kronos": "kronos-gold-alerts.yml",
    "Kronos V2": "kronos-gold-v2-shadow.yml",
    "SP2L + Pro BTB": "strategy-shadow-engines.yml",
}
lines = ["📊 گزارش هفت‌روزه آزمایش KRONOS GOLD AI",
         f"بازه: {since:%Y-%m-%d %H:%M UTC} تا {now:%Y-%m-%d %H:%M UTC}", ""]
artifacts = []
for label, workflow in workflows.items():
    data = get(f"{API}/actions/workflows/{workflow}/runs?per_page=100")
    runs = [r for r in data.get("workflow_runs", [])
            if datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= since]
    success = sum(r.get("conclusion") == "success" for r in runs)
    failed = sum(r.get("conclusion") == "failure" for r in runs)
    lines.append(f"{label}: {len(runs)} اجرا | موفق: {success} | ناموفق: {failed}")
    for run in runs:
        result = get(f"{API}/actions/runs/{run['id']}/artifacts")
        for artifact in result.get("artifacts", []):
            if not artifact.get("expired"):
                artifacts.append((label, run, artifact))
    lines.append("")

engines = ("Kronos", "Kronos V2", "SP2L", "Pro BTB")
records = {name: {} for name in engines}
validation = {}
artifact_errors = []
def identify(row, default):
    name = str(row.get("engine", row.get("strategy", default))).upper()
    if "SP2L" in name:
        return "SP2L"
    if "BTB" in name or "PRO_BTB" in name:
        return "Pro BTB"
    if "V2" in name:
        return "Kronos V2"
    return default if default in ("Kronos", "Kronos V2") else ""

def add_record(engine, row):
    if engine not in records:
        return
    direction = str(row.get("direction", row.get("signal", ""))).upper()
    signal_time = str(row.get("signal_time", row.get("time", "")))
    key = str(row.get("signal_key") or f"{engine}|{signal_time}|{direction}")
    if key.endswith("|") or key == f"{engine}||":
        return
    records[engine][key] = row

seen_artifacts = set()
for label, run, artifact in artifacts:
    artifact_key = (run["id"], artifact["id"])
    if artifact_key in seen_artifacts:
        continue
    seen_artifacts.add(artifact_key)
    try:
        archive = get(artifact["archive_download_url"], binary=True)
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            for filename in bundle.namelist():
                if filename.endswith("/"):
                    continue
                raw = bundle.read(filename).decode("utf-8-sig", errors="replace")
                if filename.endswith(".csv"):
                    for row in csv.DictReader(io.StringIO(raw)):
                        engine = identify(row, label)
                        if engine:
                            add_record(engine, row)
                elif filename.endswith(".json"):
                    obj = json.loads(raw)
                    if isinstance(obj, dict):
                        if obj.get("engine") == "Kronos V2":
                            for row in obj.get("signals", []):
                                add_record("Kronos V2", row)
                            validation["Kronos V2"] = obj.get("horizon_validation", {})
                        elif label == "SP2L + Pro BTB":
                            rows = obj.get("signals", []) if isinstance(obj.get("signals", []), list) else []
                            for row in rows:
                                engine = identify(row, "")
                                if engine:
                                    add_record(engine, row)
                        elif label == "Kronos" and "closed_signals" in obj:
                            # Summary counts are fallback only; individual journal rows remain primary.
                            validation["Kronos"] = {"summary": obj}
    except Exception as exc:
        artifact_errors.append(f"{artifact.get('name')}: {exc}")

lines.append("سیگنال‌های یکتا و نتایج ثبت‌شده:")
for engine in engines:
    rows = list(records[engine].values())
    wins = sum(str(r.get("status", "")).upper() == "WIN" for r in rows)
    losses = sum(str(r.get("status", "")).upper() == "LOSS" for r in rows)
    expired = sum(str(r.get("status", "")).upper() == "EXPIRED" for r in rows)
    open_count = sum(str(r.get("status", "")).upper() in ("OPEN", "ACTIVE", "PENDING", "SHADOW_CANDIDATE", "SHADOW_ALERT_SENT") for r in rows)
    buys = sum(str(r.get("direction", "")).upper() == "BUY" for r in rows)
    sells = sum(str(r.get("direction", "")).upper() == "SELL" for r in rows)
    lines.append(f"• {engine}: {len(rows)} سیگنال | BUY {buys} | SELL {sells} | برد {wins} | باخت {losses} | منقضی {expired} | باز/بدون نتیجه {open_count}")
    if engine in validation:
        for horizon, stats in validation[engine].items():
            if isinstance(stats, dict) and "samples" in stats:
                acc = stats.get("accuracy")
                acc_text = f"{acc*100:.1f}%" if isinstance(acc, (int, float)) else "ناموجود"
                lines.append(f"  - {horizon}: نمونه {stats['samples']} | درست {stats.get('correct', '؟')} | نادرست {stats.get('incorrect', '؟')} | دقت {acc_text}")
            elif horizon == "summary":
                lines.append("  - خلاصه ارزیابی موجود است؛ جزئیات افق‌ها در این آرتیفکت ثبت نشده.")
lines += ["", "محدودیت‌ها: این گزارش فقط داده‌های ذخیره‌شده را می‌شمارد. کاندیدای Shadow معادل هشدار تلگرام یا معامله نیست. قیمت Bid/Ask لحظه دریافت هشدار و Fill واقعی در همه موتورها ثبت نمی‌شود؛ بنابراین کیفیت اجرای Entry و سود/زیان واقعی قابل ادعا نیست."]
if artifact_errors:
    lines += ["", "هشدارهای خواندن آرتیفکت:", *[f"• {e[:350]}" for e in artifact_errors[:5]]]
message = "\n".join(lines)

def resolve_telegram_chat():
    """Match the working Kronos bot behavior: prefer the latest private /start chat."""
    base = f"https://api.telegram.org/bot{BOT}"
    try:
        me = json.loads(urlopen(Request(base + "/getMe"), timeout=20).read().decode("utf-8"))
        if not me.get("ok"):
            raise RuntimeError(f"Telegram getMe failed: {me}")
        updates = json.loads(urlopen(Request(
            base + "/getUpdates?limit=100&allowed_updates=%5B%22message%22%5D"
        ), timeout=20).read().decode("utf-8"))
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
        print(f"Telegram chat discovery unavailable; using configured TELEGRAM_CHAT_ID: {exc}")
    return CHAT

TELEGRAM_TARGET = resolve_telegram_chat()

def send(text):
    payload = json.dumps({"chat_id": TELEGRAM_TARGET, "text": text}).encode("utf-8")
    request = Request(f"https://api.telegram.org/bot{BOT}/sendMessage", data=payload,
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        raise RuntimeError(f"Telegram HTTP {exc.code}: {detail}") from exc
    if not result.get("ok"):
        raise RuntimeError(f"Telegram rejected message: {result}")
    return result

# Telegram sendMessage has a 4096-character limit; split on line boundaries.
chunks, current = [], ""
for line in message.splitlines():
    if len(current) + len(line) + 1 > 3800 and current:
        chunks.append(current)
        current = ""
    current = (current + "\n" + line).strip()
if current:
    chunks.append(current)
sent = []
for chunk in chunks:
    sent.append(send(chunk))
print(message)
print(f"TELEGRAM_REPORT_SENT chunks={len(sent)} chat_id={TELEGRAM_TARGET}")
