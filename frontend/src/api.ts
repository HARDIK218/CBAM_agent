import type {
  BOMRollupResponse,
  MaterialityResponse,
  MonitoringPlanResponse,
  OptimizeResponse,
  OrganizationItem,
  OverviewResponse,
  QuotePricingResponse,
  RegulatoryQueryResponse,
  RegulatoryTablesResponse,
  RunDetailResponse,
  UKCBAMResponse,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // ignore non-json
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getOrganizations: () => request<OrganizationItem[]>("/api/organizations"),
  getOverview: (organizationId?: string | null) =>
    request<OverviewResponse>(
      organizationId ? `/api/overview?organization_id=${encodeURIComponent(organizationId)}` : "/api/overview"
    ),
  getRunDetail: (runId: string, organizationId?: string | null) =>
    request<RunDetailResponse>(
      organizationId
        ? `/api/runs/${runId}?organization_id=${encodeURIComponent(organizationId)}`
        : `/api/runs/${runId}`
    ),
  getUKCBAM: (runId: string, periodKey = "2027-Q1") =>
    request<UKCBAMResponse>(`/api/runs/${runId}/uk-cbam?period_key=${encodeURIComponent(periodKey)}`),
  getMateriality: (runId: string) => request<MaterialityResponse>(`/api/runs/${runId}/materiality`),
  getMonitoringPlan: (runId: string) => request<MonitoringPlanResponse>(`/api/runs/${runId}/monitoring-plan`),
  updateMonitoringElement: (
    runId: string,
    elementNo: number,
    payload: {
      status?: "COMPLETE" | "NEEDS_INPUT" | "NOT_APPLICABLE_WITH_REASON";
      narrative?: string;
      meter_id?: string;
      meter_calibration_due_date?: string;
      owner?: string;
      draft_with_llm?: boolean;
    }
  ) =>
    request<MonitoringPlanResponse>(`/api/runs/${runId}/monitoring-plan/elements/${elementNo}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  monitoringExportUrl: (runId: string, fmt: "pdf" | "json" | "csv") =>
    `/api/runs/${runId}/monitoring-plan/export/${fmt}`,
  o3ciExportUrl: (runId: string) => `/api/runs/${runId}/export/o3ci`,
  optimizeRun: (
    runId: string,
    payload: {
      regime: "EU" | "UK";
      max_ppa_share_pct: number;
      min_scrap_share_pct: number;
      max_scrap_share_pct: number;
      scrap_price_eur_per_t: number;
      grid_tariff_eur_per_mwh: number;
      ppa_tariff_eur_per_mwh: number;
    }
  ) =>
    request<OptimizeResponse>(`/api/runs/${runId}/optimize`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  quotePricing: (
    runId: string,
    payload: {
      destination: string;
      delivery_year: number;
      shipment_tonnes: number;
      base_fob_eur_per_t: number;
      target_gross_margin_pct: number;
      use_actual_see: boolean;
    }
  ) =>
    request<QuotePricingResponse>(`/api/runs/${runId}/quote-pricing`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  bomRollup: (runId: string) =>
    request<BOMRollupResponse>(`/api/runs/${runId}/bom-rollup`, {
      method: "POST",
      body: JSON.stringify({ use_preset: true }),
    }),
  chasePrecursor: (
    itemId: string,
    channel: "WHATSAPP" | "EMAIL" | "BOTH",
    forceOutsideBusinessHours = false
  ) =>
    request<{ dispatched: boolean; status?: string; channels?: string[]; reminder_count?: number }>(
      `/api/precursors/${itemId}/chase`,
      {
        method: "POST",
        body: JSON.stringify({
          precursor_item_id: itemId,
          channel,
          force_outside_business_hours: forceOutsideBusinessHours,
        }),
      }
    ),
  simulateWhatsappReply: (itemId: string, messageBody: string, hasMediaPayload = false) =>
    request<{
      outcome: string;
      chase_status: string;
      detected_language: string;
      missing_fields: string[];
      reply_mode: string | null;
      reply_message: string;
      sandbox_mode: boolean;
      staged_evidence_sha256: string | null;
    }>(`/api/precursors/${itemId}/simulate-whatsapp-reply`, {
      method: "POST",
      body: JSON.stringify({ message_body: messageBody, has_media_payload: hasMediaPayload }),
    }),
  submitSupplierActuals: (payload: {
    precursor_item_id: string;
    actual_direct_see: number;
    actual_indirect_see: number;
    supplier_un_locode?: string;
    notes?: string;
  }) =>
    request<{
      savings_gain_eur: string;
      run_actual_direct_see: string;
      evidence_sha256: string;
    }>("/api/precursors/submit-actuals", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateActivity: (
    activityId: string,
    payload: {
      raw_value?: string;
      normalized_quantity?: number;
      ncv_gj_per_tonne?: number | null;
      is_ppa_qualified?: boolean;
      lineage_note?: string;
    }
  ) =>
    request<{
      activity_id: string;
      normalized_quantity: string;
      computed_tco2: string;
      is_ppa_qualified: boolean;
      run_actual_direct_see: string;
      run_savings_eur: string;
      run_status: string;
    }>(`/api/activities/${activityId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  importTally: async (
    runId: string,
    opts: { file?: File; useFixture?: boolean }
  ): Promise<{
    doc_id: string;
    filename: string;
    sha256_hash: string;
    source_format: string;
    total_vouchers_scanned: number;
    ignored_vouchers: number;
    imported_activity_rows: Array<{ voucher_number: string; material_code: string; normalized_quantity: string; normalized_unit: string }>;
    run_actual_direct_see: string;
  }> => {
    const fd = new FormData();
    if (opts.file) fd.append("file", opts.file);
    if (opts.useFixture) fd.append("use_fixture", "true");
    const res = await fetch(`/api/runs/${runId}/import-tally`, { method: "POST", body: fd });
    if (!res.ok) {
      let detail = `Tally import failed (${res.status})`;
      try {
        detail = (await res.json()).detail || detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return res.json();
  },
  uploadDocument: async (
    runId: string,
    formData: FormData
  ): Promise<{
    doc_id: string;
    filename: string;
    doc_type: string;
    sha256_hash: string;
    byte_size: number;
    ocr_flags_created?: number;
    applied_updates: string[];
    run_actual_direct_see: string;
    run_savings_eur: string;
    open_warnings: number;
  }> => {
    const res = await fetch(`/api/runs/${runId}/upload`, { method: "POST", body: formData });
    if (!res.ok) {
      let detail = `Upload failed (${res.status})`;
      try {
        detail = (await res.json()).detail || detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return res.json();
  },
  addActivityEntry: async (
    runId: string,
    formData: FormData
  ): Promise<{
    activity_id: string;
    material_code: string;
    normalized_quantity: string;
    normalized_unit: string;
    computed_tco2: string;
    evidence_sha256: string | null;
    run_actual_direct_see: string;
    run_savings_eur: string;
  }> => {
    const res = await fetch(`/api/runs/${runId}/activities`, { method: "POST", body: formData });
    if (!res.ok) {
      let detail = `Could not save entry (${res.status})`;
      try {
        detail = (await res.json()).detail || detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return res.json();
  },
  resolveAnomaly: (anomalyId: string, resolved_by: string, resolution_note: string) =>
    request(`/api/anomalies/${anomalyId}/resolve`, {
      method: "POST",
      body: JSON.stringify({ resolved_by, resolution_note, action: "RESOLVED" }),
    }),
  signoffRun: (runId: string, verifier_name: string, notes: string, override_warnings: boolean) =>
    request<{ signoff_sha256?: string }>(`/api/runs/${runId}/signoff`, {
      method: "POST",
      body: JSON.stringify({ verifier_name, notes, override_warnings }),
    }),
  verifyEvidence: (docId: string) =>
    request<{
      doc_id: string;
      filename: string;
      expected_sha256: string;
      computed_sha256: string;
      integrity_verified: boolean;
      byte_size: number;
    }>(`/api/evidence/${docId}/verify`),
  getRegulatoryTables: () => request<RegulatoryTablesResponse>("/api/regulatory/tables"),
  queryRegulatory: (question: string, sector?: string, cn_code?: string) =>
    request<RegulatoryQueryResponse>("/api/regulatory/query", {
      method: "POST",
      body: JSON.stringify({ question, sector, cn_code }),
    }),
  downloadUrl: (shipmentId: string, artifactType: "excel" | "pdf" | "zip") =>
    `/api/shipments/${shipmentId}/download/${artifactType}`,
};
