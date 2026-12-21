"use client";

import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { ChatTab } from "@/components/chat/chat-tab";
import {
  ActivityIcon,
  BrandIcon,
  ChatIcon,
  LogoutIcon,
  ReceiptIcon,
  SlidersIcon,
  UserIcon,
} from "@/components/icons";
import { InstructionsTab } from "@/components/instructions/instructions-tab";
import { ProformasTab } from "@/components/proformas/proformas-tab";
import { TracesTab } from "@/components/traces/traces-tab";
import { RoleBadge } from "@/components/ui/badge";
import { api, getApiBaseUrl } from "@/lib/api";

type TabKey = "chat" | "proformas" | "instructions" | "traces";

const TABS: { key: TabKey; label: string; icon: typeof ChatIcon }[] = [
  { key: "chat", label: "گفت‌وگو با دستیار", icon: ChatIcon },
  { key: "proformas", label: "پیش‌فاکتورها", icon: ReceiptIcon },
  { key: "instructions", label: "دستورالعمل‌های رفتاری", icon: SlidersIcon },
  { key: "traces", label: "ارزیابی و لاگ عملکرد", icon: ActivityIcon },
];

export function Dashboard() {
  const { user, logout } = useAuth();
  const [activeTab, setActiveTab] = useState<TabKey>("chat");
  const [visitedTabs, setVisitedTabs] = useState<TabKey[]>(["chat"]);
  const [instructionTitles, setInstructionTitles] = useState<Record<number, string>>({});
  const [instructionsVersion, setInstructionsVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    api
      .listInstructions(true)
      .then((response) => {
        if (cancelled) return;
        const titles: Record<number, string> = {};
        for (const item of response.items) {
          titles[item.id] = item.title;
        }
        setInstructionTitles(titles);
      })
      .catch(() => {
        // Non-critical: trace inspector falls back to showing instruction IDs only.
      });
    return () => {
      cancelled = true;
    };
  }, [instructionsVersion]);

  function selectTab(tab: TabKey) {
    setActiveTab(tab);
    setVisitedTabs((previous) => (previous.includes(tab) ? previous : [...previous, tab]));
  }

  if (!user) return null;

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900 text-white shadow-sm">
        <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-500 text-white">
              <BrandIcon className="h-5 w-5" />
            </span>
            <div>
              <p className="text-sm font-black leading-5">دستیار فروش هوشمند</p>
              <p className="text-[11px] text-slate-400">راهکار ابری — هوش تجاری فروش سازمانی</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-2 rounded-xl bg-slate-800/80 px-3 py-1.5 ring-1 ring-inset ring-slate-700">
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-indigo-500 text-white">
                <UserIcon className="h-4 w-4" />
              </span>
              <div className="leading-tight">
                <p className="text-xs font-bold">{user.full_name}</p>
                <p className="font-mono text-[10px] text-slate-400" dir="ltr">
                  {user.username}
                </p>
              </div>
              <span className="mx-1 h-6 w-px bg-slate-700" />
              <RoleBadge role={user.role} />
              <span className="rounded-full bg-slate-700 px-2 py-0.5 text-[11px] font-semibold text-slate-100">
                شعبه {user.branch}
              </span>
            </div>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-800 px-3 py-2 text-xs font-bold text-slate-100 ring-1 ring-inset ring-slate-700 transition-colors hover:bg-red-600 hover:ring-red-500"
            >
              <LogoutIcon className="h-4 w-4" />
              خروج / تغییر کاربر
            </button>
          </div>
        </div>
      </header>

      <nav
        aria-label="بخش‌های داشبورد"
        className="border-b border-slate-200 bg-white"
        role="tablist"
      >
        <div className="mx-auto flex w-full max-w-[1440px] gap-1 overflow-x-auto px-4">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                role="tab"
                id={`tab-${tab.key}`}
                aria-selected={active}
                aria-controls={`panel-${tab.key}`}
                onClick={() => selectTab(tab.key)}
                className={`relative flex shrink-0 items-center gap-2 px-4 py-3 text-sm font-bold transition-colors ${
                  active ? "text-indigo-700" : "text-slate-500 hover:text-slate-800"
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
                {active && (
                  <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-indigo-600" />
                )}
              </button>
            );
          })}
        </div>
      </nav>

      <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5">
        <div
          id="panel-chat"
          role="tabpanel"
          aria-labelledby="tab-chat"
          className={activeTab === "chat" ? "" : "hidden"}
        >
          <ChatTab instructionTitles={instructionTitles} />
        </div>

        {visitedTabs.includes("proformas") && (
          <div
            id="panel-proformas"
            role="tabpanel"
            aria-labelledby="tab-proformas"
            className={activeTab === "proformas" ? "" : "hidden"}
          >
            <ProformasTab isActive={activeTab === "proformas"} />
          </div>
        )}

        {visitedTabs.includes("instructions") && (
          <div
            id="panel-instructions"
            role="tabpanel"
            aria-labelledby="tab-instructions"
            className={activeTab === "instructions" ? "" : "hidden"}
          >
            <InstructionsTab
              onInstructionsChanged={() =>
                setInstructionsVersion((version) => version + 1)
              }
            />
          </div>
        )}

        {visitedTabs.includes("traces") && (
          <div
            id="panel-traces"
            role="tabpanel"
            aria-labelledby="tab-traces"
            className={activeTab === "traces" ? "" : "hidden"}
          >
            <TracesTab
              instructionTitles={instructionTitles}
              isActive={activeTab === "traces"}
            />
          </div>
        )}
      </main>

      <footer className="border-t border-slate-200 bg-white px-4 py-2.5 text-center text-[10px] text-slate-400">
        دستیار هوش تجاری فروش سازمانی — اتصال به API:{" "}
        <span className="font-mono" dir="ltr">
          {getApiBaseUrl()}
        </span>
      </footer>
    </div>
  );
}
