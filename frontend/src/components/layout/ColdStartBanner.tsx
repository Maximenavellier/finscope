"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { subscribeBackendWakeup } from "@/lib/api";

export function ColdStartBanner() {
  const [waking, setWaking] = useState(false);

  useEffect(() => {
    return subscribeBackendWakeup(setWaking);
  }, []);

  if (!waking) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed bottom-20 right-3 z-40 sm:bottom-4 sm:right-4"
    >
      <div className="inline-flex items-center gap-2 rounded-full border border-slate-200/80 bg-white/85 px-3 py-1.5 text-[11px] font-medium text-slate-600 shadow-sm backdrop-blur-md dark:border-slate-700/70 dark:bg-slate-900/85 dark:text-slate-400">
        <Loader2 className="h-3 w-3 animate-spin text-slate-400 dark:text-slate-500" />
        <span>Réveil du serveur…</span>
      </div>
    </div>
  );
}
