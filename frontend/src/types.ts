export interface OrganizationItem {
  id: string;
  org_code: string;
  name: string;
  org_type: string;
  city: string;
  runs_count: number;
  installations: Array<{
    id: string;
    installation_code: string;
    name: string;
    city: string;
    un_locode: string;
  }>;
}

export interface RunSummary {
  id: string;
  run_code: string;
  installation_name: string;
  un_locode: string;
  reporting_year: number;
  reporting_period: string;
  cn_code: string;
  itc_hs_code: string | null;
  production_route: string;
  status: string;
  total_net_output_tonnes: string;
  actual_direct_see: string;
  actual_indirect_see: string;
  marked_up_default_see: string;
  sefa_deduction: string;
  chargeable_actual_see: string;
  ets_price_eur: string;
  actual_liability_eur: string;
  default_liability_eur: string;
  savings_eur: string;
  missing_precursor_penalty_eur: string;
  mass_balance_error_pct: string;
  verifier_signoff_by: string | null;
  verifier_signoff_at: string | null;
  signoff_sha256: string | null;
  buyer_count: number;
  precursor_pending_count: number;
  open_blockers: number;
  open_warnings: number;
}

export interface OverviewResponse {
  runs_count: number;
  buyers_count: number;
  de_minimis_exempt_count: number;
  evidence_docs_count: number;
  regulatory_rows_count: number;
  pending_precursors_count: number;
  open_blockers_count: number;
  open_warnings_count: number;
  total_export_tonnes: string;
  total_actual_liability_eur: string;
  total_default_liability_eur: string;
  total_savings_eur: string;
  total_missing_precursor_penalty_eur: string;
  active_ets_period: string;
  active_ets_price_eur: string;
  organization_filter?: string | null;
  whatsapp_provider?: string;
  parser_provider?: string;
  llm_provider?: string;
  runs: RunSummary[];
}

export interface ActivityInputItem {
  id: string;
  input_category: string;
  material_code: string;
  raw_header: string;
  raw_value: string;
  raw_unit: string;
  normalized_quantity: string;
  normalized_unit: string;
  ncv_gj_per_tonne: string | null;
  energy_gj: string | null;
  emission_factor: string;
  oxidation_factor: string;
  computed_tco2: string;
  is_ppa_qualified: boolean;
  evidence_doc_id: string | null;
  evidence_sha256: string | null;
  ncv_cert_doc_id: string | null;
  ncv_cert_sha256: string | null;
  lineage_note: string | null;
}

export interface PrecursorItem {
  id: string;
  precursor_cn_code: string;
  precursor_name: string;
  supplier_name: string;
  supplier_un_locode: string;
  supplier_email: string;
  supplier_whatsapp: string;
  stock_type: string;
  quantity_tonnes: string;
  actual_direct_see: string | null;
  actual_indirect_see: string | null;
  applied_see: string;
  used_default_fallback: boolean;
  fallback_penalty_eur: string;
  chase_status: string;
  reminder_count: number;
  last_chased_at: string | null;
  evidence_doc_id: string | null;
  evidence_sha256: string | null;
}

export interface BuyerShipmentItem {
  id: string;
  buyer_id: string;
  buyer_name: string;
  buyer_eori: string;
  buyer_country: string;
  shipping_bill_no: string;
  shipment_date: string;
  itc_hs_code: string;
  cn_code: string;
  quantity_tonnes: string;
  cumulative_annual_tonnes: string;
  de_minimis_exempt: boolean;
  allocated_actual_tco2: string;
  allocated_chargeable_tco2: string;
  allocated_actual_eur: string;
  allocated_default_eur: string;
  allocated_savings_eur: string;
}

export interface AnomalyItem {
  id: string;
  code: string;
  severity: "BLOCKER" | "WARNING" | "INFO";
  title: string;
  description: string;
  regulatory_citation: string;
  affected_entity_id: string | null;
  status: "OPEN" | "RESOLVED" | "OVERRIDDEN";
  resolution_note: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
}

export interface EvidenceDocItem {
  id: string;
  doc_type: string;
  filename: string;
  mime_type: string;
  storage_key: string;
  storage_bucket: string;
  sha256_hash: string;
  byte_size: number;
  metadata_json: Record<string, unknown>;
}

export interface CommLogItem {
  id: string;
  channel: string;
  direction: string;
  recipient: string;
  template_name: string | null;
  message_body: string;
  status: string;
  created_at: string | null;
}

export interface RunDetailResponse {
  summary: RunSummary;
  installation: {
    name: string;
    operator_legal_name: string;
    un_locode: string;
    city: string;
    state: string;
    country_code: string;
    address: string;
  };
  regulatory: {
    product_name: string;
    sector: string;
    system_boundary_ref: string;
    indirect_in_scope: boolean;
    cbam_benchmark_sefa: string;
    cbam_benchmark_sefa_actual?: string;
    cbam_benchmark_sefa_default?: string;
    cbam_factor: string;
    default_markup_pct: string;
    base_default_direct_see: string;
    thermodynamic_min_see: string;
    thermodynamic_max_see: string;
    regulation_ref: string;
    source_type: string;
  };
  mass_balance: {
    metallic_input_tonnes: string;
    net_output_tonnes: string;
    saleable_scrap_tonnes: string;
    process_loss_tonnes: string;
    error_pct: string;
  };
  emissions: {
    direct_emissions_tco2: string;
    indirect_emissions_tco2: string;
    precursor_emissions_tco2: string;
    actual_direct_see: string;
    actual_indirect_see: string;
    actual_total_see: string;
    default_total_see: string;
    marked_up_default_see: string;
    sefa_deduction: string;
    chargeable_actual_see: string;
    chargeable_default_see: string;
    carbon_price_paid_india_eur: string;
  };
  activity_inputs: ActivityInputItem[];
  precursor_items: PrecursorItem[];
  shipments: BuyerShipmentItem[];
  anomalies: AnomalyItem[];
  evidence_docs: EvidenceDocItem[];
  communication_logs: CommLogItem[];
  graph_trace: string[];
  verifier_notes: string | null;
}

export interface UKCBAMResponse {
  run_id: string;
  run_code: string;
  period_key: string;
  sector: string;
  cn_code: string;
  live_from: string;
  indirect_in_scope: boolean;
  net_export_tonnes: string;
  actual_direct_see: string;
  actual_indirect_see_excluded: string;
  total_direct_tco2: string;
  uk_ets_ref_gbp_per_tco2: string;
  free_allowance_adj_pct: string;
  effective_tax_rate_gbp_per_tco2: string;
  gross_uk_liability_gbp: string;
  carbon_price_relief_gbp: string;
  net_uk_liability_gbp: string;
  customs_value_gbp: string;
  uk_threshold_gbp: string;
  uk_threshold_exempt: boolean;
  default_uk_liability_gbp: string;
  savings_vs_default_gbp: string;
  eu_liability_eur_equivalent: string;
  eu_liability_gbp_equivalent: string;
  eur_to_gbp_rate: string;
  delta_uk_minus_eu_gbp: string;
  effective_tax_per_tonne_gbp: string;
  regime_notes: string[];
  source_ref: string;
  shipment_comparisons: Array<{
    shipment_id: string;
    buyer_name: string;
    buyer_country: string;
    quantity_tonnes: string;
    eu_de_minimis_exempt: boolean;
    eu_liability_eur: string;
    eu_liability_gbp_equiv: string;
    uk_customs_value_gbp: string;
    uk_threshold_exempt: boolean;
    uk_liability_gbp: string;
    delta_uk_minus_eu_gbp: string;
  }>;
}

export interface MaterialityResponse {
  run_id: string;
  run_code: string;
  cn_code: string;
  reporting_year: number;
  net_output_tonnes: string;
  indirect_in_scope: boolean;
  actual_in_scope_see: string;
  sefa_deduction: string;
  see_materiality_ceiling: string;
  sefa_materiality_ceiling: string;
  rss_combined_delta_see: string;
  rss_pct_of_ceiling: string;
  linear_worst_case_delta_see: string;
  linear_pct_of_ceiling: string;
  predicted_verifier_opinion: string;
  regulatory_basis: string;
  items: Array<{
    stream_id: string;
    stream_type: string;
    label: string;
    material_code: string;
    evidence_tier: string;
    in_scope_for_see: boolean;
    quantity_value: string;
    quantity_unit: string;
    contribution_see_tco2_per_t: string;
    uncertainty_pct: string;
    partial_derivative_formula: string;
    delta_see_tco2_per_t: string;
    pct_of_materiality_ceiling: string;
    risk_band: "HIGH" | "MEDIUM" | "LOW";
    remediation_action: string | null;
  }>;
  top_corrective_actions: Array<{
    rank: string;
    stream: string;
    delta_see_tco2_per_t: string;
    pct_of_ceiling: string;
    action: string;
  }>;
}

export interface MonitoringPlanElement {
  element_no: number;
  title: string;
  legal_ref: string;
  status: "COMPLETE" | "NEEDS_INPUT" | "NOT_APPLICABLE_WITH_REASON";
  narrative: string;
  meter_id: string | null;
  meter_calibration_due_date: string | null;
  calibration_overdue: boolean;
  owner: string;
  evidence_hashes: string[];
  updated_at: string;
}

export interface MonitoringPlanResponse {
  id: string;
  run_id: string;
  run_code: string;
  cn_code: string;
  reporting_period: string;
  version: string;
  language: string;
  retention_years: number;
  legal_basis: string;
  updated_by: string | null;
  updated_at: string | null;
  summary: {
    total_elements: number;
    complete_count: number;
    not_applicable_count: number;
    needs_input_count: number;
    readiness_pct: number;
    overdue_meters_count: number;
    overdue_meters: Array<{
      element_no: number;
      title: string;
      meter_id: string | null;
      due_date: string | null;
    }>;
  };
  elements: MonitoringPlanElement[];
}

export interface OptimizeResponse {
  run_id: string;
  feasible: boolean;
  status_message: string;
  regime: string;
  demand_tonnes: string;
  constraints_verified_decimal: boolean;
  baseline_procurement_eur: string;
  baseline_power_eur: string;
  baseline_cbam_eur: string;
  baseline_total_landed_eur: string;
  baseline_emissions_tco2: string;
  optimal_procurement_eur: string;
  optimal_power_eur: string;
  optimal_cbam_eur: string;
  optimal_total_landed_eur: string;
  optimal_emissions_tco2: string;
  procurement_delta_eur: string;
  cbam_delta_eur: string;
  net_savings_eur: string;
  emissions_avoided_tco2: string;
  marginal_abatement_cost_eur_per_tco2: string | null;
  optimal_ppa_share_pct: string;
  optimal_scrap_share_pct: string;
  optimal_scrap_tonnes: string;
  allocations: Array<{
    supplier_id: string;
    supplier_name: string;
    is_verified: string;
    price_eur_per_t: string;
    direct_see: string;
    baseline_tonnes: string;
    optimal_tonnes: string;
    delta_tonnes: string;
  }>;
  pareto_frontier: Array<{
    label: string;
    emissions_tco2: string;
    total_landed_eur: string;
    scrap_share_pct: string;
  }>;
}

export interface QuotePricingResponse {
  destination: string;
  delivery_year: string;
  cn_code: string;
  basis: string;
  basis_note: string;
  shipment_tonnes: string;
  see_applied: string;
  sefa_applied: string;
  base_fob_eur_per_t: string;
  implied_unit_cost_eur_per_t: string;
  cbam_exposure_eur_per_t: string;
  cbam_exposure_ets_minus_20_eur_per_t: string;
  cbam_exposure_ets_plus_20_eur_per_t: string;
  total_cbam_exposure_eur: string;
  unadjusted_margin_erosion_pct_pts: string;
  min_fob_break_even_eur_per_t: string;
  min_fob_margin_preserved_eur_per_t: string;
  quote_at_ets_plus_20_eur_per_t: string;
}

export interface BOMRollupResponse {
  topological_order: string[];
  root_node_id: string;
  root_total_see_tco2_per_t: string;
  pre_consumer_scrap_tco2_per_t: string;
  post_consumer_scrap_tco2_per_t: string;
  edges: Array<{
    parent_id: string;
    child_id: string;
    mass_ratio_per_parent_t: string;
  }>;
  nodes: Array<{
    node_id: string;
    name: string;
    cn_code: string;
    node_type: string;
    scrap_class: string;
    own_see_tco2_per_t: string;
    upstream_see_tco2_per_t: string;
    total_see_tco2_per_t: string;
    note: string;
  }>;
}

export interface RegulatoryTablesResponse {
  cbam_regulatory_tables: Array<{
    cn_code: string;
    reporting_year: number;
    sector: string;
    product_name: string;
    production_route: string;
    good_type: string;
    indirect_in_scope: boolean;
    base_default_direct_see: string;
    default_markup_pct: string;
    cbam_benchmark_sefa: string;
    cbam_benchmark_sefa_actual?: string;
    cbam_benchmark_sefa_default?: string;
    cbam_factor: string;
    regulation_ref: string;
    source_type: string;
  }>;
  eu_ets_prices: Array<{
    period_key: string;
    reporting_year: number;
    cadence: string;
    price_eur_per_tco2: string;
    effective_from: string;
    effective_to: string;
  }>;
  uk_cbam_rates?: Array<{
    period_key: string;
    reporting_year: number;
    sector: string;
    uk_ets_ref_gbp_per_tco2: string;
    free_allowance_adj_pct: string;
    effective_tax_rate_gbp_per_tco2: string;
    effective_from: string;
    effective_to: string;
    source_ref: string;
    source_type: string;
  }>;
  emission_factors: Array<{
    factor_code: string;
    category: string;
    display_name: string;
    default_ncv_gj_per_tonne: string | null;
    ef_tco2_per_gj: string | null;
    ef_tco2_per_mwh: string | null;
    process_ef_tco2_per_tonne: string | null;
    oxidation_factor: string;
    requires_ncv_lab_cert: boolean;
    source_ref: string;
  }>;
}

export interface RegulatoryQueryResponse {
  answer: string;
  citations: Array<{
    chunk_id: string;
    citation: string;
    topic: string;
    source_file: string;
    excerpt: string;
  }>;
  numeric_disclaimer: string;
}
