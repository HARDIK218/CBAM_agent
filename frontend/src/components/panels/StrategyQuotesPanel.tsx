import React, { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatEur, formatNum } from "@/lib/utils";
import type {
  BOMRollupResponse,
  OptimizeResponse,
  QuotePricingResponse,
  RunDetailResponse,
} from "@/types";

function niceTicks(minVal: number, maxVal: number, count = 4): number[] {
  const span = Math.max(maxVal - minVal, 1);
  const rawStep = span / Math.max(1, count - 1);
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const norm = rawStep / mag;
  const nice = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10;
  const step = nice * mag;
  const start = Math.floor(minVal / step) * step;
  const out: number[] = [];
  for (let v = start; v <= maxVal + step * 0.99 && out.length < 6; v += step) {
    out.push(v);
  }
  return out;
}

function scrapRuleLabel(scrapClass: string, nodeType: string): {
  tone: "green" | "amber" | "neutral";
  label: string;
} {
  if (scrapClass === "POST_CONSUMER") {
    return { tone: "green", label: "Post-consumer" };
  }
  if (scrapClass === "PRE_CONSUMER") {
    return { tone: "amber", label: "Pre-consumer" };
  }
  if (nodeType === "PRECURSOR") return { tone: "neutral", label: "Precursor" };
  if (nodeType === "SUB_ASSEMBLY") return { tone: "neutral", label: "Sub-assembly" };
  if (nodeType === "FINISHED_GOOD") return { tone: "neutral", label: "Finished good" };
  if (nodeType === "ASSEMBLY") return { tone: "neutral", label: "Assembly" };
  const clean = nodeType.replace(/_/g, " ").toLowerCase();
  return { tone: "neutral", label: clean.charAt(0).toUpperCase() + clean.slice(1) };
}

function prettyParetoLabel(raw: string): string {
  const lower = raw.toLowerCase();
  if (lower.includes("base")) return "Current";
  if (lower.includes("opt")) return "Optimal";
  return raw;
}

function formatSignedEur(val: string | number | null | undefined): string {
  const n = Number(val ?? 0);
  if (n < 0) return `−${formatEur(Math.abs(n), true)}`;
  return formatEur(n, true);
}

function defaultFobForCn(cnCode: string): string {
  return cnCode.startsWith("76") ? "2350" : "680";
}

export function StrategyQuotesPanel({ detail }: { detail: RunDetailResponse }) {
  // Optimizer state
  const [optRegime, setOptRegime] = useState<"EU" | "UK">("EU");
  const [maxPpa, setMaxPpa] = useState("60");
  const [maxScrap, setMaxScrap] = useState("35");
  const [ppaTariff, setPpaTariff] = useState("62");
  const [optResult, setOptResult] = useState<OptimizeResponse | null>(null);
  const [optBusy, setOptBusy] = useState(false);
  const [optError, setOptError] = useState<string | null>(null);
  const [hoveredPt, setHoveredPt] = useState<number | null>(null);

  // Quote Calculator state
  const [dest, setDest] = useState("DE");
  const [year, setYear] = useState("2027");
  const [tonnes, setTonnes] = useState("250");
  const [baseFob, setBaseFob] = useState("680");
  const [marginPct, setMarginPct] = useState("15");
  const [useActual, setUseActual] = useState(true);
  const [quoteBusy, setQuoteBusy] = useState(false);
  const [quoteError, setQuoteError] = useState<string | null>(null);
  const [quoteResult, setQuoteResult] = useState<QuotePricingResponse | null>(null);

  // Downstream BOM state
  const [bomResult, setBomResult] = useState<BOMRollupResponse | null>(null);

  const runOptimize = async (regimeOverride?: "EU" | "UK") => {
    const activeRegime = regimeOverride ?? optRegime;
    setOptBusy(true);
    setOptError(null);
    setHoveredPt(null);
    try {
      const res = await api.optimizeRun(detail.summary.id, {
        regime: activeRegime,
        max_ppa_share_pct: Number(maxPpa),
        min_scrap_share_pct: 10,
        max_scrap_share_pct: Number(maxScrap),
        scrap_price_eur_per_t: 320,
        grid_tariff_eur_per_mwh: 95,
        ppa_tariff_eur_per_mwh: Number(ppaTariff),
      });
      setOptResult(res);
    } catch (err) {
      setOptError((err as Error).message);
    } finally {
      setOptBusy(false);
    }
  };

  const isSteelRun =
    detail.summary.cn_code.startsWith("72") || detail.summary.cn_code.startsWith("73");

  const runQuote = async (e?: React.FormEvent, overrides?: { useActual?: boolean; baseFob?: string }) => {
    if (e) e.preventDefault();
    setQuoteBusy(true);
    setQuoteError(null);
    try {
      const res = await api.quotePricing(detail.summary.id, {
        destination: dest,
        delivery_year: Number(year),
        shipment_tonnes: Number(tonnes),
        base_fob_eur_per_t: Number(overrides?.baseFob ?? baseFob),
        target_gross_margin_pct: Number(marginPct),
        use_actual_see: overrides?.useActual ?? useActual,
      });
      setQuoteResult(res);
    } catch (err) {
      setQuoteError((err as Error).message);
    } finally {
      setQuoteBusy(false);
    }
  };

  useEffect(() => {
    const fob = defaultFobForCn(detail.summary.cn_code);
    setBaseFob(fob);
    runOptimize();
    runQuote(undefined, { baseFob: fob });
    if (isSteelRun) {
      api.bomRollup(detail.summary.id).then(setBomResult).catch(() => setBomResult(null));
    } else {
      setBomResult(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail.summary.id]);

  // Pareto SVG layout & nice rounded axis ticks
  const paretoPts = optResult?.pareto_frontier ?? [];
  const pW = 420;
  const pH = 228;
  const padL = 56;
  const padR = 24;
  const padT = 20;
  const padB = 38;
  const plotW = pW - padL - padR;
  const plotH = pH - padT - padB;

  const emVals = paretoPts.map((p) => Number(p.emissions_tco2));
  const costVals = paretoPts.map((p) => Number(p.total_landed_eur));
  const rawMinEm = emVals.length ? Math.min(...emVals) : 0;
  const rawMaxEm = emVals.length ? Math.max(...emVals) : 1000;
  const emPad = Math.max((rawMaxEm - rawMinEm) * 0.16, 120);
  const xTicks = niceTicks(Math.max(0, rawMinEm - emPad * 0.5), rawMaxEm + emPad * 0.5, 3);
  const minEm = xTicks[0] ?? 0;
  const maxEm = xTicks[xTicks.length - 1] ?? 1000;

  const rawMinC = costVals.length ? Math.min(...costVals) : 0;
  const rawMaxC = costVals.length ? Math.max(...costVals) : 100000;
  const cPad = Math.max((rawMaxC - rawMinC) * 0.25, 15000);
  const yTicks = niceTicks(Math.max(0, rawMinC - cPad), rawMaxC + cPad, 4);
  const minC = yTicks[0] ?? 0;
  const maxC = yTicks[yTicks.length - 1] ?? 100000;

  const toX = (e: number) =>
    paretoPts.length <= 1
      ? padL + plotW / 2
      : padL + ((e - minEm) / Math.max(maxEm - minEm, 1)) * plotW;
  const toY = (c: number) =>
    padT + plotH - ((c - minC) / Math.max(maxC - minC, 1)) * plotH;

  const netSavings = Number(optResult?.net_savings_eur ?? 0);
  const activePt = hoveredPt !== null ? paretoPts[hoveredPt] : null;

  // Identify Current (baseline) & Optimal (lowest landed cost) points semantically
  const baselineIdx = paretoPts.findIndex((p) => p.label.toLowerCase().includes("base"));
  let bestCostIdx = 0;
  for (let i = 1; i < paretoPts.length; i++) {
    if (Number(paretoPts[i].total_landed_eur) < Number(paretoPts[bestCostIdx].total_landed_eur)) {
      bestCostIdx = i;
    }
  }

  return (
    <div className="space-y-7">
      {/* Clean Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
            Strategy &amp; Quotes
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{detail.summary.reporting_period}</span>
            <span>·</span>
            <span>Sourcing &amp; export pricing</span>
          </div>
        </div>

        <div className="inline-flex rounded-lg bg-[#EFEFF2] p-0.5" role="group" aria-label="Optimization regime">
          {(["EU", "UK"] as const).map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => {
                setOptRegime(r);
                runOptimize(r);
              }}
              className={`rounded-md px-3.5 py-1.5 text-[12.5px] font-medium cursor-pointer transition-all ${
                optRegime === r
                  ? "bg-white text-[#111827] shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                  : "text-[#52525B] hover:text-[#111827]"
              }`}
            >
              {r}
            </button>
          ))}
        </div>
      </div>

      {/* Unified 4-Column KPI Strip */}
      <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
        <div className="p-6 flex flex-col">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-medium text-[#71717A]">Landed savings</span>
            {optResult?.feasible && (
              <StatusDot tone={netSavings > 0 ? "green" : "neutral"}>
                {netSavings > 0 ? "Optimal" : "At baseline"}
              </StatusDot>
            )}
          </div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#047857]">
            {optResult ? formatEur(optResult.net_savings_eur, true) : "—"}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {optResult
              ? `CBAM impact ${formatSignedEur(optResult.cbam_delta_eur)}`
              : "Total cost vs current mix"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Emissions avoided</div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {optResult ? formatNum(optResult.emissions_avoided_tco2, 0) : "—"}
            </span>
            <span className="text-[12.5px] text-[#71717A]">tCO₂e</span>
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            Compared to current mix
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Optimal mix</div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {optResult
              ? `${formatNum(optResult.optimal_scrap_share_pct, 0)}% / ${formatNum(optResult.optimal_ppa_share_pct, 0)}%`
              : "—"}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {optResult
              ? `Scrap (${formatNum(optResult.optimal_scrap_tonnes, 0)} t) · Solar (${formatNum(optResult.optimal_ppa_share_pct, 0)}%)`
              : "Scrap · Solar share"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Abatement cost</div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {optResult?.marginal_abatement_cost_eur_per_tco2
              ? formatSignedEur(optResult.marginal_abatement_cost_eur_per_tco2)
              : "—"}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            Per tonne CO₂e avoided
          </div>
        </div>
      </Card>

      {optError && (
        <div className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-[13px] text-[#B91C1C]">
          {optError}
        </div>
      )}

      {/* Sourcing Optimizer Section */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
              Sourcing optimizer
            </h2>
            <p className="mt-0.5 text-[12.5px] text-[#71717A]">
              Adjust plant caps to compare lowest-cost supplier and power mix
            </p>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              runOptimize();
            }}
            className="flex flex-wrap items-end gap-3"
          >
            <div>
              <label htmlFor="opt-max-ppa" className="block text-[11.5px] font-medium text-[#52525B] mb-1">
                Max solar %
              </label>
              <input
                id="opt-max-ppa"
                name="max_ppa_share_pct"
                type="number"
                min="0"
                max="100"
                value={maxPpa}
                onChange={(e) => setMaxPpa(e.target.value)}
                className="w-24 h-8 rounded-lg border border-[#E4E4E7] bg-white px-2.5 text-[12.5px] font-mono tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="opt-max-scrap" className="block text-[11.5px] font-medium text-[#52525B] mb-1">
                Max scrap %
              </label>
              <input
                id="opt-max-scrap"
                name="max_scrap_share_pct"
                type="number"
                min="10"
                max="80"
                value={maxScrap}
                onChange={(e) => setMaxScrap(e.target.value)}
                className="w-24 h-8 rounded-lg border border-[#E4E4E7] bg-white px-2.5 text-[12.5px] font-mono tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="opt-ppa-tariff" className="block text-[11.5px] font-medium text-[#52525B] mb-1">
                Solar €/MWh
              </label>
              <input
                id="opt-ppa-tariff"
                name="ppa_tariff_eur_per_mwh"
                type="number"
                min="20"
                max="150"
                value={ppaTariff}
                onChange={(e) => setPpaTariff(e.target.value)}
                className="w-24 h-8 rounded-lg border border-[#E4E4E7] bg-white px-2.5 text-[12.5px] font-mono tabular-nums"
              />
            </div>
            <Button type="submit" size="sm" disabled={optBusy}>
              {optBusy ? "Solving…" : "Update mix"}
            </Button>
          </form>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 divide-y lg:divide-y-0 lg:divide-x divide-[#EFEFF2]">
          {/* Supplier Mix Table */}
          <div className="lg:col-span-7 overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                  <th className="py-3 px-6 font-medium">Supplier</th>
                  <th className="py-3 px-3 font-medium text-right whitespace-nowrap">Price (€/t)</th>
                  <th className="py-3 px-3 font-medium text-right whitespace-nowrap">tCO₂e/t</th>
                  <th className="py-3 px-3 font-medium text-right whitespace-nowrap">Current</th>
                  <th className="py-3 px-3 font-medium text-right whitespace-nowrap">Optimal</th>
                  <th className="py-3 px-6 font-medium text-right whitespace-nowrap">Change</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F4F4F5]">
                {(optResult?.allocations ?? []).map((a) => {
                  const delta = Number(a.optimal_tonnes) - Number(a.baseline_tonnes);
                  return (
                    <tr key={a.supplier_id} className="hover:bg-[#FAFAFB] transition-colors">
                      <td className="py-3.5 px-6 font-medium text-[#111827]">{a.supplier_name}</td>
                      <td className="py-3.5 px-3 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                        {formatEur(a.price_eur_per_t, true)}
                      </td>
                      <td className="py-3.5 px-3 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                        {formatNum(a.direct_see, 2)}
                      </td>
                      <td className="py-3.5 px-3 text-right font-mono text-[12.5px] tabular-nums text-[#71717A]">
                        {formatNum(a.baseline_tonnes, 0)}{"\u00A0"}t
                      </td>
                      <td className="py-3.5 px-3 text-right font-mono text-[12.5px] font-semibold tabular-nums text-[#111827]">
                        {formatNum(a.optimal_tonnes, 0)}{"\u00A0"}t
                      </td>
                      <td className="py-3.5 px-6 text-right font-mono text-[12px] tabular-nums whitespace-nowrap">
                        {Math.abs(delta) < 0.5 ? (
                          <span className="text-[#A1A1AA]">—</span>
                        ) : delta > 0 ? (
                          <span className="text-[#047857] font-medium">+{formatNum(delta, 0)}{"\u00A0"}t</span>
                        ) : (
                          <span className="text-[#71717A]">−{formatNum(Math.abs(delta), 0)}{"\u00A0"}t</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {optResult && optResult.allocations.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-8 px-6 text-center text-[13px] text-[#71717A]">
                      No candidate Tier-2 suppliers for this run.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {/* Crisp Interactive Cost vs Emissions Chart */}
          <div className="lg:col-span-5 p-6 flex flex-col">
            <div className="flex items-start justify-between gap-2 mb-3">
              <div>
                <h3 className="text-[13.5px] font-semibold text-[#111827]">
                  Cost vs. emissions
                </h3>
                <p className="mt-0.5 text-[12px] text-[#71717A] tabular-nums">
                  {activePt
                    ? `${prettyParetoLabel(activePt.label)} · ${formatNum(activePt.emissions_tco2, 0)} tCO₂e · €${formatNum(Number(activePt.total_landed_eur) / 1000, 1)}k`
                    : `${paretoPts.length} scenario${paretoPts.length === 1 ? "" : "s"} evaluated`}
                </p>
              </div>
              <span className="text-[11px] font-medium text-[#71717A]">{optRegime} basis</span>
            </div>

            <svg
              viewBox={`0 0 ${pW} ${pH}`}
              className="w-full h-auto mt-auto"
              role="img"
              aria-label="Total landed cost versus embedded emissions"
            >
              {/* Subtle horizontal gridlines */}
              {yTicks.map((t) => (
                <g key={t}>
                  <line
                    x1={padL}
                    x2={pW - padR}
                    y1={toY(t)}
                    y2={toY(t)}
                    stroke="#EFEFF2"
                    strokeDasharray="3 3"
                  />
                  <text
                    x={padL - 8}
                    y={toY(t) + 3.5}
                    textAnchor="end"
                    fill="#71717A"
                    fontSize="10"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    €{Math.round(t / 1000)}k
                  </text>
                </g>
              ))}

              {/* Baseline x-axis */}
              <line x1={padL} x2={pW - padR} y1={padT + plotH} y2={padT + plotH} stroke="#E4E4E7" />

              {xTicks.map((t) => (
                <text
                  key={t}
                  x={toX(t)}
                  y={padT + plotH + 15}
                  textAnchor="middle"
                  fill="#71717A"
                  fontSize="10"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {Math.round(t).toLocaleString("en-US")}
                </text>
              ))}
              <text
                x={padL + plotW / 2}
                y={pH - 4}
                textAnchor="middle"
                fill="#71717A"
                fontSize="10"
              >
                Embedded emissions (tCO₂e)
              </text>

              {paretoPts.length > 1 && (
                <polyline
                  fill="none"
                  stroke="#94A3B8"
                  strokeWidth="1.75"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={paretoPts
                    .map((p) => `${toX(Number(p.emissions_tco2))},${toY(Number(p.total_landed_eur))}`)
                    .join(" ")}
                />
              )}

              {paretoPts.map((p, i) => {
                const cx = toX(Number(p.emissions_tco2));
                const cy = toY(Number(p.total_landed_eur));
                const isBaseline = i === baselineIdx;
                const isOptimal = i === bestCostIdx && !isBaseline;
                const isHovered = hoveredPt === i;
                const label = isOptimal ? "Optimal" : isBaseline ? "Current" : prettyParetoLabel(p.label);
                // Show static labels only on Current & Optimal (zero collisions on intermediate cap points!)
                const showStaticLabel = isBaseline || isOptimal || (paretoPts.length === 1);
                const labelY = isOptimal ? cy + 17 : cy - 11;
                const textAnchor = isOptimal ? "middle" : "middle";
                return (
                  <g
                    key={i}
                    role="button"
                    aria-label={`${label}: ${formatNum(p.emissions_tco2, 0)} tCO2e, €${formatNum(Number(p.total_landed_eur), 0)}`}
                    className="cursor-pointer focus:outline-none"
                    tabIndex={0}
                    onMouseEnter={() => setHoveredPt(i)}
                    onMouseLeave={() => setHoveredPt(null)}
                    onFocus={() => setHoveredPt(i)}
                    onBlur={() => setHoveredPt(null)}
                  >
                    <circle cx={cx} cy={cy} r="14" fill="transparent" />
                    <circle
                      cx={cx}
                      cy={cy}
                      r={isHovered ? 6.5 : isOptimal || isBaseline ? 5 : 3.5}
                      fill={isOptimal ? "#059669" : isBaseline ? "#111827" : "#64748B"}
                      stroke="#FFFFFF"
                      strokeWidth="2"
                    />
                    {showStaticLabel && (
                      <text
                        x={cx}
                        y={labelY}
                        textAnchor={textAnchor}
                        fill={isOptimal ? "#047857" : "#3F3F46"}
                        fontSize="10"
                        fontWeight={isOptimal ? "600" : "500"}
                      >
                        {label}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          </div>
        </div>
      </Card>

      {/* Export Quote Calculator */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2]">
          <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
            Export quote calculator
          </h2>
          <p className="mt-0.5 text-[12.5px] text-[#71717A]">
            Calculate the minimum FOB price that preserves your gross margin after carbon fees
          </p>
        </div>

        <form onSubmit={runQuote} className="p-6 space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3.5 items-end">
            <div className="relative">
              <label htmlFor="quote-dest" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                Destination
              </label>
              <select
                id="quote-dest"
                name="destination"
                value={dest}
                onChange={(e) => setDest(e.target.value)}
                className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
              >
                <option value="DE">Germany (EU)</option>
                <option value="NL">Netherlands (EU)</option>
                <option value="NO">Norway (EEA)</option>
                <option value="IS">Iceland (EEA)</option>
                <option value="UK">United Kingdom</option>
              </select>
              <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
            </div>

            <div className="relative">
              <label htmlFor="quote-year" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                Delivery year
              </label>
              <select
                id="quote-year"
                name="delivery_year"
                value={year}
                onChange={(e) => setYear(e.target.value)}
                className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
              >
                <option value="2026">2026</option>
                <option value="2027">2027</option>
                <option value="2028">2028</option>
              </select>
              <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
            </div>

            <div>
              <label htmlFor="quote-tonnes" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                Tonnes
              </label>
              <input
                id="quote-tonnes"
                name="shipment_tonnes"
                type="number"
                min="1"
                value={tonnes}
                onChange={(e) => setTonnes(e.target.value)}
                className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px] font-mono tabular-nums"
              />
            </div>

            <div>
              <label htmlFor="quote-fob" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                Base FOB (€/t)
              </label>
              <input
                id="quote-fob"
                name="base_fob_eur_per_t"
                type="number"
                min="1"
                value={baseFob}
                onChange={(e) => setBaseFob(e.target.value)}
                className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px] font-mono tabular-nums"
              />
            </div>

            <div>
              <label htmlFor="quote-margin" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                Target margin %
              </label>
              <input
                id="quote-margin"
                name="target_gross_margin_pct"
                type="number"
                min="0"
                max="80"
                value={marginPct}
                onChange={(e) => setMarginPct(e.target.value)}
                className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px] font-mono tabular-nums"
              />
            </div>

            <Button type="submit" disabled={quoteBusy} className="w-full">
              {quoteBusy ? "Calculating…" : "Calculate"}
            </Button>
          </div>

          <label
            htmlFor="quote-use-actual"
            className="inline-flex items-center gap-2 text-[12.5px] text-[#52525B] cursor-pointer"
          >
            <input
              id="quote-use-actual"
              name="use_actual_see"
              type="checkbox"
              checked={useActual}
              onChange={(e) => {
                const next = e.target.checked;
                setUseActual(next);
                runQuote(undefined, { useActual: next });
              }}
            />
            Use verified actual emissions (uncheck to model marked-up default rates)
          </label>

          {quoteError && (
            <div className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-[12.5px] text-[#B91C1C]">
              {quoteError}
            </div>
          )}
        </form>

        {quoteResult && (
          <div className="border-t border-[#EFEFF2] grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] bg-[#FAFAFB]/60">
            <div className="p-6 flex flex-col">
              <div className="text-[12px] font-medium text-[#71717A]">CBAM fee / tonne</div>
              <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.025em] tabular-nums text-[#111827]">
                €{formatNum(quoteResult.cbam_exposure_eur_per_t, 2)}
              </div>
              <div className="mt-auto pt-1.5 text-[11.5px] text-[#71717A] tabular-nums">
                ±20% ETS: €{formatNum(quoteResult.cbam_exposure_ets_minus_20_eur_per_t, 2)} – €{formatNum(quoteResult.cbam_exposure_ets_plus_20_eur_per_t, 2)}
              </div>
            </div>

            <div className="p-6 flex flex-col">
              <div className="text-[12px] font-medium text-[#71717A]">Break-even FOB</div>
              <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.025em] tabular-nums text-[#111827]">
                €{formatNum(quoteResult.min_fob_break_even_eur_per_t, 2)}
              </div>
              <div className="mt-auto pt-1.5 text-[11.5px] text-[#71717A]">
                Direct fee pass-through
              </div>
            </div>

            <div className="p-6 flex flex-col bg-[#ECFDF5]/45">
              <div className="flex items-center justify-between gap-2 flex-nowrap">
                <span className="text-[12px] font-medium text-[#065F46] whitespace-nowrap">Recommended FOB</span>
                <StatusDot tone="green">{marginPct}%</StatusDot>
              </div>
              <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.025em] tabular-nums text-[#047857]">
                €{formatNum(quoteResult.min_fob_margin_preserved_eur_per_t, 2)}
              </div>
              <div className="mt-auto pt-1.5 text-[11.5px] text-[#065F46]/80 tabular-nums">
                At +20% ETS: €{formatNum(quoteResult.quote_at_ets_plus_20_eur_per_t, 2)}
              </div>
            </div>

            <div className="p-6 flex flex-col">
              <div className="text-[12px] font-medium text-[#71717A]">Margin at risk</div>
              <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.025em] tabular-nums text-[#B45309]">
                −{formatNum(quoteResult.unadjusted_margin_erosion_pct_pts, 2)} pts
              </div>
              <div className="mt-auto pt-1.5 text-[11.5px] text-[#71717A] tabular-nums">
                Order total: {formatEur(quoteResult.total_cbam_exposure_eur, true)}
              </div>
            </div>
          </div>
        )}
      </Card>

      {/* Downstream BOM Card */}
      {isSteelRun && bomResult ? (
        <Card className="overflow-hidden">
          <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Downstream BOM
              </h2>
              <p className="mt-0.5 text-[12.5px] text-[#71717A]">
                Fasteners (CN 73181500) · Embedded emissions roll-up
              </p>
            </div>
            <div className="text-right">
              <div className="text-[11.5px] font-medium text-[#71717A]">Root intensity</div>
              <div className="text-[18px] font-semibold tracking-[-0.02em] font-mono tabular-nums text-[#111827]">
                {formatNum(bomResult.root_total_see_tco2_per_t, 2)}{" "}
                <span className="text-[12px] font-sans font-normal text-[#71717A]">tCO₂e/t</span>
              </div>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                  <th className="py-3 px-6 font-medium">Component</th>
                  <th className="py-3 px-4 font-medium">CN code</th>
                  <th className="py-3 px-4 font-medium">Rule</th>
                  <th className="py-3 px-4 font-medium text-right">Own</th>
                  <th className="py-3 px-4 font-medium text-right">Upstream</th>
                  <th className="py-3 px-6 font-medium text-right">Total (tCO₂e/t)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F4F4F5]">
                {bomResult.nodes.map((n) => {
                  const rule = scrapRuleLabel(n.scrap_class, n.node_type);
                  return (
                    <tr key={n.node_id} className="hover:bg-[#FAFAFB] transition-colors">
                      <td className="py-3.5 px-6 font-medium text-[#111827]">{n.name}</td>
                      <td className="py-3.5 px-4 font-mono text-[12.5px] text-[#52525B] tabular-nums">
                        {n.cn_code}
                      </td>
                      <td className="py-3.5 px-4">
                        <StatusDot tone={rule.tone}>{rule.label}</StatusDot>
                      </td>
                      <td className="py-3.5 px-4 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                        {formatNum(n.own_see_tco2_per_t, 2)}
                      </td>
                      <td className="py-3.5 px-4 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                        {formatNum(n.upstream_see_tco2_per_t, 2)}
                      </td>
                      <td className="py-3.5 px-6 text-right font-mono text-[12.5px] font-semibold tabular-nums text-[#111827]">
                        {formatNum(n.total_see_tco2_per_t, 2)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      ) : !isSteelRun ? (
        <Card className="p-6 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
              Downstream BOM
            </h2>
            <p className="mt-1 text-[13px] text-[#71717A]">
              No downstream aluminium assembly preset configured for this run. Secondary extruded profiles ship directly without downstream fastener roll-up.
            </p>
          </div>
          <StatusDot tone="neutral">Direct export</StatusDot>
        </Card>
      ) : null}
    </div>
  );
}
