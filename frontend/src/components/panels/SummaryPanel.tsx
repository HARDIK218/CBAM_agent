import { useEffect, useState } from "react";
import { ArrowRight, ArrowUpRight, CheckCircle2 } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  countryName,
  formatEur,
  formatGbp,
  formatNum,
  humanRoute,
  humanStatus,
  shortProductName,
} from "@/lib/utils";
import type { OverviewResponse, RunDetailResponse, UKCBAMResponse } from "@/types";

interface Props {
  overview: OverviewResponse;
  detail: RunDetailResponse;
  onNavigate: (tab: string) => void;
}

const BUYER_PALETTE = ["#18181B", "#52525B", "#A1A1AA", "#D4D4D8"];

function formatSignedGbp(val: string | number): string {
  const n = Number(val);
  const abs = formatGbp(Math.abs(n), true);
  return n < 0 ? `−${abs}` : n > 0 ? `+${abs}` : abs;
}

function topRoundedBarPath(x: number, y: number, w: number, h: number, r = 5): string {
  if (h <= 0) return "";
  const rad = Math.min(r, w / 2, h);
  return `M${x},${y + h} L${x},${y + rad} Q${x},${y} ${x + rad},${y} L${x + w - rad},${y} Q${x + w},${y} ${x + w},${y + rad} L${x + w},${y + h} Z`;
}

function computeNiceScale(maxValue: number): { max: number; ticks: number[] } {
  const safeMax = Math.max(maxValue, 0.25);
  const stepCandidates = [0.25, 0.5, 1, 1.5, 2, 2.5, 5];
  const step = stepCandidates.find((s) => safeMax / s <= 4.2) ?? Math.ceil(safeMax / 4);
  const top = Math.ceil(safeMax / step) * step;
  const ticks: number[] = [];
  for (let v = 0; v <= top + 1e-9; v += step) {
    ticks.push(Number(v.toFixed(2)));
  }
  return { max: top, ticks };
}

export function SummaryPanel({ overview, detail, onNavigate }: Props) {
  const [regime, setRegime] = useState<"EU" | "UK">("EU");
  const [ukData, setUkData] = useState<UKCBAMResponse | null>(null);
  const [ukError, setUkError] = useState<string | null>(null);
  const [hoveredBar, setHoveredBar] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    if (regime === "UK") {
      setUkError(null);
      api
        .getUKCBAM(detail.summary.id, "2027-Q1")
        .then((res) => {
          if (active) setUkData(res);
        })
        .catch((e) => {
          if (active) setUkError((e as Error).message);
        });
    }
    return () => {
      active = false;
    };
  }, [regime, detail.summary.id]);

  const { summary, regulatory, emissions, shipments, precursor_items, installation } = detail;
  const actualEur = Number(summary.actual_liability_eur);
  const defaultEur = Number(summary.default_liability_eur);
  const savingsEur = Number(summary.savings_eur);
  const savingsPct = defaultEur > 0 ? Math.round((savingsEur / defaultEur) * 100) : 0;
  const netOut = Math.max(Number(summary.total_net_output_tonnes), 1);

  const precursorSee = Number(emissions.precursor_emissions_tco2) / netOut;
  const ownDirectSee = Math.max(0, Number(emissions.actual_direct_see) - precursorSee);
  const directSee = Number(emissions.actual_direct_see);
  const indirectSee = Number(emissions.actual_indirect_see);
  const sefaSee = Number(emissions.sefa_deduction);
  const chargeableActualSee = Number(emissions.chargeable_actual_see);
  const chargeableDefaultSee = Number(emissions.chargeable_default_see);

  const checksDone =
    (Math.abs(Number(detail.mass_balance.error_pct)) <= 3 ? 1 : 0) +
    (precursor_items.every((p) => !p.used_default_fallback) ? 1 : 0) +
    (summary.open_blockers === 0 && summary.open_warnings === 0 ? 1 : 0);
  const readinessPct = Math.round((checksDone / 3) * 100);
  const pendingEur = Number(summary.missing_precursor_penalty_eur);
  const actionCount = summary.open_blockers + summary.open_warnings;
  const totalShipped = shipments.reduce((acc, s) => acc + Number(s.quantity_tonnes), 0) || 1;
  const hasExempt = shipments.some((s) => s.de_minimis_exempt);

  const isUK = regime === "UK" && ukData !== null;

  // Apples-to-apples regime-aware bar comparison (post-SEFA for EU; direct-only for UK)
  const bars = isUK
    ? [
        { label: "Own plant", value: ownDirectSee, color: "#111827", hint: "Direct fuel & process" },
        { label: "Suppliers", value: precursorSee, color: "#52525B", hint: "Tier-2 embedded direct" },
        { label: "Taxable direct", value: directSee, color: "#059669", hint: "No UK free allowance deduction" },
        { label: "UK default", value: Number(regulatory.base_default_direct_see), color: "#D4D4D8", hint: "Reference direct default" },
      ]
    : [
        { label: "Own plant", value: ownDirectSee, color: "#111827", hint: "Direct fuel & process" },
        { label: "Suppliers", value: precursorSee, color: "#52525B", hint: "Tier-2 embedded direct" },
        { label: "Free allow.", value: sefaSee, color: "#10B981", hint: `Benchmark × ${regulatory.cbam_factor}` },
        { label: "Your net", value: chargeableActualSee, color: "#059669", hint: "Net chargeable rate" },
        { label: "EU default", value: chargeableDefaultSee, color: "#D4D4D8", hint: "Net of free allowance (+mark-up)" },
      ];

  const { max: maxVal, ticks: yTicks } = computeNiceScale(Math.max(...bars.map((b) => b.value), 0.5));
  const chartW = 560;
  const chartH = 226;
  const padL = 36;
  const padR = 12;
  const padT = 18;
  const padB = 34;
  const plotW = chartW - padL - padR;
  const plotH = chartH - padT - padB;
  const slotW = plotW / bars.length;
  const barW = Math.min(48, slotW * 0.5);

  const feePerTonneActualEur = actualEur / netOut;
  const feePerTonneDefaultEur = defaultEur / netOut;

  return (
    <div className="space-y-7">
      {/* Executive Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
              {shortProductName(summary.cn_code)}
            </h1>
            <StatusDot
              tone={
                summary.status === "APPROVED"
                  ? "green"
                  : summary.open_blockers > 0
                  ? "red"
                  : "amber"
              }
            >
              {humanStatus(summary.status)}
            </StatusDot>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{summary.reporting_period}</span>
            <span>·</span>
            <span>{humanRoute(summary.production_route)}</span>
            <span>·</span>
            <span className="font-mono text-[12px] text-[#52525B]">{summary.cn_code}</span>
            {installation?.city && (
              <>
                <span>·</span>
                <span>{installation.city}</span>
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="inline-flex rounded-lg bg-[#EFEFF2] p-0.5">
            {(["EU", "UK"] as const).map((r) => (
              <button
                key={r}
                onClick={() => {
                  setHoveredBar(null);
                  setRegime(r);
                }}
                className={`rounded-md px-3.5 py-1.5 text-[12.5px] font-medium cursor-pointer transition-all ${
                  regime === r
                    ? "bg-white text-[#111827] shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                    : "text-[#52525B] hover:text-[#111827]"
                }`}
              >
                {r}
              </button>
            ))}
          </div>
          <Button onClick={() => onNavigate("files_rules")}>
            Export files <ArrowRight className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Unified Mercury/Stripe KPI Strip */}
      {regime === "EU" ? (
        <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
          <div className="p-6">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12.5px] font-medium text-[#71717A]">Net savings</span>
              <span className="rounded-full bg-[#ECFDF5] px-2 py-0.5 text-[11px] font-semibold text-[#047857] tabular-nums">
                {savingsPct}% saved
              </span>
            </div>
            <div className="mt-2.5 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {formatEur(savingsEur, true)}
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A] tabular-nums">
              {formatEur(overview.total_savings_eur, true)} across portfolio
            </div>
          </div>

          <div className="p-6">
            <div className="text-[12.5px] font-medium text-[#71717A]">Estimated fee</div>
            <div className="mt-2.5 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {formatEur(actualEur, true)}
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A] tabular-nums">
              {formatEur(defaultEur, true)} at EU default
            </div>
          </div>

          <div className="p-6">
            <div className="text-[12.5px] font-medium text-[#71717A]">Carbon intensity</div>
            <div className="mt-2.5 flex items-baseline gap-1.5">
              <span className="text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
                {formatNum(emissions.actual_direct_see, 2)}
              </span>
              <span className="text-[12.5px] text-[#71717A]">tCO₂e/t</span>
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A]">
              {regulatory.indirect_in_scope ? "Direct + electricity" : "Direct emissions"}
            </div>
          </div>

          <div className="p-6 flex flex-col justify-between">
            <div className="flex items-center justify-between">
              <span className="text-[12.5px] font-medium text-[#71717A]">Readiness</span>
              <span className="text-[13px] font-semibold tabular-nums text-[#111827]">
                {readinessPct}%
              </span>
            </div>
            <div className="my-3 h-1.5 w-full rounded-full bg-[#F4F4F5] overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ease-out ${readinessPct === 100 ? "bg-[#10B981]" : "bg-[#F59E0B]"}`}
                style={{ width: `${Math.max(10, readinessPct)}%` }}
              />
            </div>
            <div className="text-[12px]">
              {pendingEur > 0 ? (
                <button
                  onClick={() => onNavigate("suppliers")}
                  className="font-medium text-[#B45309] hover:text-[#92400E] inline-flex items-center gap-0.5 cursor-pointer"
                >
                  {formatEur(pendingEur, true)} pending <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              ) : actionCount > 0 ? (
                <button
                  onClick={() => onNavigate("review")}
                  className="font-medium text-[#111827] hover:underline inline-flex items-center gap-0.5 cursor-pointer"
                >
                  {actionCount} item to review <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              ) : (
                <span className="inline-flex items-center gap-1 font-medium text-[#047857]">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Ready to release
                </span>
              )}
            </div>
          </div>
        </Card>
      ) : ukError ? (
        <div className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-5 py-4 text-[13px] text-[#B91C1C]">
          {ukError}
        </div>
      ) : !ukData ? (
        <Card className="p-8 text-[13px] text-[#71717A]">Loading UK CBAM figures…</Card>
      ) : (
        <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
          <div className="p-6">
            <div className="text-[12.5px] font-medium text-[#71717A]">UK fee ({ukData.period_key})</div>
            <div className="mt-2.5 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {formatGbp(ukData.net_uk_liability_gbp, true)}
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A] tabular-nums">
              {ukData.uk_threshold_exempt ? "Below £50,000 threshold" : `£${Number(ukData.effective_tax_per_tonne_gbp).toFixed(2)} / tonne`}
            </div>
          </div>
          <div className="p-6">
            <div className="text-[12.5px] font-medium text-[#71717A]">HMRC rate</div>
            <div className="mt-2.5 flex items-baseline gap-1">
              <span className="text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
                £{Number(ukData.effective_tax_rate_gbp_per_tco2).toFixed(2)}
              </span>
              <span className="text-[12.5px] text-[#71717A]">/tCO₂e</span>
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A]">Direct emissions only</div>
          </div>
          <div className="p-6">
            <div className="text-[12.5px] font-medium text-[#71717A]">EU equivalent</div>
            <div className="mt-2.5 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {formatGbp(ukData.eu_liability_gbp_equivalent, true)}
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A] tabular-nums">
              {formatEur(ukData.eu_liability_eur_equivalent, true)} · EUR/GBP {ukData.eur_to_gbp_rate}
            </div>
          </div>
          <div className="p-6">
            <div className="text-[12.5px] font-medium text-[#71717A]">UK vs. EU</div>
            <div
              className={`mt-2.5 text-[30px] font-semibold tracking-[-0.03em] tabular-nums ${
                Number(ukData.delta_uk_minus_eu_gbp) <= 0 ? "text-[#047857]" : "text-[#DC2626]"
              }`}
            >
              {formatSignedGbp(ukData.delta_uk_minus_eu_gbp)}
            </div>
            <div className="mt-1.5 text-[12px] text-[#71717A]">Live 1 Jan 2027</div>
          </div>
        </Card>
      )}

      {/* Main Grid: Grounded Regime-Aware Chart + Statement */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7 p-6">
          <div className="flex items-start justify-between gap-4 mb-5">
            <div>
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Emissions comparison
              </h2>
              <p className="mt-0.5 text-[12.5px] text-[#71717A]">
                {isUK
                  ? "tCO₂e per tonne · Direct emissions (UK basis)"
                  : "tCO₂e per tonne · Net of free allowance"}
              </p>
            </div>
            <div className="text-right text-[12px] text-[#71717A] tabular-nums shrink-0">
              {hoveredBar !== null ? (
                <div className="font-medium text-[#111827]">
                  {bars[hoveredBar].label}: {bars[hoveredBar].value.toFixed(3)} tCO₂e/t
                  <span className="ml-2 text-[#71717A] font-normal">
                    {bars[hoveredBar].hint}
                  </span>
                </div>
              ) : isUK ? (
                <span>HMRC £{Number(ukData.effective_tax_rate_gbp_per_tco2).toFixed(2)}/tCO₂e</span>
              ) : (
                <span>ETS €{Number(summary.ets_price_eur).toFixed(0)}/t</span>
              )}
            </div>
          </div>

          <svg viewBox={`0 0 ${chartW} ${chartH}`} className="w-full h-auto" aria-label="Emissions intensity comparison chart">
            {yTicks.map((tick, i) => {
              const y = padT + plotH - (tick / maxVal) * plotH;
              return (
                <g key={tick}>
                  <line
                    x1={padL}
                    x2={chartW - padR}
                    y1={y}
                    y2={y}
                    stroke={i === 0 ? "#D4D4D8" : "#F4F4F5"}
                  />
                  <text
                    x={padL - 8}
                    y={y + 3.5}
                    textAnchor="end"
                    fill="#A1A1AA"
                    fontSize="10.5"
                    fontFamily="Inter, sans-serif"
                  >
                    {Number.isInteger(tick) ? tick.toFixed(0) : tick.toFixed(1)}
                  </text>
                </g>
              );
            })}

            {bars.map((b, idx) => {
              const cx = padL + idx * slotW + slotW / 2;
              const x = cx - barW / 2;
              const h = b.value > 0 ? Math.max(2, (b.value / maxVal) * plotH) : 0;
              const y = padT + plotH - h;
              const dimmed = hoveredBar !== null && hoveredBar !== idx;
              return (
                <g
                  key={b.label}
                  role="button"
                  tabIndex={0}
                  aria-label={`${b.label}: ${b.value.toFixed(3)} tonnes CO2e per tonne`}
                  onMouseEnter={() => setHoveredBar(idx)}
                  onMouseLeave={() => setHoveredBar(null)}
                  onFocus={() => setHoveredBar(idx)}
                  onBlur={() => setHoveredBar(null)}
                  className="cursor-pointer focus:outline-none"
                >
                  {/* Transparent hit target across entire column for effortless hover */}
                  <rect x={cx - slotW / 2} y={padT} width={slotW} height={plotH + padB} fill="transparent" />
                  {h > 0 && (
                    <path
                      d={topRoundedBarPath(x, y, barW, h, 5)}
                      fill={b.color}
                      opacity={dimmed ? 0.4 : 1}
                      className="animate-bar-rise"
                      style={{
                        animationDelay: `${idx * 45}ms`,
                        transition: "opacity 0.15s ease",
                      }}
                    />
                  )}
                  <text
                    x={cx}
                    y={h > 0 ? y - 7 : padT + plotH - 8}
                    textAnchor="middle"
                    fill={b.value === 0 ? "#A1A1AA" : "#18181B"}
                    fontSize="11"
                    fontWeight="600"
                    fontFamily="Inter, sans-serif"
                  >
                    {b.value.toFixed(2)}
                  </text>
                  <text
                    x={cx}
                    y={chartH - 12}
                    textAnchor="middle"
                    fill="#71717A"
                    fontSize="11"
                    fontWeight="500"
                  >
                    {b.label}
                  </text>
                </g>
              );
            })}
          </svg>
        </Card>

        {/* High-Signal Statement Card */}
        <Card className="lg:col-span-5 p-6 flex flex-col justify-between">
          <div>
            <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
              Rate breakdown
            </h2>
            <p className="mt-0.5 text-[12.5px] text-[#71717A]">
              Per tonne · {shortProductName(summary.cn_code)}
            </p>

            {isUK ? (
              <div className="mt-5 divide-y divide-[#F4F4F5] text-[13px]">
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#52525B]">Direct emissions</span>
                  <span className="font-mono tabular-nums text-[#111827]">{directSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#71717A]">Indirect (excluded)</span>
                  <span className="font-mono tabular-nums text-[#A1A1AA]">{indirectSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#52525B]">HMRC tax rate</span>
                  <span className="font-mono tabular-nums text-[#111827]">£{Number(ukData.effective_tax_rate_gbp_per_tco2).toFixed(2)} /tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between font-semibold">
                  <span className="text-[#111827]">UK fee per tonne</span>
                  <span className="font-mono tabular-nums text-[#111827]">£{Number(ukData.effective_tax_per_tonne_gbp).toFixed(2)}</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#71717A]">EU fee per tonne</span>
                  <span className="font-mono tabular-nums text-[#71717A]">{formatEur(feePerTonneActualEur)}</span>
                </div>
              </div>
            ) : (
              <div className="mt-5 divide-y divide-[#F4F4F5] text-[13px]">
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#52525B]">Own plant</span>
                  <span className="font-mono tabular-nums text-[#111827]">{ownDirectSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#52525B]">Upstream suppliers</span>
                  <span className="font-mono tabular-nums text-[#111827]">{precursorSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#52525B]">Free allowance</span>
                  <span className="font-mono tabular-nums text-[#047857]">−{sefaSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between font-semibold">
                  <span className="text-[#111827]">Net chargeable</span>
                  <span className="font-mono tabular-nums text-[#111827]">{chargeableActualSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#71717A]">Default (net)</span>
                  <span className="font-mono tabular-nums text-[#71717A]">{chargeableDefaultSee.toFixed(3)} tCO₂e</span>
                </div>
                <div className="py-2.5 flex justify-between">
                  <span className="text-[#52525B]">Fee per tonne</span>
                  <span className="font-mono tabular-nums text-[#111827]">
                    {formatEur(feePerTonneActualEur)}{" "}
                    <span className="text-[#A1A1AA] text-[11.5px]">vs {formatEur(feePerTonneDefaultEur)}</span>
                  </span>
                </div>
              </div>
            )}
          </div>

          <div className="mt-4 pt-3.5 border-t border-[#EFEFF2] flex items-center justify-between text-[12.5px]">
            <span className="text-[#71717A]">Liable volume</span>
            <span className="font-semibold tabular-nums text-[#111827]">
              {formatNum(summary.total_net_output_tonnes, 0)} t exported
            </span>
          </div>
        </Card>
      </div>

      {/* Buyers Table */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
              Buyers
            </h2>
            <span className="text-[12.5px] text-[#71717A] tabular-nums">
              {formatNum(totalShipped, 0)} t{hasExempt ? " incl. exempt" : ""}
              {isUK ? " · What-if UK basis" : ""}
            </span>
          </div>

          <div className="flex items-center gap-4">
            <div className="hidden sm:flex items-center gap-2 text-[11.5px] text-[#71717A] tabular-nums">
              <div className="flex h-1.5 w-24 rounded-full overflow-hidden bg-[#F4F4F5] gap-px">
                {shipments.map((sh, i) => (
                  <div
                    key={sh.id}
                    title={`${sh.buyer_name}: ${Math.round((Number(sh.quantity_tonnes) / totalShipped) * 100)}%`}
                    style={{
                      width: `${(Number(sh.quantity_tonnes) / totalShipped) * 100}%`,
                      backgroundColor: BUYER_PALETTE[i % BUYER_PALETTE.length],
                    }}
                  />
                ))}
              </div>
              <span>Split</span>
            </div>
            <button
              onClick={() => onNavigate("files_rules")}
              className="text-[12.5px] font-medium text-[#111827] hover:underline cursor-pointer"
            >
              Download files →
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          {isUK ? (
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                  <th className="py-3 px-6 font-medium">Buyer</th>
                  <th className="py-3 px-4 font-medium text-right">Volume</th>
                  <th className="py-3 px-4 font-medium text-right">Customs value</th>
                  <th className="py-3 pl-8 pr-4 font-medium">Status</th>
                  <th className="py-3 px-4 font-medium text-right">UK fee</th>
                  <th className="py-3 px-6 font-medium text-right">EU equiv.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F4F4F5]">
                {ukData.shipment_comparisons.map((sc) => (
                  <tr key={sc.shipment_id} className="hover:bg-[#FAFAFB] transition-colors">
                    <td className="py-3.5 px-6">
                      <div className="font-medium text-[#111827]">{sc.buyer_name}</div>
                      <div className="text-[12px] text-[#71717A]">{countryName(sc.buyer_country)}</div>
                    </td>
                    <td className="py-3.5 px-4 text-right tabular-nums text-[#3F3F46]">
                      {formatNum(sc.quantity_tonnes, 0)} t
                    </td>
                    <td className="py-3.5 px-4 text-right tabular-nums text-[#3F3F46]">
                      {formatGbp(sc.uk_customs_value_gbp, true)}
                    </td>
                    <td className="py-3.5 pl-8 pr-4">
                      <StatusDot tone={sc.uk_threshold_exempt ? "neutral" : "green"}>
                        {sc.uk_threshold_exempt ? "Exempt" : "Liable"}
                      </StatusDot>
                    </td>
                    <td className="py-3.5 px-4 text-right font-medium tabular-nums text-[#111827]">
                      {formatGbp(sc.uk_liability_gbp, true)}
                    </td>
                    <td className="py-3.5 px-6 text-right tabular-nums text-[#71717A]">
                      {formatGbp(sc.eu_liability_gbp_equiv, true)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                  <th className="py-3 px-6 font-medium">Buyer</th>
                  <th className="py-3 px-4 font-medium">EORI</th>
                  <th className="py-3 px-4 font-medium text-right">Volume</th>
                  <th className="py-3 pl-8 pr-4 font-medium">Status</th>
                  <th className="py-3 px-4 font-medium text-right">Fee</th>
                  <th className="py-3 px-6 font-medium text-right">Saved</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F4F4F5]">
                {shipments.map((sh) => (
                  <tr key={sh.id} className="hover:bg-[#FAFAFB] transition-colors">
                    <td className="py-3.5 px-6">
                      <div className="font-medium text-[#111827]">{sh.buyer_name}</div>
                      <div className="text-[12px] text-[#71717A]">{countryName(sh.buyer_country)}</div>
                    </td>
                    <td className="py-3.5 px-4 font-mono text-[12px] text-[#52525B]">
                      {sh.buyer_eori}
                    </td>
                    <td className="py-3.5 px-4 text-right tabular-nums text-[#3F3F46]">
                      {formatNum(sh.quantity_tonnes, 0)} t
                    </td>
                    <td className="py-3.5 pl-8 pr-4">
                      <StatusDot tone={sh.de_minimis_exempt ? "neutral" : "green"}>
                        {sh.de_minimis_exempt ? "Exempt" : "Liable"}
                      </StatusDot>
                    </td>
                    <td className="py-3.5 px-4 text-right tabular-nums text-[#3F3F46]">
                      {sh.de_minimis_exempt ? "€0" : formatEur(sh.allocated_actual_eur, true)}
                    </td>
                    <td
                      className={`py-3.5 px-6 text-right tabular-nums ${
                        sh.de_minimis_exempt ? "text-[#A1A1AA]" : "font-semibold text-[#047857]"
                      }`}
                    >
                      {sh.de_minimis_exempt ? "—" : formatEur(sh.allocated_savings_eur, true)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </Card>
    </div>
  );
}
