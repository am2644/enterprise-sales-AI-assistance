# داشبورد تعاملی دستیار فروش هوشمند (Next.js)

داشبورد فارسی راست‌به‌چپ (RTL) برای تعامل با دستیار هوش تجاری فروش سازمانی:
ورود با هویت آزمایشی، گفت‌وگو با دستیار و بازرسی Trace، دفتر پیش‌فاکتورها،
مدیریت دستورالعمل‌های رفتاری و ارزیابی عملکرد.

## پیش‌نیازها

- Node.js 20.9+ (پیشنهاد: 22)
- اجرای API بک‌اند روی `http://localhost:8000` (یا مقدار دلخواه در `.env.local`)

## تنظیمات

```bash
cp .env.example .env.local
```

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | آدرس API بک‌اند از دید مرورگر کاربر |

## اجرا

```bash
npm install
npm run dev        # http://localhost:3000
```

## فرمان‌ها

```bash
npm run lint       # ESLint
npm run typecheck  # tsc --noEmit
npm run build      # بیلد پروداکشن (خروجی standalone)
npm start          # اجرای بیلد پروداکشن
npm test           # تست‌های Vitest (کلاینت API، فرمت‌دهی و کامپوننت‌ها)
```

## ساختار

- `src/app/login` — صفحه ورود و کارت‌های سه هویت آزمایشی
- `src/app/page.tsx` — دروازه نشست و داشبورد
- `src/components/chat` — گفت‌وگو، حباب پیام‌ها و کشوی بازرسی Trace
- `src/components/proformas` — دفتر پیش‌فاکتورهای شعبه
- `src/components/instructions` — مدیریت دستورالعمل‌های رفتاری
- `src/components/traces` — کارت‌های KPI، جدول Trace و مودال جزئیات
- `src/components/trace-detail-panel.tsx` — نمایش ابزارها، اسناد و دستورالعمل‌های هر Trace
- `src/lib` — کلاینت API، ذخیره‌سازی JWT، انواع و توابع قالب‌بندی

فونت Vazirmatn به‌صورت محلی در `src/app/fonts` قرار دارد؛ بنابراین بیلد بدون
دسترسی به اینترنت نیز انجام می‌شود.
