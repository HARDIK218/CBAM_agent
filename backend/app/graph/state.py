from __future__ import annotations

from typing import Any, Optional, TypedDict


class CBAMState(TypedDict, total=False):
    run_id: str
    run_code: str
    cn_code: str
    itc_hs_code: str
    country_code: str
    reporting_year: int
    reporting_period: str
    production_route: str
    sector: str
    indirect_in_scope: bool
    is_cbam_covered: bool

    # Sub-Graph 1 outputs (Ingestion)
    raw_file_paths: list[str]
    header_resolution_map: dict[str, dict[str, Optional[str]]]
    normalized_activities: list[dict[str, Any]]
    evidence_hashes: dict[str, str]
    net_output_tonnes: str
    saleable_scrap_tonnes: str
    process_loss_tonnes: str
    metallic_input_tonnes: str

    # Sub-Graph 2 outputs (Precursor BOM & Chase)
    precursor_items: list[dict[str, Any]]
    pending_suppliers: list[str]
    missing_precursor_penalty_eur: str
    chase_actions_taken: list[dict[str, str]]

    # Sub-Graph 3 outputs (Physics, Finance, Audit & Export)
    physics_result: dict[str, Any]
    finance_result: dict[str, Any]
    anomalies: list[dict[str, Any]]
    citations: list[dict[str, str]]
    has_blockers: bool
    hitl_required: bool
    status: str
    monitoring_plan_readiness_pct: Optional[int]

    # Buyer-isolated export artifacts
    buyer_filter_id: Optional[str]
    exported_packets: list[dict[str, str]]

    # Execution trace
    agent_trace: list[str]
    errors: list[str]
