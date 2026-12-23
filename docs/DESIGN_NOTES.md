# یادداشت‌های طراحی (Design Notes)

این سند تصمیمات معماری، مرزهای تراکنش، رفتار بازیابی و محدودیت‌های شناخته‌شده سامانه را توضیح می‌دهد. اعداد ارزیابی و آزمایش Before/After در [EVALUATION_REPORT.md](EVALUATION_REPORT.md) آمده است.

---

## ۱. جریان داده سرتاسری (End-to-End Data Flow)

```
Browser (Next.js RTL Dashboard)
   │  Authorization: Bearer <JWT>
   ▼
FastAPI Routers (/api/v1/auth, reports, proformas, instructions, knowledge, chat)
   │
   ├─► Auth (JWT HS256 + Argon2 password hash)
   │      └─► UserContext{user_id, username, role, branch}  ── injected into every service/tool
   │
   ├─► AgentOrchestrator (POST /api/v1/chat)
   │      1) System prompt = IMMUTABLE_CORE_RULES
   │                        + [USER_CONTEXT] / [ACTIVE_PENDING_ACTIONS]
   │                        + [PRESENTATION_INSTRUCTIONS_ONLY] (dynamic instructions)
   │      2) Replay last 40 messages (user/assistant/tool) of the conversation
   │      3) Loop up to AGENT_MAX_TOOL_ITERATIONS (8):
   │            LLM (OpenAI-compatible / DeepSeek v4 flash) ──► tool_calls
   │                 │
   │                 ▼
   │            ToolRuntime.execute(name, args) — user context injected in code
   │                 ├─► ReportsService   ─┐
   │                 ├─► ProformasService ─┤──► PostgreSQL
   │                 ├─► search_customers / list_services (branch-scoped SQL) │
   │                 └─► KnowledgeRetriever (pgvector + BM25 + RRF + rerank) ─┤
   │                                                                          ▼
   │            Tool observations (JSON) fed back to the LLM for self-correction
   │      4) Persist app.messages (user/tool/assistant) and app.agent_traces
   │         (tool_calls, retrieved_docs, applied_instruction_ids, tokens, latency, status)
   │
   └─► PostgreSQL
          ├─ schema `source`  (ERP data: customers/services/invoices/lines/payments) — read-only for app
          └─ schema `app`     (users, proformas, pending_actions, audit, instructions,
                               knowledge_chunks, conversations, messages, agent_traces)
```

نکات کلیدی جریان داده:

- **جداسازی شعبه (Branch Isolation)**: شعبه و نقش فقط از `UserContext` (استخراج‌شده از توکن/JWT و رکورد کاربر) گرفته می‌شود؛ ورودی LLM هرگز شعبه یا شناسه کاربر تعیین نمی‌کند. گزارش‌ها با `WHERE c.branch = :branch` (بر اساس شعبه مشتری طبق FIN-01) و پیش‌فاکتورها با بررسی `customer.branch == user.branch` اجرا می‌شوند. ابزار `search_customers` فقط مشتریان همان شعبه را برمی‌گرداند.
- **اسناد دانش**: فایل‌های Markdown در `erp/knowledge` با هدر `# DOC_ID | عنوان | بازه اعتبار` توسط `app.rag.parser` نرمال‌سازی فارسی (حروف عربی/فارسی، ارقام فارسی/عربی، اعراب، ZWNJ) و قطعه‌بندی می‌شوند؛ Embedding با AvalAI ساخته و در `app.knowledge_chunks` (pgvector) با `INSERT ... ON CONFLICT DO UPDATE` ذخیره می‌شود.
- **بازیابی ترکیبی و زمانی**: جست‌وجو = pgvector (کسینوس) + BM25 فارسی با حذف Stopword و IDF هموارشده، ادغام با RRF (`k=60`)، سپس Rerank اختیاری. فیلتر زمانی `point_in_time` (بازه `effective_from <= as_of <= effective_to`)، `all_versions` و `none` را پشتیبانی می‌کند. `has_sufficient_evidence` بر اساس آستانه کالیبره‌شده (Vector 0.35 پیش‌فرض / Rerank 0.3) تعیین می‌شود و هنگام شکست Reranker، به‌صورت خودکار به `hybrid` با `fallback_used=true` و `warning` تنزل می‌کند.
- **Trace**: هر نوبت چت همیشه یک ردیف `app.agent_traces` با وضعیت صادقانه (`ok` / `timeout` / `rate_limited` / `invalid_output` / `error`)، ابزارهای فراخوانی‌شده، اسناد بازیابی‌شده، دستورالعمل‌های اعمال‌شده، مصرف توکن و `latency_ms` ثبت می‌کند. داشبورد همین Trace را برای شفافیت نمایش می‌دهد.

---

## ۲. تصمیمات کلیدی معماری و گزینه‌های جایگزین

### ۲.۱ نقش کم‌دسترسی پایگاه داده `erp_app`

- **انتخاب**: اپلیکیشن در زمان اجرا با نقش `erp_app` وصل می‌شود: فقط `SELECT` روی `source.*` و `SELECT/INSERT/UPDATE` روی `app.*` (بدون `DELETE` و `TRUNCATE`). Alembic، تست‌های پاک‌سازی و ابزارهای مدیریتی از نقش Admin (`ADMIN_DATABASE_URL`) استفاده می‌کنند.
- **جایگزین‌ها**: یک نقش سوپرادمین برای همه‌چیز (ساده‌تر، اما یک باگ یا تزریق می‌تواند تاریخچه را نابود کند)؛ یا جداسازی کامل با دو connection pool (پیچیده‌تر بدون منفعت اضافه).
- **نتیجه عملی**: ورود دانش به‌جای delete-and-reinsert با `UPSERT` انجام می‌شود؛ ابطال پیش‌فاکتور رکورد را حذف نمی‌کند بلکه `status='void'` می‌گذارد؛ Audit Log فقط append است. پاک‌سازی Eval Suite و تست‌ها با نقش Admin انجام می‌شود (`evals/harness.py`).

### ۲.۲ Tool-Calling قطعی در برابر Text-to-SQL

- **انتخاب**: ۱۴ ابزار تایپ‌دار با Pydantic (`extra="forbid"`) روی سرویس‌های قطعی؛ مدل فقط «کدام ابزار با چه آرگومان‌هایی» را انتخاب می‌کند. محاسبات (فروش خالص، معوق، سقف تخفیف، مبلغ نهایی) در SQL/Python قطعی است و LLM فقط تفسیر و بیان فارسی انجام می‌دهد.
- **جایگزین**: Text-to-SQL یا تولید SQL توسط مدل (انعطاف بیشتر برای سؤالات آزاد، اما ریسک تزریق SQL، نشت بین‌شعبه‌ای، محاسبات ناسازگار با سیاست‌ها و غیرقابل‌حسابرسی).
- **حفاظت‌های کد**: کلیدهای هویتی/شعبه‌ای در آرگومان ابزار (`branch`, `role`, `user_id`, `user`, `username`) پیش از اجرا مسدود می‌شوند (`FORBIDDEN_ARGUMENT_KEYS`)؛ نام ابزار ناشناخته یا JSON نامعتبر به‌صورت مشاهده ساختاریافته به مدل برگردانده می‌شود تا خودش اصلاح کند؛ خطاهای سرویس به کدهای ساختاریافته (۴۰۳/۴۰۴/۴۰۹/۴۲۲) تبدیل می‌شوند تا «نبود داده»، «دسترسی غیرمجاز»، «نقض سیاست» و «صفر بودن داده» از هم قابل‌تفکیک باشند.

### ۲.۳ عملیات نوشتنی دومرحله‌ای (`pending_actions`) با تأیید صریح

- **انتخاب**: `prepare_proforma_draft` / `prepare_void_proforma` فقط یک ردیف `pending_actions` با `confirmation_token` و `idempotency_key` و Payload اسنپ‌شات‌شده (مشتری، خدمت، تعداد، نرخ واحد، تخفیف، مبلغ کل/نهایی، hash) می‌سازند و **هیچ پیش‌فاکتوری ثبت نمی‌کنند**. `confirm_pending_action` در یک نوبت بعدی و با تأیید صریح کاربر اجرا می‌کند.
- **جایگزین**: ثبت یک‌مرحله‌ای با یک ابزار (سریع‌تر اما مستعد ثبت ناخواسته با یک جمله مبهم یا تزریق Prompt). یا فرم‌های مستقیم UI بدون لایه Agent (کاهش نقش دستیار).
- **حفاظت در کد و Prompt**:
  - گاردریل `same_turn_confirmation_blocked` در Orchestrator: اگر در همان نوبت `prepare_*` فراخوانی شود، `confirm_pending_action` همان نوبت مسدود و به مدل مشاهده خطای `guardrail_violation` برگردانده می‌شود.
  - دستورالعمل‌های رفتاری ادمین در `[PRESENTATION_INSTRUCTIONS_ONLY]` محصور و صراحتاً تابع قواعد تغییرناپذیر اعلام می‌شوند؛ حتی دستورالعمل مخرب «بدون تأیید ثبت کن» نمی‌تواند گاردریل کد را دور بزند. `confirmation_token`های فعال هر گفتگو در `[ACTIVE_PENDING_ACTIONS]` به مدل داده می‌شود تا در نوبت بعد نیت کاربر به «تأیید» یا «تغییر جزئیات» (با `supersedes_token`) متصل شود.
  - تغییر جزئیات، پیش‌نویس قبلی را `superseded` می‌کند؛ تأیید قبلی بی‌اعتبار می‌شود.

### ۲.۴ RAG ترکیبی و زمانی در برابر جست‌وجوی برداری ساده

- **انتخاب**: Hybrid = pgvector + BM25 فارسی (با حذف Stopword و نرمال‌سازی ارقام/حروف که برای شناسه‌ها و اعداد فارسی مثل «۱۵ درصد» و «FIN-01» حیاتی است) + RRF + Rerank؛ به‌همراه فیلتر زمانی و آستانه کفایت شواهد.
- **جایگزین**: vector-only با آستانه خام (0.2) که در آزمایش Before/After نشان داده شده در گزارش، اسناد منقضی (SAL-01) را به پرس‌وجوهای ۲۰۲۶ نشت می‌دهد و برای پرس‌وجوهای خارج از دامنه به‌راحتی False Positive می‌دهد.
- **جزئیات**: `strategy` می‌تواند `vector_only` / `bm25_only` / `hybrid` / `hybrid_rerank` باشد؛ پاسخ، `strategy_used`، `fallback_used`، `warning` و `insufficiency_reason` را برای شفافیت برمی‌گرداند. آستانه‌ها در `KnowledgeRetriever` پارامتری‌اند و در آزمایش A/B صریحاً ثبت می‌شوند.

### ۲.۵ دستورالعمل‌های رفتاری پویا (بدون تغییر کد)

- **انتخاب**: دستورالعمل‌ها در جدول `app.behavioral_instructions` با `is_active` و `priority` نگهداری می‌شوند، در هر نوبت از DB خوانده می‌شوند (بدون restart/cache)، بر اساس `priority` مرتب و در انتهای System Prompt داخل fence نمایشی تزریق می‌شوند. شناسه‌های فعال در `applied_instruction_ids` Trace ثبت می‌شوند.
- **محدودیت عامدانه**: این لایه فقط «ترجیحات نمایشی» است؛ RBAC، جداسازی شعبه و الزام تأیید در کد اعمال می‌شوند و از این جدول قابل تغییر نیستند.

### ۲.۶ محاسبات و سیاست‌های عددی

- فروش خالص (FIN-01): فقط فاکتورهای `posted`، تاریخ مبنا `issued`، محاسبه صحیح `qty * unit_rial * (100 - discount_pct) / 100` با تقسیم صحیح ریالی، بدون مالیات (در داده وجود ندارد)، شعبه از مشتری.
- مطالبات معوق (FIN-02): `due < as_of_date` (روز سررسید برابر تاریخ گزارش معوق نیست)، مانده = خالص فاکتور − مجموع پرداخت‌های تا پایان روز گزارش، فقط مانده مثبت.
- مشتری فعال (CRM-01): حداقل یک فاکتور `posted` در بازه ۹۰ روزه شامل خود روز گزارش و ۸۹ روز قبل؛ پرداخت و سطح مشتری بی‌تأثیر.
- مقایسه ماهانه: اگر فروش ماه پایه صفر باشد `change_pct=null` با یادداشت صریح فارسی (بدون تقسیم بر صفر).
- پیش‌فاکتور (OPS-01/OPS-02/SAL-02): فقط خدمت فعال، تعداد صحیح مثبت، برای اشتراک `qty = users_count × months_count`، سقف تخفیف طلایی ۱۰٪ و عادی ۵٪ (SAL-02)، پیشنهاد نرخ مجاز در صورت تجاوز.

---

## ۳. مرزهای تراکنش و رفتار بازیابی پس از Retry/Timeout

### ۳.۱ آماده‌سازی (`prepare_create` / `prepare_void`)

- یک تراکنش کوتاه: بررسی مشتری/شعبه/خدمت فعال/سقف تخفیف → (در صورت `supersedes_token`) قفل ردیف pending با `SELECT ... FOR UPDATE` و بررسی مالکیت/شعبه/وضعیت `pending` → علامت‌گذاری `superseded` → درج ردیف `pending` جدید با توکن و کلید Idempotency یکتا → `COMMIT`.
- `UNIQUE(idempotency_key)` در DB مانع رقابت هم‌زمان است؛ در صورت برخورد `IntegrityError` تراکنش rollback و خطای `409` برگردانده می‌شود.
- `idempotency_key` یک فیلد اختیاری در بدنه JSON مرحله prepare است (`POST /api/v1/proformas/drafts` و `/{proforma_id}/void-draft`) که کلاینت می‌تواند ارسال کند — در هدر HTTP نیست؛ در صورت ارسال‌نشدن، سرور UUID تولید می‌کند و در پاسخ برمی‌گرداند.
- هیچ رکورد کسب‌وکاری (proforma) در این مرحله ساخته نمی‌شود.

### ۳.۲ تأیید ثبت (`confirm` روی `create_proforma`)

- تراکنش واحد با قفل ردیف: `SELECT ... FOR UPDATE` روی `pending_actions` (سریال‌سازی تأییدهای هم‌زمان همان توکن).
- بررسی‌ها: مالکیت کاربر و شعبه (۴۰۳)، وضعیت (اگر `executed` → پاسخ idempotent با `already_executed=true` و همان پیش‌فاکتور؛ وضعیت‌های دیگر ۴۰۹)، انقضا (`expires_at <= now` → علامت `expired` + commit + ۴۰۹).
- اعتبارسنجی زنده پیش از درج: وجود مشتری و تطابق شعبه، وجود و فعال بودن خدمت، برابری نرخ زنده با نرخ اسنپ‌شات (`unit_price_rial`) و سقف تخفیف فعلی مشتری. در صورت هر تغییر: ردیف pending `invalidated` با دلیل ثبت و commit می‌شود و `409` برمی‌گردد؛ مشتری باید پیش‌نمایش/تأیید تازه بگیرد.
- درج اتمی: `INSERT app.proformas` + `INSERT app.proforma_audit_log (action='created')` + علامت `executed` و `result_proforma_id` + `COMMIT`. هر خطا پیش از commit کل تراکنش را برمی‌گرداند (تست‌پذیری با hook پس از INSERT و پیش از commit).
- نتیجه: هیچ «ثبت بدون Audit» یا «Audit بدون ثبت» یا «پیش‌فاکتور تکراری با یک کلید» ممکن نیست.

### ۳.۳ تأیید ابطال (`confirm` روی `void_proforma`)

- قفل pending (همان قواعد بالا) سپس قفل ردیف پیش‌فاکتور با `SELECT ... FOR UPDATE`؛ بررسی وجود، تعلق به همان شعبه و وضعیت `open` (در غیر این صورت pending `invalidated` + ۴۰۹).
- `UPDATE status='void'` همراه `voided_by_user_id`, `voided_at`, `void_reason` + درج Audit `action='voided'` + علامت `executed` + `COMMIT`. رکورد حذف نمی‌شود و تاریخچه حفظ می‌شود.

### ۳.۴ Idempotency و تکرار تأیید

- کلید Idempotency در `pending_actions` و `proformas` یکتاست. تماس مکرر `confirm` با همان توکن:
  - اگر قبلاً اجرا شده: پاسخ `already_executed=true` و همان پیش‌فاکتور (بدون ردیف جدید).
  - اگر `invalidated`/`expired`/`superseded`: `409` با دلیل.
- `supersedes_token` فقط برای pending در وضعیت `pending` مجاز است.

### ۳.۵ رفتار Retry/Timeout و «نتیجه نامعلوم»

- **کلاینت LLM** (`app/agent/llm_client.py`): خطاهای گذرا (اتصال، HTTP 429، 5xx) با Backoff نمایی محدود (پیش‌فرض ۲ بار تلاش مجدد، سقف ۸ ثانیه، احترام به `Retry-After`) تکرار می‌شوند؛ **Timeout تکرار نمی‌شود** و `LLMTimeoutError` می‌دهد (`LLM_TIMEOUT_SECONDS` پیش‌فرض ۳۰).
- **Orchestrator**: همه خطاها را می‌گیرد، Trace را با وضعیت صادقانه (`timeout` / `rate_limited` / `invalid_output` / `error`) و `error_detail` ذخیره می‌کند و پاسخ فارسی محافظه‌کارانه برمی‌گرداند؛ هرگز «موفق» اعلام نمی‌کند و نتیجه نامعلوم را موفق نمی‌نامد.
- **نکته صادقانه درباره نوشتن + Timeout**: اگر ابزار `confirm` با موفقیت تراکنش را commit کرده باشد و سپس فراخوانی بعدی LLM (برای تولید متن نهایی) Timeout بخورد، پیام خطای نوبت تضمین نمی‌کند که هیچ نوشتنی رخ نداده باشد. بنابراین منبع حقیقت برای عملیات نوشتنی:
  1. `GET /api/v1/proformas/actions/{token_or_idempotency_key}/status` (بازیابی وضعیت `pending/executed/invalidated/expired/superseded` و `result_proforma_id`)، و
  2. فراخوانی مجدد idempotent `confirm` (اجرا شده → همان رکورد؛ نامعتبر → ۴۰۹).
  - `idempotency_key` نیز در پاسخ `prepare` و در Trace/پیام‌های ابزار ثبت می‌شود تا پس از قطع اتصال قابل استفاده باشد. TTL پیش‌فرض pending actionها ۱۵ دقیقه است.
- **Embedding/Rerank** (`app/rag/clients.py`): تا ۳ تلاش مجدد با Backoff برای خطاهای گذرا؛ خطای Reranker هرگز کل جست‌وجو را نمی‌شکند و به `hybrid` (RRF) با `fallback_used=true` و `warning` تنزل می‌کند. خطای Embedding به مشاهده ساختاریافته `knowledge_search_failed` در ابزار تبدیل می‌شود (بدون کرش نوبت گفتگو).
- **پایداری گفتگو**: پیام کاربر، پیام‌های ابزار و پاسخ نهایی هر نوبت commit می‌شوند تا حتی در خطای LLM، Trace و تاریخچه برای بررسی و ادامه باقی بمانند.

---

## ۴. محدودیت‌های شناخته‌شده و نقشه راه اولویت‌دار

> **وضعیت پوشش نیازمندی‌ها:** همه نیازمندی‌های اصلی پیاده‌سازی شده‌اند:
> گزارش‌های عددی قطعی با RBAC و جداسازی شعبه؛ پرسش‌وپاسخ سیاستی RAG ترکیبی/زمانی با کنترل کفایت شواهد و امتناع؛ پیش‌فاکتور و ابطال دومرحله‌ای با Idempotency و Audit Log؛ دستورالعمل‌های رفتاری پویا؛ داشبورد فارسی RTL و Trace؛ و Eval Suite ۳۶ سناریویی + آزمایش A/B (شواهد عددی در [EVALUATION_REPORT.md](EVALUATION_REPORT.md)).
> موارد فهرست‌شده در ادامه محدودیت‌ها و trade-offهای آگاهانه‌اند، نه قابلیت‌های جامانده؛ برای هر مورد دلیل و راهکار پیشنهادی در نقشه راه آمده است.

### محدودیت‌های فعلی (صادقانه)

1. **پیش‌فاکتور تک‌ردیفی (طبق OPS-01)**: هر پیش‌فاکتور فقط یک مشتری و یک خدمت دارد؛ چندخدمتی/چندردیفی پشتیبانی نمی‌شود.
2. **حلقه ابزار هم‌زمان (Synchronous) بدون Streaming**: پاسخ پس از پایان همه فراخوانی‌ها برمی‌گردد؛ به همین دلیل پاسخ‌های چندابزاری چند ثانیه طول می‌کشند (اعداد واقعی Latency در گزارش ارزیابی). SSE و نمایش مرحله‌به‌مرحله ابزارها وجود ندارد.
3. **BM25 در حافظه و بازمحاسبه در هر پرس‌وجو**: برای ۷ سند فعلی سریع است اما O(N) روی پیکره است؛ برای هزاران سند باید به ایندکس Persist شده یا موتور جست‌وجوی تمام‌متن (Postgres FTS/tsvector یا OpenSearch) مهاجرت کرد. pgvector فعلاً ایندکس برداری ANN ندارد (pgvector بدون ایندکس؛ برای پیکره بزرگ باید HNSW/IVFFlat اضافه شود).
4. **تک‌ارائه‌دهنده LLM**: DeepSeek تنها ارائه‌دهنده است؛ Fallback بین‌ارائه‌دهنده‌ای یا Circuit Breaker وجود ندارد.
5. **ابهام Timeout پس از نوشتن**: توضیح داده شد؛ بازیابی با `status` و `confirm` idempotent انجام می‌شود اما پاسخ چت ممکن است «هیچ عملیاتی انجام نشد» بگوید در حالی که نوشتن قبلاً commit شده است. اصلاح آینده: بازگرداندن وضعیت actual از Trace/ابزار در متن پاسخ.
6. **مدیریت دستورالعمل‌ها فقط با احراز هویت**: هر کاربر وارد شده می‌تواند دستورالعمل بسازد/ویرایش کند (نقش Admin در دمو تعریف نشده است). ارتقا: نقش Admin + Audit تغییرات.
7. **نبود Rate Limit / Quota در سطح اپلیکیشن**: محدودیت‌ها به ارائه‌دهندگان بیرونی واگذار شده است.
8. **حافظه گفتگو**: فقط ۴۰ پیام آخر به‌صورت خام Replay می‌شود؛ خلاصه‌سازی یا پنجره‌بندی معنایی وجود ندارد.
9. **کالیبراسیون آستانه‌ها بر ۷ سند**: آستانه‌های ۰.۳/۰.۳۵ برای همین پیکره کالیبره شده‌اند و با رشد پیکره نیاز به بازکالیبراسیون و مجموعه ارزیابی بزرگ‌تر دارند.
10. **ارزیابی ۳۶ سناریو + ۱۰ پرس‌وجوی A/B**: کیفیت مدل‌ها غیرقطعی است؛ ارزیابی فعلی یک Snapshot است، سقف گذر ۱۰۰٪ تضمین کیفیت آینده نیست و بازبین انسانی در صف تأیید است.
11. **بدون DELETE برای `erp_app`**: سیاست حفظ داده به ابزارهای Admin نیاز دارد.
12. **فرانت‌اند دمو**: توکن در `localStorage` نگهداری می‌شود؛ برای Production نیاز به Cookie امن/Refresh Token و CSP سخت‌گیرانه‌تر است.
13. **پشتیبانی تک‌زبانه فارسی/تقویم میلادی**: تاریخ‌ها میلادی (مطابق داده و سیاست‌ها) و پاسخ‌ها فارسی‌اند؛ Multi-language پشتیبانی نمی‌شود.

### نقشه راه اولویت‌دار

- **P0 (پایداری و صحت)**
  - بازگرداندن وضعیت نوشتن در صورت خطای پس از commit (خواندن از Trace/پندینگ در متن پاسخ) و افزودن تست‌های همت و تکرار برای آن.
  - افزودن ایندکس ANN (HNSW) و ایندکس متنی/tsvector برای مقیاس پیکره؛ بنچمارک Latency مجدد.
  - محدود کردن مدیریت Instructionها به نقش Admin و ثبت Audit.
  - CI زمان‌بندی‌شده برای Eval Suite زنده + گزارش روند.

- **P1 (تجربه کاربری و وسیع‌سازی)**
  - Streaming پاسخ (SSE) و نمایش مرحله‌ای Tool Calls در داشبورد.
  - پشتیبانی پیش‌فاکتور چندردیفی (نیازمند به‌روزرسانی OPS-01، اسکیما و محاسبات).
  - Rate limiting/Quota در سطح کاربر و Trace و ابزارهای مدیریتی Retention.

- **P2 (بلوغ)**
  - Multi-provider LLM با Circuit Breaker و Fallback.
  - خلاصه‌سازی حافظه گفتگوهای طولانی و قابلیت جست‌وجو در تاریخچه.
  - گسترش مجموعه ارزیابی (سناریوهای جدید، perturbed prompts) و مقایسه A/B چندمدلی.
  - سخت‌سازی امنیتی فرانت‌اند (توکن HttpOnly، CSP، رفع بستگی‌های Deprecated مانند `httpx`/TestClient).
