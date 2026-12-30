import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, FileSpreadsheet, FileText, Plus, Upload, X } from "lucide-react";
import { api } from "@/api";
import { StatusDot } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatNum, humanCategory, humanDocType, humanMaterial } from "@/lib/utils";
import type { ActivityInputItem, RunDetailResponse } from "@/types";

// Calm slate/neutral ramp so emerald remains strictly reserved for verified/balanced/savings
const DONUT_COLORS = ["#111827", "#475569", "#94A3B8", "#CBD5E1", "#64748B"];

const DOC_TYPES = [
  { value: "UTILITY_BILL", label: "Electricity bill (PDF / Image)" },
  { value: "NCV_LAB_CERT", label: "Coal lab certificate (PDF)" },
  { value: "PPA_CONTRACT", label: "Solar PPA contract (PDF)" },
  { value: "WEIGHBRIDGE_LOG", label: "Weighbridge log (PDF)" },
  { value: "PRODUCTION_LOG", label: "Production log (Excel)" },
  { value: "SUPPLIER_SEE_SHEET", label: "Supplier emissions sheet (Excel)" },
  { value: "OTHER", label: "Other bill or receipt" },
];

const MATERIAL_OPTIONS = [
  { code: "INDIAN_STEAM_COAL", label: "Thermal coal", defaultUnit: "MT", units: ["MT", "kg", "qtl"] },
  { code: "IMPORTED_COKING_COAL", label: "Coking coal", defaultUnit: "MT", units: ["MT", "kg"] },
  { code: "PET_COKE", label: "Pet coke", defaultUnit: "MT", units: ["MT", "kg"] },
  { code: "FURNACE_OIL", label: "Furnace oil", defaultUnit: "Ltrs", units: ["Ltrs", "kL", "MT"] },
  { code: "DIESEL", label: "Diesel (HSD)", defaultUnit: "Ltrs", units: ["Ltrs", "kL", "MT"] },
  { code: "NATURAL_GAS", label: "Natural gas", defaultUnit: "MT", units: ["MT", "m3"] },
  { code: "LIMESTONE_FLUX", label: "Limestone flux", defaultUnit: "MT", units: ["MT", "kg"] },
  { code: "GRAPHITE_ELECTRODES", label: "Graphite electrodes", defaultUnit: "MT", units: ["MT", "kg"] },
  { code: "GRID_ELECTRICITY", label: "Grid electricity", defaultUnit: "kWh", units: ["kWh", "MWh"] },
  { code: "CAPTIVE_SOLAR_PPA", label: "Captive solar (PPA)", defaultUnit: "MWh", units: ["MWh", "kWh"] },
];

function formatInputNum(val: string | number | null | undefined, decimals = 4): string {
  if (val === null || val === undefined || val === "") return "";
  const n = Number(val);
  if (Number.isNaN(n)) return "";
  const factor = Math.pow(10, decimals);
  return String(Math.round(n * factor) / factor);
}

function friendlyFilename(name: string): string {
  // Compact raw UUID segments inside generated attachment filenames
  const m = name.match(/^(.*?)([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(.*)$/i);
  if (!m) return name;
  return `${m[1]}${m[2].slice(0, 6)}…${m[3]}`;
}

export function InputsPanel({
  detail,
  onRefresh,
}: {
  detail: RunDetailResponse;
  onRefresh: () => Promise<void>;
}) {
  const [verifyMap, setVerifyMap] = useState<Record<string, boolean>>({});
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [editing, setEditing] = useState<ActivityInputItem | null>(null);
  const [editQty, setEditQty] = useState("");
  const [editNcv, setEditNcv] = useState("");
  const [editPpa, setEditPpa] = useState(false);
  const [saving, setSaving] = useState(false);

  const [showUpload, setShowUpload] = useState(false);
  const [drawerTab, setDrawerTab] = useState<"file" | "manual">("file");
  const [docType, setDocType] = useState("UTILITY_BILL");
  const [linkActivityId, setLinkActivityId] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [matCode, setMatCode] = useState("DIESEL");
  const [billQty, setBillQty] = useState("");
  const [billUnit, setBillUnit] = useState("Ltrs");
  const [billDesc, setBillDesc] = useState("");
  const [billFile, setBillFile] = useState<File | null>(null);
  const [billPpa, setBillPpa] = useState(false);

  const [hoveredSlice, setHoveredSlice] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setEditing(null);
    setShowUpload(false);
    setFeedback(null);
    setHoveredSlice(null);
  }, [detail.summary.id]);

  useEffect(() => {
    if (!editing && !showUpload) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setEditing(null);
        setShowUpload(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editing, showUpload]);

  const activeMat = MATERIAL_OPTIONS.find((m) => m.code === matCode) ?? MATERIAL_OPTIONS[0];

  const handleImportTally = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await api.importTally(detail.summary.id, { useFixture: true });
      setFeedback({
        ok: true,
        text: `Imported ${res.imported_activity_rows.length} voucher(s) from ${res.filename}.`,
      });
      await onRefresh();
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) return;
    setBusy(true);
    setFeedback(null);
    try {
      const fd = new FormData();
      fd.append("file", selectedFile);
      fd.append("doc_type", docType);
      if (linkActivityId) fd.append("link_activity_id", linkActivityId);
      const res = await api.uploadDocument(detail.summary.id, fd);
      const flagNote = res.ocr_flags_created ? ` · ${res.ocr_flags_created} review flag added` : "";
      setFeedback({ ok: true, text: `Uploaded ${res.filename}${flagNote}.` });
      setSelectedFile(null);
      setLinkActivityId("");
      setShowUpload(false);
      await onRefresh();
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      const fd = new FormData();
      fd.append("material_code", matCode);
      fd.append("quantity", billQty);
      fd.append("unit", billUnit);
      fd.append("description", billDesc);
      fd.append("is_ppa_qualified", String(billPpa));
      if (billFile) fd.append("file", billFile);
      const res = await api.addActivityEntry(detail.summary.id, fd);
      setFeedback({
        ok: true,
        text: `Added ${humanMaterial(res.material_code)} (${formatNum(res.normalized_quantity, 2)} ${res.normalized_unit}).`,
      });
      setBillQty("");
      setBillDesc("");
      setBillFile(null);
      setBillPpa(false);
      setShowUpload(false);
      await onRefresh();
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setSaving(true);
    setFeedback(null);
    try {
      await api.updateActivity(editing.id, {
        normalized_quantity: Number(editQty),
        ncv_gj_per_tonne: editing.input_category === "FUEL" && editNcv ? Number(editNcv) : null,
        is_ppa_qualified: editing.input_category === "ELECTRICITY" ? editPpa : undefined,
      });
      setFeedback({ ok: true, text: `Updated ${humanMaterial(editing.material_code)}.` });
      setEditing(null);
      await onRefresh();
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setSaving(false);
    }
  };

  const handleVerify = async (docId: string) => {
    setVerifyingId(docId);
    try {
      const res = await api.verifyEvidence(docId);
      setVerifyMap((prev) => ({ ...prev, [docId]: res.integrity_verified }));
    } finally {
      setVerifyingId(null);
    }
  };

  const mb = detail.mass_balance;
  const mbIn = Number(mb.metallic_input_tonnes) || 1;
  const mbOut = Number(mb.net_output_tonnes);
  const mbScrap = Number(mb.saleable_scrap_tonnes);
  const mbLoss = Number(mb.process_loss_tonnes);
  const mbOk = Math.abs(Number(mb.error_pct)) <= 3;

  const directByMaterial = new Map<string, number>();
  detail.activity_inputs
    .filter((a) => a.input_category !== "ELECTRICITY")
    .forEach((a) => {
      const key = humanMaterial(a.material_code);
      directByMaterial.set(key, (directByMaterial.get(key) ?? 0) + Number(a.computed_tco2));
    });
  const ownTotalTco2 = Array.from(directByMaterial.values()).reduce((s, v) => s + v, 0);
  const donutSlices = Array.from(directByMaterial.entries()).sort((a, b) => b[1] - a[1]);
  const donutTotal = ownTotalTco2 || 1;

  // Largest-remainder rounding so percentages sum strictly to 100%
  const rawPcts = donutSlices.map(([, v]) => (v / donutTotal) * 100);
  const roundedPcts = rawPcts.map((p) => Math.floor(p));
  let rem = 100 - roundedPcts.reduce((s, n) => s + n, 0);
  rawPcts
    .map((p, idx) => ({ idx, frac: p - Math.floor(p) }))
    .sort((a, b) => b.frac - a.frac)
    .forEach(({ idx }) => {
      if (rem > 0) {
        roundedPcts[idx] += 1;
        rem -= 1;
      }
    });

  const radius = 38;
  const circumference = 2 * Math.PI * radius;
  let cumulative = 0;

  const missingProofCount = detail.activity_inputs.filter(
    (a) => !a.evidence_sha256 || (a.material_code === "INDIAN_STEAM_COAL" && !a.ncv_cert_sha256)
  ).length;

  return (
    <div className="space-y-7">
      {/* Clean Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.03em] text-[#111827]">
            Inputs &amp; Proof
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-[#71717A]">
            <span>{detail.summary.reporting_period}</span>
            <span>·</span>
            <span>{detail.activity_inputs.length} entries</span>
            <span>·</span>
            <span>{detail.evidence_docs.length} documents</span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" disabled={busy} onClick={handleImportTally}>
            <FileSpreadsheet className="h-3.5 w-3.5" /> Import Tally
          </Button>
          <Button
            variant="outline"
            onClick={() => {
              setDrawerTab("manual");
              setShowUpload(true);
            }}
          >
            <Plus className="h-3.5 w-3.5" /> Add bill
          </Button>
          <Button
            onClick={() => {
              setDrawerTab("file");
              setShowUpload(true);
            }}
          >
            <Upload className="h-3.5 w-3.5" /> Upload
          </Button>
        </div>
      </div>

      {/* Unified 4-Column KPI Strip */}
      <Card className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-[#EFEFF2] overflow-hidden">
        <div className="p-6 flex flex-col">
          <div className="flex items-center justify-between">
            <span className="text-[12.5px] font-medium text-[#71717A]">Mass balance</span>
            <StatusDot tone={mbOk ? "green" : "red"}>
              {mbOk ? "Balanced" : "Off"}
            </StatusDot>
          </div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {Number(mb.error_pct) < 0 ? `−${Math.abs(Number(mb.error_pct)).toFixed(2)}%` : `${Number(mb.error_pct).toFixed(2)}%`}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A] tabular-nums">
            {formatNum(mbIn, 0)} t metallic input
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Entries</div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {detail.activity_inputs.length}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            Standardized fuel &amp; power
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-medium text-[#71717A]">Documents</span>
            <StatusDot tone={missingProofCount === 0 ? "green" : "amber"}>
              {missingProofCount === 0 ? "Complete" : `${missingProofCount} needs cert`}
            </StatusDot>
          </div>
          <div className="mt-2 text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
            {detail.evidence_docs.length}
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            {missingProofCount === 0
              ? "All items backed by proof"
              : "Missing lab certificate"}
          </div>
        </div>

        <div className="p-6 flex flex-col">
          <div className="text-[12.5px] font-medium text-[#71717A]">Factory emissions</div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-[30px] font-semibold tracking-[-0.03em] tabular-nums text-[#111827]">
              {formatNum(ownTotalTco2, 0)}
            </span>
            <span className="text-[12.5px] text-[#71717A]">tCO₂e</span>
          </div>
          <div className="mt-auto pt-2 text-[12px] text-[#71717A]">
            Excludes suppliers &amp; grid
          </div>
        </div>
      </Card>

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

      {/* Upload / Manual Bill Drawer */}
      {showUpload && (
        <Card className="animate-popover-enter overflow-hidden">
          <div className="px-6 pt-4 border-b border-[#EFEFF2] bg-[#FAFAFB] flex items-center justify-between gap-4">
            <div className="flex items-center gap-6">
              {(["file", "manual"] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setDrawerTab(t)}
                  className={`pb-3 text-[13px] border-b-2 -mb-px cursor-pointer transition-colors ${
                    drawerTab === t
                      ? "border-[#111827] text-[#111827] font-semibold"
                      : "border-transparent text-[#71717A] hover:text-[#111827]"
                  }`}
                >
                  {t === "file" ? "Upload document" : "Add bill"}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setShowUpload(false)}
              aria-label="Close upload drawer"
              className="mb-2.5 p-1 rounded-md text-[#71717A] hover:bg-[#EFEFF2] cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="p-6">
            {drawerTab === "file" ? (
              <form onSubmit={handleUploadSubmit} className="space-y-4">
                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragActive(true);
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragActive(false);
                    const f = e.dataTransfer.files?.[0];
                    if (f) setSelectedFile(f);
                  }}
                  onClick={() => fileInputRef.current?.click()}
                  className={`rounded-xl border border-dashed px-6 py-9 text-center cursor-pointer transition-colors ${
                    dragActive
                      ? "border-[#111827] bg-[#F4F4F6]"
                      : "border-[#D4D4D8] bg-[#FAFAFB] hover:border-[#71717A]"
                  }`}
                >
                  <input
                    id="evidence-file-input"
                    name="evidence_file"
                    ref={fileInputRef}
                    type="file"
                    accept=".pdf,.xlsx,.xls,.csv,.txt,.png,.jpg,.jpeg"
                    className="hidden"
                    onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                  />
                  <Upload className="h-5 w-5 text-[#71717A] mx-auto mb-2" />
                  <div className="text-[13.5px] font-medium text-[#111827]">
                    {selectedFile ? selectedFile.name : "Drop a file or click to browse"}
                  </div>
                  <div className="mt-0.5 text-[12px] text-[#71717A]">
                    {selectedFile
                      ? `${(selectedFile.size / 1024).toFixed(1)} KB`
                      : "PDF, XLSX, CSV, PNG, or JPG up to 25 MB"}
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="relative">
                    <label htmlFor="upload-doc-type" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Document type
                    </label>
                    <select
                      id="upload-doc-type"
                      name="doc_type"
                      value={docType}
                      onChange={(e) => setDocType(e.target.value)}
                      className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
                    >
                      {DOC_TYPES.map((d) => (
                        <option key={d.value} value={d.value}>
                          {d.label}
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
                  </div>
                  <div className="relative">
                    <label htmlFor="upload-link-entry" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Link to entry
                    </label>
                    <select
                      id="upload-link-entry"
                      name="link_activity_id"
                      value={linkActivityId}
                      onChange={(e) => setLinkActivityId(e.target.value)}
                      className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
                    >
                      <option value="">Auto-match</option>
                      {detail.activity_inputs.map((a) => (
                        <option key={a.id} value={a.id}>
                          {humanMaterial(a.material_code)} — {a.raw_header}
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
                  </div>
                </div>

                <div className="flex justify-end gap-2">
                  <Button type="button" variant="ghost" onClick={() => setShowUpload(false)}>
                    Cancel
                  </Button>
                  <Button type="submit" disabled={!selectedFile || busy}>
                    {busy ? "Uploading…" : "Upload"}
                  </Button>
                </div>
              </form>
            ) : (
              <form onSubmit={handleManualSubmit} className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
                  <div className="sm:col-span-2 relative">
                    <label htmlFor="bill-material" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Material
                    </label>
                    <select
                      id="bill-material"
                      name="material_code"
                      value={matCode}
                      onChange={(e) => {
                        setMatCode(e.target.value);
                        const o = MATERIAL_OPTIONS.find((m) => m.code === e.target.value);
                        if (o) setBillUnit(o.defaultUnit);
                      }}
                      className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
                    >
                      {MATERIAL_OPTIONS.map((m) => (
                        <option key={m.code} value={m.code}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
                  </div>
                  <div>
                    <label htmlFor="bill-quantity" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Quantity
                    </label>
                    <input
                      id="bill-quantity"
                      name="quantity"
                      type="number"
                      step="0.01"
                      min="0.01"
                      placeholder="1200"
                      value={billQty}
                      onChange={(e) => setBillQty(e.target.value)}
                      className="w-full h-9 rounded-lg border border-[#E4E4E7] px-3 text-[13px] font-mono"
                      required
                    />
                  </div>
                  <div className="relative">
                    <label htmlFor="bill-unit" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Unit
                    </label>
                    <select
                      id="bill-unit"
                      name="unit"
                      value={billUnit}
                      onChange={(e) => setBillUnit(e.target.value)}
                      className="w-full appearance-none h-9 rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-8 text-[13px]"
                    >
                      {activeMat.units.map((u) => (
                        <option key={u} value={u}>
                          {u}
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="h-3.5 w-3.5 text-[#71717A] absolute right-2.5 bottom-2.5 pointer-events-none" />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label htmlFor="bill-reference" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Reference
                    </label>
                    <input
                      id="bill-reference"
                      name="description"
                      placeholder="HPCL Diesel Inv #4821"
                      value={billDesc}
                      onChange={(e) => setBillDesc(e.target.value)}
                      className="w-full h-9 rounded-lg border border-[#E4E4E7] px-3 text-[13px]"
                    />
                  </div>
                  <div>
                    <label htmlFor="bill-receipt" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                      Receipt
                    </label>
                    <label
                      htmlFor="bill-receipt"
                      className="flex items-center justify-between h-9 rounded-lg border border-[#E4E4E7] bg-white px-3 text-[12.5px] cursor-pointer hover:border-[#A1A1AA] transition-colors"
                    >
                      <span className={`truncate ${billFile ? "text-[#111827]" : "text-[#71717A]"}`}>
                        {billFile ? billFile.name : "Attach PDF, Excel, or image"}
                      </span>
                      <span className="ml-2 shrink-0 rounded bg-[#F4F4F5] px-2 py-0.5 text-[11px] font-medium text-[#18181B]">
                        Browse
                      </span>
                      <input
                        id="bill-receipt"
                        name="receipt"
                        type="file"
                        accept=".pdf,.xlsx,.xls,.csv,.png,.jpg,.jpeg"
                        onChange={(e) => setBillFile(e.target.files?.[0] ?? null)}
                        className="sr-only"
                      />
                    </label>
                  </div>
                </div>

                {matCode === "CAPTIVE_SOLAR_PPA" && (
                  <label htmlFor="bill-ppa-toggle" className="inline-flex items-center gap-2 text-[12.5px] text-[#3F3F46] cursor-pointer">
                    <input
                      id="bill-ppa-toggle"
                      name="is_ppa_qualified"
                      type="checkbox"
                      checked={billPpa}
                      onChange={(e) => setBillPpa(e.target.checked)}
                    />
                    Zero-emission solar contract (attach PDF)
                  </label>
                )}

                <div className="flex justify-end gap-2">
                  <Button type="button" variant="ghost" onClick={() => setShowUpload(false)}>
                    Cancel
                  </Button>
                  <Button type="submit" disabled={!billQty || busy}>
                    {busy ? "Saving…" : "Save entry"}
                  </Button>
                </div>
              </form>
            )}
          </div>
        </Card>
      )}

      {/* Balance & Emissions Mix Row */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7 p-6 flex flex-col justify-between gap-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Mass balance
              </h2>
              <p className="mt-0.5 text-[12.5px] text-[#71717A] tabular-nums">
                {formatNum(mbIn, 0)} t input reconciled against outputs
              </p>
            </div>
            <span className="text-[12px] font-medium text-[#71717A] tabular-nums">
              {formatNum(mbOut + mbScrap + mbLoss, 0)} t accounted
              {Math.abs(mbIn - (mbOut + mbScrap + mbLoss)) >= 0.5 && (
                <span>
                  {" · "}
                  {mbOut + mbScrap + mbLoss - mbIn < 0 ? "−" : "+"}
                  {formatNum(Math.abs(mbOut + mbScrap + mbLoss - mbIn), 0)} t gap
                </span>
              )}
            </span>
          </div>

          <div className="space-y-4">
            <div className="h-3.5 w-full rounded-full overflow-hidden flex bg-[#F4F4F5] gap-px">
              <div
                style={{ width: `${(mbOut / mbIn) * 100}%` }}
                className="bg-[#111827] animate-grow-x"
                title={`Product: ${formatNum(mbOut, 0)} t`}
              />
              <div
                style={{ width: `${(mbScrap / mbIn) * 100}%` }}
                className="bg-[#71717A] animate-grow-x"
                title={`Scrap: ${formatNum(mbScrap, 0)} t`}
              />
              <div
                style={{ width: `${(mbLoss / mbIn) * 100}%` }}
                className="bg-[#D4D4D8] animate-grow-x"
                title={`Loss: ${formatNum(mbLoss, 0)} t`}
              />
            </div>

            <div className="grid grid-cols-3 gap-4 pt-1">
              {[
                { label: "Product", val: mbOut, color: "#111827" },
                { label: "Scrap", val: mbScrap, color: "#71717A" },
                { label: "Process loss", val: mbLoss, color: "#D4D4D8" },
              ].map((s) => (
                <div key={s.label}>
                  <div className="flex items-center gap-1.5 text-[12px] text-[#71717A]">
                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: s.color }} />
                    {s.label}
                  </div>
                  <div className="mt-1 text-[16px] font-semibold tabular-nums text-[#111827]">
                    {formatNum(s.val, 0)} t
                  </div>
                </div>
              ))}
            </div>
          </div>
        </Card>

        <Card className="lg:col-span-5 p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
              Fuel &amp; flux mix
            </h2>
            <span className="text-[12px] font-medium text-[#71717A] tabular-nums">
              {hoveredSlice !== null
                ? `${donutSlices[hoveredSlice][0]} · ${formatNum(donutSlices[hoveredSlice][1], 1)} tCO₂e`
                : `${formatNum(ownTotalTco2, 0)} tCO₂e`}
            </span>
          </div>

          <div className="flex items-center gap-6">
            <div className="relative h-[104px] w-[104px] shrink-0">
              <svg width="104" height="104" viewBox="0 0 100 100" className="-rotate-90" aria-label="Fuel and process emissions mix">
                <circle cx="50" cy="50" r={radius} fill="none" stroke="#F4F4F5" strokeWidth="13" />
                {donutSlices.map(([label, val], idx) => {
                  const seg = (val / donutTotal) * circumference;
                  const offset = -cumulative;
                  cumulative += seg;
                  const dim = hoveredSlice !== null && hoveredSlice !== idx;
                  return (
                    <circle
                      key={label}
                      cx="50"
                      cy="50"
                      r={radius}
                      fill="none"
                      stroke={DONUT_COLORS[idx % DONUT_COLORS.length]}
                      strokeWidth={hoveredSlice === idx ? 15 : 13}
                      strokeDasharray={`${seg} ${circumference}`}
                      strokeDashoffset={offset}
                      opacity={dim ? 0.35 : 1}
                      onMouseEnter={() => setHoveredSlice(idx)}
                      onMouseLeave={() => setHoveredSlice(null)}
                      className="cursor-pointer transition-all duration-200"
                    />
                  );
                })}
              </svg>
              <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                <span className="text-[13px] font-semibold tabular-nums text-[#111827] leading-none">
                  {hoveredSlice !== null ? `${roundedPcts[hoveredSlice]}%` : formatNum(ownTotalTco2, 0)}
                </span>
                <span className="mt-0.5 text-[9.5px] text-[#71717A] leading-none">
                  {hoveredSlice !== null ? "share" : "tCO₂e"}
                </span>
              </div>
            </div>

            <div className="flex-1 space-y-2 text-[12.5px]">
              {donutSlices.map(([label], idx) => (
                <div
                  key={label}
                  onMouseEnter={() => setHoveredSlice(idx)}
                  onMouseLeave={() => setHoveredSlice(null)}
                  className="flex items-center justify-between gap-2 cursor-pointer"
                >
                  <span className="flex items-center gap-2 text-[#52525B] truncate">
                    <span
                      className="h-2 w-2 rounded-full shrink-0"
                      style={{ backgroundColor: DONUT_COLORS[idx % DONUT_COLORS.length] }}
                    />
                    {label}
                  </span>
                  <span className="font-mono font-medium tabular-nums text-[#111827]">
                    {roundedPcts[idx] ?? 0}%
                  </span>
                </div>
              ))}
              {donutSlices.length === 1 && (
                <div className="pt-1.5 border-t border-[#F4F4F5] text-[11.5px] text-[#71717A]">
                  Excludes grid &amp; solar electricity
                </div>
              )}
            </div>
          </div>
        </Card>
      </div>

      {/* Inline Activity Edit Panel */}
      {editing && (
        <Card className="p-6 animate-popover-enter">
          <div className="flex items-start justify-between gap-4 mb-4">
            <div>
              <h3 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
                Edit {humanMaterial(editing.material_code)}
              </h3>
              <p className="mt-0.5 text-[12.5px] text-[#71717A]">{editing.raw_header}</p>
            </div>
            <button
              type="button"
              onClick={() => setEditing(null)}
              aria-label="Close editor"
              className="p-1 rounded-md text-[#71717A] hover:bg-[#F4F4F5] cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <form onSubmit={handleSaveEdit} className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
            <div>
              <label htmlFor="edit-act-qty" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                Quantity ({editing.normalized_unit})
              </label>
              <input
                id="edit-act-qty"
                name="normalized_quantity"
                type="number"
                step="0.0001"
                value={editQty}
                onChange={(e) => setEditQty(e.target.value)}
                className="w-full h-9 rounded-lg border border-[#E4E4E7] px-3 text-[13px] font-mono"
                required
              />
            </div>
            {editing.input_category === "FUEL" ? (
              <div>
                <label htmlFor="edit-act-ncv" className="block text-[12px] font-medium text-[#3F3F46] mb-1.5">
                  Heat value (GJ/t)
                </label>
                <input
                  id="edit-act-ncv"
                  name="ncv_gj_per_tonne"
                  type="number"
                  step="0.01"
                  value={editNcv}
                  onChange={(e) => setEditNcv(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[#E4E4E7] px-3 text-[13px] font-mono"
                />
              </div>
            ) : editing.input_category === "ELECTRICITY" ? (
              <label htmlFor="edit-act-ppa" className="flex items-center gap-2 h-9 text-[12.5px] text-[#3F3F46] cursor-pointer">
                <input
                  id="edit-act-ppa"
                  name="is_ppa_qualified"
                  type="checkbox"
                  checked={editPpa}
                  onChange={(e) => setEditPpa(e.target.checked)}
                />
                Zero-emission solar contract
              </label>
            ) : (
              <div />
            )}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setEditing(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Saving…" : "Save"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {/* Clean Entries Table */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex items-center justify-between">
          <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
            Entries
          </h2>
          <span className="text-[12.5px] text-[#71717A] tabular-nums">
            {detail.activity_inputs.length} total
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead>
              <tr className="text-[11.5px] font-medium text-[#71717A] border-b border-[#F4F4F5]">
                <th className="py-3 px-6 font-medium">Material</th>
                <th className="py-3 px-4 font-medium">Type</th>
                <th className="py-3 px-4 font-medium text-right">Quantity</th>
                <th className="py-3 px-4 font-medium text-right">CO₂e (t)</th>
                <th className="py-3 pl-8 pr-4 font-medium">Proof</th>
                <th className="py-3 px-6 font-medium text-right"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F4F4F5]">
              {detail.activity_inputs.map((act) => {
                const needsLab =
                  act.material_code === "INDIAN_STEAM_COAL" && !act.ncv_cert_sha256;
                const isEditingRow = editing?.id === act.id;
                return (
                  <tr
                    key={act.id}
                    className={`transition-colors ${
                      isEditingRow ? "bg-[#F4F4F6]" : "hover:bg-[#FAFAFB]"
                    }`}
                  >
                    <td className="py-3.5 px-6">
                      <div className="font-medium text-[#111827]">
                        {humanMaterial(act.material_code)}
                      </div>
                      <div className="text-[12px] text-[#71717A]">{act.raw_header}</div>
                    </td>
                    <td className="py-3.5 px-4 text-[#52525B]">
                      {humanCategory(act.input_category)}
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono text-[12.5px] tabular-nums text-[#3F3F46]">
                      <span className="inline-flex items-baseline justify-end gap-1.5">
                        <span>{formatNum(act.normalized_quantity, 2)}</span>
                        <span className="w-8 text-left text-[#71717A]">{act.normalized_unit}</span>
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono text-[12.5px] font-medium tabular-nums text-[#111827]">
                      {formatNum(act.computed_tco2, 2)}
                    </td>
                    <td className="py-3.5 pl-8 pr-4">
                      {needsLab ? (
                        <StatusDot tone="amber">Needs lab cert</StatusDot>
                      ) : act.is_ppa_qualified ? (
                        <StatusDot tone="green">Solar verified</StatusDot>
                      ) : act.evidence_sha256 ? (
                        <StatusDot tone="green">Verified</StatusDot>
                      ) : (
                        <StatusDot tone="red">Missing</StatusDot>
                      )}
                    </td>
                    <td className="py-3.5 px-6 text-right">
                      <button
                        onClick={() => {
                          setEditing(act);
                          setEditQty(formatInputNum(act.normalized_quantity, 4));
                          setEditNcv(formatInputNum(act.ncv_gj_per_tonne, 2));
                          setEditPpa(act.is_ppa_qualified);
                        }}
                        className="text-[12.5px] font-medium text-[#52525B] hover:text-[#111827] cursor-pointer"
                      >
                        Edit
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Clean Documents List */}
      <Card className="overflow-hidden">
        <div className="px-6 py-4 border-b border-[#EFEFF2] flex items-center justify-between">
          <h2 className="text-[15px] font-semibold tracking-[-0.015em] text-[#111827]">
            Documents
          </h2>
          <span className="text-[12.5px] text-[#71717A] tabular-nums">
            {detail.evidence_docs.length} stored
          </span>
        </div>

        <div className="divide-y divide-[#F4F4F5]">
          {detail.evidence_docs.map((doc) => {
            const meta = doc.metadata_json || {};
            const needsReview = Boolean(meta.needs_ocr_review);
            const verified = verifyMap[doc.id];
            const isSheet =
              doc.filename.endsWith(".xlsx") ||
              doc.filename.endsWith(".xml") ||
              doc.filename.endsWith(".csv");
            return (
              <div
                key={doc.id}
                className="px-6 py-4 flex flex-wrap items-center justify-between gap-4 hover:bg-[#FAFAFB] transition-colors"
              >
                <div className="flex items-center gap-3.5 min-w-0">
                  <div className="h-9 w-9 rounded-lg border border-[#E4E4E7] bg-[#FAFAFB] flex items-center justify-center shrink-0 text-[#52525B]">
                    {isSheet ? (
                      <FileSpreadsheet className="h-4 w-4" />
                    ) : (
                      <FileText className="h-4 w-4" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[13px] font-medium text-[#111827] truncate" title={doc.filename}>
                        {friendlyFilename(doc.filename)}
                      </span>
                      {needsReview && <StatusDot tone="amber">Needs review</StatusDot>}
                    </div>
                    <div className="mt-0.5 text-[12px] text-[#71717A] flex flex-wrap items-center gap-x-2">
                      <span>{humanDocType(doc.doc_type)}</span>
                      <span>·</span>
                      <span className="tabular-nums">{(doc.byte_size / 1024).toFixed(1)} KB</span>
                      <span>·</span>
                      <span className="font-mono text-[11.5px] text-[#A1A1AA]">
                        {doc.sha256_hash.slice(0, 10)}…{doc.sha256_hash.slice(-6)}
                      </span>
                    </div>
                  </div>
                </div>

                <Button
                  size="sm"
                  variant={verified ? "ghost" : "outline"}
                  disabled={verifyingId === doc.id}
                  onClick={() => handleVerify(doc.id)}
                  className={verified ? "text-[#047857]" : ""}
                >
                  {verified ? (
                    <>
                      <Check className="h-3.5 w-3.5" /> Intact
                    </>
                  ) : verifyingId === doc.id ? (
                    "Checking…"
                  ) : (
                    "Verify"
                  )}
                </Button>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
