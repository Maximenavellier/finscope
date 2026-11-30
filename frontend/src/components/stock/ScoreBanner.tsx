"use client";

import { useDisplayCurrency } from "@/components/layout/CurrencyProvider";
import { InfoTooltip } from "@/components/stock/InfoTooltip";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { formatPercent, getToneClasses, isValidNumber } from "@/lib/formatters";
import type { ScorePillar, ScoresBundle } from "@/lib/types";
import { cn } from "@/lib/utils";

interface CircularGaugeProps {
  pillar: ScorePillar;
  featured?: boolean;
  tooltipText?: string;
  tooltipExample?: string;
}

const PILLAR_TOOLTIPS: Record<string, { text: string; example: string }> = {
  "Note Globale": {
    text: "Synthèse sur 100 pondérant 4 piliers : Qualité & Rentabilité (30 %), Valorisation (25 %), Croissance (25 %) et Santé Financière (20 %).",
    example:
      "Exemple : Une entreprise qui obtient 80 en Qualité, 70 en Valo, 75 en Croissance et 85 en Santé décroche 77/100. En gros, c'est la note moyenne sur 100 pour juger le dossier d'un coup d'œil.",
  },
  "Valorisation": {
    text: "Évalue le prix payé par rapport aux bénéfices futurs (PER prévisionnel 35 %, PEG 30 %), à l'historique 3-5 ans (20 %) et au secteur (15 %).",
    example:
      "Exemple : Si la pizzeria vaut 18x ses bénéfices prévus alors que le secteur se paie 24x (et PEG à 1,0), la note dépasse 80/100. En gros, est-ce que tu paies l'action au prix fort ou en promo ?",
  },
  "Croissance": {
    text: "Mesure la dynamique future et passée (BPA prévisionnel 35 %, CA 25 %, BPA historique 20 %, FCF 10 %, accélération 10 %) comparée à la médiane du secteur.",
    example:
      "Exemple : Une pizzeria industrielle qui fait +11 %/an alors que son secteur progresse de +6 %/an obtient une très bonne note. En gros, est-ce que le business grossit plus vite que ses concurrents ?",
  },
  "Qualité & Rentabilité": {
    text: "Compare les marges (brute, opérationnelle, nette), le ROE/ROIC et la conversion en cash (FCF) aux médianes du secteur.",
    example:
      "Exemple : Une entreprise industrielle avec 12 % de marge nette face à une médiane sectorielle de 8 % décroche plus de 90/100. En gros, est-ce une machine à cash plus efficace que ses pairs ?",
  },
  "Santé Financière": {
    text: "Analyse la solidité du bilan via la Dette nette / EBITDA (45 %), la Dette / Fonds propres (30 %) et la liquidité court terme (25 %).",
    example:
      "Exemple : Une pizzeria avec plus de cash en banque que de dettes (Dette nette/EBITDA négative) approche les 100/100. En gros, peut-elle encaisser une crise sans risquer la faillite ?",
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
    text: "Synthèse sur 100 pondérant les frais courants TER (30 %), la performance annualisée (30 %), l'encours AUM (20 %) et le risque/drawdown (20 %).",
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

function CircularGauge({ pillar, featured = false, tooltipText, tooltipExample }: CircularGaugeProps) {
  const score = isValidNumber(pillar.score) ? pillar.score : null;
  const tone = getToneClasses(pillar.tone);
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const progress = score !== null ? (Math.max(0, Math.min(100, score)) / 100) * circumference : 0;
  const fallbackTip = PILLAR_TOOLTIPS[pillar.label];
  const tipText = tooltipText ?? fallbackTip?.text;
  const tipExample = tooltipExample ?? fallbackTip?.example;

  return (
    <div
      className={cn(
        "flex items-center gap-3.5 rounded-2xl border p-3.5 transition-colors",
        featured
          ? cn("border-2", tone.border, tone.bg)
          : "border-slate-200 bg-slate-50/70 dark:border-slate-800 dark:bg-slate-900/60"
      )}
    >
      <div className="relative flex h-16 w-16 shrink-0 items-center justify-center">
        <svg className="h-16 w-16 -rotate-90" viewBox="0 0 64 64">
          <circle
            cx="32"
            cy="32"
            r={radius}
            fill="none"
            strokeWidth="5.5"
            className="stroke-slate-200 dark:stroke-slate-800"
          />
          {score !== null && (
            <circle
              cx="32"
              cy="32"
              r={radius}
              fill="none"
              strokeWidth="5.5"
              strokeLinecap="round"
              stroke={tone.stroke}
              strokeDasharray={circumference}
              strokeDashoffset={circumference - progress}
              className="transition-all duration-500"
            />
          )}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className={cn("text-sm font-bold tabular-nums", score !== null ? tone.text : "text-slate-400")}>
            {score !== null ? Math.round(score) : "—"}
          </span>
          <span className="text-[9px] text-slate-400">/100</span>
        </div>
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="text-xs font-semibold text-slate-900 dark:text-slate-100">{pillar.label}</p>
          {tipText && <InfoTooltip text={tipText} example={tipExample} />}
        </div>
        <p className="mt-0.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400 break-words">
          {formatFrDecimals(pillar.explanation)}
        </p>
      </div>
    </div>
  );
}

function CompactSubScorePill({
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

  return (
    <div
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
        tone.border,
        tone.bg
      )}
    >
      <span className="text-slate-700 dark:text-slate-200">{pillar.label}</span>
      <span className={cn("font-bold tabular-nums", score !== null ? tone.text : "text-slate-400")}>
        {score !== null ? `${Math.round(score)}/100` : "—"}
      </span>
      {tipText && <InfoTooltip text={tipText} example={tipExample} />}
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

  const globalTooltipText =
    scores.mode === "EQUITY" && scores.decline_penalty_applied
      ? `${PILLAR_TOOLTIPS["Note Globale"].text} Malus prévisions en baisse (-10 pts) : ${formatFrDecimals(scores.decline_penalty_reason)}.`
      : undefined;

  const potentialTooltipText =
    scores.mode === "EQUITY" && scores.decline_penalty_applied
      ? `${PILLAR_TOOLTIPS["Potentiel"].text} Actif : ${formatFrDecimals(scores.decline_penalty_reason)}.`
      : undefined;

  return (
    <Card>
      <CardContent className="space-y-4 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Notation Automatique /100
            </h2>
            <Badge variant={badgeVariant} className="font-semibold">
              {scores.summary_badge}
            </Badge>
            {scores.mode === "EQUITY" && scores.solidity && (
              <CompactSubScorePill pillar={scores.solidity} />
            )}
            {scores.mode === "EQUITY" && scores.potential && (
              <CompactSubScorePill pillar={scores.potential} tooltipText={potentialTooltipText} />
            )}
            {scores.mode === "EQUITY" && scores.decline_penalty_applied && (
              <Badge
                variant="coral"
                className="font-semibold"
                title={formatFrDecimals(scores.decline_penalty_reason)}
              >
                Malus prévisions en baisse (-10)
              </Badge>
            )}
            {scores.mode === "EQUITY" && scores.cycle_peak_warning && (
              <Badge
                variant="amber"
                className="border-amber-300 bg-amber-100/90 font-semibold text-amber-800 dark:border-amber-700 dark:bg-amber-950/80 dark:text-amber-200"
                title={
                  scores.cycle_peak_reason ||
                  "Marge nette actuelle supérieure à 2x sa médiane 5 ans et d'au moins +10 pts."
                }
              >
                ⚠️ Haut de cycle / Marges atypiques
              </Badge>
            )}
            {scores.mode === "EQUITY" && scores.growth_trend && (
              <Badge variant="outline">Croissance : {scores.growth_trend}</Badge>
            )}
          </div>
          <p className="text-xs font-medium text-slate-600 dark:text-slate-300">
            {formatFrDecimals(scores.valuation_verdict)}
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <CircularGauge pillar={scores.global} featured tooltipText={globalTooltipText} />
          <CircularGauge pillar={scores.valuation} />
          <CircularGauge pillar={scores.growth} />
          <CircularGauge pillar={scores.quality} />
          <CircularGauge pillar={scores.health} />
        </div>

        {scores.mode === "ETF" && scores.etf_metrics && (
          <div className="grid grid-cols-2 gap-3 rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-950/40 sm:grid-cols-4 lg:grid-cols-7">
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Frais (TER)</p>
              <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                {formatPercent(scores.etf_metrics.ter_pct, { decimals: 2 })}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">Encours (AUM)</p>
              <p className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                {formatDisplayCompact(scores.etf_metrics.aum, currency)}
              </p>
            </div>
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
