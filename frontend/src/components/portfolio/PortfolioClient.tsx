"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Briefcase, Plus, RefreshCw, Star, TrendingUp } from "lucide-react";
import { useDisplayCurrency } from "@/components/layout/CurrencyProvider";
import { ClosedSalesSection } from "@/components/portfolio/ClosedSalesSection";
import { DcaAssistantCard } from "@/components/portfolio/DcaAssistantCard";
import { DividendsCard } from "@/components/portfolio/DividendsCard";
import { ExportBackupMenu } from "@/components/portfolio/ExportBackupMenu";
import { PortfolioDonutCard } from "@/components/portfolio/PortfolioDonutCard";
import { PortfolioPerformanceCard } from "@/components/portfolio/PortfolioPerformanceCard";
import { PortfolioPeriodicReturnsCard } from "@/components/portfolio/PortfolioPeriodicReturnsCard";
import { PositionModal } from "@/components/portfolio/PositionModal";
import { PositionsTable } from "@/components/portfolio/PositionsTable";
import { ReinforcePositionModal } from "@/components/portfolio/ReinforcePositionModal";
import { SellPositionModal } from "@/components/portfolio/SellPositionModal";
import { WatchlistModal } from "@/components/portfolio/WatchlistModal";
import { WatchlistTab } from "@/components/portfolio/WatchlistTab";
import { WeightedStatsCard } from "@/components/portfolio/WeightedStatsCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  deletePortfolioPosition,
  deletePortfolioSale,
  deleteWatchlistItem,
  getPortfolio,
  getPortfolioPerformance,
  getWatchlist,
  savePortfolioCash,
} from "@/lib/api";
import type {
  PortfolioDashboardResponse,
  PortfolioPerformanceResponse,
  PortfolioPositionItem,
  PortfolioSaleItem,
  WatchlistItemEnriched,
  WatchlistResponse,
} from "@/lib/types";
import { cn } from "@/lib/utils";

export function PortfolioClient() {
  const [portfolio, setPortfolio] = useState<PortfolioDashboardResponse | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"portfolio" | "watchlist">("portfolio");

  const [posModalOpen, setPosModalOpen] = useState(false);
  const [editingPosition, setEditingPosition] = useState<PortfolioPositionItem | null>(null);

  const [sellModalOpen, setSellModalOpen] = useState(false);
  const [sellingPosition, setSellingPosition] = useState<PortfolioPositionItem | null>(null);
  const [reinforceModalOpen, setReinforceModalOpen] = useState(false);
  const [reinforcingPosition, setReinforcingPosition] = useState<PortfolioPositionItem | null>(null);
  const [perfRefreshKey, setPerfRefreshKey] = useState(0);
  const [perfForceSeq, setPerfForceSeq] = useState(0);
  const handledMaxForceSeqRef = useRef(0);
  const [exportNotice, setExportNotice] = useState<{ msg: string; isError: boolean } | null>(null);
  const { displayCurrency, syncEurUsdRate } = useDisplayCurrency();
  const [periodicMode, setPeriodicMode] = useState<"real" | "backtest">("real");
  const [targetAnnualPct, setTargetAnnualPct] = useState<number>(() => {
    if (typeof window !== "undefined") {
      const saved = Number(window.localStorage.getItem("finscope_target_annual_pct"));
      if (Number.isFinite(saved) && saved > 0) return saved;
    }
    return 8;
  });
  const [maxPerf, setMaxPerf] = useState<PortfolioPerformanceResponse | null>(null);
  const [maxPerfLoading, setMaxPerfLoading] = useState(false);

  const [wlModalOpen, setWlModalOpen] = useState(false);
  const [editingWatchlist, setEditingWatchlist] = useState<WatchlistItemEnriched | null>(null);

  const SNAPSHOT_KEY = "finscope_portfolio_snapshot_v1";
  const hasPortfolioRef = useRef(false);

  const loadData = useCallback(
    async (forceRefresh = false, background = false, notifyPerf = false) => {
      if (forceRefresh) {
        setRefreshing(true);
      } else if (!background && !hasPortfolioRef.current) {
        setLoading(true);
      }
      setLoadError(null);
      try {
        const portfolioPromise = getPortfolio(forceRefresh).then((pRes) => {
          hasPortfolioRef.current = true;
          setPortfolio(pRes);
          if (pRes?.eurusd_rate) {
            syncEurUsdRate(pRes.eurusd_rate);
          }
          setLoading(false);
          if (forceRefresh) {
            setPerfForceSeq((s) => s + 1);
            setPerfRefreshKey((k) => k + 1);
          } else if (notifyPerf) {
            setPerfRefreshKey((k) => k + 1);
          }
          if (typeof window !== "undefined") {
            try {
              window.localStorage.setItem(SNAPSHOT_KEY, JSON.stringify(pRes));
            } catch {
              // ignore storage errors
            }
          }
          return pRes;
        });
        const watchlistPromise = getWatchlist(forceRefresh)
          .then((wRes) => {
            setWatchlist(wRes);
          })
          .catch(() => {
            // watchlist fetch failure should not block portfolio view
          });
        await Promise.all([portfolioPromise, watchlistPromise]);
      } catch (err) {
        setLoadError(
          err instanceof Error
            ? err.message
            : "Impossible de charger le portefeuille."
        );
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [syncEurUsdRate]
  );

  useEffect(() => {
    let hasSnapshot = false;
    if (typeof window !== "undefined") {
      try {
        const rawSnap = window.localStorage.getItem(SNAPSHOT_KEY);
        if (rawSnap) {
          const parsed = JSON.parse(rawSnap) as PortfolioDashboardResponse;
          if (parsed && Array.isArray(parsed.positions) && parsed.stats) {
            hasPortfolioRef.current = true;
            setPortfolio(parsed);
            setLoading(false);
            hasSnapshot = true;
          }
        }
      } catch {
        // ignore corrupted snapshot
      }
    }
    loadData(false, hasSnapshot, false);
  }, [loadData]);

  const positionsCount = portfolio?.positions.length ?? 0;

  useEffect(() => {
    if (positionsCount <= 0) {
      setMaxPerf(null);
      return;
    }
    const shouldForce = perfForceSeq > handledMaxForceSeqRef.current;
    if (shouldForce) {
      handledMaxForceSeqRef.current = perfForceSeq;
    }
    let cancelled = false;
    setMaxPerfLoading(true);
    getPortfolioPerformance("MAX", "^GSPC", displayCurrency, periodicMode, shouldForce)
      .then((res) => {
        if (!cancelled) setMaxPerf(res);
      })
      .catch(() => {
        if (!cancelled) setMaxPerf(null);
      })
      .finally(() => {
        if (!cancelled) setMaxPerfLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [positionsCount, displayCurrency, periodicMode, perfRefreshKey, perfForceSeq]);

  const handleTargetChange = (nextVal: number) => {
    setTargetAnnualPct(nextVal);
    if (typeof window !== "undefined") {
      window.localStorage.setItem("finscope_target_annual_pct", String(nextVal));
    }
  };

  const showActionError = (err: unknown, fallback: string) => {
    setExportNotice({
      msg: err instanceof Error ? err.message : fallback,
      isError: true,
    });
    setTimeout(() => setExportNotice(null), 5000);
  };

  const handleDeletePosition = async (pos: PortfolioPositionItem) => {
    try {
      await deletePortfolioPosition(pos.id);
      await loadData(false, true, true);
    } catch (err) {
      showActionError(err, `Impossible de supprimer ${pos.ticker}.`);
    }
  };

  const handleDeleteSale = async (sale: PortfolioSaleItem) => {
    try {
      await deletePortfolioSale(sale.id);
      await loadData(false, true, true);
    } catch (err) {
      showActionError(err, `Impossible de supprimer la vente ${sale.ticker}.`);
    }
  };

  const handleDeleteWatchlist = async (item: WatchlistItemEnriched) => {
    try {
      await deleteWatchlistItem(item.id);
      await loadData(false, true, false);
    } catch (err) {
      showActionError(err, `Impossible de retirer ${item.ticker} de la watchlist.`);
    }
  };

  if (loading && !portfolio) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-14 w-full" />
        <div className="grid gap-6 lg:grid-cols-[1fr_1.4fr]">
          <Skeleton className="h-80 w-full" />
          <Skeleton className="h-80 w-full" />
        </div>
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const alertsCount = watchlist?.alerts_count || 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Mon Espace Personnel
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Synchronisé multi-appareils · Taux EUR/USD :{" "}
            {portfolio ? portfolio.eurusd_rate.toFixed(4) : "—"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/projections"
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            <TrendingUp className="h-3.5 w-3.5 text-emerald-600" />
            <span>Projections PEA</span>
          </Link>
          <ExportBackupMenu
            onRestored={() => loadData(false, true, true)}
            onNotice={(msg, isError = false) => {
              setExportNotice({ msg, isError });
              setTimeout(() => setExportNotice(null), 5000);
            }}
          />
          <Button
            variant="outline"
            size="sm"
            disabled={refreshing}
            onClick={() => loadData(true, false, true)}
          >
            <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
            <span>{refreshing ? "Actualisation..." : "Rafraîchir"}</span>
          </Button>
          <Button
            size="sm"
            onClick={() => {
              setEditingPosition(null);
              setPosModalOpen(true);
            }}
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Ajouter une position</span>
          </Button>
        </div>
      </div>

      {loadError && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-300">
          <span>{loadError}</span>
          <Button size="sm" variant="outline" onClick={() => loadData(true, false, true)}>
            Réessayer
          </Button>
        </div>
      )}

      {exportNotice && (
        <div
          className={cn(
            "rounded-2xl border px-4 py-2.5 text-xs font-medium",
            exportNotice.isError
              ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-300"
              : "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200"
          )}
        >
          {exportNotice.msg}
        </div>
      )}

      {/* Tabs */}
      <div className="flex items-center gap-2 border-b border-slate-200 pb-2 dark:border-slate-800">
        <button
          type="button"
          onClick={() => setActiveTab("portfolio")}
          className={cn(
            "inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors cursor-pointer",
            activeTab === "portfolio"
              ? "bg-blue-600 text-white shadow-xs"
              : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
          )}
        >
          <Briefcase className="h-4 w-4" />
          <span>Mon Portefeuille ({portfolio?.positions.length ?? 0})</span>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("watchlist")}
          className={cn(
            "inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors cursor-pointer",
            activeTab === "watchlist"
              ? "bg-blue-600 text-white shadow-xs"
              : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
          )}
        >
          <Star className="h-4 w-4" />
          <span>Watchlist ({watchlist?.items.length ?? 0})</span>
          {alertsCount > 0 && (
            <Badge variant="emerald" className="ml-0.5">
              {alertsCount}
            </Badge>
          )}
        </button>
      </div>

      {activeTab === "portfolio" && portfolio && (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-[1fr_1.45fr]">
            <PortfolioDonutCard donuts={portfolio.donuts} />
            <WeightedStatsCard
              stats={portfolio.stats}
              annualizedReturnPct={maxPerf?.portfolio_cagr_pct}
              elapsedYears={maxPerf?.elapsed_years}
              targetAnnualReturnPct={targetAnnualPct}
              loadingReturn={maxPerfLoading}
              onSaveCash={async (cashEur) => {
                await savePortfolioCash(cashEur);
                await loadData(false);
              }}
            />
          </div>

          <PortfolioPerformanceCard
            positionsCount={portfolio.positions.length}
            refreshSignal={perfRefreshKey}
            forceRefreshSeq={perfForceSeq}
          />

          <PortfolioPeriodicReturnsCard
            data={maxPerf}
            loading={maxPerfLoading}
            calcMode={periodicMode}
            onCalcModeChange={setPeriodicMode}
            targetAnnualPct={targetAnnualPct}
            onTargetAnnualPctChange={handleTargetChange}
          />

          <PositionsTable
            positions={portfolio.positions}
            onReinforce={(pos) => {
              setReinforcingPosition(pos);
              setReinforceModalOpen(true);
            }}
            onEdit={(pos) => {
              setEditingPosition(pos);
              setPosModalOpen(true);
            }}
            onSell={(pos) => {
              setSellingPosition(pos);
              setSellModalOpen(true);
            }}
            onDelete={handleDeletePosition}
          />

          <DividendsCard dividends={portfolio.dividends} />

          <ClosedSalesSection
            sales={portfolio.sales || []}
            totalRealizedPnlEur={portfolio.total_realized_pnl_eur || 0}
            onDeleteSale={handleDeleteSale}
          />

          <DcaAssistantCard refreshSignal={perfRefreshKey} />
        </div>
      )}

      {activeTab === "watchlist" && (
        <WatchlistTab
          watchlist={watchlist}
          onAdd={() => {
            setEditingWatchlist(null);
            setWlModalOpen(true);
          }}
          onEdit={(item) => {
            setEditingWatchlist(item);
            setWlModalOpen(true);
          }}
          onDelete={handleDeleteWatchlist}
        />
      )}

      <PositionModal
        open={posModalOpen}
        onOpenChange={setPosModalOpen}
        initialPosition={editingPosition}
        onSaved={() => loadData(false, true, true)}
      />

      <SellPositionModal
        open={sellModalOpen}
        onOpenChange={setSellModalOpen}
        position={sellingPosition}
        onSold={() => loadData(false, true, true)}
      />

      <ReinforcePositionModal
        open={reinforceModalOpen}
        onOpenChange={setReinforceModalOpen}
        position={reinforcingPosition}
        onReinforced={() => loadData(false, true, true)}
      />

      <WatchlistModal
        open={wlModalOpen}
        onOpenChange={setWlModalOpen}
        initialItem={editingWatchlist}
        onSaved={() => loadData(false, true, false)}
      />
    </div>
  );
}
