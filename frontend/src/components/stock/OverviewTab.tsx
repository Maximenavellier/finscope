"use client";

import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { InfoTooltip } from "@/components/stock/InfoTooltip";
import { NewsAndEarningsCard } from "@/components/stock/NewsAndEarningsCard";
import { PriceChartCard } from "@/components/stock/PriceChartCard";
import { ScoreHistoryCard } from "@/components/stock/ScoreHistoryCard";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatMultiple, formatPercent } from "@/lib/formatters";
import type {
  PriceHistoryResponse,
  ScoreHistoryResponse,
  ScoresBundle,
  StockInfoResponse,
  StockNewsResponse,
  SurprisesResponse,
  TickerTransactionItem,
} from "@/lib/types";
import { cn } from "@/lib/utils";

interface OverviewTabProps {
  info: StockInfoResponse;
  scores: ScoresBundle;
  prices: PriceHistoryResponse | null;
  fairValue?: number | null;
  scoreHistory?: ScoreHistoryResponse | null;
  surprises?: SurprisesResponse | null;
  news?: StockNewsResponse | null;
  transactions?: TickerTransactionItem[];
}

interface KpiItem {
  label: string;
  value: string;
  tooltip: string;
  example: string;
}

export function OverviewTab({
  info,
  scores,
  prices,
  fairValue,
  scoreHistory,
  surprises,
  news,
  transactions,
}: OverviewTabProps) {
  const [descExpanded, setDescExpanded] = useState(false);
  const m = scores.metrics || {};
  const isEtf = info.asset_type === "ETF";

  const columns: { title: string; items: KpiItem[] }[] = [
    {
      title: "Valorisation",
      items: [
        {
          label: "Cours / Bénéfice (PER)",
          value: formatMultiple(m.pe ?? info.pe),
          tooltip: "Prix de l'action divisé par le bénéfice par action des 12 derniers mois.",
          example:
            "Exemple : L'action de la pizzeria vaut 100 € et elle gagne 5 € de bénéfice par action (100 / 5 = 20x). En gros, il te faut 20 ans de bénéfices pour rembourser le prix de ton action.",
        },
        {
          label: "PER prévisionnel",
          value: formatMultiple(m.forward_pe ?? info.forward_pe),
          tooltip: "Prix actuel divisé par les bénéfices attendus par les analystes sur les 12 prochains mois.",
          example:
            "Exemple : L'action vaut 100 € et les analystes attendent 6,25 € de bénéfice l'an prochain (100 / 6,25 = 16x). En gros, c'est le PER de demain : s'il est plus bas que le PER actuel, les profits montent.",
        },
        {
          label: "Cours / Cash libre (P/FCF)",
          value: formatMultiple(m.p_fcf),
          tooltip: "Capitalisation divisée par le cash libre généré après investissements.",
          example:
            "Exemple : La pizzeria vaut 200 000 € et dégage 10 000 € de vrai cash libre par an (200 000 / 10 000 = 20x). En gros, combien d'années de cash réel dans la caisse il faut pour racheter toute la boîte.",
        },
        {
          label: "Valeur d'entreprise / EBITDA",
          value: formatMultiple(m.ev_ebitda ?? info.ev_to_ebitda),
          tooltip: "Valeur totale de l'entreprise (dette incluse, cash déduit) rapportée à l'excédent brut d'exploitation.",
          example:
            "Exemple : Racheter la pizzeria + reprendre ses dettes coûte 120 000 €, et elle génère 10 000 €/an avant impôts et amortissements (120 000 / 10 000 = 12x). En gros, c'est le prix réel « tout compris » de l'entreprise.",
        },
        {
          label: "Ratio PEG",
          value: formatMultiple(m.peg ?? info.peg, 2),
          tooltip: "PER rapporté à la croissance attendue des bénéfices (proche ou sous 1,2 = attractif).",
          example:
            "Exemple : Une action avec un PER de 20x dont les bénéfices grimpent de +20 %/an a un PEG de 1,0 (20 / 20). En gros, sous 1,2 tu paies la croissance à un prix très raisonnable.",
        },
      ],
    },
    {
      title: "Croissance",
      items: [
        {
          label: "Croissance Chiffre d'affaires (1A)",
          value: formatPercent(m.rev_growth_1y, { isDecimal: true, signed: true }),
          tooltip: "Progression du chiffre d'affaires sur le dernier exercice annuel.",
          example:
            "Exemple : La pizzeria passe de 100 000 € à 115 000 € de ventes en un an (+15 %). En gros, est-ce que de plus en plus de clients poussent la porte cette année ?",
        },
        {
          label: "Croissance Chiffre d'affaires (3A)",
          value: formatPercent(m.rev_growth_3y, { isDecimal: true, signed: true }),
          tooltip: "Taux de croissance annuel composé (CAGR) du chiffre d'affaires sur 3 ans.",
          example:
            "Exemple : Les ventes ont progressé de +12 % par an en moyenne sur les 3 dernières années. En gros, c'est la vitesse de croissance régulière sans se laisser piéger par une seule bonne année.",
        },
        {
          label: "Croissance Bénéfices (1A)",
          value: formatPercent(m.eps_growth_1y, { isDecimal: true, signed: true }),
          tooltip: "Progression du bénéfice par action sur le dernier exercice.",
          example:
            "Exemple : Le bénéfice par action passe de 4 € à 5 € cette année (+25 %). En gros, ta part personnelle du gâteau a grossi d'un quart en un an.",
        },
        {
          label: "Croissance BPA prév. (Forward)",
          value: formatPercent(m.forward_eps_growth, { isDecimal: true, signed: true }),
          tooltip: "Croissance annuelle estimée du bénéfice par action (consensus analystes N+1 vs N).",
          example:
            "Exemple : Les analystes prévoient que le bénéfice par action passe de 5 € cette année à 6 € l'an prochain (+20 %). En gros, c'est le carburant attendu pour faire monter le cours dans les 12 prochains mois.",
        },
        {
          label: "Croissance CA prév. (Forward)",
          value: formatPercent(m.forward_rev_growth, { isDecimal: true, signed: true }),
          tooltip: "Croissance annuelle estimée du chiffre d'affaires (consensus analystes N+1 vs N).",
          example:
            "Exemple : Les analystes attendent une hausse des ventes de +10 % l'an prochain. En gros, est-ce que le chiffre d'affaires est attendu en hausse ou en baisse ?",
        },
      ],
    },
    {
      title: "Rentabilité",
      items: [
        {
          label: "Marge brute",
          value: formatPercent(m.gross_margin ?? info.gross_margin, { isDecimal: true }),
          tooltip: "Part du chiffre d'affaires conservée après coûts directs de production.",
          example:
            "Exemple : La pizzeria vend une pizza 10 € et les ingrédients coûtent 3 € (7 / 10 = 70 %). En gros, plus elle est haute, plus la boîte a du pouvoir de fixer ses prix.",
        },
        {
          label: "Marge opérationnelle",
          value: formatPercent(m.op_margin ?? info.op_margin, { isDecimal: true }),
          tooltip: "Part du chiffre d'affaires transformée en résultat d'exploitation.",
          example:
            "Exemple : Sur une pizza à 10 €, après ingrédients, salaires et loyer, il reste 2 € avant impôts (2 / 10 = 20 %). En gros, ça mesure l'efficacité pure du cœur de métier.",
        },
        {
          label: "Marge nette",
          value: formatPercent(m.net_margin ?? info.net_margin, { isDecimal: true }),
          tooltip: "Part du chiffre d'affaires restante en bénéfice net final.",
          example:
            "Exemple : La pizzeria vend une pizza 10 €. Une fois la farine, le loyer, les salaires et les impôts payés, il reste 1 € (1 / 10 = 10 %). En gros, c'est ce qui tombe vraiment dans la poche à la fin.",
        },
        {
          label: "Rentabilité fonds propres (ROE)",
          value: formatPercent(m.roe ?? info.roe, { isDecimal: true }),
          tooltip: "Bénéfice net rapporté aux capitaux propres des actionnaires.",
          example:
            "Exemple : Les actionnaires ont mis 100 000 € dans la pizzeria et elle gagne 20 000 €/an (20 000 / 100 000 = 20 %). En gros, c'est le rendement que génère ton argent investi dans l'entreprise.",
        },
        {
          label: "Rentabilité du capital (ROIC)",
          value: formatPercent(m.roic, { isDecimal: true }),
          tooltip: "Efficacité du capital total investi (fonds propres + dette nette) à générer du profit.",
          example:
            "Exemple : Ouvrir une 2e pizzeria coûte 100 000 € (cash + crédit) et rapporte 18 000 €/an (18 %). En gros, plus c'est élevé (souvent > 15 %), plus la boîte sait faire fructifier chaque euro investi.",
        },
      ],
    },
    {
      title: "Santé & Dividende",
      items: [
        {
          label: "Dette nette / EBITDA",
          value: formatMultiple(m.net_debt_ebitda),
          tooltip: "Nombre d'années d'EBITDA nécessaires pour rembourser la dette nette (négatif = trésorerie nette positive).",
          example:
            "Exemple : La pizzeria a 30 000 € de dettes nettes et génère 20 000 € de bénéfice brut par an (30 000 / 20 000 = 1,5x). En gros, il lui faut 1 an et demi de boulot pour rembourser toutes ses dettes.",
        },
        {
          label: "Dette / Fonds propres",
          value: formatMultiple(m.debt_to_equity, 2),
          tooltip: "Ratio d'endettement rapporté aux capitaux propres.",
          example:
            "Exemple : La pizzeria a 50 000 € de dettes pour 100 000 € de fonds propres (0,50x). En gros, sous 1x elle s'autofinance surtout avec son propre argent plutôt qu'à crédit.",
        },
        {
          label: "Liquidité court terme",
          value: formatMultiple(m.current_ratio, 2),
          tooltip: "Actifs courants divisés par dettes à court terme (> 1,5x = confortable).",
          example:
            "Exemple : La pizzeria a 18 000 € de cash/stocks disponibles face à 10 000 € de factures à payer bientôt (1,80x). En gros, au-dessus de 1,5x elle dort tranquille pour payer ses fournisseurs.",
        },
        {
          label: "Rendement du dividende",
          value: formatPercent(info.dividend_yield, {
            isDecimal: (info.dividend_yield ?? 0) < 0.25,
            decimals: 2,
          }),
          tooltip: "Dividende annuel versé rapporté au cours actuel de l'action.",
          example:
            "Exemple : L'action vaut 100 € et te verse 3 € de dividende par an (3 / 100 = 3 %). En gros, c'est le « loyer » annuel qui tombe sur ton compte rien qu'en gardant l'action.",
        },
      ],
    },
  ];

  return (
    <div className="space-y-6">
      {info.description && (
        <Card>
          <CardContent className="p-4 sm:p-5">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0 flex-1 space-y-1">
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  À propos de {info.name}
                </p>
                <p
                  className={cn(
                    "text-xs leading-relaxed text-slate-600 dark:text-slate-300",
                    !descExpanded && "line-clamp-3"
                  )}
                >
                  {info.description}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDescExpanded((v) => !v)}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-blue-600 hover:bg-blue-50 dark:text-blue-400 dark:hover:bg-blue-950/50 cursor-pointer"
              >
                <span>{descExpanded ? "Réduire" : "Voir plus"}</span>
                {descExpanded ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          </CardContent>
        </Card>
      )}

      {!isEtf && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Indicateurs clés en un coup d&apos;œil</CardTitle>
          </CardHeader>
          <CardContent className="pt-2">
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {columns.map((col) => (
                <div key={col.title} className="space-y-2.5">
                  <p className="border-b border-slate-100 pb-1.5 text-xs font-bold uppercase tracking-wider text-slate-500 dark:border-slate-800 dark:text-slate-400">
                    {col.title}
                  </p>
                  <dl className="space-y-2">
                    {col.items.map((item) => (
                      <div key={item.label} className="flex items-center justify-between gap-2 text-xs">
                        <dt className="flex items-center gap-1 text-slate-600 dark:text-slate-300">
                          <span>{item.label}</span>
                          <InfoTooltip text={item.tooltip} example={item.example} />
                        </dt>
                        <dd className="shrink-0 whitespace-nowrap font-semibold tabular-nums text-slate-900 dark:text-white">
                          {item.value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      <PriceChartCard
        ticker={info.ticker}
        initialPrices={prices}
        fairValue={fairValue}
        transactions={transactions}
      />

      <ScoreHistoryCard scoreHistory={scoreHistory ?? null} currency={info.currency} />

      <NewsAndEarningsCard
        ticker={info.ticker}
        surprises={surprises ?? null}
        news={news ?? null}
        currency={info.currency}
        isEtf={isEtf}
      />
    </div>
  );
}
