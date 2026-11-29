# Kronos Gold AI — Cloud Telegram alerts

این بخش اجرای زمان‌بندی‌شده پیش‌بینی XAUUSD را با GitHub Actions انجام می‌دهد؛ برای اجرا، کامپیوتر شخصی لازم نیست روشن بماند.

## راه‌اندازی یک‌باره
در مخزن GitHub به مسیر **Settings → Secrets and variables → Actions → New repository secret** بروید و این سه Secret را بسازید:

- `TWELVEDATA_API_KEY` — کلید API سرویس Twelve Data
- `TELEGRAM_BOT_TOKEN` — توکن ربات تلگرام
- `TELEGRAM_CHAT_ID` — شناسه چت مقصد

سپس به **Actions → Kronos Gold AI alerts → Run workflow** بروید و یک بار **Run workflow** را اجرا کنید.

## نکات مهم
- داده از نماد `XAU/USD` در Twelve Data و بازه ۵ دقیقه دریافت می‌شود؛ دسترسی و محدودیت آن تابع پلن API است.
- مدل `Kronos-small` روی CPU اجرا می‌شود و اولین اجرا وزن‌ها را از Hugging Face می‌گیرد.
- زمان‌بندی GitHub Actions هر ۵ دقیقه درخواست می‌شود، اما GitHub تضمین نمی‌کند اجرا دقیقاً سر هر ۵ دقیقه آغاز شود؛ ممکن است با تأخیر یا محدودیت سهمیه روبه‌رو شود.
- این نسخه پیش‌بینی مدل را می‌فرستد، نه سیگنال معاملاتی تأییدشده. هیچ سفارش بروکری ثبت نمی‌کند.
- برای مخفی ماندن کلیدها، مقادیر را در کد یا فایل‌های مخزن قرار ندهید؛ فقط از GitHub Secrets استفاده کنید.
