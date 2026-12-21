"use client";

import { useEffect, useState, type FormEvent } from "react";

import { EditIcon, PlusIcon, RefreshIcon, ShieldIcon, SlidersIcon } from "@/components/icons";
import { Badge } from "@/components/ui/badge";
import { ErrorBanner, InfoBanner } from "@/components/ui/banner";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Instruction } from "@/lib/types";

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return "خطای نامشخص رخ داد.";
}

const DEFAULT_PRIORITY = 100;

function ToggleSwitch({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={onChange}
      className={`flex h-6 w-11 shrink-0 items-center rounded-full p-0.5 transition-colors focus:outline-none focus:ring-2 focus:ring-indigo-300 disabled:cursor-not-allowed disabled:opacity-60 ${
        checked ? "justify-end bg-emerald-500" : "justify-start bg-slate-300"
      }`}
    >
      <span className="h-5 w-5 rounded-full bg-white shadow-sm" />
    </button>
  );
}

export function InstructionsTab({
  onInstructionsChanged,
}: {
  onInstructionsChanged?: () => void;
}) {
  const [items, setItems] = useState<Instruction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);

  const [newTitle, setNewTitle] = useState("");
  const [newContent, setNewContent] = useState("");
  const [newPriority, setNewPriority] = useState(String(DEFAULT_PRIORITY));
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);

  const [pendingIds, setPendingIds] = useState<number[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);

  const [editing, setEditing] = useState<Instruction | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [editPriority, setEditPriority] = useState(String(DEFAULT_PRIORITY));
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .listInstructions(true)
      .then((response) => {
        if (cancelled) return;
        setItems(response.items);
        setError(null);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(errorMessage(err));
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  function refresh() {
    setLoading(true);
    setVersion((value) => value + 1);
  }

  function parsePriority(raw: string): number | null {
    const trimmed = raw.trim();
    if (!trimmed) return DEFAULT_PRIORITY;
    const parsed = Number(trimmed);
    if (!Number.isInteger(parsed)) return null;
    return parsed;
  }

  async function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAddError(null);
    setNotice(null);
    const title = newTitle.trim();
    const content = newContent.trim();
    if (!title || !content) {
      setAddError("عنوان و متن دستورالعمل نمی‌توانند خالی باشند.");
      return;
    }
    const priority = parsePriority(newPriority);
    if (priority === null) {
      setAddError("اولویت باید یک عدد صحیح باشد.");
      return;
    }
    setAdding(true);
    try {
      const created = await api.createInstruction({
        title,
        content,
        priority,
        is_active: true,
      });
      setItems((previous) =>
        [...previous, created].sort((a, b) =>
          a.priority === b.priority ? a.id - b.id : a.priority - b.priority,
        ),
      );
      setNewTitle("");
      setNewContent("");
      setNewPriority(String(DEFAULT_PRIORITY));
      setNotice("دستورالعمل جدید اضافه و فعال شد.");
      onInstructionsChanged?.();
    } catch (err) {
      setAddError(errorMessage(err));
    } finally {
      setAdding(false);
    }
  }

  async function toggleActive(instruction: Instruction) {
    setActionError(null);
    setNotice(null);
    setPendingIds((previous) => [...previous, instruction.id]);
    try {
      const updated = await api.updateInstruction(instruction.id, {
        is_active: !instruction.is_active,
      });
      setItems((previous) =>
        previous.map((item) => (item.id === updated.id ? updated : item)),
      );
      setNotice(
        updated.is_active
          ? `دستورالعمل «${updated.title}» فعال شد.`
          : `دستورالعمل «${updated.title}» غیرفعال شد.`,
      );
      onInstructionsChanged?.();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setPendingIds((previous) => previous.filter((id) => id !== instruction.id));
    }
  }

  function openEdit(instruction: Instruction) {
    setEditing(instruction);
    setEditTitle(instruction.title);
    setEditContent(instruction.content);
    setEditPriority(String(instruction.priority));
    setEditError(null);
  }

  function closeEdit() {
    if (savingEdit) return;
    setEditing(null);
    setEditError(null);
  }

  async function handleEditSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    setEditError(null);
    const title = editTitle.trim();
    const content = editContent.trim();
    if (!title || !content) {
      setEditError("عنوان و متن دستورالعمل نمی‌توانند خالی باشند.");
      return;
    }
    const priority = parsePriority(editPriority);
    if (priority === null) {
      setEditError("اولویت باید یک عدد صحیح باشد.");
      return;
    }
    setSavingEdit(true);
    try {
      const updated = await api.updateInstruction(editing.id, {
        title,
        content,
        priority,
      });
      setItems((previous) =>
        previous
          .map((item) => (item.id === updated.id ? updated : item))
          .sort((a, b) =>
            a.priority === b.priority ? a.id - b.id : a.priority - b.priority,
          ),
      );
      setNotice(`دستورالعمل «${updated.title}» ویرایش شد.`);
      setEditing(null);
      onInstructionsChanged?.();
    } catch (err) {
      setEditError(errorMessage(err));
    } finally {
      setSavingEdit(false);
    }
  }

  const activeCount = items.filter((item) => item.is_active).length;

  return (
    <div className="flex flex-col gap-4">
      <InfoBanner>
        <p className="font-bold">دستورالعمل‌های رفتاری چیست؟</p>
        <p className="mt-0.5">
          این دستورالعمل‌ها فقط نحوهٔ <strong>ارائه و لحن پاسخ دستیار</strong> را بدون تغییر کد
          کنترل می‌کنند؛ برای نمونه «مبالغ را علاوه بر ریال به تومان هم نمایش بده» یا «پاسخ‌ها را
          خلاصه‌تر بنویس». این دستورالعمل‌ها{" "}
          <strong>هرگز نمی‌توانند مجوز دسترسی (RBAC) یا الزام تأیید صریح (OPS-02) را تغییر دهند</strong>؛
          این محدودیت‌ها در کد اعمال می‌شوند و از این جدول قابل ویرایش نیستند.
        </p>
      </InfoBanner>

      <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between sm:p-5">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white">
              <SlidersIcon className="h-4 w-4" />
            </span>
            مدیریت دستورالعمل‌های رفتاری
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            {activeCount} دستورالعمل فعال از {items.length} مورد. ترتیب اعمال بر اساس اولویت
            صعودی است (عدد کمتر = اولویت بالاتر).
          </p>
        </div>
        <button
          type="button"
          onClick={refresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 self-start rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-60 sm:self-auto"
        >
          {loading ? <Spinner className="h-3.5 w-3.5" /> : <RefreshIcon className="h-3.5 w-3.5" />}
          بازخوانی
        </button>
      </div>

      <form
        onSubmit={handleAdd}
        className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5"
      >
        <h3 className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
          <PlusIcon className="h-4 w-4 text-indigo-600" />
          افزودن دستورالعمل جدید
        </h3>
        <div className="mt-3 grid gap-3 md:grid-cols-12">
          <div className="md:col-span-4">
            <label htmlFor="new-title" className="mb-1.5 block text-xs font-semibold text-slate-700">
              عنوان
            </label>
            <input
              id="new-title"
              value={newTitle}
              onChange={(event) => setNewTitle(event.target.value)}
              disabled={adding}
              placeholder="نمایش مبالغ به تومان"
              maxLength={200}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none transition-colors placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
          </div>
          <div className="md:col-span-6">
            <label htmlFor="new-content" className="mb-1.5 block text-xs font-semibold text-slate-700">
              متن دستورالعمل
            </label>
            <textarea
              id="new-content"
              value={newContent}
              onChange={(event) => setNewContent(event.target.value)}
              disabled={adding}
              rows={2}
              maxLength={4000}
              placeholder="مبالغ را علاوه بر ریال به تومان هم نمایش بده"
              className="w-full resize-y rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm leading-6 outline-none transition-colors placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
          </div>
          <div className="md:col-span-2">
            <label htmlFor="new-priority" className="mb-1.5 block text-xs font-semibold text-slate-700">
              اولویت
            </label>
            <input
              id="new-priority"
              type="number"
              dir="ltr"
              value={newPriority}
              onChange={(event) => setNewPriority(event.target.value)}
              disabled={adding}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-start text-sm outline-none transition-colors focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
            <p className="mt-1 text-[10px] text-slate-400">عدد کمتر = زودتر اعمال می‌شود</p>
          </div>
        </div>
        {addError && (
          <div className="mt-3">
            <ErrorBanner message={addError} onDismiss={() => setAddError(null)} />
          </div>
        )}
        {notice && (
          <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-800">
            {notice}
          </div>
        )}
        <div className="mt-3 flex justify-end">
          <button
            type="submit"
            disabled={adding}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white transition-colors hover:bg-indigo-700 disabled:opacity-60"
          >
            {adding ? <Spinner className="h-3.5 w-3.5" /> : <PlusIcon className="h-3.5 w-3.5" />}
            افزودن دستورالعمل
          </button>
        </div>
      </form>

      {error && <ErrorBanner message={error} onRetry={refresh} />}
      {actionError && <ErrorBanner message={actionError} onDismiss={() => setActionError(null)} />}

      <div className="rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 sm:px-5">
          <h3 className="text-sm font-bold text-slate-900">فهرست دستورالعمل‌ها</h3>
          <p className="text-[11px] text-slate-500">
            حذف دائمی وجود ندارد؛ دستورالعمل را غیرفعال کنید تا اعمال نشود.
          </p>
        </div>

        {loading && items.length === 0 && (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Spinner className="h-5 w-5 text-indigo-600" />
            در حال بارگذاری دستورالعمل‌ها…
          </div>
        )}

        {!loading && !error && items.length === 0 && (
          <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 text-slate-400">
              <ShieldIcon className="h-5 w-5" />
            </span>
            <p className="text-sm font-semibold text-slate-700">
              هنوز دستورالعمل رفتاری ثبت نشده است.
            </p>
            <p className="max-w-md text-xs leading-6 text-slate-500">
              برای نمونه دستورالعمل «مبالغ را علاوه بر ریال به تومان هم نمایش بده» را اضافه کنید و
              سپس در تب گفت‌وگو اثر آن را ببینید.
            </p>
          </div>
        )}

        <ul className="divide-y divide-slate-100">
          {items.map((instruction) => {
            const pending = pendingIds.includes(instruction.id);
            return (
              <li key={instruction.id} className="px-4 py-4 sm:px-5">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[11px] font-bold text-slate-400" dir="ltr">
                        #{instruction.id}
                      </span>
                      <h4 className="text-sm font-bold text-slate-900">{instruction.title}</h4>
                      <Badge tone={instruction.is_active ? "emerald" : "slate"} dot>
                        {instruction.is_active ? "فعال" : "غیرفعال"}
                      </Badge>
                      <Badge tone="slate" className="font-mono">
                        <span dir="ltr">priority {instruction.priority}</span>
                      </Badge>
                    </div>
                    <p className="mt-1.5 whitespace-pre-wrap text-xs leading-6 text-slate-700">
                      {instruction.content}
                    </p>
                    <p className="mt-1.5 text-[10px] text-slate-400">
                      ایجاد: {formatDateTime(instruction.created_at)} • آخرین ویرایش:{" "}
                      {formatDateTime(instruction.updated_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2 sm:flex-col sm:items-end">
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] font-semibold text-slate-600">
                        {instruction.is_active ? "روشن" : "خاموش"}
                      </span>
                      <ToggleSwitch
                        checked={instruction.is_active}
                        onChange={() => void toggleActive(instruction)}
                        disabled={pending}
                        label={`تغییر وضعیت دستورالعمل ${instruction.title}`}
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => openEdit(instruction)}
                      disabled={pending}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50"
                    >
                      <EditIcon className="h-3.5 w-3.5" />
                      ویرایش
                    </button>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      <Modal
        open={editing !== null}
        onClose={closeEdit}
        title="ویرایش دستورالعمل رفتاری"
        subtitle={editing ? `شناسه #${editing.id}` : undefined}
        size="lg"
      >
        <form onSubmit={handleEditSubmit} className="flex flex-col gap-3">
          <div>
            <label htmlFor="edit-title" className="mb-1.5 block text-xs font-semibold text-slate-700">
              عنوان
            </label>
            <input
              id="edit-title"
              value={editTitle}
              onChange={(event) => setEditTitle(event.target.value)}
              disabled={savingEdit}
              maxLength={200}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none transition-colors focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
          </div>
          <div>
            <label htmlFor="edit-content" className="mb-1.5 block text-xs font-semibold text-slate-700">
              متن دستورالعمل
            </label>
            <textarea
              id="edit-content"
              value={editContent}
              onChange={(event) => setEditContent(event.target.value)}
              disabled={savingEdit}
              rows={5}
              maxLength={4000}
              className="w-full resize-y rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm leading-7 outline-none transition-colors focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
          </div>
          <div className="max-w-40">
            <label htmlFor="edit-priority" className="mb-1.5 block text-xs font-semibold text-slate-700">
              اولویت
            </label>
            <input
              id="edit-priority"
              type="number"
              dir="ltr"
              value={editPriority}
              onChange={(event) => setEditPriority(event.target.value)}
              disabled={savingEdit}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-start text-sm outline-none transition-colors focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
          </div>
          {editError && <ErrorBanner message={editError} />}
          <div className="mt-1 flex justify-end gap-2">
            <button
              type="button"
              onClick={closeEdit}
              disabled={savingEdit}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50"
            >
              انصراف
            </button>
            <button
              type="submit"
              disabled={savingEdit}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white transition-colors hover:bg-indigo-700 disabled:opacity-60"
            >
              {savingEdit && <Spinner className="h-3.5 w-3.5" />}
              ذخیره تغییرات
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
