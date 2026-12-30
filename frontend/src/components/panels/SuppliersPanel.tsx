import React, { useEffect, useState } from "react";
import { ChevronDown, Mail, MessageSquare, Send, X } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatEur, formatNum, shortProductName } from "@/lib/utils";
import type { OverviewResponse, PrecursorItem, RunDetailResponse } from "@/types";

interface Props {
  overview: OverviewResponse;
  detail: RunDetailResponse;
  onRefresh: () => Promise<void>;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

function supplierStatusLabel(status: string): string {
  const map: Record<string, string> = {
    VERIFIED_ACTUAL: "Verified",
    PENDING_VERIFICATION_APPROVAL: "Pending review",
    REMINDED: "Awaiting reply",
    PENDING: "Not requested",
    OVERDUE_FALLBACK: "Default applied",
  };
  return map[status] ?? status;
}

function formatMessageTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const datePart = d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const timePart = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return `${datePart}, ${timePart}`;
}

function cleanMessagePreview(text: string): string {
  return text
    .replaceAll("PENDING_VERIFICATION_APPROVAL", "pending review")
    .replace(/(\d+)\.0000\b/g, "$1")
    .replace(/€0\.00\b/g, "€0");
}

function formatInputRate(val: string | number | null | undefined, fallback: string): string {
  if (val === null || val === undefined || val === "") return fallback;
  const n = Number(val);
  if (Number.isNaN(n)) return fallback;
  return n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
}

export function SuppliersPanel({ overview, detail, onRefresh }: Props) {
  const [notice, setNotice] = useState<{ tone: "green" | "amber"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [activeSubmit, setActiveSubmit] = useState<PrecursorItem | null>(null);
  const [directSee, setDirectSee] = useState("2.45");
  const [indirectSee, setIndirectSee] = useState("0.11");
  const [sendAnytime, setSendAnytime] = useState(false);

  // Compact reply test drawer
  const [showTestComposer, setShowTestComposer] = useState(false);
  const defaultTarget =
    detail.precursor_items.find((p) => p.used_default_fallback) ?? detail.precursor_items[0];
  const [simTargetId, setSimTargetId] = useState<string>(defaultTarget?.id ?? "");
  const [simReply, setSimReply] = useState("");
  const [activePreset, setActivePreset] = useState<"complete" | "hinglish" | "bounds">("complete");
  const [simBusy, setSimBusy] = useState(false);
  const [showAllLogs, setShowAllLogs] = useState(false);

  useEffect(() => {
    const first =
      detail.precursor_items.find((p) => p.used_default_fallback) ?? detail.precursor_items[0];
    setSimTargetId(first?.id ?? "");
    if (first) {
      setSimReply(
        `${first.supplier_name} Q4 2026 actual SEE 2.45 tCO2/t, UNLOCODE ${first.supplier_un_locode}, lab cert attached`
      );
    } else {
      setSimReply("");
    }
    setActiveSubmit(null);
    setShowTestComposer(false);
    setNotice(null);
  }, [detail.summary.id]);

  useEffect(() => {
    if (!activeSubmit && !showTestComposer) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setActiveSubmit(null);
        setShowTestComposer(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeSubmit, showTestComposer]);

  const items = detail.precursor_items;
  const selectedSimSupplier = items.find((p) => p.id === simTargetId) ?? defaultTarget;
  const totalT = items.reduce((s, p) => s + Number(p.quantity_tonnes), 0);
  const verifiedT = items
    .filter((p) => !p.used_default_fallback)
    .reduce((s, p) => s + Number(p.quantity_tonnes), 0);
  const coveragePct = totalT > 0 ? Math.round((verifiedT / totalT) * 100) : 100;
  const verifiedCount = items.filter((p) => !p.used_default_fallback).length;
  const pendingCount = items.filter((p) => p.used_default_fallback).length;
  const totalPenaltyEur = items.reduce((s, p) => s + Number(p.fallback_penalty_eur), 0);
  const hasPending = pendingCount > 0;
  const isMockWA = overview.whatsapp_provider !== "meta";

  const openRecordForm = (p: PrecursorItem) => {
    // Pre-fill from staged WhatsApp evidence metadata if available
    const stagedDoc = p.evidence_doc_id
      ? detail.evidence_docs.find((d) => d.id === p.evidence_doc_id)
      : undefined;
    const stagedSee = stagedDoc?.metadata_json?.staged_actual_direct_see;
    setDirectSee(
      typeof stagedSee === "string"
        ? formatInputRate(stagedSee, "2.45")
        : formatInputRate(p.actual_direct_see, "2.45")
    );
    setIndirectSee(formatInputRate(p.actual_indirect_see, "0.11"));
    setActiveSubmit(p);
    setNotice(null);
  };

  const handleChase = async (itemId: string) => {
    setBusyId(itemId);
    setNotice(null);
    try {
      const res = await api.chasePrecursor(itemId, "BOTH", sendAnytime);
      setNotice(
        !res.dispatched
          ? { tone: "amber", text: "Queued for business hours (Mon–Sat, 09:30–19:30 IST)." }
          : { tone: "green", text: `Reminder #${res.reminder_count} sent.` }
      );
      await onRefresh();
    } catch (e) {
      setNotice({ tone: "amber", text: (e as Error).message });
    } finally {
      setBusyId(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeSubmit) return;
    setBusyId(activeSubmit.id);
    setNotice(null);
    try {
      const res = await api.submitSupplierActuals({
        precursor_item_id: activeSubmit.id,
        actual_direct_see: Number(directSee),
        actual_indirect_see: Number(indirectSee),
        supplier_un_locode: activeSubmit.supplier_un_locode,
      });
      const gain = Number(res.savings_gain_eur);
      setNotice({
        tone: "green",
        text:
          gain > 0
            ? `Saved. ${formatEur(gain, true)} unlocked.`
            : "Updated verified supplier emissions.",
      });
      setActiveSubmit(null);
      await onRefresh();
    } catch (err) {
      setNotice({ tone: "amber", text: (err as Error).message });
    } finally {
      setBusyId(null);
    }
  };

  const handleSimulateInbound = async (e: React.FormEvent) => {
    e.preventDefault();
    const target = simTargetId || items[0]?.id;
    if (!target || !simReply.trim()) return;
    setSimBusy(true);
    setNotice(null);
    try {
      const res = await api.simulateWhatsappReply(target, simReply.trim(), false);
      setNotice({
        tone: res.outcome === "STAGED_PENDING_APPROVAL" ? "green" : "amber",
        text: res.reply_message,
      });
      setShowTestComposer(false);
      await onRefresh();
    } catch (err) {
      setNotice({ tone: "amber", text: (err as Error).message });
    } finally {
      setSimBusy(false);
    }
  };

  const visibleLogs = showAllLogs
    ? [...detail.communication_logs].reverse()
    : [...detail.communication_logs].reverse().slice(0, 6);

  return (
    <div className="space-y-7">
      {/* Clean Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
            Suppliers
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{detail.summary.reporting_period}</span>
            <span>·</span>
            <span>{shortProductName(detail.summary.cn_code)}</span>
            <span>·</span>
            <span>
              {items.length} {items.length === 1 ? "provider" : "providers"}
            </span>
          </div>
        </div>

        {hasPending && (
          <label
            htmlFor="send-outside-hours"
            className="inline-flex items-center gap-2 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-[12.5px] text-[#52525B] cursor-pointer"
          >
            <input
              id="send-outside-hours"
              name="send_outside_hours"
              type="checkbox"
              checked={sendAnytime}
              onChange={(e) => setSendAnytime(e.target.checked)}
            />
            Send outside business hours
          </label>
        )}
      </div>

      {/* Unified 4-Column KPI Strip */}
      <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
        <div className="p-6 flex flex-col">
          <div className="flex items-center justify-between">
            <span className="text-[12.5px] font-medium text-[#71717A]">Coverage</span>
            <span className="text-[12px] font-semibold tabular-nums text-[#111827]">
              {coveragePct}%
            </span>
          </div>
          <div className="mt-4 h-1.5 w-full rounded-full bg-[#F4F4F5] overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${
                coveragePct === 100 ? "bg-[#10B981]" : "bg-[#F59E0B]"
              }`}
              style={{ width: `${items.length === 0 ? 100 : Math.max(4, coveragePct)}%` }}
            />
          </div>
          <div className="mt-auto pt-3 text-[12px] text-[#71717A] tabular-nums">
            {items.length === 0
              ? "Recycled scrap only"
              : `${formatNum(verifiedT, 0)} of ${formatNum(totalT, 0)} t verified`}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Verified</div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {verifiedCount}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            {items.length === 0 ? "No external reports needed" : "Actual reports received"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Pending</div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {pendingCount}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            {items.length === 0
              ? "No follow-ups"
              : pendingCount === 0
              ? "All up to date"
              : "Awaiting emissions sheet"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Penalty exposure</div>
          <div
            className={`mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums ${
              totalPenaltyEur > 0 ? "text-[#B45309]" : "text-[#111827]"
            }`}
          >
            {formatEur(totalPenaltyEur, true)}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            {items.length === 0
              ? "Not applicable"
              : `+${Math.round(Number(detail.regulatory.default_markup_pct) * 100)}% default mark-up`}
          </div>
        </div>
      </Card>

      {notice && (
        <div
          className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-[13px] ${
            notice.tone === "green"
              ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#047857]"
              : "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]"
          }`}
        >
          <span>{notice.text}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss message"
            className="opacity-70 hover:opacity-100 cursor-pointer shrink-0"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Clean Suppliers Table */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex items-center justify-between">
          <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
            Providers
          </h2>
          {items.length > 0 && (
            <span className="text-[12.5px] text-[#71717A] tabular-nums">
              {formatNum(totalT, 0)} t total
            </span>
          )}
        </div>

        {items.length === 0 ? (
          <div className="px-6 py-16 text-center space-y-1">
            <div className="text-[14px] font-medium text-[#111827]">No external suppliers</div>
            <p className="text-[13px] text-[#71717A]">
              This run uses recycled material with no purchased upstream precursors.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                  <th className="py-3 px-6 font-medium">Supplier</th>
                  <th className="py-3 px-4 font-medium">Material</th>
                  <th className="py-3 px-4 font-medium text-right">Volume</th>
                  <th className="py-3 px-4 font-medium text-right">
                    Rate <span className="text-[#A1A1AA] font-normal">(tCO₂e/t)</span>
                  </th>
                  <th className="py-3 px-4 font-medium text-right">Penalty</th>
                  <th className="py-3 pl-8 pr-4 font-medium">Status</th>
                  <th className="py-3 px-6 font-medium text-right"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F4F4F5]">
                {items.map((p) => {
                  const isStaged = p.chase_status === "PENDING_VERIFICATION_APPROVAL";
                  const isEditing = activeSubmit?.id === p.id;
                  return (
                    <tr
                      key={p.id}
                      className={`transition-colors ${
                        isEditing ? "bg-[#F4F4F6]" : "hover:bg-[#FAFAFB]"
                      }`}
                    >
                      <td className="py-4 px-6">
                        <div className="flex items-center gap-3">
                          <div className="h-9 w-9 rounded-full bg-[#F4F4F5] border border-[#E4E4E7] text-[#3F3F46] flex items-center justify-center text-[11.5px] font-semibold shrink-0">
                            {initials(p.supplier_name)}
                          </div>
                          <div>
                            <div className="font-medium text-[#111827]">{p.supplier_name}</div>
                            <div className="text-[12px] font-mono text-[#71717A]">
                              {p.supplier_un_locode}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-4 px-4">
                        <div className="text-[#18181B]">{shortProductName(p.precursor_cn_code)}</div>
                        <div className="text-[11.5px] font-mono text-[#71717A]">
                          {p.precursor_cn_code}
                        </div>
                      </td>
                      <td className="py-4 px-4 text-right tabular-nums text-[#3F3F46]">
                        {formatNum(p.quantity_tonnes, 0)} t
                      </td>
                      <td className="py-4 px-4 text-right">
                        <div className="font-mono font-medium tabular-nums text-[#111827]">
                          {formatNum(p.applied_see, 2)}
                        </div>
                        <div className="text-[11.5px] text-[#71717A]">
                          {p.used_default_fallback ? "Default" : "Actual"}
                        </div>
                      </td>
                      <td className="py-4 px-4 text-right tabular-nums">
                        {Number(p.fallback_penalty_eur) > 0 ? (
                          <span className="font-medium text-[#B45309]">
                            {formatEur(p.fallback_penalty_eur, true)}
                          </span>
                        ) : (
                          <span className="text-[#A1A1AA]">—</span>
                        )}
                      </td>
                      <td className="py-4 pl-8 pr-4">
                        <StatusDot
                          tone={isStaged ? "blue" : p.used_default_fallback ? "amber" : "green"}
                        >
                          {supplierStatusLabel(p.chase_status)}
                        </StatusDot>
                      </td>
                      <td className="py-4 px-6 text-right">
                        <div className="flex justify-end gap-2">
                          {p.used_default_fallback && !isStaged && (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyId === p.id}
                              onClick={() => handleChase(p.id)}
                            >
                              Remind
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant={p.used_default_fallback ? "default" : "outline"}
                            onClick={() => openRecordForm(p)}
                          >
                            {isStaged ? "Review" : p.used_default_fallback ? "Enter rate" : "Update"}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Clean Inline Rate Editor */}
      {activeSubmit && (
        <Card className="p-6">
          <div className="flex items-start justify-between gap-4 mb-5">
            <div>
              <h3 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                {activeSubmit.supplier_name}
              </h3>
              <p className="mt-0.5 text-[12.5px] text-[#71717A]">
                {activeSubmit.chase_status === "PENDING_VERIFICATION_APPROVAL"
                  ? "Confirm the staged reply figures to apply them."
                  : "Enter verified emissions from the supplier’s signed report."}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setActiveSubmit(null)}
              aria-label="Close form"
              className="p-1 rounded-md text-[#71717A] hover:bg-[#F4F4F5] cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <form onSubmit={handleSubmit} className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
            <div>
              <label
                htmlFor="supplier-direct-see"
                className="block text-[12px] font-medium text-[#3F3F46] mb-1.5"
              >
                Direct emissions (tCO₂e/t)
              </label>
              <input
                id="supplier-direct-see"
                name="actual_direct_see"
                type="number"
                step="0.0001"
                value={directSee}
                onChange={(e) => setDirectSee(e.target.value)}
                className="w-full h-9 rounded-lg border border-[#E4E4E7] px-3 text-[13px] font-mono"
                required
              />
            </div>
            <div>
              <label
                htmlFor="supplier-indirect-see"
                className="block text-[12px] font-medium text-[#3F3F46] mb-1.5"
              >
                Electricity (tCO₂e/t)
              </label>
              <input
                id="supplier-indirect-see"
                name="actual_indirect_see"
                type="number"
                step="0.0001"
                value={indirectSee}
                onChange={(e) => setIndirectSee(e.target.value)}
                className="w-full h-9 rounded-lg border border-[#E4E4E7] px-3 text-[13px] font-mono"
                required
              />
            </div>
            <div className="flex gap-2">
              <Button type="submit" disabled={busyId === activeSubmit.id}>
                Save rate
              </Button>
              <Button type="button" variant="ghost" onClick={() => setActiveSubmit(null)}>
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      {/* Messages Feed (renamed cleanly from "WhatsApp & Email Thread" with zero technical prose) */}
      {(detail.communication_logs.length > 0 || items.length > 0) && (
        <Card className="overflow-hidden">
          <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Messages
              </h2>
              {detail.communication_logs.length > 0 && (
                <span className="rounded-full bg-[#F4F4F5] px-2 py-0.5 text-[11px] font-medium text-[#52525B] tabular-nums">
                  {detail.communication_logs.length}
                </span>
              )}
            </div>

            {items.length > 0 && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setShowTestComposer((v) => !v)}
              >
                {showTestComposer ? "Close" : "Test reply"}
              </Button>
            )}
          </div>

          {showTestComposer && items.length > 0 && (
            <form
              onSubmit={handleSimulateInbound}
              className="px-6 py-4 border-b border-[#EFEFF2] bg-[#FAFAFB] space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-[12.5px] font-medium text-[#18181B]">
                  Sample supplier reply
                </div>
                {isMockWA && <StatusDot tone="neutral">Test mode</StatusDot>}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                <div className="relative">
                  <label htmlFor="sim-supplier-select" className="sr-only">
                    Supplier
                  </label>
                  <select
                    id="sim-supplier-select"
                    name="sim_supplier"
                    value={simTargetId || items[0]?.id}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      setSimTargetId(nextId);
                      const sup = items.find((p) => p.id === nextId);
                      if (sup) {
                        setActivePreset("complete");
                        setSimReply(
                          `${sup.supplier_name} Q4 2026 actual SEE 2.45 tCO2/t, UNLOCODE ${sup.supplier_un_locode}, lab cert attached`
                        );
                      }
                    }}
                    className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[12.5px]"
                  >
                    {items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.supplier_name}
                      </option>
                    ))}
                  </select>
                  <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                </div>
                <div className="sm:col-span-3 flex gap-2">
                  <label htmlFor="sim-reply-input" className="sr-only">
                    Supplier message
                  </label>
                  <input
                    id="sim-reply-input"
                    name="sim_reply"
                    value={simReply}
                    onChange={(e) => setSimReply(e.target.value)}
                    placeholder="Type a reply…"
                    className="flex-1 h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px]"
                  />
                  <Button type="submit" disabled={simBusy}>
                    <Send className="h-3.5 w-3.5" /> {simBusy ? "Sending…" : "Send"}
                  </Button>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[12px]">
                {[
                  {
                    id: "complete" as const,
                    label: "Complete",
                    text: `${selectedSimSupplier?.supplier_name ?? "Supplier"} Q4 2026 actual SEE 2.45 tCO2/t, UNLOCODE ${selectedSimSupplier?.supplier_un_locode ?? "INRPR"}, lab cert attached`,
                  },
                  {
                    id: "hinglish" as const,
                    label: "Incomplete (Hinglish)",
                    text: "Sir hamara Q4 SEE 2.60 tCO2 hai",
                  },
                  {
                    id: "bounds" as const,
                    label: "Out of range",
                    text: `Q4 2026 SEE 14.90 tCO2/t, UNLOCODE ${selectedSimSupplier?.supplier_un_locode ?? "INRPR"}, pdf attached`,
                  },
                ].map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => {
                      setActivePreset(preset.id);
                      setSimReply(preset.text);
                    }}
                    className={`rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors cursor-pointer ${
                      activePreset === preset.id
                        ? "border-[#111827] bg-[#111827] text-white"
                        : "border-[#E4E4E7] bg-white text-[#52525B] hover:border-[#A1A1AA] hover:text-[#111827]"
                    }`}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </form>
          )}

          {detail.communication_logs.length === 0 ? (
            <div className="px-6 py-12 text-center text-[13px] text-[#71717A]">
              No messages yet.
            </div>
          ) : (
            <div className="divide-y divide-[#F4F4F5]">
              {visibleLogs.map((log) => {
                const matched = items.find((p) => p.supplier_whatsapp === log.recipient || p.supplier_email === log.recipient);
                const isInbound = log.direction === "INBOUND";
                return (
                  <div
                    key={log.id}
                    className="px-6 py-4 flex items-start justify-between gap-4 hover:bg-[#FAFAFB] transition-colors"
                  >
                    <div className="flex items-start gap-3 min-w-0">
                      <div
                        className={`mt-0.5 h-8 w-8 rounded-full flex items-center justify-center shrink-0 ${
                          isInbound
                            ? "bg-[#EFF6FF] text-[#1D4ED8]"
                            : log.channel === "WHATSAPP"
                            ? "bg-[#ECFDF5] text-[#047857]"
                            : "bg-[#F4F4F5] text-[#52525B]"
                        }`}
                      >
                        {log.channel === "WHATSAPP" ? (
                          <MessageSquare className="h-3.5 w-3.5" />
                        ) : (
                          <Mail className="h-3.5 w-3.5" />
                        )}
                      </div>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[13px] font-medium text-[#111827]">
                            {matched ? matched.supplier_name : log.recipient}
                          </span>
                          <span className="text-[11.5px] text-[#71717A]">
                            {log.channel === "WHATSAPP" ? "WhatsApp" : "Email"} ·{" "}
                            <span className={isInbound ? "font-medium text-[#1D4ED8]" : ""}>
                              {isInbound ? "Replied" : "Sent"}
                            </span>
                          </span>
                        </div>
                        <p className="text-[13px] text-[#52525B] mt-0.5 leading-relaxed">
                          {cleanMessagePreview(log.message_body)}
                        </p>
                      </div>
                    </div>
                    <div className="text-right shrink-0 text-[12px] text-[#71717A] tabular-nums whitespace-nowrap">
                      {formatMessageTime(log.created_at)}
                    </div>
                  </div>
                );
              })}

              {detail.communication_logs.length > 6 && (
                <div className="px-6 py-3 text-center bg-[#FAFAFB]">
                  <button
                    type="button"
                    onClick={() => setShowAllLogs((v) => !v)}
                    className="text-[12.5px] font-medium text-[#52525B] hover:text-[#111827] cursor-pointer"
                  >
                    {showAllLogs
                      ? "Show recent 6"
                      : `View all ${detail.communication_logs.length} messages`}
                  </button>
                </div>
              )}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
