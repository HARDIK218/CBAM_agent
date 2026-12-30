import { useEffect, useState } from "react";
import { Check, CheckCircle2, ChevronRight, Copy, Lock, ShieldCheck, X } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cleanProse, formatDate, formatNum } from "@/lib/utils";
import type { MaterialityResponse, RunDetailResponse } from "@/types";

interface Props {
  detail: RunDetailResponse;
  onRefresh: () => Promise<void>;
}

const STREAM_LABELS: Array<[RegExp, string]> = [
  [/\bINDIAN_STEAM_COAL\b/g, "Thermal coal"],
  [/\bIMPORTED_COKING_COAL\b/g, "Coking coal"],
  [/\bFURNACE_OIL\b/g, "Furnace oil"],
  [/\bGRAPHITE_ELECTRODES\b/g, "Graphite electrodes"],
  [/\bGRID_ELECTRICITY\b/g, "Grid electricity"],
  [/\bLIMESTONE_FLUX\b/g, "Limestone flux"],
  [/\bCAPTIVE_SOLAR_PPA\b/g, "Captive solar (PPA)"],
  [/\bNATURAL_GAS\b/g, "Natural gas"],
  [/\bPET_COKE\b/g, "Pet coke"],
  [/\bDIESEL\b/g, "Diesel"],
  [/\bNCV_LAB_CERT\b/g, "lab certificate"],
  [/\bPPA_CONTRACT\b/g, "PPA contract"],
  [/flagged\s+DE_MINIMIS_EXEMPT/gi, "exempt under the 50-tonne threshold"],
  [/\bDE_MINIMIS_EXEMPT\b/g, "exempt under the 50-tonne threshold"],
  [/\btCO2e\b/g, "tCO₂e"],
  [/\btCO2\b/g, "tCO₂"],
  [/\bCO2\b/g, "CO₂"],
];

function cleanStreamLabel(raw: string): string {
  return formatAuditText(raw)
    .replace(/\s*\(CN\s+\d+\)\s*/gi, "")
    .replace(/\s*\(MT\)\s*/gi, "")
    .replace(/\s+Ltrs\b/gi, "")
    .replace(/\s+Cons\.\s*/gi, " ")
    .replace(/—\s*Missing NCV Cert/i, "— no lab cert")
    .trim();
}

function formatAuditText(raw: string): string {
  let out = cleanProse(raw);
  for (const [pat, rep] of STREAM_LABELS) {
    out = out.replace(pat, rep);
  }
  out = out.replace(/\b(\d+\.\d{5,})\b/g, (m) => Number(m).toFixed(2));
  return out;
}

function opinionMeta(opinion: string): {
  short: string;
  badge: string;
  tone: "green" | "amber" | "red";
} {
  if (opinion === "SATISFACTORY_READY") {
    return { short: "Satisfactory", badge: "Low risk", tone: "green" };
  }
  if (opinion === "SATISFACTORY_WITH_COMMENTS_RISK") {
    return { short: "Comments risk", badge: "Moderate", tone: "amber" };
  }
  return { short: "Material risk", badge: "High risk", tone: "red" };
}

function humanFlagCode(code: string): string {
  return code
    .replace(/^FLAG_/, "")
    .replace(/^ERR_/, "")
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/^\w/, (c) => c.toUpperCase());
}

export function ReviewPanel({ detail, onRefresh }: Props) {
  const [mat, setMat] = useState<MaterialityResponse | null>(null);
  const [matError, setMatError] = useState<string | null>(null);
  const [hoveredStream, setHoveredStream] = useState<string | null>(null);

  const [reviewer, setReviewer] = useState("Vikram Joshi");
  const [note, setNote] = useState("");
  const [ackWarnings, setAckWarnings] = useState(false);
  const [copiedHash, setCopiedHash] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let mounted = true;
    setMsg(null);
    setAckWarnings(false);
    setHoveredStream(null);
    setMatError(null);
    api
      .getMateriality(detail.summary.id)
      .then((res) => {
        if (mounted) setMat(res);
      })
      .catch((err) => {
        if (mounted) setMatError((err as Error).message);
      });
    return () => {
      mounted = false;
    };
  }, [detail.summary.id, detail.summary.actual_direct_see]);

  const actionItems = detail.anomalies.filter((a) => a.severity !== "INFO" && a.status === "OPEN");
  const resolvedItems = detail.anomalies.filter((a) => a.severity !== "INFO" && a.status !== "OPEN");
  const notesItems = detail.anomalies.filter((a) => a.severity === "INFO");
  const blockerCount = actionItems.filter((a) => a.severity === "BLOCKER").length;
  const warningCount = actionItems.filter((a) => a.severity === "WARNING").length;
  const hasBlockers = blockerCount > 0;
  const isApproved = detail.summary.status === "APPROVED";

  const handleResolve = async (id: string) => {
    setBusy(true);
    setMsg(null);
    try {
      await api.resolveAnomaly(id, reviewer, "Reviewed and resolved.");
      setMsg({ ok: true, text: "Flag marked resolved." });
      await onRefresh();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const handleSignoff = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reviewer.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.signoffRun(detail.summary.id, reviewer.trim(), note.trim(), ackWarnings);
      setMsg({ ok: true, text: `Quarter approved and sealed by ${reviewer.trim()}.` });
      await onRefresh();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const handleCopyHash = async (hash: string) => {
    try {
      await navigator.clipboard.writeText(hash);
      setCopiedHash(true);
      setTimeout(() => setCopiedHash(false), 1800);
    } catch {
      // ignore clipboard restrictions
    }
  };

  const allInScopeItems = (mat?.items ?? []).filter((i) => i.in_scope_for_see);
  const matItems = allInScopeItems.slice(0, 6);
  const hiddenMinorCount = Math.max(0, allInScopeItems.length - matItems.length);
  const maxPct = Math.max(
    115,
    ...matItems.map((i) => Number(i.pct_of_materiality_ceiling)),
    Number(mat?.rss_pct_of_ceiling ?? 0)
  );
  const ceilingLeftPct = (100 / maxPct) * 100;
  const hoveredItem = matItems.find((i) => i.stream_id === hoveredStream) ?? null;

  const opinion = mat ? opinionMeta(mat.predicted_verifier_opinion) : null;
  const rssPct = Number(mat?.rss_pct_of_ceiling ?? 0);
  const hasHighStream = matItems.some((i) => i.risk_band === "HIGH");
  const hasVerifiedPrecursor = matItems.some((i) => i.stream_type === "PRECURSOR");

  return (
    <div className="space-y-7">
      {/* Clean Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
            Review &amp; Sign Off
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{detail.summary.reporting_period}</span>
            <span>·</span>
            <span>Audit readiness &amp; approval</span>
          </div>
        </div>

        <StatusDot
          tone={isApproved ? "green" : hasBlockers ? "red" : actionItems.length > 0 ? "amber" : "green"}
        >
          {isApproved ? "Approved" : hasBlockers ? "Blocked" : actionItems.length > 0 ? "Needs review" : "Ready to sign"}
        </StatusDot>
      </div>

      {/* Unified 4-Column KPI Strip */}
      <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center justify-between gap-2 flex-nowrap">
            <span className="text-[12.5px] font-medium text-[#71717A] whitespace-nowrap">Verifier outlook</span>
            {opinion && <StatusDot tone={opinion.tone}>{opinion.badge}</StatusDot>}
          </div>
          <div className="mt-2 text-[26px] font-semibold tracking-[-0.03em] text-[#111827] leading-tight">
            {opinion ? opinion.short : "—"}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            Predicted audit opinion
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center text-[12.5px] font-medium text-[#71717A]">
            5% ceiling
          </div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {mat ? formatNum(mat.see_materiality_ceiling, 3) : "—"}
            </span>
            <span className="text-[12.5px] text-[#71717A]">tCO₂e/t</span>
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {mat ? `5% of ${formatNum(mat.actual_in_scope_see, 2)} intensity` : "Materiality threshold"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center text-[12.5px] font-medium text-[#71717A]">
            Combined risk
          </div>
          <div
            className={`mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums ${
              rssPct >= 100 ? "text-[#B91C1C]" : rssPct >= 60 || hasHighStream ? "text-[#B45309]" : "text-[#047857]"
            }`}
          >
            {mat ? `${formatNum(mat.rss_pct_of_ceiling, 1)}%` : "—"}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {mat ? `Worst case: ${formatNum(mat.linear_pct_of_ceiling, 1)}%` : "Share of 5% ceiling"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="min-h-[24px] flex items-center justify-between gap-2 flex-nowrap">
            <span className="text-[12.5px] font-medium text-[#71717A] whitespace-nowrap">Open flags</span>
            <StatusDot tone={hasBlockers ? "red" : warningCount > 0 ? "amber" : "green"}>
              {hasBlockers ? "Blocked" : warningCount > 0 ? "Review" : "Clear"}
            </StatusDot>
          </div>
          <div
            className={`mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums ${
              hasBlockers ? "text-[#B91C1C]" : warningCount > 0 ? "text-[#B45309]" : "text-[#111827]"
            }`}
          >
            {actionItems.length}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {blockerCount} blocker{blockerCount === 1 ? "" : "s"} · {warningCount} warning{warningCount === 1 ? "" : "s"}
          </div>
        </div>
      </Card>

      {matError && (
        <div className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-[13px] text-[#B91C1C]">
          {matError}
        </div>
      )}

      {/* Materiality Breakdown & Priority Actions */}
      {mat && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
          <Card className="lg:col-span-8 flex flex-col overflow-hidden">
            <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                  Risk breakdown
                </h2>
                <p className="mt-0.5 text-[12.5px] text-[#71717A] tabular-nums">
                  {hoveredItem
                    ? `${cleanStreamLabel(hoveredItem.label)} · ±${formatNum(hoveredItem.delta_see_tco2_per_t, 3)} tCO₂e/t`
                    : "Uncertainty contribution as a share of the 5% ceiling"}
                </p>
              </div>
              <span className="text-[11.5px] font-medium text-[#B91C1C] whitespace-nowrap">
                Dashed line = 100% ceiling
              </span>
            </div>

            <div className="p-6 flex-1">
              {matItems.length === 0 ? (
                <div className="py-6 text-center text-[13px] text-[#71717A]">
                  No in-scope emission streams found.
                </div>
              ) : (
                <div className="relative space-y-4">
                  {/* Single continuous vertical ceiling marker across all bar tracks */}
                  <div
                    aria-hidden
                    className="hidden sm:grid grid-cols-[200px_1fr_56px] gap-4 pointer-events-none absolute inset-0"
                  >
                    <div />
                    <div className="relative h-full">
                      <span
                        className="absolute -top-2 -bottom-2 border-l border-dashed border-[#DC2626]/65"
                        style={{ left: `${ceilingLeftPct}%` }}
                      />
                    </div>
                    <div />
                  </div>

                  {matItems.map((it) => {
                    const pct = Number(it.pct_of_materiality_ceiling);
                    const widthPct = Math.min(100, (pct / maxPct) * 100);
                    const barColor =
                      it.risk_band === "HIGH"
                        ? "bg-[#DC2626]"
                        : it.risk_band === "MEDIUM"
                        ? "bg-[#D97706]"
                        : "bg-[#059669]";
                    const dimmed = hoveredStream !== null && hoveredStream !== it.stream_id;
                    const cleanLabel = cleanStreamLabel(it.label);
                    return (
                      <div
                        key={it.stream_id}
                        onMouseEnter={() => setHoveredStream(it.stream_id)}
                        onMouseLeave={() => setHoveredStream(null)}
                        className={`relative z-10 grid grid-cols-1 sm:grid-cols-[200px_1fr_56px] gap-2 sm:gap-4 items-center transition-opacity cursor-default ${
                          dimmed ? "opacity-45" : "opacity-100"
                        }`}
                      >
                        <div
                          className="text-[13px] font-medium text-[#18181B] truncate"
                          title={formatAuditText(it.label)}
                        >
                          {cleanLabel}
                        </div>

                        <div className="relative h-2 rounded-full bg-[#F4F4F5] overflow-hidden">
                          <div
                            className={`h-full rounded-full animate-grow-x ${barColor}`}
                            style={{ width: `${Math.max(0.8, widthPct)}%` }}
                          />
                        </div>

                        <div className="text-right font-mono text-[12px] font-medium tabular-nums text-[#111827]">
                          {pct.toFixed(1)}%
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="px-6 py-3.5 border-t border-[#EFEFF2] bg-[#FAFAFB] flex flex-wrap items-center justify-between gap-3 text-[12px] text-[#71717A] tabular-nums">
              <span>
                Combined uncertainty: <strong className="font-medium text-[#18181B]">±{formatNum(mat.rss_combined_delta_see, 3)} tCO₂e/t</strong> ({formatNum(mat.rss_pct_of_ceiling, 1)}%)
              </span>
              <span>
                Worst-case linear: <strong className="font-medium text-[#18181B]">±{formatNum(mat.linear_worst_case_delta_see, 3)} tCO₂e/t</strong> ({formatNum(mat.linear_pct_of_ceiling, 1)}%)
                {hiddenMinorCount > 0 ? ` · +${hiddenMinorCount} minor stream` : ""}
              </span>
            </div>
          </Card>

          <Card className="lg:col-span-4 flex flex-col overflow-hidden">
            <div className="px-6 py-4 border-b border-[#EFEFF2]">
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Priority actions
              </h2>
              <p className="mt-0.5 text-[12.5px] text-[#71717A]">
                Ranked by largest risk reduction
              </p>
            </div>

            <div className="divide-y divide-[#F4F4F5] flex-1">
              {mat.top_corrective_actions.length === 0 ? (
                hasHighStream || opinion?.tone !== "green" ? (
                  <div className="p-6 text-[12.5px] leading-relaxed text-[#92400E]">
                    No automated document gaps detected. Review meter calibration and measurement records for the highlighted stream before audit.
                  </div>
                ) : (
                  <div className="p-6 flex items-center gap-2 text-[13px] text-[#047857]">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    All streams sit well within the 5% ceiling.
                  </div>
                )
              ) : (
                mat.top_corrective_actions.map((a) => (
                  <div key={a.rank} className="px-6 py-4 space-y-1.5">
                    <div className="flex items-center justify-between gap-2 text-[12px]">
                      <span className="font-medium text-[#71717A] tabular-nums">Action {a.rank}</span>
                      <span
                        className={`font-mono font-medium tabular-nums ${
                          Number(a.pct_of_ceiling) >= 100
                            ? "text-[#B91C1C]"
                            : Number(a.pct_of_ceiling) >= 40
                            ? "text-[#B45309]"
                            : "text-[#52525B]"
                        }`}
                      >
                        {formatNum(a.pct_of_ceiling, 1)}% of ceiling
                      </span>
                    </div>
                    <p className="text-[12.5px] leading-relaxed text-[#3F3F46]">
                      {formatAuditText(a.action)}
                    </p>
                  </div>
                ))
              )}
            </div>

            {hasVerifiedPrecursor && (
              <div className="px-6 py-3.5 border-t border-[#EFEFF2] bg-[#FAFAFB] text-[12px] leading-relaxed text-[#71717A]">
                Verified Tier-2 suppliers carry standard ±3% audit uncertainty and require no corrective action.
              </div>
            )}
          </Card>
        </div>
      )}

      {msg && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-[13px] ${
            msg.ok
              ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#047857]"
              : "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]"
          }`}
        >
          <span>{msg.text}</span>
          <button
            type="button"
            onClick={() => setMsg(null)}
            aria-label="Dismiss message"
            className="opacity-70 hover:opacity-100 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Open Flags */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex items-center justify-between">
          <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
            Open flags
          </h2>
          <span className="text-[12.5px] text-[#71717A] tabular-nums">
            {actionItems.length} open
          </span>
        </div>

        {actionItems.length === 0 ? (
          <div className="px-6 py-8 flex items-center justify-center gap-2 text-[13px] text-[#047857]">
            <CheckCircle2 className="h-4 w-4" />
            No open blockers or warnings.
          </div>
        ) : (
          <div className="divide-y divide-[#F4F4F5]">
            {actionItems.map((flag) => (
              <div
                key={flag.id}
                className="px-6 py-4 flex flex-col sm:flex-row sm:items-start justify-between gap-4 hover:bg-[#FAFAFB] transition-colors"
              >
                <div className="space-y-1 max-w-3xl">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <StatusDot tone={flag.severity === "BLOCKER" ? "red" : "amber"}>
                      {flag.severity === "BLOCKER" ? "Blocker" : "Warning"}
                    </StatusDot>
                    <span className="text-[13.5px] font-semibold text-[#111827]">
                      {formatAuditText(flag.title)}
                    </span>
                  </div>
                  <p className="text-[13px] leading-relaxed text-[#52525B]">
                    {formatAuditText(flag.description)}
                  </p>
                  <div className="text-[11.5px] text-[#71717A] flex flex-wrap items-center gap-x-2">
                    <span>{humanFlagCode(flag.code)}</span>
                    {flag.regulatory_citation && (
                      <>
                        <span>·</span>
                        <span>{flag.regulatory_citation}</span>
                      </>
                    )}
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => handleResolve(flag.id)}
                  className="shrink-0"
                >
                  Resolve
                </Button>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* Quarter Sign-Off Gate */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            {isApproved ? (
              <ShieldCheck className="h-4.5 w-4.5 text-[#059669]" />
            ) : (
              <Lock className="h-4 w-4 text-[#52525B]" />
            )}
            <div>
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                {isApproved ? "Quarter approved" : "Quarter sign-off"}
              </h2>
              <p className="text-[12.5px] text-[#71717A]">
                {isApproved && detail.summary.verifier_signoff_by
                  ? `Approved by ${detail.summary.verifier_signoff_by} on ${formatDate(detail.summary.verifier_signoff_at)}`
                  : hasBlockers
                  ? "Resolve all open blockers before approving this quarter."
                  : "Creates a tamper-evident approval record locked to the current quarter figures."}
              </p>
            </div>
          </div>
          {isApproved && <StatusDot tone="green">Sealed</StatusDot>}
        </div>

        <div className="p-6">
          {isApproved && detail.summary.signoff_sha256 ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#A7F3D0] bg-[#ECFDF5] px-4 py-3">
              <div className="min-w-0">
                <div className="text-[11px] font-medium text-[#065F46]">Approval hash (SHA-256)</div>
                <div className="mt-0.5 font-mono text-[12px] text-[#064E3B] break-all">
                  {detail.summary.signoff_sha256}
                </div>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => handleCopyHash(detail.summary.signoff_sha256!)}
                className="shrink-0 bg-white"
              >
                {copiedHash ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-[#059669]" /> Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" /> Copy
                  </>
                )}
              </Button>
            </div>
          ) : (
            <form onSubmit={handleSignoff} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="signoff-reviewer" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                    Approving manager
                  </label>
                  <input
                    id="signoff-reviewer"
                    name="verifier_name"
                    value={reviewer}
                    onChange={(e) => setReviewer(e.target.value)}
                    placeholder="Full name"
                    className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px]"
                    required
                  />
                </div>
                <div>
                  <label htmlFor="signoff-note" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                    Approval note
                  </label>
                  <input
                    id="signoff-note"
                    name="signoff_note"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="Optional"
                    className="w-full h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[13px]"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-4">
                {actionItems.length > 0 && !hasBlockers ? (
                  <label htmlFor="signoff-ack" className="inline-flex items-center gap-2 text-[12.5px] text-[#52525B] cursor-pointer">
                    <input
                      id="signoff-ack"
                      name="ack_warnings"
                      type="checkbox"
                      checked={ackWarnings}
                      onChange={(e) => setAckWarnings(e.target.checked)}
                    />
                    Acknowledge {warningCount} open warning{warningCount === 1 ? "" : "s"} to proceed
                  </label>
                ) : (
                  <span />
                )}

                <Button type="submit" disabled={busy || hasBlockers || !reviewer.trim()}>
                  {busy ? "Approving…" : "Approve & seal quarter"}
                </Button>
              </div>
            </form>
          )}
        </div>
      </Card>

      {/* Collapsible Resolved Items & Statutory Notes */}
      {(notesItems.length > 0 || resolvedItems.length > 0) && (
        <details className="group rounded-xl border border-[#E8E8EC] bg-white overflow-hidden">
          <summary className="flex items-center justify-between px-6 py-3.5 text-[13px] font-medium text-[#52525B] hover:text-[#111827] cursor-pointer list-none transition-colors">
            <span className="flex items-center gap-2">
              <ChevronRight className="h-4 w-4 text-[#71717A] transition-transform group-open:rotate-90" />
              Resolved items &amp; notes ({notesItems.length + resolvedItems.length})
            </span>
          </summary>
          <div className="border-t border-[#EFEFF2] divide-y divide-[#F4F4F5] bg-[#FAFAFB]">
            {[...notesItems, ...resolvedItems].map((item) => (
              <div key={item.id} className="px-6 py-3.5 text-[13px]">
                <div className="font-medium text-[#111827]">{formatAuditText(item.title)}</div>
                <p className="text-[#52525B] mt-0.5 leading-relaxed">
                  {formatAuditText(item.description)}
                </p>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
