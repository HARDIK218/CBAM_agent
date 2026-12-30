import React, { useEffect, useState } from "react";
import { Download, FileJson, Lock, Search, X } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  countryName,
  formatDate,
  formatEur,
  formatNum,
  humanCategory,
  humanMaterial,
  humanRoute,
  humanSector,
  shortProductName,
} from "@/lib/utils";
import type { RegulatoryQueryResponse, RegulatoryTablesResponse, RunDetailResponse } from "@/types";

const QUICK_PROMPTS = [
  "Are indirect electricity emissions excluded under Annex II?",
  "Which goods are excluded from the 50-tonne exemption?",
  "Explain the 5% materiality threshold and 22-element monitoring plan.",
];

function formatCitationText(raw: string): string {
  return raw
    .replace(/\btCO2e\b/g, "tCO₂e")
    .replace(/\btCO2\b/g, "tCO₂")
    .replace(/\bCO2\b/g, "CO₂")
    .replace(/\bAluminum\b/g, "Aluminium")
    .replace(/\bFertilizers\b/g, "Fertilisers")
    .replace(/\bFertilizer\b/g, "Fertiliser");
}

function formatBillNo(raw: string): string {
  return /^SB[\s-]/i.test(raw) ? raw : `SB ${raw}`;
}

function humanCadence(raw: string): string {
  const clean = raw.replace(/_/g, " ").toLowerCase();
  return clean.charAt(0).toUpperCase() + clean.slice(1);
}

export function BuyersRulesPanel({ detail }: { detail: RunDetailResponse }) {
  const [section, setSection] = useState<"packets" | "rules">("packets");
  const [question, setQuestion] = useState("");
  const [ragResult, setRagResult] = useState<RegulatoryQueryResponse | null>(null);
  const [ragError, setRagError] = useState<string | null>(null);
  const [tables, setTables] = useState<RegulatoryTablesResponse | null>(null);
  const [tablesError, setTablesError] = useState<string | null>(null);
  const [rateTab, setRateTab] = useState<"eu" | "uk" | "ets" | "factors">("eu");
  const [yearFilter, setYearFilter] = useState<number | "all">(2026);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    let mounted = true;
    api
      .getRegulatoryTables()
      .then((res) => {
        if (mounted) setTables(res);
      })
      .catch((err) => {
        if (mounted) setTablesError((err as Error).message);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const ask = async (e?: React.FormEvent, preset?: string) => {
    if (e) e.preventDefault();
    const q = (preset ?? question).trim();
    if (!q) return;
    setQuestion(q);
    setSearching(true);
    setRagError(null);
    try {
      setRagResult(await api.queryRegulatory(q));
    } catch (err) {
      setRagError((err as Error).message);
    } finally {
      setSearching(false);
    }
  };

  const liableCount = detail.shipments.filter((s) => !s.de_minimis_exempt).length;
  const exemptCount = detail.shipments.filter((s) => s.de_minimis_exempt).length;
  const totalTonnes = detail.shipments.reduce((sum, s) => sum + Number(s.quantity_tonnes), 0);
  const liableTonnes = detail.shipments
    .filter((s) => !s.de_minimis_exempt)
    .reduce((sum, s) => sum + Number(s.quantity_tonnes), 0);
  const exemptTonnes = totalTonnes - liableTonnes;
  const totalSavings = detail.shipments.reduce((sum, s) => sum + Number(s.allocated_savings_eur), 0);

  const euRows = (tables?.cbam_regulatory_tables ?? []).filter(
    (r) => yearFilter === "all" || r.reporting_year === yearFilter
  );

  return (
    <div className="space-y-7">
      {/* Clean Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
            Buyer Files &amp; Rules
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{detail.summary.reporting_period}</span>
            <span>·</span>
            <span>Isolated packets &amp; reference tables</span>
          </div>
        </div>

        <div className="inline-flex rounded-lg bg-[#EFEFF2] p-0.5" role="group" aria-label="View section">
          {(["packets", "rules"] as const).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setSection(s)}
              className={`rounded-md px-3.5 py-1.5 text-[12.5px] font-medium cursor-pointer transition-all whitespace-nowrap ${
                section === s
                  ? "bg-white text-[#111827] shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                  : "text-[#52525B] hover:text-[#111827]"
              }`}
            >
              {s === "packets" ? "Buyer files" : "Rules & rates"}
            </button>
          ))}
        </div>
      </div>

      {section === "packets" ? (
        <div className="space-y-6">
          {/* Unified 4-Column KPI Strip */}
          <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
            <div className="p-6 flex flex-col">
              <div className="min-h-[24px] flex items-center text-[12.5px] font-medium text-[#71717A]">
                Buyers
              </div>
              <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
                {detail.shipments.length}
              </div>
              <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
                {liableCount} liable · {exemptCount} exempt
              </div>
            </div>

            <div className="p-6 flex flex-col">
              <div className="min-h-[24px] flex items-center text-[12.5px] font-medium text-[#71717A]">
                Shipped volume
              </div>
              <div className="mt-2 flex items-baseline gap-1.5">
                <span className="text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
                  {formatNum(totalTonnes, 0)}
                </span>
                <span className="text-[12.5px] text-[#71717A]">t</span>
              </div>
              <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
                {exemptTonnes > 0
                  ? `${formatNum(liableTonnes, 0)} t liable · ${formatNum(exemptTonnes, 0)} t exempt`
                  : "Across active shipments"}
              </div>
            </div>

            <div className="p-6 flex flex-col">
              <div className="min-h-[24px] flex items-center text-[12.5px] font-medium text-[#71717A]">
                Buyer savings
              </div>
              <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#047857]">
                {formatEur(totalSavings, true)}
              </div>
              <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
                vs. default penalties
              </div>
            </div>

            <div className="p-6 flex flex-col">
              <div className="min-h-[24px] flex items-center justify-between gap-2 flex-nowrap">
                <span className="text-[12.5px] font-medium text-[#71717A] whitespace-nowrap">Portal pack</span>
                <StatusDot tone="green">Ready</StatusDot>
              </div>
              <div className="mt-2 text-[26px] font-semibold tracking-[-0.03em] text-[#111827] leading-tight">
                O3CI JSON
              </div>
              <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
                No buyer names included
              </div>
            </div>
          </Card>

          {/* EU Operator Portal Card */}
          <Card className="px-6 py-5 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                  EU Operator Portal submission
                </h2>
                <StatusDot tone="neutral">No buyer names</StatusDot>
              </div>
              <p className="text-[13px] text-[#71717A]">
                Installation details, monitoring plan version, verified emissions intensity, and evidence manifest.
              </p>
            </div>
            <a href={api.o3ciExportUrl(detail.summary.id)}>
              <Button variant="outline">
                <FileJson className="h-3.5 w-3.5" /> Download JSON
              </Button>
            </a>
          </Card>

          {/* Buyer Packets Card */}
          <Card className="overflow-hidden">
            <div className="px-6 py-4 border-b border-[#EFEFF2] flex items-center justify-between">
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Buyer packets
              </h2>
              <span className="text-[12.5px] text-[#71717A] tabular-nums">
                {detail.shipments.length} buyer{detail.shipments.length === 1 ? "" : "s"}
              </span>
            </div>

            {detail.shipments.length === 0 ? (
              <div className="px-6 py-10 text-center text-[13px] text-[#71717A]">
                No shipments recorded for this run yet.
              </div>
            ) : (
              <div className="divide-y divide-[#F4F4F5]">
                {detail.shipments.map((sh) => (
                  <div
                    key={sh.id}
                    className="px-6 py-5 flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4 hover:bg-[#FAFAFB] transition-colors"
                  >
                    <div className="min-w-0 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <span className="font-mono text-[11px] font-semibold bg-[#F4F4F6] border border-[#E4E4E7] rounded-md px-1.5 py-0.5 text-[#18181B]">
                          {sh.buyer_country}
                        </span>
                        <span className="text-[14px] font-semibold text-[#111827]">
                          {sh.buyer_name}
                        </span>
                        <StatusDot tone={sh.de_minimis_exempt ? "neutral" : "green"}>
                          {sh.de_minimis_exempt ? "Exempt" : "Liable"}
                        </StatusDot>
                      </div>
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-[#71717A] tabular-nums">
                        <span className="font-mono text-[#52525B] whitespace-nowrap">{sh.buyer_eori}</span>
                        <span className="whitespace-nowrap">{countryName(sh.buyer_country)}</span>
                        <span className="whitespace-nowrap">{formatDate(sh.shipment_date)}</span>
                        <span className="font-mono whitespace-nowrap">{formatBillNo(sh.shipping_bill_no)}</span>
                        <span className="font-mono text-[#18181B] font-medium whitespace-nowrap">
                          {formatNum(sh.quantity_tonnes, 0)}{"\u00A0"}t
                        </span>
                        <span
                          className={`whitespace-nowrap ${
                            sh.de_minimis_exempt ? "text-[#71717A]" : "text-[#047857] font-medium"
                          }`}
                        >
                          {sh.de_minimis_exempt ? "€0 fee" : `${formatEur(sh.allocated_savings_eur, true)} saved`}
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <a href={api.downloadUrl(sh.id, "excel")}>
                        <Button size="sm" variant="outline">
                          <Download className="h-3.5 w-3.5" /> Buyer Excel
                        </Button>
                      </a>
                      <a href={api.downloadUrl(sh.id, "pdf")}>
                        <Button size="sm" variant="outline">
                          <Download className="h-3.5 w-3.5" /> Buyer PDF
                        </Button>
                      </a>
                      <a
                        href={api.downloadUrl(sh.id, "zip")}
                        title="Auditor NDA only — includes raw factory files and monitoring plan. Do not send to the buyer."
                      >
                        <Button size="sm" variant="danger">
                          <Lock className="h-3.5 w-3.5" /> Verifier ZIP (NDA)
                        </Button>
                      </a>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      ) : (
        <div className="space-y-6">
          {/* Guidance Search Card */}
          <Card className="p-6 space-y-4">
            <div>
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Guidance search
              </h2>
              <p className="mt-0.5 text-[12.5px] text-[#71717A]">
                Search official EU and UK CBAM guidance with legal citations
              </p>
            </div>

            <form onSubmit={ask} className="flex flex-col sm:flex-row gap-2.5">
              <div className="relative flex-1">
                <label htmlFor="guidance-search-input" className="sr-only">
                  Search CBAM guidance
                </label>
                <Search className="h-4 w-4 text-[#71717A] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="guidance-search-input"
                  name="guidance_query"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Ask about Annex II exclusions, 50 t threshold, 5% materiality, or UK CBAM…"
                  className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white pl-9 pr-3 text-[13px] placeholder:text-[#A1A1AA]"
                />
              </div>
              <Button type="submit" disabled={searching || !question.trim()}>
                {searching ? "Searching…" : "Search"}
              </Button>
            </form>

            <div className="flex flex-wrap gap-2">
              {QUICK_PROMPTS.map((p) => {
                const isActive = question.trim() === p;
                return (
                  <button
                    key={p}
                    type="button"
                    onClick={() => ask(undefined, p)}
                    className={`rounded-full border px-3 py-1 text-[12px] transition-colors cursor-pointer ${
                      isActive
                        ? "border-[#111827] bg-[#111827] text-white"
                        : "border-[#E4E4E7] bg-[#FAFAFB] text-[#52525B] hover:border-[#A1A1AA] hover:text-[#111827]"
                    }`}
                  >
                    {p}
                  </button>
                );
              })}
            </div>

            {ragError && (
              <div className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-[13px] text-[#B91C1C]">
                {ragError}
              </div>
            )}

            {ragResult && (
              <div className="animate-popover-enter rounded-xl border border-[#E4E4E7] bg-[#FAFAFB] p-5 space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="text-[13px] text-[#18181B] leading-relaxed space-y-2">
                    {formatCitationText(ragResult.answer)
                      .split(/(?=Additional supporting guidance:)/i)
                      .map((para, idx) => (
                        <p key={idx} className={idx > 0 ? "text-[#52525B]" : ""}>
                          {para.trim()}
                        </p>
                      ))}
                  </div>
                  <button
                    type="button"
                    onClick={() => setRagResult(null)}
                    aria-label="Clear search result"
                    className="p-1 rounded-md text-[#71717A] hover:bg-[#EFEFF2] cursor-pointer shrink-0"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>

                {ragResult.citations.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-3 border-t border-[#E8E8EC]">
                    {ragResult.citations.map((c) => (
                      <div
                        key={c.chunk_id}
                        className="rounded-lg border border-[#E4E4E7] bg-white px-3.5 py-2.5 text-[12px]"
                      >
                        <div className="font-mono font-medium text-[#111827] text-[11.5px]">
                          {c.citation}
                        </div>
                        <div className="mt-0.5 text-[#71717A]">{c.topic}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </Card>

          {/* Reference Rate Tables Card */}
          <Card className="overflow-hidden">
            <div className="px-6 pt-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-6 overflow-x-auto">
                {[
                  { id: "eu", label: "EU defaults" },
                  { id: "uk", label: "UK rates" },
                  { id: "ets", label: "EU ETS" },
                  { id: "factors", label: "Fuel & grid factors" },
                ].map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setRateTab(t.id as "eu" | "uk" | "ets" | "factors")}
                    className={`pb-3 text-[13px] border-b-2 -mb-px cursor-pointer whitespace-nowrap transition-colors ${
                      rateTab === t.id
                        ? "border-[#111827] text-[#111827] font-semibold"
                        : "border-transparent text-[#71717A] hover:text-[#111827]"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              {rateTab === "eu" && (
                <div className="inline-flex rounded-lg bg-[#EFEFF2] p-0.5 mb-2.5" role="group" aria-label="Filter by year">
                  {([2026, 2027, 2028, "all"] as const).map((y) => (
                    <button
                      key={String(y)}
                      type="button"
                      onClick={() => setYearFilter(y)}
                      className={`rounded-md px-2.5 py-1 text-[11.5px] font-mono cursor-pointer transition-all ${
                        yearFilter === y
                          ? "bg-white text-[#111827] font-medium shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                          : "text-[#52525B] hover:text-[#111827]"
                      }`}
                    >
                      {y === "all" ? "All" : y}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {tablesError ? (
              <div className="p-6 text-[13px] text-[#B91C1C]">{tablesError}</div>
            ) : !tables ? (
              <div className="py-14 text-center text-[13px] text-[#71717A]">
                Loading reference tables…
              </div>
            ) : rateTab === "eu" ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead>
                    <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                      <th className="py-3 px-6 font-medium">Product</th>
                      <th className="py-3 px-3 font-medium">Year</th>
                      <th className="py-3 px-3 font-medium">Route</th>
                      <th className="py-3 px-3 font-medium">Indirect</th>
                      <th className="py-3 px-3 font-medium text-right whitespace-nowrap">Default (tCO₂e/t)</th>
                      <th className="py-3 px-3 font-medium text-right whitespace-nowrap">Mark-up</th>
                      <th className="py-3 px-6 font-medium text-right whitespace-nowrap">SEFA (Act / Def)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F4F4F5]">
                    {euRows.map((r, i) => (
                      <tr key={i} className="hover:bg-[#FAFAFB] transition-colors">
                        <td className="py-3.5 px-6">
                          <div className="font-medium text-[#111827]">{shortProductName(r.cn_code)}</div>
                          <div className="text-[11.5px] text-[#71717A] font-mono">
                            {humanSector(r.sector)} · {r.cn_code}
                          </div>
                        </td>
                        <td className="py-3.5 px-3 font-mono text-[12.5px] tabular-nums text-[#52525B]">
                          {r.reporting_year}
                        </td>
                        <td className="py-3.5 px-3 text-[#52525B]">{humanRoute(r.production_route)}</td>
                        <td className="py-3.5 px-3 whitespace-nowrap">
                          <StatusDot tone={r.indirect_in_scope ? "amber" : "neutral"}>
                            {r.indirect_in_scope ? "In scope" : "Excluded"}
                          </StatusDot>
                        </td>
                        <td className="py-3.5 px-3 text-right font-mono text-[12.5px] tabular-nums text-[#111827]">
                          {Number(r.base_default_direct_see).toFixed(2)}
                        </td>
                        <td className="py-3.5 px-3 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                          +{Math.round(Number(r.default_markup_pct) * 100)}%
                        </td>
                        <td className="py-3.5 px-6 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                          {Number(r.cbam_benchmark_sefa_actual ?? r.cbam_benchmark_sefa).toFixed(3)}
                          {" / "}
                          {Number(r.cbam_benchmark_sefa_default ?? r.cbam_benchmark_sefa).toFixed(3)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : rateTab === "uk" ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead>
                    <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                      <th className="py-3 px-6 font-medium">Period</th>
                      <th className="py-3 px-4 font-medium">Sector</th>
                      <th className="py-3 px-4 font-medium text-right whitespace-nowrap">UK ETS ref (£/tCO₂)</th>
                      <th className="py-3 px-4 font-medium text-right whitespace-nowrap">Allowance adj.</th>
                      <th className="py-3 px-6 font-medium text-right whitespace-nowrap">Tax rate (£/tCO₂e)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F4F4F5]">
                    {(tables.uk_cbam_rates ?? []).map((u, i) => (
                      <tr key={i} className="hover:bg-[#FAFAFB] transition-colors">
                        <td className="py-3.5 px-6 font-mono text-[12.5px] font-medium text-[#111827]">
                          {u.period_key}
                        </td>
                        <td className="py-3.5 px-4 text-[#52525B]">{humanSector(u.sector)}</td>
                        <td className="py-3.5 px-4 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                          £{Number(u.uk_ets_ref_gbp_per_tco2).toFixed(2)}
                        </td>
                        <td className="py-3.5 px-4 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                          {Math.round(Number(u.free_allowance_adj_pct) * 100)}%
                        </td>
                        <td className="py-3.5 px-6 text-right font-mono text-[12.5px] font-semibold tabular-nums text-[#111827]">
                          £{Number(u.effective_tax_rate_gbp_per_tco2).toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : rateTab === "ets" ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead>
                    <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                      <th className="py-3 px-6 font-medium">Period</th>
                      <th className="py-3 px-4 font-medium">Cadence</th>
                      <th className="py-3 px-4 font-medium">Effective dates</th>
                      <th className="py-3 px-6 font-medium text-right whitespace-nowrap">Price (€/tCO₂)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F4F4F5]">
                    {tables.eu_ets_prices.map((p) => {
                      const isActivePeriod = p.period_key === detail.summary.reporting_period;
                      return (
                        <tr
                          key={p.period_key}
                          className={`transition-colors ${
                            isActivePeriod ? "bg-[#ECFDF5]/45" : "hover:bg-[#FAFAFB]"
                          }`}
                        >
                          <td className="py-3.5 px-6 font-mono text-[12.5px] font-medium text-[#111827] flex items-center gap-2">
                            <span>{p.period_key}</span>
                            {isActivePeriod && <StatusDot tone="green">Active</StatusDot>}
                          </td>
                          <td className="py-3.5 px-4 text-[#52525B]">{humanCadence(p.cadence)}</td>
                          <td className="py-3.5 px-4 font-mono text-[12px] text-[#71717A]">
                            {p.effective_from} → {p.effective_to}
                          </td>
                          <td className="py-3.5 px-6 text-right font-mono text-[12.5px] font-semibold tabular-nums text-[#111827]">
                            €{Number(p.price_eur_per_tco2).toFixed(2)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead>
                    <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                      <th className="py-3 px-6 font-medium">Material</th>
                      <th className="py-3 px-4 font-medium">Type</th>
                      <th className="py-3 px-4 font-medium text-right whitespace-nowrap">Heat value (GJ/t)</th>
                      <th className="py-3 px-4 font-medium text-right whitespace-nowrap">Factor (tCO₂e)</th>
                      <th className="py-3 px-6 font-medium">Lab cert</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F4F4F5]">
                    {tables.emission_factors.map((e) => (
                      <tr key={e.factor_code} className="hover:bg-[#FAFAFB] transition-colors">
                        <td className="py-3.5 px-6 font-medium text-[#111827]">
                          {humanMaterial(e.factor_code)}
                        </td>
                        <td className="py-3.5 px-4 text-[#52525B]">{humanCategory(e.category)}</td>
                        <td className="py-3.5 px-4 text-right font-mono text-[12.5px] tabular-nums text-[#52525B]">
                          {e.default_ncv_gj_per_tonne && Number(e.default_ncv_gj_per_tonne) > 0
                            ? Number(e.default_ncv_gj_per_tonne).toFixed(2)
                            : "—"}
                        </td>
                        <td className="py-3.5 px-4 text-right font-mono text-[12.5px] font-semibold tabular-nums text-[#111827]">
                          {e.ef_tco2_per_mwh
                            ? `${Number(e.ef_tco2_per_mwh).toFixed(3)} t/MWh`
                            : e.process_ef_tco2_per_tonne
                            ? `${Number(e.process_ef_tco2_per_tonne).toFixed(3)} t/t`
                            : e.ef_tco2_per_gj
                            ? `${Number(e.ef_tco2_per_gj).toFixed(4)} t/GJ`
                            : "—"}
                        </td>
                        <td className="py-3.5 px-6">
                          <StatusDot tone={e.requires_ncv_lab_cert ? "amber" : "neutral"}>
                            {e.requires_ncv_lab_cert ? "Required" : "Optional"}
                          </StatusDot>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
