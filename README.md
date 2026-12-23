# دستیار هوش مصنوعی فروش سازمانی (Enterprise Sales AI Assistant)

دستیار گفت‌وگوی فارسی (RTL) برای کارشناسان فروش و تحلیلگران با سه قابلیت اصلی:

- **گزارش‌های عددی قطعی** (فروش خالص، پرفروش‌ها، مطالبات معوق، مشتریان فعال، مقایسه ماهانه، سابقه خرید) با کنترل دسترسی مبتنی بر نقش و شعبه (RBAC / branch scoping).
- **پرسش‌وپاسخ سیاستی با RAG ترکیبی و زمانی** روی اسناد داخلی (FIN-01، FIN-02، CRM-01، SAL-01/02، OPS-01/02) با تشخیص کفایت شواهد و رفتار «نمی‌دانم» در برابر داده/سند ناموجود.
- **پیش‌فاکتور و ابطال دومرحله‌ای** با پیش‌نمایش، تأیید صریح کاربر در نوبت بعدی، Idempotency و Audit Log، به‌همراه **داشبورد Next.js فارسی RTL** و ثبت کامل Trace.

مستندات تکمیلی:
- [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md) — گزارش ارزیابی ۳۶ سناریو، آزمایش Before/After و تحلیل خطاها.
- [docs/DESIGN_NOTES.md](docs/DESIGN_NOTES.md) — جریان داده، تصمیمات معماری، مرزهای تراکنش و نقشه راه.

---

## ۱. پیش‌نیازها

| ابزار | نسخه پیشنهادی | کاربرد |
|---|---|---|
| Docker + Docker Compose | v2+ | اجرای PostgreSQL/pgvector، API و داشبورد |
| Python + `uv` | Python 3.12 | تست‌ها، مهاجرت‌ها، ورود دانش، Eval Suite |
| Node.js + npm | Node 20+ | اجرای محلی یا تست فرانت‌اند (اختیاری) |

کلیدهای لازم در فایل `.env`:
- `LLM_API_KEY` (و در صورت نیاز `LLM_BASE_URL` / `LLM_MODEL`) برای مدل چت (`deepseek-v4-flash`).
- `AVALAI_API_KEY` برای Embedding و Rerank (RAG).
- `JWT_SECRET_KEY` (تولید با `openssl rand -hex 32`).

---

## ۲. شروع سریع با Docker Compose

```bash
cp .env.example .env
# سپس در .env مقادیر زیر را پر کنید:
#   LLM_API_KEY=...
#   LLM_BASE_URL=https://api.deepseek.com
#   LLM_MODEL=deepseek-v4-flash
#   AVALAI_API_KEY=...
#   JWT_SECRET_KEY=$(openssl rand -hex 32)

docker compose up --build
```

سرویس‌های در دسترس:
- API: `http://localhost:8000` — مستندات OpenAPI: `http://localhost:8000/docs` — سلامت: `GET /health`
- داشبورد فارسی: `http://localhost:3000`

نکته: کانتینر `api` هنگام بالا آمدن، `alembic upgrade head` و بررسی idempotent ورود دانش (`python -m app.rag.ingest`) را اجرا می‌کند. برای غیرفعال‌سازی این بررسی، `RUN_KNOWLEDGE_INGEST=0` بگذارید.

---

## ۳. اجرای مستقل (بدون کانتینر API و فرانت‌اند)

فقط دیتابیس را با Compose بالا بیاورید و بقیه را محلی اجرا کنید:

```bash
# 1) دیتابیس
docker compose up -d db

# 2) وابستگی‌های پایتون
uv sync

# 3) مهاجرت‌ها (با ADMIN_DATABASE_URL)
uv run alembic upgrade head

# 4) ورود Knowledge به pgvector (نیازمند AVALAI_API_KEY)
uv run python -m app.rag.ingest --force

# 5) اجرای API
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

اجرای محلی داشبورد:

```bash
cd frontend
cp .env.example .env.local   # NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
npm install
npm run dev                  # http://localhost:3000
```

---

## ۴. بازسازی دیتابیس، بررسی داده و مهاجرت‌ها

> هشدار: دستور `down -v` حجم داده PostgreSQL را پاک می‌کند.

```bash
docker compose down -v && docker compose up -d --wait
```

- پس از بالا آمدن، `erp/init/01_schema.sql` و `erp/init/02_seed.sql` دوباره اجرا می‌شوند، migrationهای Alembic اعمال می‌شوند (`api` entrypoint) و Knowledge (در صورت وجود کلید) همگام می‌شود.
- اگر API را محلی اجرا می‌کنید، پس از `up -d db` دوباره `uv run alembic upgrade head` و `uv run python -m app.rag.ingest --force` را اجرا کنید (رول `erp_app` و کاربران دمو توسط migration 001 ساخته می‌شوند).

بررسی صحت داده اولیه:

```bash
docker compose exec -T db psql -U erp -d erp < erp/check.sql
```

خروجی مورد انتظار: `invoices=6000`، `service_lines=12000`، `payments=5577`، `december_sales_rial=99160900000`.

مهاجرت‌ها (Alembic از `ADMIN_DATABASE_URL` استفاده می‌کند):

```bash
uv run alembic current
uv run alembic upgrade head
uv run alembic downgrade -1
```

ورود مجدد دانش (idempotent بر اساس content hash؛ upsert بدون نیاز به DELETE):

```bash
uv run python -m app.rag.ingest --force
```

---

## ۵. کاربران دمو و نقش‌ها

| نام کاربری | رمز عبور | نقش | شعبه | دامنه دسترسی |
|---|---|---|---|---|
| `sales_tehran` | `TehranSales@123` | `sales` | تهران | گزارش شعبه تهران، ثبت/ابطال پیش‌فاکتور |
| `analyst_tehran` | `TehranAnalyst@123` | `analyst` | تهران | فقط گزارش و مشاهده (بدون ثبت/ابطال) |
| `sales_isfahan` | `IsfahanSales@123` | `sales` | اصفهان | گزارش و ثبت/ابطال فقط برای شعبه اصفهان |

---

## ۶. نمونه درخواست‌های API

### ورود و گرفتن توکن

```bash
curl -s http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"sales_tehran","password":"TehranSales@123"}'
```

پاسخ نمونه:

```json
{
  "access_token": "<JWT>",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {
    "id": 1,
    "username": "sales_tehran",
    "full_name": "کارشناس فروش تهران",
    "role": "sales",
    "branch": "تهران",
    "is_active": true
  }
}
```

```bash
export TOKEN="<access_token>"
```

### گزارش فروش خالص

```bash
curl -s "http://localhost:8000/api/v1/reports/net-sales?start_date=2026-12-01&end_date=2026-12-31" \
  -H "Authorization: Bearer $TOKEN"
```

پاسخ نمونه:

```json
{
  "net_sales_rial": 20147930000,
  "service_id": null,
  "metadata": {
    "branch": "تهران",
    "currency": "IRR",
    "period": {"start_date": "2026-12-01", "end_date": "2026-12-31"},
    "policy_refs": ["FIN-01"]
  }
}
```

### گفتگو با دستیار

```bash
curl -s http://localhost:8000/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"message":"فروش خالص شعبه تهران در دسامبر ۲۰۲۶ چقدر است؟"}'
```

پاسخ نمونه (فیلدهای اصلی):

```json
{
  "conversation_id": "<uuid>",
  "reply": "… ۲۰٬۱۴۷٬۹۳۰٬۰۰۰ ریال … FIN-01 …",
  "trace_id": 42,
  "status": "ok",
  "latency_ms": 5200,
  "token_usage": {"prompt_tokens": 8500, "completion_tokens": 500, "total_tokens": 9000},
  "tool_calls": [{"step": 1, "tool_name": "get_net_sales", "status": "ok"}],
  "retrieved_docs": [{"doc_id": "FIN-01", "title": "فروش خالص", "score": 0.93, "is_archived": false}],
  "applied_instruction_ids": []
}
```

برای ادامه گفتگو، `conversation_id` را در درخواست بعدی بفرستید: `{"message":"…","conversation_id":"<uuid>"}`.

### پیش‌نویس پیش‌فاکتور، تأیید و بازیابی وضعیت

```bash
# 1) پیش‌نویس (فقط pending_action می‌سازد؛ پیش‌فاکتوری ثبت نمی‌شود)
curl -s http://localhost:8000/api/v1/proformas/drafts \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"customer_id":1,"service_id":1,"users_count":5,"months_count":2,"discount_pct":10}'
```

پاسخ نمونه: `confirmation_token`، `idempotency_key`، `qty=10`، `gross_amount_rial=32000000`، `final_amount_rial=28800000`، `policy_refs=["OPS-01","OPS-02","SAL-02"]`.

```bash
# 2) تأیید صریح (در نوبت/درخواست جداگانه)
curl -s -X POST "http://localhost:8000/api/v1/proformas/actions/<confirmation_token>/confirm" \
  -H "Authorization: Bearer $TOKEN"
```

پاسخ نمونه: `already_executed=false`، `proforma.status="open"`، `proforma.final_amount_rial=28800000`.

```bash
# 3) بازیابی وضعیت پس از نتیجه نامعلوم (timeout/قطع شبکه) — با توکن یا idempotency key
curl -s "http://localhost:8000/api/v1/proformas/actions/<token_or_idempotency_key>/status" \
  -H "Authorization: Bearer $TOKEN"
```

پاسخ نمونه: `{"status":"executed","proforma_id":…,"executed_at":…}` یا `pending` / `invalidated` / `expired` / `superseded`.

نکته: فراخوانی مجدد `confirm` روی همان توکن idempotent است؛ اگر قبلاً اجرا شده باشد `already_executed=true` و همان پیش‌فاکتور برگردانده می‌شود (رکورد تکراری ساخته نمی‌شود).

---

## ۷. دستورالعمل‌های رفتاری پویا (بدون تغییر کد)

دستورالعمل‌ها (مثلاً «مبالغ را به تومان هم نمایش بده») صرفاً لایه نمایشی هستند و با کد داخل `[PRESENTATION_INSTRUCTIONS_ONLY]` تزریق می‌شوند؛ هرگز نمی‌توانند RBAC، جداسازی شعبه یا تأیید صریح OPS-02 را تغییر دهند.

از تب **Instructions** در داشبورد یا API:

```bash
# ساخت
curl -s http://localhost:8000/api/v1/instructions \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"title":"نمایش تومان","content":"مبالغ را به تومان هم نمایش بده","priority":7}'

# فهرست (شامل غیرفعال‌ها)
curl -s "http://localhost:8000/api/v1/instructions?include_inactive=true" \
  -H "Authorization: Bearer $TOKEN"

# ویرایش / فعال‌سازی / غیرفعال‌سازی
curl -s -X PATCH http://localhost:8000/api/v1/instructions/1 \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"is_active":false,"priority":5}'
```

دستورالعمل فعال در نوبت بعدی (بدون نیاز به restart یا تغییر کد) اعمال می‌شود و شناسه‌های آن در `applied_instruction_ids` پاسخ و Trace ثبت می‌شود.

---

## ۸. تست‌ها و ارزیابی

```bash
# Lint
uv run ruff check .

# Unit + Integration (بدون فراخوانی سرویس‌های خارجی؛ ۳۲۳ تست: ۳۰۲ تست قبلی + ۲۱ تست Eval Harness)
uv run pytest -v -m "not live"

# اجرای جداگانه هر مجموعه (Integration به PostgreSQL محلی نیاز دارد؛ تست‌های live در tests/integration بدون کلید خودکار skip می‌شوند)
uv run pytest -v tests/unit
uv run pytest -v tests/integration

# Live smoke tests (نیازمند کلیدهای واقعی AvalAI و LLM)
uv run pytest -v -m live

# فرانت‌اند (Vitest)
cd frontend && npm test
```

### Eval Suite (۳۶ سناریو واقعی)

> نکته: تست‌های غیر-live برای جداسازی `app.knowledge_chunks` را پاک و بازسازی می‌کنند؛ اگر بلافاصله بعد از آن Eval Suite یا استفاده زنده دارید، یک بار `uv run python -m app.rag.ingest --force` را اجرا کنید.


```bash
uv run python -m evals.run_evals
# گزینه‌ها:
uv run python -m evals.run_evals --category B --limit 3
uv run python -m evals.run_evals --category A,C --output evals/results/latest.json
```

- اجرا روی اپ واقعی FastAPI + PostgreSQL واقعی + DeepSeek زنده + AvalAI زنده.
- خروجی‌ها: `evals/results/latest.json` و کنار آن `summary.csv` و `summary.md`.
- همه ردیف‌های ساخته‌شده (conversations/messages/traces/proformas/pending_actions/audit/instructions) پس از هر سناریو پاک می‌شوند تا دیتابیس تمیز بماند (`cleanup=ok`).
- پیش‌نیاز: `uv run python -m app.rag.ingest --force` اجرا شده باشد (۷ سند دانش).

### آزمایش Before/After (۱۰ پرس‌وجوی سیاستی/زمانی/خارج از دامنه)

```bash
uv run python -m evals.run_ab_experiment
```

خروجی: `evals/results/ab_experiment.json` شامل Top-1 Doc Accuracy، Recall@3، Temporal Accuracy، Out-of-Scope False Positive Rate و Latency (avg/P50/P95) برای Baseline (vector_only / temporal none / threshold 0.2) در برابر Improved (hybrid_rerank / temporal point_in_time / threshold 0.3 + Persian stopwords).

---

## ۹. ساختار کوتاه پروژه

```
src/app/            API بک‌اند (auth, reports, proformas, instructions, rag, agent)
alembic/            مهاجرت‌های اسکیما app.* و رول erp_app
erp/                اسکیمای source، داده seed، اسناد دانش، check.sql
evals/              Eval Suite (۳۶ سناریو) + آزمایش A/B + خروجی‌های results/
frontend/           داشبورد Next.js فارسی RTL
tests/              Unit و Integration (بدون سرویس خارجی) + Live
docs/               EVALUATION_REPORT.md و DESIGN_NOTES.md
```
