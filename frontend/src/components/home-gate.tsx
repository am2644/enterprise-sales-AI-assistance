"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "@/components/auth-provider";
import { Dashboard } from "@/components/dashboard";
import { FullScreenLoader } from "@/components/ui/spinner";

export function HomeGate() {
  const router = useRouter();
  const { status, user } = useAuth();

  useEffect(() => {
    if (status === "unauthenticated") {
      router.replace("/login");
    }
  }, [status, router]);

  if (status === "authenticated" && user) {
    return <Dashboard />;
  }

  return (
    <FullScreenLoader
      label={
        status === "loading"
          ? "در حال بررسی نشست کاربر…"
          : "در حال انتقال به صفحه ورود…"
      }
    />
  );
}
