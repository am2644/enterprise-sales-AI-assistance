"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  BrandIcon,
  ShieldIcon,
  SparklesIcon,
  UserIcon,
} from "@/components/icons";
import { ErrorBanner, InfoBanner } from "@/components/ui/banner";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api";
import { consumeSessionExpiredNotice } from "@/lib/auth-storage";
import { DEMO_USERS, type DemoUser } from "@/lib/demo-users";

export default function LoginPage() {
  const router = useRouter();
  const { status, login } = useAuth();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [selectedDemo, setSelectedDemo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expiredNotice, setExpiredNotice] = useState(false);

  useEffect(() => {
    if (status === "authenticated") {
      router.replace("/");
    }
  }, [status, router]);

  useEffect(() => {
    void Promise.resolve().then(() => {
      if (consumeSessionExpiredNotice()) {
        setExpiredNotice(true);
      }
    });
  }, []);

  async function handleLogin(user: string, pass: string) {
    setError(null);
    if (!user.trim() || !pass) {
      setError("نام کاربری و رمز عبور را وارد کنید.");
      return;
    }
    setSubmitting(true);
    try {
      await login(user.trim(), pass);
      router.replace("/");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(
          err.isNetworkError
            ? err.detail
            : `ورود ناموفق بود: ${err.detail}`,
        );
      } else {
        setError("ورود ناموفق بود. لطفاً دوباره تلاش کنید.");
      }
      setSubmitting(false);
      setSelectedDemo(null);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void handleLogin(username, password);
  }

  function handleDemoClick(demo: DemoUser) {
    if (submitting) return;
    setSelectedDemo(demo.key);
    setUsername(demo.username);
    setPassword(demo.password);
    void handleLogin(demo.username, demo.password);
  }

  return (
    <main className="flex flex-1 flex-col items-center justify-center px-4 py-10">
      <div className="w-full max-w-5xl">
        <header className="mb-8 flex flex-col items-center gap-3 text-center">
          <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-900 text-white shadow-lg shadow-slate-900/20">
            <BrandIcon className="h-7 w-7" />
          </div>
          <div>
            <h1 className="text-2xl font-black text-slate-900">
              دستیار فروش هوشمند راهکار ابری
            </h1>
            <p className="mt-1.5 text-sm text-slate-600">
              گزارش‌گیری، بررسی مقررات، صدور پیش‌فاکتور و ارزیابی عملکرد دستیار هوش تجاری
            </p>
          </div>
        </header>

        {expiredNotice && (
          <div className="mb-4">
            <InfoBanner tone="warning">
              نشست شما منقضی شده است یا اعتبارنامه دیگر معتبر نیست. لطفاً دوباره وارد شوید.
            </InfoBanner>
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-5">
          <section className="lg:col-span-3">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
              <div className="mb-4 flex items-center justify-between gap-3">
                <div>
                  <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
                    <SparklesIcon className="h-4 w-4 text-indigo-600" />
                    ورود سریع با هویت آزمایشی
                  </h2>
                  <p className="mt-1 text-xs text-slate-500">
                    با یک کلیک، نام کاربری و رمز عبور پر شده و وارد می‌شوید.
                  </p>
                </div>
                <span className="hidden rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-600 sm:inline">
                  محیط ارزیابی
                </span>
              </div>

              <div className="grid gap-3">
                {DEMO_USERS.map((demo) => {
                  const isSelected = selectedDemo === demo.key;
                  return (
                    <button
                      key={demo.key}
                      type="button"
                      disabled={submitting}
                      onClick={() => handleDemoClick(demo)}
                      className={`group flex w-full items-center gap-3 rounded-xl border p-3.5 text-start transition-all disabled:cursor-not-allowed disabled:opacity-70 ${
                        isSelected
                          ? "border-indigo-500 bg-indigo-50 ring-2 ring-indigo-200"
                          : "border-slate-200 bg-white hover:border-indigo-300 hover:bg-indigo-50/40"
                      }`}
                    >
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-900 text-white group-hover:bg-indigo-600">
                        {isSelected ? (
                          <Spinner className="h-4 w-4" />
                        ) : (
                          <UserIcon className="h-4.5 w-4.5" />
                        )}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-slate-900">
                            {demo.fullName}
                          </span>
                          <span className="rounded-full bg-slate-900 px-2 py-0.5 text-[10px] font-bold text-white">
                            {demo.badge}
                          </span>
                          <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 ring-1 ring-inset ring-indigo-200">
                            {demo.roleLabel}
                          </span>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700 ring-1 ring-inset ring-slate-200">
                            شعبه {demo.branch}
                          </span>
                        </span>
                        <span className="mt-1 block text-xs leading-5 text-slate-600">
                          {demo.scope}
                        </span>
                        <span
                          dir="ltr"
                          className="mt-1 block text-start font-mono text-[11px] text-slate-400"
                        >
                          {demo.username}
                        </span>
                      </span>
                      <span className="shrink-0 text-xs font-semibold text-indigo-600 opacity-0 transition-opacity group-hover:opacity-100">
                        {isSelected ? "در حال ورود…" : "ورود ‹"}
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="mt-4 flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-[11px] leading-5 text-slate-500">
                <ShieldIcon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
                <p>
                  هر کاربر فقط داده‌های شعبه خود را می‌بیند. نقش تحلیلگر فقط گزارش و مشاهده دارد و
                  ثبت یا ابطال پیش‌فاکتور تنها در اختیار کارشناس فروش همان شعبه است.
                </p>
              </div>
            </div>
          </section>

          <section className="lg:col-span-2">
            <div className="h-full rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
              <h2 className="text-base font-bold text-slate-900">ورود با نام کاربری</h2>
              <p className="mt-1 text-xs text-slate-500">
                نام کاربری و رمز عبور خود را وارد کنید.
              </p>

              <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-3" noValidate>
                <div>
                  <label
                    htmlFor="username"
                    className="mb-1.5 block text-xs font-semibold text-slate-700"
                  >
                    نام کاربری
                  </label>
                  <input
                    id="username"
                    name="username"
                    type="text"
                    dir="ltr"
                    autoComplete="username"
                    value={username}
                    onChange={(event) => setUsername(event.target.value)}
                    placeholder="sales_tehran"
                    disabled={submitting}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition-colors placeholder:text-start placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
                  />
                </div>
                <div>
                  <label
                    htmlFor="password"
                    className="mb-1.5 block text-xs font-semibold text-slate-700"
                  >
                    رمز عبور
                  </label>
                  <input
                    id="password"
                    name="password"
                    type="password"
                    dir="ltr"
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder="••••••••••"
                    disabled={submitting}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition-colors placeholder:text-start placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
                  />
                </div>

                {error && <ErrorBanner message={error} />}

                <button
                  type="submit"
                  disabled={submitting}
                  className="mt-1 inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {submitting && !selectedDemo && <Spinner className="h-4 w-4" />}
                  {submitting ? "در حال ورود…" : "ورود به داشبورد"}
                </button>
              </form>
            </div>
          </section>
        </div>
      </div>
    </main>
  );
}
