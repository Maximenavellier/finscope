"use client";

import { AlertTriangle } from "lucide-react";

import { useDisplayCurrency } from "@/components/layout/CurrencyProvider";
import { InfoTooltip } from "@/components/stock/InfoTooltip";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { formatPercent, getToneClasses, isValidNumber } from "@/lib/formatters";
import type { ScorePillar, ScoresBundle } from "@/lib/types";
import { cn } from "@/lib/utils";

const PILLAR_TOOLTIPS: Record<string, { text: string; example: string }> = {
  "Note Globale": {
    text: "Moyenne pondérée sur 100 : Qualité & Rentabilité (30 %), Valorisation (25 %), Croissance (25 %) et Santé Financière (20 %).",
    example:
      "Exemple : Une entreprise qui obtient 80 en Qualité, 70 en Valo, 75 en Croissance et 85 en Santé décroche 77/100. En gros, c'est la note globale sur 100 pour juger le dossier d'un coup d'œil.",
  },
  "Valorisation": {
    text: "Évalue le prix payé par rapport aux bénéfices futurs (PER prévisionnel 35 %, PEG 30 %), à l'historique 3-5 ans (20 %) et au secteur (15 %).",
    example:
      "Exemple : Si la pizzeria vaut 18x ses bénéfices prévus alors que le secteur se paie 24x (et PEG à 1,0), la note dépasse 80/100. En gros, est-ce que tu paies l'action au prix fort ou en promo ?",
  },
  "Croissance": {
    text: "Mesure la dynamique future et passée (BPA prévisionnel 35 %, CA 25 %, BPA historique 20 %, FCF 10 %, dynamique 10 %) comparée à la médiane du secteur.",
    example:
      "Exemple : Une entreprise qui progresse de +11 %/an alors que son secteur fait +6 %/an obtient une très bonne note. En gros, est-ce que le business grossit plus vite que ses concurrents ?",
  },
  "Qualité & Rentabilité": {
    text: "Compare les marges (brute, opérationnelle, nette), le ROE/ROIC et la conversion en cash (FCF) aux médianes du secteur.",
    example:
      "Exemple : Une entreprise avec 12 % de marge nette face à une médiane sectorielle de 8 % décroche plus de 90/100. En gros, est-ce une machine à cash plus efficace que ses pairs ?",
  },
  "Santé Financière": {
    text: "Analyse la solidité du bilan via la Dette nette / EBITDA (45 %), la Dette / Fonds propres (30 %) et la liquidité court terme (25 %).",
    example:
      "Exemple : Une entreprise avec plus de cash en banque que de dettes (Dette nette/EBITDA négative) approche les 100/100. En gros, peut-elle encaisser une crise sans risquer la faillite ?",
  },
  "Solidité": {
    text: "Sous-score défensif combinant Qualité & Rentabilité (60 %) et Santé Financière (40 %).",
    example:
      "Exemple : Mesure la qualité intrinsèque du business et la robustesse du bilan, indépendamment du prix de l'action ou du cycle court terme.",
  },
  "Potentiel": {
    text: "Sous-score prospectif combinant Valorisation (50 %) et Croissance (50 %). Plafonné à 45/100 si le CA ou le BPA prévu (+1A) est en baisse.",
    example:
      "Exemple : Mesure l'attractivité du point d'entrée et le moteur de croissance futur pour les 12 à 36 prochains mois.",
  },
  "Note Globale ETF": {
    text: "Moyenne pondérée sur 100 : frais courants TER (30 %), performance annualisée (30 %), encours AUM (20 %) et risque/drawdown (20 %).",
    example:
      "Exemple : Un ETF MSCI World à 0,20 % de frais, 5 Md€ d'encours et +10 %/an sur 5 ans dépasse 80/100. En gros, c'est un indicateur rapide pour choisir un ETF solide et peu cher.",
  },
  "Frais (TER)": {
    text: "Frais annuels de gestion prélevés automatiquement sur l'encours de l'ETF.",
    example:
      "Exemple : Un TER de 0,20 % sur 10 000 € investis coûte 20 € par an (vs 150 € pour un fonds à 1,50 %). En gros, plus c'est bas, plus tu gardes la performance dans ta poche.",
  },
  "Performance": {
    text: "Taux de croissance annuel composé (CAGR) de l'ETF sur 5 ans (ou 3 ans / 1 an si plus récent).",
    example:
      "Exemple : Un CAGR de +10 %/an double ton capital en un peu plus de 7 ans. En gros, c'est la vitesse de croisière moyenne de l'ETF chaque année.",
  },
  "Encours (AUM)": {
    text: "Montant total d'argent géré par l'ETF, gage de liquidité et de pérennité du fonds.",
    example:
      "Exemple : Un ETF avec 4 milliards € d'encours s'achète et se vend instantanément sans risque de fermeture. En gros, plus le paquebot est gros, plus il est sûr et liquide.",
  },
  "Risque & Drawdown": {
    text: "Évalue la volatilité annualisée et la plus forte baisse historique depuis un sommet (drawdown maximum).",
    example:
      "Exemple : Un drawdown max de -30 % signifie que 1 000 € investis au pire moment sont temporairement tombés à 700 €. En gros, ça te montre jusqu'où ça peut secouer en cas de krach.",
  },
};

function formatFrDecimals(text?: string | null): string {
  if (!text) return "";
  return text.replace(/(\d)\.(\d)/g, "$1,$2");
}

function getBarFillClass(tone?: string | null): string {
  if (tone === "emerald") return "bg-emerald-500";
  if (tone === "coral") return "bg-rose-500";
  return "bg-amber-500";
}

function shortenPillarExplanation(text?: string | null): string {
  const formatted = formatFrDecimals(text);
  if (!formatted) return "";

  const cheapMatch = formatted.match(/(?:Moins chère|Plus chère) que d'habitude\s*:\s*(.+?)\s+vs moyenne\s+(\d+A)/i);
  if (cheapMatch) {
    return `${cheapMatch[1]} vs moy. ${cheapMatch[2]}`;
  }
  const inlineMatch = formatted.match(/En ligne avec sa moyenne\s+(\d+A)\s*\(([^)]+)\)/i);
  if (inlineMatch) {
    return `${inlineMatch[2]} vs moy. ${inlineMatch[1]}`;
  }
  const growthMatch = formatted.match(/Tendance\s*:\s*[^(]+\(([^)]+)\)/i);
  if (growthMatch) {
    return growthMatch[1];
  }
  return formatted;
}

function GlobalCircularGauge({ pillar }: { pillar: ScorePillar }) {
  const score = isValidNumber(pillar.score) ? pillar.score : null;
  const tone = getToneClasses(pillar.tone);
  const radius = 40;
  const circumference = 2 * Math.PI * radius;
  const progress = score !== null ? (Math.max(0, Math.min(100, score)) / 100) * circumference : 0;

  return (
    <div className="relative flex h-24 w-24 shrink-0 items-center justify-center">
      <svg className="h-24 w-24 -rotate-90" viewBox="0 0 96 96">
        <circle
          cx="48"
          cy="48"
          r={radius}
          fill="none"
          strokeWidth="7"
          className="stroke-slate-200/90 dark:stroke-slate-800"
        />
        {score !== null && (
          <circle
            cx="48"
            cy="48"
            r={radius}
            fill="none"
            strokeWidth="7"
            strokeLinecap="round"
            stroke={tone.stroke}
            strokeDasharray={circumference}
            strokeDashoffset={circumference - progress}
            className="transition-all duration-500"
          />
        )}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className={cn("text-2xl font-bold leading-none tabular-nums", score !== null ? tone.text : "text-slate-400")}>
          {score !== null ? Math.round(score) : "—"}
        </span>
        <span className="mt-1 text-[10px] font-medium text-slate-400">/100</span>
      </div>
    </div>
  );
}

function SubScoreBar({
  pillar,
  tooltipText,
  tooltipExample,
}: {
  pillar: ScorePillar;
  tooltipText?: string;
  tooltipExample?: string;
}) {
  const score = isValidNumber(pillar.score) ? pillar.score : null;
  const tone = getToneClasses(pillar.tone);
  const fallbackTip = PILLAR_TOOLTIPS[pillar.label];
  const tipText = tooltipText ?? fallbackTip?.text;
  const tipExample = tooltipExample ?? fallbackTip?.example;
  const pct = score !== null ? Math.max(0, Math.min(100, score)) : 0;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-1 text-slate-600 dark:text-slate-300">
          <span className="font-medium">{pillar.label}</span>
          {tipText && <InfoTooltip text={tipText} example={tipExample} />}
        </div>
        <span className={cn("font-semibold tabular-nums", score !== null ? tone.text : "text-slate-400")}>
          {score !== null ? `${Math.round(score)}/100` : "—"}
        </span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80 dark:bg-slate-800">
        <div
          className={cn("h-full rounded-full transition-all duration-500", getBarFillClass(pillar.tone))}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

function PillarCard({ pillar }: { pillar: ScorePillar }) {
  const score = isValidNumber(pillar.score) ? pillar.score : null;
  const tone = getToneClasses(pillar.tone);
  const fallbackTip = PILLAR_TOOLTIPS[pillar.label];
  const pct = score !== null ? Math.max(0, Math.min(100, score)) : 0;
  const shortExpl = shortenPillarExplanation(pillar.explanation);

  return (
    <div className="flex flex-col justify-between gap-2.5 rounded-xl border border-slate-200/70 bg-slate-50/60 p-4 dark:border-slate-800/70 dark:bg-slate-900/40">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1">
          <p className="truncate text-xs font-semibold text-slate-900 dark:text-slate-100">
            {pillar.label}
          </p>
          {fallbackTip && <InfoTooltip text={fallbackTip.text} example={fallbackTip.example} />}
        </div>
        <span className={cn("shrink-0 text-sm font-bold tabular-nums", score !== null ? tone.text : "text-slate-400")}>
          {score !== null ? `${Math.round(score)}/100` : "—"}
        </span>
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80 dark:bg-slate-800">
        <div
          className={cn("h-full rounded-full transition-all duration-500", getBarFillClass(pillar.tone))}
          style={{ width: `${pct}%` }}
        />
      </div>

      <p
        className="truncate text-xs text-slate-500 dark:text-slate-400"
        title={formatFrDecimals(pillar.explanation)}
      >
        {shortExpl || "—"}
      </p>
    </div>
  );
}

export function ScoreBanner({ scores, currency }: { scores: ScoresBundle; currency?: string | null }) {
  const { formatDisplayCompact } = useDisplayCurrency();
  const badgeVariant =
    scores.summary_tone === "emerald"
      ? "emerald"
      : scores.summary_tone === "coral"
        ? "coral"
        : "amber";

  const globalTipBase = PILLAR_TOOLTIPS[scores.global.label] ?? PILLAR_TOOLTIPS["Note Globale"];
  const globalTooltipText =
    scores.mode === "EQUITY" && scores.decline_penalty_applied
      ? `${globalTipBase.text} Malus prévisions en baisse (-10 pts) : ${formatFrDecimals(scores.decline_penalty_reason)}.`
      : globalTipBase.text;

  const potentialTooltipText =
    scores.mode === "EQUITY" && scores.decline_penalty_applied
      ? `${PILLAR_TOOLTIPS["Potentiel"].text} Actif : ${formatFrDecimals(scores.decline_penalty_reason)}.`
      : undefined;

  const criticalAlerts: string[] = [];
  if (scores.mode === "EQUITY" && scores.decline_penalty_applied) {
    criticalAlerts.push(
      formatFrDecimals(scores.decline_penalty_reason) ||
        "Malus prévisions en baisse (-10 pts Note Globale, Potentiel plafonné à 45/100)"
    );
  }
  if (scores.mode === "EQUITY" && scores.cycle_peak_warning) {
    criticalAlerts.push(
      `Haut de cycle / Marges atypiques : ${
        formatFrDecimals(scores.cycle_peak_reason) ||
        "marge nette > 2x la médiane 5 ans (+10 pts min.)"
      }`
    );
  }

  const isEtf = scores.mode === "ETF";
  const hasEtfTer = isEtf
    ? scores.etf_metrics
      ? isValidNumber(scores.etf_metrics.ter_pct)
      : isValidNumber(scores.valuation.score)
    : true;
  const hasEtfAum = isEtf
    ? scores.etf_metrics
      ? isValidNumber(scores.etf_metrics.aum)
      : isValidNumber(scores.quality.score)
    : true;

  const visiblePillars: ScorePillar[] = isEtf
    ? [
        ...(hasEtfTer ? [scores.valuation] : []),
        scores.growth,
        ...(hasEtfAum ? [scores.quality] : []),
        scores.health,
      ]
    : [scores.valuation, scores.growth, scores.quality, scores.health];

  const pillarsGridClass =
    visiblePillars.length === 1
      ? "grid-cols-1"
      : visiblePillars.length === 3
        ? "sm:grid-cols-3"
        : "sm:grid-cols-2";

  const etfMetricsCount = 5 + (hasEtfTer ? 1 : 0) + (hasEtfAum ? 1 : 0);
  const etfMetricsGridClass =
    etfMetricsCount === 5
      ? "grid-cols-2 sm:grid-cols-3 lg:grid-cols-5"
      : etfMetricsCount === 6
        ? "grid-cols-2 sm:grid-cols-3 lg:grid-cols-6"
        : "grid-cols-2 sm:grid-cols-4 lg:grid-cols-7";

  return (
    <Card>
      <CardContent className="space-y-5 p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            Notation Automatique /100
          </h2>
          {scores.mode === "EQUITY" && scores.growth_trend && (
            <span className="text-xs text-slate-500 dark:text-slate-400">
              Croissance : {scores.growth_trend}
            </span>
          )}
        </div>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,35%)_minmax(0,65%)] lg:items-center">
          {/* Colonne gauche : Le Verdict */}
          <div className="flex flex-col justify-between gap-5 lg:border-r lg:border-slate-200/70 lg:pr-6 dark:lg:border-slate-800/70">
            <div className="flex items-center gap-4">
              <GlobalCircularGauge pillar={scores.global} />
              <div className="min-w-0 space-y-2">
                <div className="flex items-center gap-1">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    {scores.global.label}
                  </p>
                  <InfoTooltip text={globalTooltipText} example={globalTipBase.example} />
                </div>
                <Badge variant={badgeVariant} className="font-semibold">
                  {scores.summary_badge}
                </Badge>
              </div>
            </div>

            {scores.mode === "EQUITY" && (scores.solidity || scores.potential) && (
              <div className="space-y-3 pt-1">
                {scores.solidity && <SubScoreBar pillar={scores.solidity} />}
                {scores.potential && (
                  <SubScoreBar pillar={scores.potential} tooltipText={potentialTooltipText} />
                )}
              </div>
            )}
          </div>

          {/* Colonne droite : Les Piliers */}
          <div className={cn("grid gap-3.5", pillarsGridClass)}>
            {visiblePillars.map((pillar) => (
              <PillarCard key={pillar.label} pillar={pillar} />
            ))}
          </div>
        </div>

        {criticalAlerts.length > 0 && (
          <div
            className={cn(
              "flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs",
              scores.decline_penalty_applied
                ? "border-rose-200/80 bg-rose-50/60 text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-200"
                : "border-amber-200/80 bg-amber-50/60 text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/25 dark:text-amber-200"
            )}
          >
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <div className="space-y-0.5">
              {criticalAlerts.map((alertText, idx) => (
                <p key={idx} className="leading-snug">
                  {alertText}
                </p>
              ))}
            </div>
          </div>
        )}

        {scores.mode === "ETF" && scores.etf_metrics && (
          <div
            className={cn(
              "grid gap-3 rounded-xl border border-slate-200/70 bg-slate-50/60 p-3.5 dark:border-slate-800/70 dark:bg-slate-900/40",
              etfMetricsGridClass
            )}
          >
            {hasEtfTer && (
              <div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">Frais (TER)</p>
                <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                  {formatPercent(scores.etf_metrics.ter_pct, { decimals: 2 })}
                </p>
              </div>
            )}
            {hasEtfAum && (
              <div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">Encours (AUM)</p>
                <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                  {formatDisplayCompact(scores.etf_metrics.aum, currency)}
                </p>
              </div>
            )}
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Perf 1A</p>
              <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                {formatPercent(scores.etf_metrics.perf_1y_pct, { signed: true })}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Perf 3A</p>
              <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                {formatPercent(scores.etf_metrics.perf_3y_pct, { signed: true })}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Perf 5A</p>
              <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                {formatPercent(scores.etf_metrics.perf_5y_pct, { signed: true })}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Volatilité</p>
              <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                {formatPercent(scores.etf_metrics.volatility_pct)}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Drawdown max</p>
              <p className="text-sm font-semibold tabular-nums text-rose-600 dark:text-rose-400">
                {formatPercent(scores.etf_metrics.max_drawdown_pct)}
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
