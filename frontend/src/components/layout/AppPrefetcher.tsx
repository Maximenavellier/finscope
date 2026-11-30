"use client";

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { useDisplayCurrency } from "@/components/layout/CurrencyProvider";
import {
  getOpportunityRadar,
  getPortfolio,
  getPortfolioPerformance,
  getProjectionDefaults,
  getScreener,
  getWatchlist,
  prefetchStockOverview,
} from "@/lib/api";

const PREFETCH_ROUTES = ["/", "/portfolio", "/projections", "/compare", "/screener"] as const;
const RADAR_SNAPSHOT_KEY = "finscope_radar_snapshot_v1";
const PORTFOLIO_SNAPSHOT_KEY = "finscope_portfolio_snapshot_v1";
const SCREENER_SNAPSHOT_KEY = "finscope_screener_snapshot_v1";

/**
 * Silent hybrid prefetcher: warms Next.js route bundles and core API caches in parallel
 * on app launch, then pre-warms Portfolio & Watchlist stock overviews in small batches
 * (2 at a time) so Render 512MB RAM and free API quotas stay safe.
 */
export function AppPrefetcher() {
  const router = useRouter();
  const { displayCurrency } = useDisplayCurrency();
  const startedRef = useRef(false);

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    let cancelled = false;

    const timer = setTimeout(async () => {
      if (cancelled) return;

      // Prefetch Next.js route chunks
      for (const route of PREFETCH_ROUTES) {
        try {
          router.prefetch(route);
        } catch {
          // ignore
        }
      }

      // Wave 1a: warm portfolio first so shared tickers populate backend cache before radar/watchlist
      const [portRes] = await Promise.allSettled([getPortfolio(false)]);
      if (cancelled) return;

      // Wave 1b: remaining core pages (now benefiting from warm ticker cache)
      const [radarRes, wlRes, scrRes] = await Promise.allSettled([
        getOpportunityRadar(false),
        getWatchlist(false),
        getScreener({ sort_by: "score_global", sort_dir: "desc", page: 1, page_size: 50 }),
      ]);

      if (cancelled) return;

      try {
        if (radarRes.status === "fulfilled" && radarRes.value) {
          window.localStorage.setItem(RADAR_SNAPSHOT_KEY, JSON.stringify(radarRes.value));
        }
        if (portRes.status === "fulfilled" && portRes.value) {
          window.localStorage.setItem(PORTFOLIO_SNAPSHOT_KEY, JSON.stringify(portRes.value));
        }
        if (scrRes.status === "fulfilled" && scrRes.value) {
          window.localStorage.setItem(SCREENER_SNAPSHOT_KEY, JSON.stringify(scrRes.value));
        }
      } catch {
        // ignore storage quota errors
      }

      // Wave 2: secondary charts (1Y + MAX) & defaults in parallel
      const hasPositions =
        portRes.status === "fulfilled" && (portRes.value?.positions?.length ?? 0) > 0;
      await Promise.allSettled([
        hasPositions
          ? getPortfolioPerformance("1Y", "^GSPC", displayCurrency, "real", false)
          : Promise.resolve(null),
        hasPositions
          ? getPortfolioPerformance("MAX", "^GSPC", displayCurrency, "real", false)
          : Promise.resolve(null),
        getProjectionDefaults(false),
      ]);

      if (cancelled) return;

      // Wave 3: warm stock overviews for held/watched tickers (2 concurrent max, capped at 10)
      const tickers = new Set<string>();
      if (portRes.status === "fulfilled") {
        for (const p of portRes.value.positions || []) {
          tickers.add(p.ticker);
        }
      }
      if (wlRes.status === "fulfilled") {
        for (const w of wlRes.value.items || []) {
          tickers.add(w.ticker);
        }
      }
      const list = Array.from(tickers).slice(0, 10);
      for (let i = 0; i < list.length; i += 2) {
        if (cancelled) return;
        const batch = list.slice(i, i + 2);
        await Promise.allSettled(
          batch.map((sym) => {
            try {
              router.prefetch(`/stock/${encodeURIComponent(sym)}`);
            } catch {
              // ignore
            }
            return prefetchStockOverview(sym);
          })
        );
      }
    }, 1200);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [router, displayCurrency]);

  return null;
}
