import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, ChevronDown, Download, X } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { MonitoringPlanElement, MonitoringPlanResponse, RunDetailResponse } from "@/types";

type FilterKey = "all" | "needs_input" | "overdue" | "complete";

const STREAM_REPLACEMENTS: Array<[RegExp, string]> = [
  [/\bIRON_STEEL\b/g, "Iron & Steel"],
  [/\bALUMINUM\b/g, "Aluminium"],
  [/\bSECONDARY_RECYCLED\b/g, "Secondary recycled"],
  [/\bPRIMARY_SMELTING\b/g, "Primary smelting"],
  [/\bFURNACE_OIL\b/g, "Furnace oil"],
  [/\bGRAPHITE_ELECTRODES\b/g, "Graphite electrodes"],
  [/\bGRID_ELECTRICITY\b/g, "Grid electricity"],
  [/\bINDIAN_STEAM_COAL\b/g, "Thermal coal"],
  [/\bIMPORTED_COKING_COAL\b/g, "Coking coal"],
  [/\bPET_COKE\b/g, "Pet coke"],
  [/\bLIMESTONE_FLUX\b/g, "Limestone flux"],
  [/\bCAPTIVE_SOLAR_PPA\b/g, "Captive solar (PPA)"],
  [/\bNATURAL_GAS\b/g, "Natural gas"],
  [/\bDIESEL\b/g, "Diesel"],
  [/\bAluminum\b/g, "Aluminium"],
  [/\.\./g, "."],
  [/ -> /g, " → "],
  [/deterministic SI unit normalizer \(Decimal\)/gi, "unit standardization"],
  [/SHA-256 immutable evidence vault/gi, "evidence vault"],
  [/LangGraph compliance pipeline/gi, "verification pipeline"],
  [/\btCO2e\b/g, "tCO₂e"],
  [/\btCO2\b/g, "tCO₂"],
  [/\bCO2\b/g, "CO₂"],
  [/(\d+\.\d{2})0000\b/g, "$1"],
];

function formatNarrative(raw: string): string {
  let out = raw;
  for (const [pattern, replacement] of STREAM_REPLACEMENTS) {
    out = out.replace(pattern, replacement);
  }
  out = out.replace(/(\b\d+\b) ([^().,;]+?)\(s\)/g, (_, num, word) => {
    const n = Number(num);
    return `${num} ${word}${n === 1 ? "" : "s"}`;
  });
  return out;
}

function statusMeta(status: MonitoringPlanElement["status"]): {
  tone: "green" | "amber" | "neutral";
  label: string;
} {
  if (status === "COMPLETE") return { tone: "green", label: "Complete" };
  if (status === "NEEDS_INPUT") return { tone: "amber", label: "Needs input" };
  return { tone: "neutral", label: "N/A" };
}

export function MonitoringPlanPanel({ detail }: { detail: RunDetailResponse }) {
  const [plan, setPlan] = useState<MonitoringPlanResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FilterKey>("all");

  const [editing, setEditing] = useState<MonitoringPlanElement | null>(null);
  const [statusVal, setStatusVal] = useState<MonitoringPlanElement["status"]>("COMPLETE");
  const [narrative, setNarrative] = useState("");
  const [meterId, setMeterId] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const statusSelectRef = useRef<HTMLSelectElement | null>(null);
  const editTriggerRefs = useRef<Record<number, HTMLButtonElement | null>>({});

  useEffect(() => {
    let mounted = true;
    setPlan(null);
    setLoadError(null);
    setEditing(null);
    setFeedback(null);
    setFilter("all");
    api
      .getMonitoringPlan(detail.summary.id)
      .then((res) => {
        if (mounted) setPlan(res);
      })
      .catch((err) => {
        if (mounted) setLoadError((err as Error).message);
      });
    return () => {
      mounted = false;
    };
  }, [detail.summary.id]);

  const closeEditor = (restoreFocus = false) => {
    const no = editing?.element_no;
    setEditing(null);
    if (restoreFocus && no !== undefined) {
      requestAnimationFrame(() => editTriggerRefs.current[no]?.focus());
    }
  };

  useEffect(() => {
    if (!editing) return;
    requestAnimationFrame(() => statusSelectRef.current?.focus());
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeEditor(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing?.element_no]);

  const startEdit = (el: MonitoringPlanElement) => {
    setEditing(el);
    setStatusVal(el.status);
    setNarrative(el.narrative);
    setMeterId(el.meter_id ?? "");
    setDueDate(el.meter_calibration_due_date ?? "");
    setFeedback(null);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setSaving(true);
    setFeedback(null);
    try {
      const updated = await api.updateMonitoringElement(detail.summary.id, editing.element_no, {
        status: statusVal,
        narrative,
        meter_id: meterId,
        meter_calibration_due_date: dueDate,
      });
      setPlan(updated);
      setFeedback({
        ok: true,
        text: `Element ${String(editing.element_no).padStart(2, "0")} updated · Plan saved as ${updated.version}.`,
      });
      setEditing(null);
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setSaving(false);
    }
  };

  if (loadError) {
    return (
      <div className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-5 py-4 text-[13px] text-[#B91C1C]">
        {loadError}
      </div>
    );
  }

  if (!plan) {
    return (
      <div className="py-20 text-center text-[13px] text-[#71717A]">
        Loading monitoring plan…
      </div>
    );
  }

  const coveredCount = plan.summary.complete_count + plan.summary.not_applicable_count;
  const overdueCount = plan.summary.overdue_meters_count;
  const needsInputCount = plan.summary.needs_input_count;
  const readyPct = Math.round(plan.summary.readiness_pct);

  const visibleElements = plan.elements.filter((el) => {
    if (filter === "needs_input") return el.status === "NEEDS_INPUT";
    if (filter === "overdue") return el.calibration_overdue;
    if (filter === "complete") return el.status === "COMPLETE" || el.status === "NOT_APPLICABLE_WITH_REASON";
    return true;
  });

  const filterOptions: Array<{ key: FilterKey; label: string; count: number }> = [
    { key: "all", label: "All", count: plan.summary.total_elements },
    { key: "needs_input", label: "Needs input", count: needsInputCount },
    { key: "overdue", label: "Overdue", count: overdueCount },
    { key: "complete", label: "Covered", count: coveredCount },
  ];

  return (
    <div className="space-y-7">
      {/* Clean Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
            Monitoring Plan
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{plan.reporting_period}</span>
            <span>·</span>
            <span className="font-mono text-[12.5px] text-[#52525B]">{plan.version}</span>
            <span>·</span>
            <span>English</span>
            <span>·</span>
            <span>{plan.retention_years}-year retention</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a href={api.monitoringExportUrl(detail.summary.id, "csv")}>
            <Button variant="outline">
              <Download className="h-3.5 w-3.5" /> CSV
            </Button>
          </a>
          <a href={api.monitoringExportUrl(detail.summary.id, "json")}>
            <Button variant="outline">
              <Download className="h-3.5 w-3.5" /> JSON
            </Button>
          </a>
          <a href={api.monitoringExportUrl(detail.summary.id, "pdf")}>
            <Button>
              <Download className="h-3.5 w-3.5" /> Export PDF
            </Button>
          </a>
        </div>
      </div>

      {/* Unified 4-Column KPI Strip */}
      <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-medium text-[#71717A]">Readiness</span>
            <StatusDot tone={readyPct === 100 && overdueCount === 0 ? "green" : "amber"}>
              {readyPct === 100 && overdueCount === 0 ? "Audit ready" : "In progress"}
            </StatusDot>
          </div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {readyPct}%
          </div>
          <div className="mt-auto pt-2.5 space-y-2">
            <div className="h-1.5 w-full rounded-full bg-[#F4F4F5] overflow-hidden">
              <div
                className="h-full rounded-full bg-[#059669] transition-all duration-500 ease-out"
                style={{ width: `${Math.min(100, Math.max(0, readyPct))}%` }}
              />
            </div>
            <div className="text-[12px] text-[#71717A] tabular-nums">
              {coveredCount} of {plan.summary.total_elements} elements covered
            </div>
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center text-[12.5px] font-medium text-[#71717A]">Complete</div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {plan.summary.complete_count}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {plan.summary.not_applicable_count} marked N/A with reason
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-medium text-[#71717A]">Needs input</span>
            {needsInputCount > 0 && <StatusDot tone="amber">Pending</StatusDot>}
          </div>
          <div
            className={`mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums ${
              needsInputCount > 0 ? "text-[#B45309]" : "text-[#111827]"
            }`}
          >
            {needsInputCount}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            {needsInputCount === 0 ? "No open sections" : "Requires operator note"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center justify-between gap-2 flex-nowrap">
            <span className="text-[12.5px] font-medium text-[#71717A] whitespace-nowrap">Overdue meters</span>
            <StatusDot tone={overdueCount > 0 ? "red" : "green"}>
              {overdueCount > 0 ? "Due" : "Current"}
            </StatusDot>
          </div>
          <div
            className={`mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums ${
              overdueCount > 0 ? "text-[#B91C1C]" : "text-[#111827]"
            }`}
          >
            {overdueCount}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            {overdueCount === 0 ? "All calibrations up to date" : "Calibration date passed"}
          </div>
        </div>
      </Card>

      {/* Subtle Overdue Meter Notice */}
      {overdueCount > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-[13px] text-[#B91C1C]">
          <div className="flex items-center gap-2.5 min-w-0">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>
              Calibration overdue:{" "}
              {plan.summary.overdue_meters
                .map((m) => `Element ${String(m.element_no).padStart(2, "0")} (${m.meter_id ?? "meter"}, due ${m.due_date ?? "n/a"})`)
                .join(", ")}
            </span>
          </div>
          {filter !== "overdue" && (
            <button
              type="button"
              onClick={() => setFilter("overdue")}
              className="text-[12.5px] font-medium underline underline-offset-2 hover:text-[#991B1B] cursor-pointer shrink-0"
            >
              View overdue
            </button>
          )}
        </div>
      )}

      {/* Save Feedback */}
      {feedback && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-[13px] ${
            feedback.ok
              ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#047857]"
              : "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]"
          }`}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            aria-label="Dismiss message"
            className="opacity-70 hover:opacity-100 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* 22-Element Register Table (inline accordion editor opens directly under clicked row) */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-baseline gap-2.5">
            <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
              Elements
            </h2>
            <span className="text-[12.5px] text-[#71717A] tabular-nums">
              {visibleElements.length} shown
            </span>
          </div>

          <div className="inline-flex rounded-lg bg-[#EFEFF2] p-0.5" role="group" aria-label="Filter elements">
            {filterOptions.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setFilter(opt.key)}
                className={`rounded-md px-2.5 py-1 text-[12px] transition-all cursor-pointer whitespace-nowrap ${
                  filter === opt.key
                    ? "bg-white text-[#111827] font-medium shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                    : "text-[#52525B] hover:text-[#111827]"
                }`}
              >
                {opt.label}
                <span className="ml-1.5 text-[11px] text-[#71717A] tabular-nums">{opt.count}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead>
              <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                <th className="py-3 pl-6 pr-2 w-12 font-medium">#</th>
                <th className="py-3 px-4 w-[240px] font-medium">Element</th>
                <th className="py-3 px-4 w-[132px] font-medium">Status</th>
                <th className="py-3 px-4 font-medium">Details</th>
                <th className="py-3 pl-4 pr-6 w-16 font-medium text-right"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F4F4F5]">
              {visibleElements.map((el) => {
                const st = statusMeta(el.status);
                const isEditingRow = editing?.element_no === el.element_no;
                return (
                  <React.Fragment key={el.element_no}>
                    <tr
                      className={`align-top transition-colors ${
                        isEditingRow ? "bg-[#F4F4F6]" : "hover:bg-[#FAFAFB]"
                      }`}
                    >
                      <td className="py-4 pl-6 pr-2 font-mono text-[12px] text-[#71717A] tabular-nums">
                        {String(el.element_no).padStart(2, "0")}
                      </td>
                      <td className="py-4 px-4">
                        <div className="font-medium text-[#111827] leading-snug">{el.title}</div>
                        <div className="mt-0.5 text-[11.5px] text-[#71717A]">{el.legal_ref}</div>
                      </td>
                      <td className="py-4 px-4 whitespace-nowrap">
                        <StatusDot tone={st.tone}>{st.label}</StatusDot>
                      </td>
                      <td className="py-4 px-4 text-[#52525B] leading-relaxed">
                        <div>{formatNarrative(el.narrative)}</div>
                        {(el.meter_id || el.evidence_hashes.length > 0) && (
                          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px]">
                            {el.meter_id && (
                              <span
                                className={`font-mono tabular-nums ${
                                  el.calibration_overdue ? "text-[#B91C1C] font-medium" : "text-[#71717A]"
                                }`}
                              >
                                {el.meter_id}
                                {el.meter_calibration_due_date ? ` · due ${el.meter_calibration_due_date}` : ""}
                                {el.calibration_overdue ? " (overdue)" : ""}
                              </span>
                            )}
                            {el.evidence_hashes.length > 0 && (
                              <span
                                className="text-[#71717A] tabular-nums"
                                title={`Primary document SHA-256: ${el.evidence_hashes[0]}`}
                              >
                                {el.evidence_hashes.length} file{el.evidence_hashes.length === 1 ? "" : "s"} linked
                                <span className="ml-1.5 font-mono text-[#A1A1AA]">
                                  hash {el.evidence_hashes[0].slice(0, 8)}…
                                </span>
                              </span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="py-4 pl-4 pr-6 text-right">
                        <button
                          ref={(node) => {
                            editTriggerRefs.current[el.element_no] = node;
                          }}
                          type="button"
                          onClick={() => (isEditingRow ? closeEditor(false) : startEdit(el))}
                          className={`text-[12.5px] font-medium cursor-pointer ${
                            isEditingRow ? "text-[#111827]" : "text-[#52525B] hover:text-[#111827]"
                          }`}
                        >
                          {isEditingRow ? "Editing" : "Edit"}
                        </button>
                      </td>
                    </tr>
                    {isEditingRow && editing && (
                      <tr className="bg-[#FAFAFB]">
                        <td colSpan={5} className="px-6 py-5 border-t border-[#E4E4E7]">
                          <form onSubmit={handleSave} className="animate-popover-enter space-y-4">
                            <div className="flex items-start justify-between gap-4">
                              <div>
                                <div className="text-[13.5px] font-semibold text-[#111827]">
                                  Edit element {String(editing.element_no).padStart(2, "0")} · {editing.title}
                                </div>
                                <div className="mt-0.5 text-[12px] text-[#71717A]">
                                  {editing.legal_ref} · Saving increments the plan version
                                </div>
                              </div>
                              <button
                                type="button"
                                onClick={() => closeEditor(true)}
                                aria-label="Close editor"
                                className="p-1 rounded-md text-[#71717A] hover:bg-[#EFEFF2] cursor-pointer"
                              >
                                <X className="h-4 w-4" />
                              </button>
                            </div>

                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                              <div className="relative">
                                <label htmlFor="mp-edit-status" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                                  Status
                                </label>
                                <select
                                  ref={statusSelectRef}
                                  id="mp-edit-status"
                                  name="status"
                                  value={statusVal}
                                  onChange={(e) => setStatusVal(e.target.value as MonitoringPlanElement["status"])}
                                  className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
                                >
                                  <option value="COMPLETE">Complete</option>
                                  <option value="NEEDS_INPUT">Needs input</option>
                                  <option value="NOT_APPLICABLE_WITH_REASON">Not applicable</option>
                                </select>
                                <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
                              </div>

                              <div>
                                <label htmlFor="mp-edit-meter" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                                  Meter ID
                                </label>
                                <input
                                  id="mp-edit-meter"
                                  name="meter_id"
                                  placeholder="Optional"
                                  value={meterId}
                                  onChange={(e) => setMeterId(e.target.value)}
                                  className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px] font-mono"
                                />
                              </div>

                              <div>
                                <label htmlFor="mp-edit-due" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                                  Calibration due
                                </label>
                                <input
                                  id="mp-edit-due"
                                  name="meter_calibration_due_date"
                                  type="date"
                                  value={dueDate}
                                  onChange={(e) => setDueDate(e.target.value)}
                                  className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px] font-mono"
                                />
                              </div>
                            </div>

                            <div>
                              <label htmlFor="mp-edit-narrative" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                                Procedure note
                              </label>
                              <textarea
                                id="mp-edit-narrative"
                                name="narrative"
                                rows={3}
                                value={narrative}
                                onChange={(e) => setNarrative(e.target.value)}
                                className="w-full rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-[13px] leading-relaxed"
                              />
                            </div>

                            <div className="flex justify-end gap-2">
                              <Button type="button" variant="ghost" onClick={() => closeEditor(true)}>
                                Cancel
                              </Button>
                              <Button type="submit" disabled={saving}>
                                {saving ? "Saving…" : "Save"}
                              </Button>
                            </div>
                          </form>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
              {visibleElements.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-10 px-6 text-center text-[13px] text-[#71717A]">
                    {filter === "overdue"
                      ? "No overdue meters."
                      : filter === "needs_input"
                      ? "All sections complete."
                      : "No elements match this filter."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
