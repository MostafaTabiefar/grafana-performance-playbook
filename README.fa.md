<div dir="rtl">

# راهنمای کارایی Grafana

[English](README.md)

این مجموعه شامل مستند، ابزار، قالب و یک اسکیل هوش مصنوعی است. با آن مشخص می‌شود **چرا Grafana (نسخهٔ خودمیزبان) کند است** و اصلاح‌ها **فقط بعد از تأیید صریح** اعمال می‌شوند. سه سطح را پوشش می‌دهد: داشبورد، کوئری‌های SQL Server و ClickHouse، و خود سرور Grafana (نسخه‌های OSS ۱۱، ۱۲ و ۱۳).

</div>

```
scope ─► inventory ─► baseline ─► causes ─► change package ─► approval ─► apply (via grafana-dashboard-workflow) ─► measure again ─► lessons
```

<div dir="rtl">

## محتوا

| مسیر | توضیح |
|---|---|
| [docs/PLAYBOOK.md](docs/PLAYBOOK.md) | روند گام‌به‌گام، همراه با دستورها |
| [docs/CHECKLIST.md](docs/CHECKLIST.md) | حدود ۵۰ مورد بررسی. هر مورد منبع، نسخه/ویرایشی که به آن مربوط است و ابزاری که شاهد را می‌دهد دارد |
| [docs/LESSONS.md](docs/LESSONS.md) | دفتر درس‌ها. با چند درس عمومی شروع می‌شود که با برچسب seed مشخص شده‌اند |
| [docs/references.md](docs/references.md) | منابع، به‌علاوهٔ بررسی اسکیل‌ها، سرورهای MCP و لینترها (مجوز و نتیجه‌گیری) |
| [docs/using-with-ai.md](docs/using-with-ai.md) | کار با Claude Code، Codex، OpenCode و چت ساده |
| `tools/` | فقط کتابخانهٔ استاندارد پایتون ۳؛ اجرا با `python -I` |
| `templates/` | بستهٔ تغییر (چه، چرا، بهبود مورد انتظار، ریسک، بازگشت) و گزارش بررسی |
| `tests/` | تست‌های `unittest` با داشبوردهای ساختگی، بدون شبکه |
| `.claude/skills/`، `.agents/skills/` | اسکیل `grafana-performance-review` (دو نسخهٔ یکسان) |

## ابزارها

| ابزار | شبکه | کار |
|---|---|---|
| `dash_lint.py` | ندارد | بررسی ایستای JSON داشبورد (کلاسیک، و schema v2 تا حد امکان). سیاههٔ پنل‌ها، کوئری‌ها، متغیرها، تکرارها و رفرش را می‌دهد، به‌علاوهٔ یافته‌ها با شدت و راه‌حل. نمونهٔ یافته‌ها: پنل یا کوئری زیاد، رفرش خودکار سریع، متغیری که با هر تغییر بازهٔ زمانی دوباره اجرا می‌شود، Include All بدون مقدار سفارشی، کوئری تکراری (به‌جایش `-- Dashboard --`)، تبدیل‌هایی که در مرورگر اجرا می‌شوند، تایمر در کد ECharts، SQL بدون ماکروی زمان، تابع داخل `$__timeFilter`، باکت زمانی ثابت، `SELECT *`، جدول بدون سقف ردیف، NOLOCK، و FINAL/SAMPLE در ClickHouse |
| `ds_timing.py` | فقط `POST /api/ds/query` | کوئری‌های خود هر پنل را با بازهٔ زمانی و مقدار متغیرها اجرا می‌کند و میانهٔ زمان، تعداد ردیف و خطا را گزارش می‌دهد. پنل‌های تکراری را برای هر مقدار جدا زمان‌گیری می‌کند. `--dry-run` فقط فهرست کوئری‌ها را نشان می‌دهد. توکن از متغیر محیطی خوانده می‌شود و هرگز چاپ نمی‌شود. SQL نوشتنی را اجرا نمی‌کند |
| `compare_timing.py` | ندارد | مقایسهٔ قبل و بعد برای هر پنل، با علامت‌گذاری کندشدن و تغییر تعداد ردیف |
| `ini_check.py` | ندارد | بررسی `grafana.ini`: پایگاه‌دادهٔ SQLite یا MySQL/Postgres، WAL، متریک‌ها، لاگ درخواست‌ها، کف رفرش، HTTP/2، رندرر، هشدارها و کش (کش فقط در نسخهٔ Enterprise) |
| `metrics_summary.py` | ندارد | خلاصهٔ دو خروجی ذخیره‌شده از `/metrics`: درخواست‌ها، پلاگین‌های منبع داده، پایگاه‌دادهٔ خود Grafana و ارزیابی هشدارها |

</div>

```bash
python -I tools/dash_lint.py tests/fixtures/classic_slow.json
python -I tools/ds_timing.py tests/fixtures/classic_slow.json --var region=north,south --var store=s1 --dry-run
python -I tests/test_tools.py
```

<div dir="rtl">

## مدل ایمنی
- **پیش‌فرض فقط‌خواندنی است.** تنها تماس شبکه در این مخزن همان درخواست خواندنی است که پنل خودش می‌فرستد: `POST /api/ds/query`.
- **اول تأیید.** تغییرها در یک «بستهٔ تغییر» نوشته می‌شوند. تغییر داشبورد بعد از تأیید فقط از مسیر [grafana-dashboard-workflow](../../../grafana-dashboard-workflow) اعمال می‌شود: بررسی، ساخت یک داشبورد جداگانهٔ `[PREVIEW]`، بازبینی، و در آخر انتشار با محافظ نسخه. تغییرهای پایگاه‌داده و سرور با روش بازگشت به مسئول خودشان تحویل داده می‌شوند.
- **اسرار.** توکن با نقش Viewer فقط در متغیر محیطی یا فایل `.env` که در git نادیده گرفته می‌شود نگه داشته می‌شود. خروجی‌های واقعی در `work/` می‌مانند که آن هم در git نیست.

## مخزن‌های مرتبط
- [grafana-dashboard-workflow](../../../grafana-dashboard-workflow): راه امن اعمال تغییر داشبورد
- [grafana-echarts-design-kit](../../../grafana-echarts-design-kit): پنل‌های Business Charts و Business Text
- [clickhouse-performance-playbook](../../../clickhouse-performance-playbook) و [sql-server-query-store-tuning](../../../sql-server-query-store-tuning): تنظیم عمیق پایگاه‌داده

## وضعیت
واقعیت‌ها در تاریخ ۲۰۲۶-۱۲-۲۳ با مستندات Grafana 13، فایل `conf/defaults.ini` شاخهٔ main و صفحه‌های پلاگین‌ها بررسی شدند. پرسش‌های باز در انتهای `docs/references.md` آمده‌اند. ابزارها فقط روی داده‌های ساختگی تست شده‌اند و هنوز روی یک Grafana واقعی اجرا نشده‌اند.

## مجوز
[MIT](LICENSE)

</div>
