"use client";

import { useEffect } from "react";
import Link from "next/link";
import { ArrowDown, ArrowUp, ArrowUpDown, Briefcase } from "lucide-react";
import { useDisplayCurrency } from "@/components/layout/CurrencyProvider";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { prefetchStockOverview } from "@/lib/api";
import { formatMultiple, formatPercent, isValidNumber } from "@/lib/formatters";
import type { ScreenerItem } from "@/lib/types";
import { cn } from "@/lib/utils";

interface ScreenerTableProps {
  items: ScreenerItem[];
  sortBy: string;
  sortDir: "asc" | "desc";
  onSort: (col: string) => void;
}

function ScoreBadge({ val }: { val?: number | null }) {
  if (!isValidNumber(val)) return <span className="text-slate-400">—</span>;
  const variant = val >= 70 ? "emerald" : val >= 45 ? "amber" : "coral";
  return <Badge variant={variant}>{Math.round(val)}</Badge>;
}

function SortHeader({
  col,
  label,
  align = "right",
  sortBy,
  sortDir,
  onSort,
}: {
  col: string;
  label: string;
  align?: "left" | "right";
  sortBy: string;
  sortDir: "asc" | "desc";
  onSort: (col: string) => void;
}) {
  const active = sortBy === col;
  return (
    <th className={cn("px-3 py-3 font-semibold", align === "left" ? "text-left" : "text-right")}>
      <button
        type="button"
        onClick={() => onSort(col)}
        className={cn(
          "inline-flex items-center gap-1 hover:text-blue-600 dark:hover:text-blue-400 cursor-pointer",
          active && "text-blue-600 dark:text-blue-400"
        )}
      >
        <span>{label}</span>
        {active ? (
          sortDir === "asc" ? (
            <ArrowUp className="h-3 w-3" />
          ) : (
            <ArrowDown className="h-3 w-3" />
          )
        ) : (
          <ArrowUpDown className="h-3 w-3 opacity-40" />
        )}
      </button>
    </th>
  );
}

export function ScreenerTable({ items, sortBy, sortDir, onSort }: ScreenerTableProps) {
  const { formatDisplayPrice, ensureFxRate } = useDisplayCurrency();

  useEffect(() => {
    for (const item of items) {
      ensureFxRate(item.currency);
    }
  }, [items, ensureFxRate]);

  return (
    <Card>
      <CardContent className="p-0">
        {items.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500 dark:text-slate-400">
            Aucun titre ne correspond à vos filtres actuels. Essayez d&apos;élargir les seuils ou d&apos;enrichir l&apos;univers ci-dessus.
          </div>
        ) : (
          <>
            {/* Mobile Sort Bar */}
            <div className="flex items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/80 px-4 py-2.5 text-xs dark:border-slate-800 dark:bg-slate-950/40 md:hidden">
              <label htmlFor="screener-mobile-sort" className="font-semibold text-slate-500 dark:text-slate-400">
                Trier par
              </label>
              <div className="flex items-center gap-1.5">
                <select
                  id="screener-mobile-sort"
                  value={sortBy}
                  onChange={(e) => onSort(e.target.value)}
                  className="h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                >
                  <option value="score_global">Note Globale</option>
                  <option value="score_valuation">Valorisation</option>
                  <option value="score_growth">Croissance</option>
                  <option value="score_quality">Qualité</option>
                  <option value="score_health">Santé</option>
                  <option value="pe">PER</option>
                  <option value="forward_pe">PER prév.</option>
                  <option value="rev_growth_1y">CA 1A</option>
                  <option value="net_margin">Marge nette</option>
                  <option value="net_debt_ebitda">Dette / EBITDA</option>
                  <option value="ticker">Ticker (A-Z)</option>
                </select>
                <button
                  type="button"
                  onClick={() => onSort(sortBy)}
                  title="Inverser l'ordre de tri"
                  className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
                >
                  {sortDir === "asc" ? <ArrowUp className="h-3.5 w-3.5" /> : <ArrowDown className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>

            {/* Mobile Cards View */}
            <div className="divide-y divide-slate-100 dark:divide-slate-800/80 md:hidden">
              {items.map((item) => (
                <Link
                  key={item.ticker}
                  href={`/stock/${encodeURIComponent(item.ticker)}`}
                  onMouseEnter={() => prefetchStockOverview(item.ticker)}
                  className="block p-4 transition-colors hover:bg-slate-50/70 dark:hover:bg-slate-800/40"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-sm font-bold text-slate-900 dark:text-white">
                          {item.ticker}
                        </span>
                        {item.pea_eligible && <Badge variant="emerald">PEA</Badge>}
                        {item.asset_type === "ETF" && <Badge variant="secondary">ETF</Badge>}
                        <Badge variant="outline">{item.region}</Badge>
                        {item.in_portfolio && (
                          <Badge
                            variant="default"
                            className="inline-flex items-center gap-1 border-indigo-200 bg-indigo-50/90 px-1.5 py-0 text-[10px] font-semibold text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300"
                            title="Dans votre portefeuille"
                          >
                            <Briefcase className="h-2.5 w-2.5" />
                            <span>Portefeuille</span>
                          </Badge>
                        )}
                        {item.cycle_peak_warning && (
                          <Badge
                            variant="amber"
                            className="border-amber-300 bg-amber-100/90 px-1.5 py-0 text-[10px] font-semibold text-amber-800 dark:border-amber-700 dark:bg-amber-950/80 dark:text-amber-200"
                            title={
                              item.cycle_peak_reason ||
                              "Marge nette actuelle supérieure à 2x sa médiane 5 ans et d'au moins +10 pts."
                            }
                          >
                            ⚠️ Haut de cycle / Marges atypiques
                          </Badge>
                        )}
                      </div>
                      <p className="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400">
                        {item.name}
                        {item.sector ? ` · ${item.sector}` : ""}
                      </p>
                    </div>
                    <div className="shrink-0 text-right tabular-nums">
                      <div className="whitespace-nowrap text-sm font-semibold text-slate-900 dark:text-slate-100">
                        {item.price != null ? formatDisplayPrice(item.price, item.currency) : "Analyser →"}
                      </div>
                      <div className="mt-1 flex justify-end">
                        <ScoreBadge val={item.score_global} />
                      </div>
                    </div>
                  </div>

                  <div className="mt-3 grid grid-cols-4 gap-2 rounded-xl bg-slate-50/80 p-2 text-center text-[11px] tabular-nums dark:bg-slate-800/50">
                    <div>
                      <p className="text-[10px] text-slate-500 dark:text-slate-400">Valo</p>
                      <div className="mt-0.5"><ScoreBadge val={item.score_valuation} /></div>
                    </div>
                    <div>
                      <p className="text-[10px] text-slate-500 dark:text-slate-400">Croiss.</p>
                      <div className="mt-0.5"><ScoreBadge val={item.score_growth} /></div>
                    </div>
                    <div>
                      <p className="text-[10px] text-slate-500 dark:text-slate-400">Qualité</p>
                      <div className="mt-0.5"><ScoreBadge val={item.score_quality} /></div>
                    </div>
                    <div>
                      <p className="text-[10px] text-slate-500 dark:text-slate-400">Santé</p>
                      <div className="mt-0.5"><ScoreBadge val={item.score_health} /></div>
                    </div>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] tabular-nums text-slate-600 dark:text-slate-300">
                    <span>PER : <strong>{formatMultiple(item.pe)}</strong></span>
                    <span>
                      CA 1A :{" "}
                      <strong
                        className={cn(
                          isValidNumber(item.rev_growth_1y) &&
                            (item.rev_growth_1y >= 0
                              ? "text-emerald-600 dark:text-emerald-400"
                              : "text-rose-600 dark:text-rose-400")
                        )}
                      >
                        {formatPercent(item.rev_growth_1y, { isDecimal: true, signed: true })}
                      </strong>
                    </span>
                    <span>Marge : <strong>{formatPercent(item.net_margin, { isDecimal: true })}</strong></span>
                  </div>
                </Link>
              ))}
            </div>

            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[960px] border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/80 text-slate-500 dark:border-slate-800 dark:bg-slate-950/40 dark:text-slate-400">
                  <SortHeader col="ticker" label="Titre" align="left" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <th className="px-3 py-3 text-right font-semibold">Prix</th>
                  <SortHeader col="score_global" label="Globale" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="score_valuation" label="Valo" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="score_growth" label="Croiss." sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="score_quality" label="Qualité" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="score_health" label="Santé" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="pe" label="PER" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="forward_pe" label="PER prév." sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="rev_growth_1y" label="CA 1A" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="net_margin" label="Marge nette" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                  <SortHeader col="net_debt_ebitda" label="Dette/EBITDA" sortBy={sortBy} sortDir={sortDir} onSort={onSort} />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
                {items.map((item) => (
                  <tr key={item.ticker} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <Link
                        href={`/stock/${encodeURIComponent(item.ticker)}`}
                        onMouseEnter={() => prefetchStockOverview(item.ticker)}
                        className="group flex flex-col"
                      >
                        <div className="flex items-center gap-1.5">
                          <span className="font-bold text-slate-900 group-hover:text-blue-600 dark:text-white dark:group-hover:text-blue-400">
                            {item.ticker}
                          </span>
                          {item.pea_eligible && <Badge variant="emerald">PEA</Badge>}
                          {item.asset_type === "ETF" && <Badge variant="secondary">ETF</Badge>}
                          <Badge variant="outline">{item.region}</Badge>
                          {item.in_portfolio && (
                            <Badge
                              variant="default"
                              className="inline-flex items-center gap-1 border-indigo-200 bg-indigo-50/90 px-1.5 py-0 text-[10px] font-semibold text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300"
                              title="Dans votre portefeuille"
                            >
                              <Briefcase className="h-2.5 w-2.5" />
                              <span>Portefeuille</span>
                            </Badge>
                          )}
                        </div>
                        <span className="max-w-[210px] truncate text-[11px] text-slate-500 dark:text-slate-400">
                          {item.name}
                          {item.sector ? ` · ${item.sector}` : ""}
                        </span>
                        {item.cycle_peak_warning && (
                          <div className="mt-1">
                            <Badge
                              variant="amber"
                              className="border-amber-300 bg-amber-100/90 px-1.5 py-0 text-[10px] font-semibold text-amber-800 dark:border-amber-700 dark:bg-amber-950/80 dark:text-amber-200"
                              title={
                                item.cycle_peak_reason ||
                                "Marge nette actuelle atypique vs moyenne 5 ans ou perte récente."
                              }
                            >
                              ⚠️ Haut de cycle / Marges atypiques
                            </Badge>
                          </div>
                        )}
                      </Link>
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 text-right font-medium tabular-nums text-slate-900 dark:text-slate-100">
                      {item.price != null ? (
                        formatDisplayPrice(item.price, item.currency)
                      ) : (
                        <Link
                          href={`/stock/${encodeURIComponent(item.ticker)}`}
                          className="text-[11px] font-medium text-blue-600 hover:underline dark:text-blue-400"
                        >
                          Analyser →
                        </Link>
                      )}
                    </td>

                    <td className="px-3 py-3 text-right tabular-nums">
                      <ScoreBadge val={item.score_global} />
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      <ScoreBadge val={item.score_valuation} />
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      <ScoreBadge val={item.score_growth} />
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      <ScoreBadge val={item.score_quality} />
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      <ScoreBadge val={item.score_health} />
                    </td>

                    <td className="px-3 py-3 text-right tabular-nums text-slate-700 dark:text-slate-200">
                      {formatMultiple(item.pe)}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums text-slate-700 dark:text-slate-200">
                      {formatMultiple(item.forward_pe)}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      <span
                        className={cn(
                          isValidNumber(item.rev_growth_1y) &&
                            (item.rev_growth_1y >= 0
                              ? "text-emerald-600 dark:text-emerald-400"
                              : "text-rose-600 dark:text-rose-400")
                        )}
                      >
                        {formatPercent(item.rev_growth_1y, { isDecimal: true, signed: true })}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums text-slate-700 dark:text-slate-200">
                      {formatPercent(item.net_margin, { isDecimal: true })}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums text-slate-700 dark:text-slate-200">
                      {formatMultiple(item.net_debt_ebitda)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
