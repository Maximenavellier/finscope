"use client";

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import {
  getOpportunityRadar,
  getPortfolio,
  getScreener,
  getWatchlist,
} from "@/lib/api";

const PREFETCH_ROUTES = ["/", "/portfolio", "/projections", "/compare", "/screener"] as const;
const RADAR_SNAPSHOT_KEY = "finscope_radar_snapshot_v1";
const PORTFOLIO_SNAPSHOT_KEY = "finscope_portfolio_snapshot_v1";
const SCREENER_SNAPSHOT_KEY = "finscope_screener_snapshot_v1";

/**
 * Lightweight prefetcher: warms Next.js route chunks immediately and gently warms core
 * API snapshots sequentially after the active page settles, preventing concurrent bursts
 * on 512MB Render free-tier instances.
 */
export function AppPrefetcher() {
  const router = useRouter();
  const startedRef = useRef(false);

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    let cancelled = false;

    const timer = setTimeout(async () => {
      if (cancelled) return;

      // Prefetch Next.js route chunks (zero backend load)
      for (const route of PREFETCH_ROUTES) {
        try {
          router.prefetch(route);
        } catch {
          // ignore
        }
      }

      // Gently warm core snapshots one at a time so Render 512MB RAM / 0.1 vCPU never spikes
      try {
        const portRes = await getPortfolio(false);
        if (cancelled) return;
        if (portRes) {
          window.localStorage.setItem(PORTFOLIO_SNAPSHOT_KEY, JSON.stringify(portRes));
        }
      } catch {
        // ignore background warmup failure
      }

      if (cancelled) return;

      try {
        const radarRes = await getOpportunityRadar(false);
        if (cancelled) return;
        if (radarRes) {
          window.localStorage.setItem(RADAR_SNAPSHOT_KEY, JSON.stringify(radarRes));
        }
      } catch {
        // ignore background warmup failure
      }

      if (cancelled) return;

      try {
        await getWatchlist(false);
      } catch {
        // ignore
      }

      if (cancelled) return;

      try {
        const scrRes = await getScreener({
          sort_by: "score_global",
          sort_dir: "desc",
          page: 1,
          page_size: 50,
        });
        if (!cancelled && scrRes) {
          window.localStorage.setItem(SCREENER_SNAPSHOT_KEY, JSON.stringify(scrRes));
        }
      } catch {
        // ignore
      }
    }, 2500);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [router]);

  return null;
}
