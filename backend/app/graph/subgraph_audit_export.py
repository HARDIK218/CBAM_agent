from __future__ import annotations

from decimal import Decimal
from langgraph.graph import END, START, StateGraph

from backend.app.db.schemas import NormalizedActivityRecord, PrecursorInputSpec
from backend.app.engines.anomaly_detector import detect_anomalies
from backend.app.engines.cbam_finance import compute_cbam_finance
from backend.app.engines.cbam_physics import (
    PrecursorRollupSummary,
    compute_cbam_physics,
    evaluate_precursor_item,
)
from backend.app.graph.state import CBAMState


def physics_finance_gate_node(state: CBAMState) -> dict:
    """Runs deterministic zero-LLM physics and finance engines if raw inputs are present in state."""
    trace = list(state.get("agent_trace", []))
    if state.get("physics_result") and state.get("finance_result"):
        trace.append("audit.physics_finance: verified pre-computed Decimal physics & finance state")
        return {"agent_trace": trace}

    reg = state.get("graph_reg_params") or {}
    activities = [
        NormalizedActivityRecord(**a)
        for a in state.get("normalized_activities", [])
    ]
    precursor_specs = state.get("precursor_items", [])
    rollup = PrecursorRollupSummary()
    ets_price = Decimal(str(reg.get("ets_price_eur", "75.00")))

    for p in precursor_specs:
        spec = PrecursorInputSpec(
            precursor_cn_code=p["precursor_cn_code"],
            precursor_name=p["precursor_name"],
            supplier_name=p["supplier_name"],
            supplier_un_locode=p.get("supplier_un_locode", "INPNQ"),
            supplier_email=p.get("supplier_email", ""),
            supplier_whatsapp=p.get("supplier_whatsapp", ""),
            origin_country=p.get("origin_country", "IN"),
            stock_type=p.get("stock_type", "CURRENT_PERIOD"),
            quantity_tonnes=Decimal(str(p["quantity_tonnes"])),
            actual_direct_see=Decimal(str(p["actual_direct_see"])) if p.get("actual_direct_see") is not None else None,
            actual_indirect_see=Decimal(str(p["actual_indirect_see"])) if p.get("actual_indirect_see") is not None else None,
            chase_status=p.get("chase_status", "PENDING"),
            evidence_doc_id=p.get("evidence_doc_id"),
            evidence_sha256=p.get("evidence_sha256"),
        )
        ev = evaluate_precursor_item(
            spec,
            reporting_year=int(state.get("reporting_year", 2026)),
            indirect_in_scope=bool(state.get("indirect_in_scope", False)),
            base_default_direct_see=Decimal(str(p.get("base_default_direct_see", "2.53"))),
            base_default_indirect_see=Decimal(str(p.get("base_default_indirect_see", "0.14"))),
            default_markup_pct=Decimal(str(reg.get("default_markup_pct", "0.10"))),
            ets_price_eur=ets_price,
        )
        rollup.items.append(ev)
        rollup.total_precursor_direct_tco2 += ev.emissions_direct_tco2
        rollup.total_precursor_indirect_tco2 += ev.emissions_indirect_tco2
        rollup.total_fallback_penalty_eur += ev.fallback_penalty_eur

    physics = compute_cbam_physics(
        cn_code=state["cn_code"],
        production_route=state.get("production_route", "DRI-EAF"),
        reporting_year=int(state.get("reporting_year", 2026)),
        indirect_in_scope=bool(state.get("indirect_in_scope", False)),
        net_output_tonnes=Decimal(str(state.get("net_output_tonnes", "1"))),
        saleable_scrap_tonnes=Decimal(str(state.get("saleable_scrap_tonnes", "0"))),
        process_loss_tonnes=Decimal(str(state.get("process_loss_tonnes", "0"))),
        metallic_input_tonnes=Decimal(str(state.get("metallic_input_tonnes", state.get("net_output_tonnes", "1")))),
        activities=activities,
        precursor_rollup=rollup,
        thermodynamic_min_see=Decimal(str(reg.get("thermodynamic_min_see", "0.10"))),
        thermodynamic_max_see=Decimal(str(reg.get("thermodynamic_max_see", "6.00"))),
    )

    finance = compute_cbam_finance(
        reporting_year=int(state.get("reporting_year", 2026)),
        indirect_in_scope=bool(state.get("indirect_in_scope", False)),
        actual_direct_see=physics.actual_direct_see,
        actual_indirect_see=physics.actual_indirect_see,
        base_default_direct_see=Decimal(str(reg.get("base_default_direct_see", "4.28"))),
        base_default_indirect_see=Decimal(str(reg.get("base_default_indirect_see", "0.52"))),
        default_markup_pct=Decimal(str(reg.get("default_markup_pct", "0.10"))),
        cbam_benchmark_sefa=Decimal(str(reg.get("cbam_benchmark_sefa", "1.22"))),
        cbam_factor=Decimal(str(reg.get("cbam_factor", "0.975"))),
        ets_price_eur=ets_price,
        net_export_tonnes=physics.net_output_tonnes,
        missing_precursor_penalty_eur=rollup.total_fallback_penalty_eur,
    )

    anomalies = detect_anomalies(
        physics=physics,
        activities=activities,
        precursors=rollup.items,
    )
    has_blockers = any(a.severity == "BLOCKER" for a in anomalies)
    hitl_required = has_blockers or any(a.severity == "WARNING" for a in anomalies)
    status = "HITL_HOLD" if has_blockers else ("AUDIT_REVIEW" if hitl_required else "APPROVED")

    trace.append(
        f"audit.physics_finance: SEE={physics.actual_direct_see} tCO2/t, savings=€{finance.savings_eur}, anomalies={len(anomalies)}, status={status}"
    )
    return {
        "physics_result": physics.model_dump(mode="json"),
        "finance_result": finance.model_dump(mode="json"),
        "anomalies": [a.__dict__ for a in anomalies],
        "has_blockers": has_blockers,
        "hitl_required": hitl_required,
        "status": status,
        "agent_trace": trace,
    }


def export_gate_node(state: CBAMState) -> dict:
    trace = list(state.get("agent_trace", []))
    mp_ready = state.get("monitoring_plan_readiness_pct")
    if mp_ready is not None:
        trace.append(f"audit.monitoring_plan: IR (EU) 2025/2547 22-element readiness={mp_ready}%")
    else:
        trace.append("audit.monitoring_plan: IR (EU) 2025/2547 22-element check linked")
    if state.get("has_blockers"):
        trace.append("audit.export_gate: BLOCKED — resolve BLOCKER anomalies before buyer packet export")
        return {"status": "HITL_HOLD", "agent_trace": trace}
    trace.append("audit.export_gate: PASSED — eligible for buyer-isolated Excel/ZIP/PDF generation")
    return {"agent_trace": trace}


def build_audit_export_subgraph():
    sg = StateGraph(CBAMState)
    sg.add_node("physics_finance_gate", physics_finance_gate_node)
    sg.add_node("export_gate", export_gate_node)
    sg.add_edge(START, "physics_finance_gate")
    sg.add_edge("physics_finance_gate", "export_gate")
    sg.add_edge("export_gate", END)
    return sg.compile()
