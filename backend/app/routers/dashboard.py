from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel
from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.ec_excel_exporter import BuyerIsolatedExportData
from backend.app.adapters.packet_packager import EvidenceBundleItem, build_verifier_evidence_zip
from backend.app.adapters.parser_base import get_parser_provider
from backend.app.adapters.storage import compute_sha256, get_storage_provider
from backend.app.adapters.tally_importer import parse_tally_csv, parse_tally_prime_xml
from backend.app.config import get_settings
from backend.app.db.models import (
    ActivityInput,
    AnomalyFlag,
    BuyerShipment,
    CBAMRegulatoryTable,
    CommunicationLog,
    ComplianceRun,
    EUBuyer,
    EUETSPrice,
    EmissionFactorTable,
    EvidenceDocument,
    Installation,
    MonitoringPlan,
    Organization,
    PrecursorBOMItem,
    UKCBAMRate,
)
from backend.app.db.schemas import (
    ActivityUpdateRequest,
    NormalizedActivityRecord,
    PrecursorChaseRequest,
    PrecursorInputSpec,
    RegulatoryQueryRequest,
    ResolveAnomalyRequest,
    SignoffRequest,
    SimulatorRequest,
    SupplierActualSubmission,
)
from backend.app.db.session import SyncSessionLocal
from backend.app.engines.anomaly_detector import detect_anomalies
from backend.app.engines.cbam_finance import allocate_buyer_liability, compute_cbam_finance
from backend.app.engines.cbam_physics import (
    CEA_GRID_EF_FALLBACK_TCO2_PER_MWH,
    PrecursorRollupSummary,
    compute_cbam_physics,
    evaluate_precursor_item,
)
from backend.app.engines.uk_cbam import compute_uk_cbam_liability, normalize_uk_sector
from backend.app.engines.materiality import compute_materiality_risk
from backend.app.engines.monitoring_plan import (
    build_default_22_elements,
    bump_version,
    draft_element_prose_with_llm,
    refresh_calibration_flags,
    summarize_monitoring_plan,
)
from backend.app.engines.bom_dag import (
    BOMCycleError,
    BOMEdge,
    BOMNode,
    default_fastener_bom_preset,
    rollup_bom_dag,
)
from backend.app.engines.optimizer import (
    CandidateSupplier,
    compute_export_quote,
    optimize_landed_cost,
)
from backend.app.exporters.monitoring_plan_exporter import (
    export_monitoring_plan_csv,
    export_monitoring_plan_json,
    export_monitoring_plan_pdf,
)
from backend.app.exporters.o3ci_exporter import build_o3ci_operator_submission
from backend.app.engines.unit_normalizer import (
    electricity_to_tco2,
    fuel_to_gj_and_tco2,
    normalize_electricity_to_mwh,
    normalize_volume_to_tonnes,
    process_material_to_tco2,
)
from backend.app.graph.rag_regulator import answer_regulatory_question
from backend.app.graph.supervisor import supervisor_graph
from backend.app.scheduler.tasks import dispatch_single_precursor_chase

router = APIRouter(prefix="/api", tags=["cbam-dashboard"])


def _str_dec(val: Optional[Decimal], places: str = "0.01") -> Optional[str]:
    if val is None:
        return None
    return str(val)


def _get_reg_row(
    session: Session, cn_code: str, year: int, route: Optional[str] = None
) -> CBAMRegulatoryTable:
    # Always prioritize OFFICIAL override over SEED, then latest version_tag descending
    from sqlalchemy import case

    source_rank = case((CBAMRegulatoryTable.source_type == "OFFICIAL", 0), else_=1)
    row = None
    if route:
        row = session.execute(
            select(CBAMRegulatoryTable)
            .where(
                CBAMRegulatoryTable.cn_code == cn_code,
                CBAMRegulatoryTable.country_code == "IN",
                CBAMRegulatoryTable.reporting_year == year,
                CBAMRegulatoryTable.production_route == route,
            )
            .order_by(source_rank, CBAMRegulatoryTable.version_tag.desc())
        ).scalars().first()
    if not row:
        row = session.execute(
            select(CBAMRegulatoryTable)
            .where(
                CBAMRegulatoryTable.cn_code == cn_code,
                CBAMRegulatoryTable.country_code == "IN",
                CBAMRegulatoryTable.reporting_year == year,
            )
            .order_by(source_rank, CBAMRegulatoryTable.version_tag.desc())
        ).scalars().first()
    if not row:
        raise HTTPException(
            status_code=404,
            detail=f"Regulatory table row not found for CN {cn_code}, year {year}, route {route}",
        )
    return row


def _recalculate_run(session: Session, run: ComplianceRun) -> None:
    """Re-run zero-LLM deterministic engines + supervisor trace + refresh buyer allocations."""
    reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
    acts_orm = list(
        session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all()
    )
    activities = [
        NormalizedActivityRecord(
            input_category=a.input_category,  # type: ignore[arg-type]
            material_code=a.material_code,
            raw_header=a.raw_header,
            raw_value=a.raw_value,
            raw_unit=a.raw_unit,
            normalized_quantity=a.normalized_quantity,
            normalized_unit=a.normalized_unit,  # type: ignore[arg-type]
            ncv_gj_per_tonne=a.ncv_gj_per_tonne,
            energy_gj=a.energy_gj,
            emission_factor=a.emission_factor,
            oxidation_factor=a.oxidation_factor,
            computed_tco2=a.computed_tco2,
            is_ppa_qualified=a.is_ppa_qualified,
            evidence_doc_id=a.evidence_doc_id,
            evidence_sha256=a.evidence_sha256,
            ncv_cert_doc_id=a.ncv_cert_doc_id,
            ncv_cert_sha256=a.ncv_cert_sha256,
            lineage_note=a.lineage_note,
        )
        for a in acts_orm
    ]

    precursors_orm = list(
        session.execute(
            select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)
        ).scalars().all()
    )
    rollup = PrecursorRollupSummary()
    for p in precursors_orm:
        p_reg = _get_reg_row(session, p.precursor_cn_code, run.reporting_year)
        spec = PrecursorInputSpec(
            precursor_cn_code=p.precursor_cn_code,
            precursor_name=p.precursor_name,
            supplier_name=p.supplier_name,
            supplier_un_locode=p.supplier_un_locode,
            supplier_email=p.supplier_email,
            supplier_whatsapp=p.supplier_whatsapp,
            origin_country=p.origin_country,
            stock_type=p.stock_type,  # type: ignore[arg-type]
            quantity_tonnes=p.quantity_tonnes,
            actual_direct_see=p.actual_direct_see,
            actual_indirect_see=p.actual_indirect_see,
            chase_status=p.chase_status,
            evidence_doc_id=p.evidence_doc_id,
            evidence_sha256=p.evidence_sha256,
        )
        ev = evaluate_precursor_item(
            spec,
            reporting_year=run.reporting_year,
            indirect_in_scope=reg.indirect_in_scope,
            base_default_direct_see=p_reg.base_default_direct_see,
            base_default_indirect_see=p_reg.base_default_indirect_see,
            default_markup_pct=reg.default_markup_pct,
            ets_price_eur=run.ets_price_eur,
        )
        p.applied_see = ev.applied_see
        p.used_default_fallback = ev.used_default_fallback
        p.fallback_penalty_eur = ev.fallback_penalty_eur
        rollup.items.append(ev)
        rollup.total_precursor_direct_tco2 += ev.emissions_direct_tco2
        rollup.total_precursor_indirect_tco2 += ev.emissions_indirect_tco2
        rollup.total_fallback_penalty_eur += ev.fallback_penalty_eur

    physics = compute_cbam_physics(
        cn_code=run.cn_code,
        production_route=run.production_route,
        reporting_year=run.reporting_year,
        indirect_in_scope=reg.indirect_in_scope,
        net_output_tonnes=run.total_net_output_tonnes,
        saleable_scrap_tonnes=run.saleable_scrap_tonnes,
        process_loss_tonnes=run.process_loss_tonnes,
        metallic_input_tonnes=run.metallic_input_tonnes,
        activities=activities,
        precursor_rollup=rollup,
        thermodynamic_min_see=reg.thermodynamic_min_see,
        thermodynamic_max_see=reg.thermodynamic_max_see,
    )
    finance = compute_cbam_finance(
        reporting_year=run.reporting_year,
        indirect_in_scope=reg.indirect_in_scope,
        actual_direct_see=physics.actual_direct_see,
        actual_indirect_see=physics.actual_indirect_see,
        base_default_direct_see=reg.base_default_direct_see,
        base_default_indirect_see=reg.base_default_indirect_see,
        default_markup_pct=reg.default_markup_pct,
        cbam_benchmark_sefa=reg.cbam_benchmark_sefa,
        cbam_benchmark_sefa_actual=reg.cbam_benchmark_sefa_actual or reg.cbam_benchmark_sefa,
        cbam_benchmark_sefa_default=reg.cbam_benchmark_sefa_default or reg.cbam_benchmark_sefa,
        cbam_factor=reg.cbam_factor,
        ets_price_eur=run.ets_price_eur,
        net_export_tonnes=run.total_net_output_tonnes,
        carbon_price_paid_india_eur=run.carbon_price_paid_india_eur,
        missing_precursor_penalty_eur=rollup.total_fallback_penalty_eur,
        cn_code=run.cn_code,
    )

    run.direct_emissions_tco2 = physics.direct_emissions_tco2
    run.indirect_emissions_tco2 = physics.indirect_emissions_tco2
    run.precursor_emissions_tco2 = physics.precursor_emissions_tco2
    run.actual_direct_see = physics.actual_direct_see
    run.actual_indirect_see = physics.actual_indirect_see
    run.actual_total_see = physics.actual_total_see
    run.default_total_see = finance.base_default_in_scope_see
    run.marked_up_default_see = finance.marked_up_default_see
    run.sefa_deduction = finance.sefa_deduction
    run.chargeable_actual_see = finance.chargeable_actual_see
    run.chargeable_default_see = finance.chargeable_default_see
    run.actual_liability_eur = finance.actual_liability_eur
    run.default_liability_eur = finance.default_liability_eur
    run.savings_eur = finance.savings_eur
    run.missing_precursor_penalty_eur = finance.missing_precursor_penalty_eur
    run.mass_balance_error_pct = physics.mass_balance_error_pct

    # Refresh buyer allocations & clear stale packet paths so downloads stay fresh
    shipments = list(
        session.execute(select(BuyerShipment).where(BuyerShipment.run_id == run.id)).scalars().all()
    )
    dm_names: list[str] = []
    for sh in shipments:
        buyer = session.get(EUBuyer, sh.buyer_id)
        alloc = allocate_buyer_liability(
            buyer_quantity_tonnes=sh.quantity_tonnes,
            cumulative_annual_tonnes=sh.cumulative_annual_tonnes,
            in_scope_actual_see=physics.in_scope_actual_see,
            chargeable_actual_see=finance.chargeable_actual_see,
            chargeable_default_see=finance.chargeable_default_see,
            ets_price_eur=run.ets_price_eur,
            cn_code=run.cn_code,
            destination_country=buyer.country_code if buyer else None,
        )
        sh.de_minimis_exempt = alloc.de_minimis_exempt
        sh.allocated_actual_tco2 = alloc.allocated_actual_tco2
        sh.allocated_chargeable_tco2 = alloc.allocated_chargeable_tco2
        sh.allocated_actual_eur = alloc.allocated_actual_eur
        sh.allocated_default_eur = alloc.allocated_default_eur
        sh.allocated_savings_eur = alloc.allocated_savings_eur
        sh.excel_export_path = None
        sh.verifier_zip_path = None
        sh.savings_pdf_path = None
        if sh.de_minimis_exempt and buyer:
            dm_names.append(f"{buyer.name} ({buyer.eori_number})")

    # Refresh auto-detected anomalies while preserving RESOLVED/OVERRIDDEN records
    existing_resolved = {
        (a.code, a.affected_entity_id): a
        for a in session.execute(select(AnomalyFlag).where(AnomalyFlag.run_id == run.id)).scalars().all()
        if a.status in {"RESOLVED", "OVERRIDDEN"}
    }
    for old in session.execute(
        select(AnomalyFlag).where(AnomalyFlag.run_id == run.id, AnomalyFlag.status == "OPEN")
    ).scalars().all():
        session.delete(old)

    inst = session.get(Installation, run.installation_id)
    new_flags = detect_anomalies(
        physics=physics,
        activities=activities,
        precursors=rollup.items,
        has_de_minimis_buyers=bool(dm_names),
        de_minimis_buyer_names=dm_names,
        installation_un_locode=inst.un_locode if inst else None,
        installation_latitude=inst.latitude if inst else None,
        installation_longitude=inst.longitude if inst else None,
    )
    for nf in new_flags:
        if (nf.code, nf.affected_entity_id) in existing_resolved:
            continue
        session.add(
            AnomalyFlag(
                run_id=run.id,
                code=nf.code,
                severity=nf.severity,
                title=nf.title,
                description=nf.description,
                regulatory_citation=nf.regulatory_citation,
                affected_entity_id=nf.affected_entity_id,
                status="OPEN",
            )
        )

    graph_out = supervisor_graph.invoke(
        {
            "run_id": run.id,
            "run_code": run.run_code,
            "itc_hs_code": run.itc_hs_code or run.cn_code,
            "cn_code": run.cn_code,
            "reporting_year": run.reporting_year,
            "reporting_period": run.reporting_period,
            "production_route": run.production_route,
            "normalized_activities": [a.model_dump(mode="json") for a in activities],
            "precursor_items": [
                {
                    "precursor_cn_code": p.precursor_cn_code,
                    "supplier_name": p.supplier_name,
                    "chase_status": p.chase_status,
                    "used_default_fallback": p.used_default_fallback,
                    "fallback_penalty_eur": str(p.fallback_penalty_eur),
                }
                for p in precursors_orm
            ],
            "physics_result": physics.model_dump(mode="json"),
            "finance_result": finance.model_dump(mode="json"),
            "anomalies": [a.__dict__ for a in new_flags],
            "has_blockers": any(a.severity == "BLOCKER" for a in new_flags),
            "hitl_required": any(a.severity in {"BLOCKER", "WARNING"} for a in new_flags),
            "status": run.status,
            "agent_trace": [],
            "errors": [],
        }
    )
    run.graph_state_json = {"agent_trace": graph_out.get("agent_trace", [])}
    session.commit()


def _serialize_run_summary(session: Session, run: ComplianceRun) -> dict:
    inst = session.get(Installation, run.installation_id)
    anomalies = list(
        session.execute(select(AnomalyFlag).where(AnomalyFlag.run_id == run.id)).scalars().all()
    )
    shipments = list(
        session.execute(select(BuyerShipment).where(BuyerShipment.run_id == run.id)).scalars().all()
    )
    precursors = list(
        session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all()
    )
    return {
        "id": run.id,
        "run_code": run.run_code,
        "installation_name": inst.name if inst else "",
        "un_locode": inst.un_locode if inst else "",
        "reporting_year": run.reporting_year,
        "reporting_period": run.reporting_period,
        "cn_code": run.cn_code,
        "itc_hs_code": run.itc_hs_code,
        "production_route": run.production_route,
        "status": run.status,
        "total_net_output_tonnes": str(run.total_net_output_tonnes),
        "actual_direct_see": str(run.actual_direct_see),
        "actual_indirect_see": str(run.actual_indirect_see),
        "marked_up_default_see": str(run.marked_up_default_see),
        "sefa_deduction": str(run.sefa_deduction),
        "chargeable_actual_see": str(run.chargeable_actual_see),
        "ets_price_eur": str(run.ets_price_eur),
        "actual_liability_eur": str(run.actual_liability_eur),
        "default_liability_eur": str(run.default_liability_eur),
        "savings_eur": str(run.savings_eur),
        "missing_precursor_penalty_eur": str(run.missing_precursor_penalty_eur),
        "mass_balance_error_pct": str(run.mass_balance_error_pct),
        "verifier_signoff_by": run.verifier_signoff_by,
        "verifier_signoff_at": run.verifier_signoff_at.isoformat() if run.verifier_signoff_at else None,
        "signoff_sha256": run.signoff_sha256,
        "buyer_count": len(shipments),
        "precursor_pending_count": sum(1 for p in precursors if p.used_default_fallback),
        "open_blockers": sum(1 for a in anomalies if a.status == "OPEN" and a.severity == "BLOCKER"),
        "open_warnings": sum(1 for a in anomalies if a.status == "OPEN" and a.severity == "WARNING"),
    }


def _resolve_org_filter(organization_id: Optional[str], x_organization_id: Optional[str]) -> Optional[str]:
    val = (organization_id or x_organization_id or "").strip()
    return val or None


def _get_scoped_run(session: Session, run_id: str, org_id: Optional[str]) -> ComplianceRun:
    run = session.get(ComplianceRun, run_id)
    if not run:
        run = session.execute(select(ComplianceRun).where(ComplianceRun.run_code == run_id)).scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Compliance run not found")
    if org_id:
        inst = session.get(Installation, run.installation_id)
        if not inst or inst.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Compliance run not found in active organization workspace")
    return run


@router.get("/organizations")
def list_organizations() -> list[dict]:
    with SyncSessionLocal() as session:
        orgs = list(session.execute(select(Organization).order_by(Organization.org_code)).scalars().all())
        out = []
        for org in orgs:
            insts = list(
                session.execute(select(Installation).where(Installation.organization_id == org.id)).scalars().all()
            )
            inst_ids = [i.id for i in insts]
            runs_count = (
                len(list(session.execute(select(ComplianceRun).where(ComplianceRun.installation_id.in_(inst_ids))).scalars().all()))
                if inst_ids
                else 0
            )
            out.append(
                {
                    "id": org.id,
                    "org_code": org.org_code,
                    "name": org.name,
                    "org_type": org.org_type,
                    "city": org.city,
                    "runs_count": runs_count,
                    "installations": [
                        {
                            "id": i.id,
                            "installation_code": i.installation_code,
                            "name": i.name,
                            "city": i.city,
                            "un_locode": i.un_locode,
                        }
                        for i in insts
                    ],
                }
            )
        return out


@router.get("/overview")
def get_overview(
    organization_id: Optional[str] = None,
    installation_id: Optional[str] = None,
    x_organization_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
) -> dict:
    org_filter = _resolve_org_filter(organization_id, x_organization_id)
    with SyncSessionLocal() as session:
        inst_stmt = select(Installation)
        if org_filter:
            inst_stmt = inst_stmt.where(Installation.organization_id == org_filter)
        if installation_id:
            inst_stmt = inst_stmt.where(Installation.id == installation_id)
        allowed_inst_ids = [i.id for i in session.execute(inst_stmt).scalars().all()]

        if org_filter or installation_id:
            runs = (
                list(session.execute(select(ComplianceRun).where(ComplianceRun.installation_id.in_(allowed_inst_ids))).scalars().all())
                if allowed_inst_ids
                else []
            )
        else:
            runs = list(session.execute(select(ComplianceRun)).scalars().all())
        run_ids = [r.id for r in runs]
        shipments = (
            list(session.execute(select(BuyerShipment).where(BuyerShipment.run_id.in_(run_ids))).scalars().all())
            if run_ids
            else []
        )
        buyers_ids = {s.buyer_id for s in shipments}
        buyers = (
            list(session.execute(select(EUBuyer).where(EUBuyer.id.in_(buyers_ids))).scalars().all())
            if buyers_ids
            else []
        )
        anomalies = (
            list(session.execute(select(AnomalyFlag).where(AnomalyFlag.run_id.in_(run_ids))).scalars().all())
            if run_ids
            else []
        )
        docs = (
            list(session.execute(select(EvidenceDocument).where(EvidenceDocument.run_id.in_(run_ids))).scalars().all())
            if run_ids
            else []
        )
        precursors = (
            list(session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id.in_(run_ids))).scalars().all())
            if run_ids
            else []
        )
        reg_count = len(list(session.execute(select(CBAMRegulatoryTable)).scalars().all()))
        ets_q4 = session.execute(
            select(EUETSPrice).where(EUETSPrice.period_key == "2026-Q4")
        ).scalar_one_or_none()

        total_exports = sum((r.total_net_output_tonnes for r in runs), Decimal("0"))
        total_actual_eur = sum((r.actual_liability_eur for r in runs), Decimal("0"))
        total_default_eur = sum((r.default_liability_eur for r in runs), Decimal("0"))
        total_savings_eur = sum((r.savings_eur for r in runs), Decimal("0"))
        total_penalty_eur = sum((r.missing_precursor_penalty_eur for r in runs), Decimal("0"))

        return {
            "runs_count": len(runs),
            "buyers_count": len(buyers),
            "de_minimis_exempt_count": sum(1 for s in shipments if s.de_minimis_exempt),
            "evidence_docs_count": len(docs),
            "regulatory_rows_count": reg_count,
            "pending_precursors_count": sum(1 for p in precursors if p.used_default_fallback),
            "open_blockers_count": sum(1 for a in anomalies if a.status == "OPEN" and a.severity == "BLOCKER"),
            "open_warnings_count": sum(1 for a in anomalies if a.status == "OPEN" and a.severity == "WARNING"),
            "total_export_tonnes": str(total_exports),
            "total_actual_liability_eur": str(total_actual_eur),
            "total_default_liability_eur": str(total_default_eur),
            "total_savings_eur": str(total_savings_eur),
            "total_missing_precursor_penalty_eur": str(total_penalty_eur),
            "active_ets_period": ets_q4.period_key if ets_q4 else "2026-Q4",
            "active_ets_price_eur": str(ets_q4.price_eur_per_tco2) if ets_q4 else "75.00",
            "organization_filter": org_filter,
            "whatsapp_provider": get_settings().whatsapp_provider,
            "parser_provider": get_settings().parser_provider,
            "llm_provider": get_settings().llm_provider,
            "runs": [_serialize_run_summary(session, r) for r in runs],
        }


@router.get("/runs")
def list_runs(
    organization_id: Optional[str] = None,
    x_organization_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
) -> list[dict]:
    org_filter = _resolve_org_filter(organization_id, x_organization_id)
    with SyncSessionLocal() as session:
        if org_filter:
            inst_ids = [
                i.id for i in session.execute(select(Installation).where(Installation.organization_id == org_filter)).scalars().all()
            ]
            runs = (
                list(session.execute(select(ComplianceRun).where(ComplianceRun.installation_id.in_(inst_ids))).scalars().all())
                if inst_ids
                else []
            )
        else:
            runs = list(session.execute(select(ComplianceRun)).scalars().all())
        return [_serialize_run_summary(session, r) for r in runs]


@router.get("/runs/{run_id}")
def get_run_detail(
    run_id: str,
    organization_id: Optional[str] = None,
    x_organization_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
) -> dict:
    org_filter = _resolve_org_filter(organization_id, x_organization_id)
    with SyncSessionLocal() as session:
        run = _get_scoped_run(session, run_id, org_filter)

        inst = session.get(Installation, run.installation_id)
        reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
        acts = list(
            session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all()
        )
        precursors = list(
            session.execute(
                select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)
            ).scalars().all()
        )
        shipments = list(
            session.execute(select(BuyerShipment).where(BuyerShipment.run_id == run.id)).scalars().all()
        )
        anomalies = list(
            session.execute(select(AnomalyFlag).where(AnomalyFlag.run_id == run.id)).scalars().all()
        )
        docs = list(
            session.execute(
                select(EvidenceDocument).where(EvidenceDocument.run_id == run.id)
            ).scalars().all()
        )
        comms = list(
            session.execute(
                select(CommunicationLog).where(CommunicationLog.run_id == run.id)
            ).scalars().all()
        )

        shipment_payload = []
        for s in shipments:
            b = session.get(EUBuyer, s.buyer_id)
            shipment_payload.append(
                {
                    "id": s.id,
                    "buyer_id": s.buyer_id,
                    "buyer_name": b.name if b else "",
                    "buyer_eori": b.eori_number if b else "",
                    "buyer_country": b.country_code if b else "",
                    "shipping_bill_no": s.shipping_bill_no,
                    "shipment_date": s.shipment_date.isoformat(),
                    "itc_hs_code": s.itc_hs_code,
                    "cn_code": s.cn_code,
                    "quantity_tonnes": str(s.quantity_tonnes),
                    "cumulative_annual_tonnes": str(s.cumulative_annual_tonnes),
                    "de_minimis_exempt": s.de_minimis_exempt,
                    "allocated_actual_tco2": str(s.allocated_actual_tco2),
                    "allocated_chargeable_tco2": str(s.allocated_chargeable_tco2),
                    "allocated_actual_eur": str(s.allocated_actual_eur),
                    "allocated_default_eur": str(s.allocated_default_eur),
                    "allocated_savings_eur": str(s.allocated_savings_eur),
                }
            )

        return {
            "summary": _serialize_run_summary(session, run),
            "installation": {
                "name": inst.name,
                "operator_legal_name": inst.operator_legal_name,
                "un_locode": inst.un_locode,
                "city": inst.city,
                "state": inst.state,
                "country_code": inst.country_code,
                "address": inst.address,
            } if inst else {},
            "regulatory": {
                "product_name": reg.product_name,
                "sector": reg.sector,
                "system_boundary_ref": reg.system_boundary_ref,
                "indirect_in_scope": reg.indirect_in_scope,
                "cbam_benchmark_sefa": str(reg.cbam_benchmark_sefa),
                "cbam_benchmark_sefa_actual": str(reg.cbam_benchmark_sefa_actual or reg.cbam_benchmark_sefa),
                "cbam_benchmark_sefa_default": str(reg.cbam_benchmark_sefa_default or reg.cbam_benchmark_sefa),
                "cbam_factor": str(reg.cbam_factor),
                "default_markup_pct": str(reg.default_markup_pct),
                "base_default_direct_see": str(reg.base_default_direct_see),
                "thermodynamic_min_see": str(reg.thermodynamic_min_see),
                "thermodynamic_max_see": str(reg.thermodynamic_max_see),
                "regulation_ref": reg.regulation_ref,
                "source_type": reg.source_type,
            },
            "mass_balance": {
                "metallic_input_tonnes": str(run.metallic_input_tonnes),
                "net_output_tonnes": str(run.total_net_output_tonnes),
                "saleable_scrap_tonnes": str(run.saleable_scrap_tonnes),
                "process_loss_tonnes": str(run.process_loss_tonnes),
                "error_pct": str(run.mass_balance_error_pct),
            },
            "emissions": {
                "direct_emissions_tco2": str(run.direct_emissions_tco2),
                "indirect_emissions_tco2": str(run.indirect_emissions_tco2),
                "precursor_emissions_tco2": str(run.precursor_emissions_tco2),
                "actual_direct_see": str(run.actual_direct_see),
                "actual_indirect_see": str(run.actual_indirect_see),
                "actual_total_see": str(run.actual_total_see),
                "default_total_see": str(run.default_total_see),
                "marked_up_default_see": str(run.marked_up_default_see),
                "sefa_deduction": str(run.sefa_deduction),
                "chargeable_actual_see": str(run.chargeable_actual_see),
                "chargeable_default_see": str(run.chargeable_default_see),
                "carbon_price_paid_india_eur": str(run.carbon_price_paid_india_eur),
            },
            "activity_inputs": [
                {
                    "id": a.id,
                    "input_category": a.input_category,
                    "material_code": a.material_code,
                    "raw_header": a.raw_header,
                    "raw_value": a.raw_value,
                    "raw_unit": a.raw_unit,
                    "normalized_quantity": str(a.normalized_quantity),
                    "normalized_unit": a.normalized_unit,
                    "ncv_gj_per_tonne": str(a.ncv_gj_per_tonne) if a.ncv_gj_per_tonne is not None else None,
                    "energy_gj": str(a.energy_gj) if a.energy_gj is not None else None,
                    "emission_factor": str(a.emission_factor),
                    "oxidation_factor": str(a.oxidation_factor),
                    "computed_tco2": str(a.computed_tco2),
                    "is_ppa_qualified": a.is_ppa_qualified,
                    "evidence_doc_id": a.evidence_doc_id,
                    "evidence_sha256": a.evidence_sha256,
                    "ncv_cert_doc_id": a.ncv_cert_doc_id,
                    "ncv_cert_sha256": a.ncv_cert_sha256,
                    "lineage_note": a.lineage_note,
                }
                for a in acts
            ],
            "precursor_items": [
                {
                    "id": p.id,
                    "precursor_cn_code": p.precursor_cn_code,
                    "precursor_name": p.precursor_name,
                    "supplier_name": p.supplier_name,
                    "supplier_un_locode": p.supplier_un_locode,
                    "supplier_email": p.supplier_email,
                    "supplier_whatsapp": p.supplier_whatsapp,
                    "stock_type": p.stock_type,
                    "quantity_tonnes": str(p.quantity_tonnes),
                    "actual_direct_see": str(p.actual_direct_see) if p.actual_direct_see is not None else None,
                    "actual_indirect_see": str(p.actual_indirect_see) if p.actual_indirect_see is not None else None,
                    "applied_see": str(p.applied_see),
                    "used_default_fallback": p.used_default_fallback,
                    "fallback_penalty_eur": str(p.fallback_penalty_eur),
                    "chase_status": p.chase_status,
                    "reminder_count": p.reminder_count,
                    "last_chased_at": p.last_chased_at.isoformat() if p.last_chased_at else None,
                    "evidence_doc_id": p.evidence_doc_id,
                    "evidence_sha256": p.evidence_sha256,
                }
                for p in precursors
            ],
            "shipments": shipment_payload,
            "anomalies": [
                {
                    "id": a.id,
                    "code": a.code,
                    "severity": a.severity,
                    "title": a.title,
                    "description": a.description,
                    "regulatory_citation": a.regulatory_citation,
                    "affected_entity_id": a.affected_entity_id,
                    "status": a.status,
                    "resolution_note": a.resolution_note,
                    "resolved_by": a.resolved_by,
                    "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
                }
                for a in anomalies
            ],
            "evidence_docs": [
                {
                    "id": d.id,
                    "doc_type": d.doc_type,
                    "filename": d.filename,
                    "mime_type": d.mime_type,
                    "storage_key": d.storage_key,
                    "storage_bucket": d.storage_bucket,
                    "sha256_hash": d.sha256_hash,
                    "byte_size": d.byte_size,
                    "metadata_json": d.metadata_json,
                }
                for d in docs
            ],
            "communication_logs": [
                {
                    "id": c.id,
                    "channel": c.channel,
                    "direction": c.direction,
                    "recipient": c.recipient,
                    "template_name": c.template_name,
                    "message_body": c.message_body,
                    "status": c.status,
                    "created_at": c.created_at.isoformat() if c.created_at else None,
                }
                for c in comms
            ],
            "graph_trace": (run.graph_state_json or {}).get("agent_trace", []),
            "verifier_notes": run.verifier_notes,
        }


@router.post("/runs/{run_id}/simulate")
def simulate_scenarios(run_id: str, req: SimulatorRequest) -> dict:
    """Zero-LLM Decimal What-If Simulator (PPA, Tier-2 DRI actuals, Carbon Price, 2026-2028 phase-in)."""
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        year = req.reporting_year_override or run.reporting_year
        reg = _get_reg_row(session, run.cn_code, year, run.production_route)
        ets_price = req.ets_price_override_eur or run.ets_price_eur

        sim_direct_tco2 = run.direct_emissions_tco2
        sim_indirect_tco2 = run.indirect_emissions_tco2
        notes: list[str] = []

        # Adjust indirect emissions if PPA renewable share changes (note: only impacts liability if Annex I)
        if req.ppa_renewable_share_pct > Decimal("0"):
            frac = min(Decimal("1"), req.ppa_renewable_share_pct / Decimal("100"))
            sim_indirect_tco2 = run.indirect_emissions_tco2 * (Decimal("1") - frac)
            if not reg.indirect_in_scope:
                notes.append(
                    f"PPA {req.ppa_renewable_share_pct}% lowers informational indirect SEE, "
                    "but Annex II excludes indirect electricity from CBAM charges for Steel/Aluminum."
                )
            else:
                notes.append(f"PPA {req.ppa_renewable_share_pct}% reduces chargeable indirect emissions.")

        # Simulate DRI / pending Tier-2 precursor submitting verified actual SEE
        if req.dri_actual_see_override is not None:
            precursors = list(
                session.execute(
                    select(PrecursorBOMItem).where(
                        PrecursorBOMItem.run_id == run.id,
                        PrecursorBOMItem.used_default_fallback.is_(True),
                    )
                ).scalars().all()
            )
            delta_tco2 = Decimal("0")
            for p in precursors:
                old_tco2 = p.quantity_tonnes * p.applied_see
                new_tco2 = p.quantity_tonnes * req.dri_actual_see_override
                delta_tco2 += (new_tco2 - old_tco2)
            sim_direct_tco2 = max(Decimal("0"), sim_direct_tco2 + delta_tco2)
            notes.append(
                f"Replacing missing Tier-2 precursor default(s) with verified actual SEE "
                f"{req.dri_actual_see_override} tCO2/t shifts direct emissions by {delta_tco2:.2f} tCO2."
            )

        if req.reporting_year_override and req.reporting_year_override != run.reporting_year:
            notes.append(
                f"Phase-in scenario {year}: CBAM Factor={reg.cbam_factor}, "
                f"Default Mark-Up=+{int(reg.default_markup_pct * 100)}%."
            )

        sim_direct_see = sim_direct_tco2 / run.total_net_output_tonnes
        sim_indirect_see = sim_indirect_tco2 / run.total_net_output_tonnes

        sim_fin = compute_cbam_finance(
            reporting_year=year,
            indirect_in_scope=reg.indirect_in_scope,
            actual_direct_see=sim_direct_see,
            actual_indirect_see=sim_indirect_see,
            base_default_direct_see=reg.base_default_direct_see,
            base_default_indirect_see=reg.base_default_indirect_see,
            default_markup_pct=reg.default_markup_pct,
            cbam_benchmark_sefa=reg.cbam_benchmark_sefa,
            cbam_benchmark_sefa_actual=reg.cbam_benchmark_sefa_actual or reg.cbam_benchmark_sefa,
            cbam_benchmark_sefa_default=reg.cbam_benchmark_sefa_default or reg.cbam_benchmark_sefa,
            cbam_factor=reg.cbam_factor,
            ets_price_eur=ets_price,
            net_export_tonnes=run.total_net_output_tonnes,
            carbon_price_paid_india_eur=req.carbon_price_paid_india_eur,
            cn_code=run.cn_code,
        )

        incremental = run.actual_liability_eur - sim_fin.actual_liability_eur
        return {
            "run_id": run.id,
            "reporting_year": year,
            "cbam_factor": str(reg.cbam_factor),
            "default_markup_pct": str(reg.default_markup_pct),
            "ets_price_eur": str(ets_price),
            "baseline_actual_liability_eur": str(run.actual_liability_eur),
            "baseline_default_liability_eur": str(run.default_liability_eur),
            "baseline_savings_eur": str(run.savings_eur),
            "simulated_actual_see": str(sim_fin.actual_in_scope_see),
            "simulated_marked_up_default_see": str(sim_fin.marked_up_default_see),
            "simulated_sefa_deduction": str(sim_fin.sefa_deduction),
            "simulated_actual_liability_eur": str(sim_fin.actual_liability_eur),
            "simulated_default_liability_eur": str(sim_fin.default_liability_eur),
            "simulated_savings_eur": str(sim_fin.savings_eur),
            "incremental_savings_eur": str(incremental),
            "notes": notes,
        }


@router.post("/runs/{run_id}/signoff")
def signoff_run(run_id: str, req: SignoffRequest) -> dict:
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        anomalies = list(
            session.execute(
                select(AnomalyFlag).where(AnomalyFlag.run_id == run.id, AnomalyFlag.status == "OPEN")
            ).scalars().all()
        )
        blockers = [a for a in anomalies if a.severity == "BLOCKER"]
        if blockers:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot approve run: {len(blockers)} OPEN BLOCKER anomalies must be resolved first.",
            )
        warnings = [a for a in anomalies if a.severity == "WARNING"]
        if warnings and not req.override_warnings:
            raise HTTPException(
                status_code=409,
                detail=f"{len(warnings)} OPEN WARNING flags remain. Acknowledge override_warnings to sign off.",
            )

        run.status = "APPROVED"
        run.verifier_signoff_by = req.verifier_name
        run.verifier_signoff_at = datetime.now(timezone.utc)
        run.verifier_notes = req.notes or "Approved by Compliance Manager"

        # Compute immutable cryptographic quarter sign-off attestation digest (SHA-256)
        act_hashes = sorted(
            f"{a.id}:{a.material_code}:{a.normalized_quantity}:{a.computed_tco2}:{a.evidence_sha256}"
            for a in session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all()
        )
        prec_hashes = sorted(
            f"{p.id}:{p.precursor_cn_code}:{p.applied_see}:{p.evidence_sha256}"
            for p in session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all()
        )
        payload = (
            f"{run.run_code}|{run.reporting_period}|{run.cn_code}|{run.production_route}|"
            f"SEE={run.actual_direct_see}|EUR={run.actual_liability_eur}|"
            f"BY={req.verifier_name}|AT={run.verifier_signoff_at.isoformat()}|"
            f"ACTS={','.join(act_hashes)}|PRECS={','.join(prec_hashes)}"
        ).encode("utf-8")
        run.signoff_sha256 = compute_sha256(payload)
        session.commit()
        return {
            "status": "APPROVED",
            "run_id": run.id,
            "signed_off_by": req.verifier_name,
            "signoff_sha256": run.signoff_sha256,
        }


@router.patch("/activities/{activity_id}")
def update_activity_input(activity_id: str, req: ActivityUpdateRequest) -> dict:
    """Edit an activity input row and deterministically re-run physics, finance, anomalies, and LangGraph."""
    with SyncSessionLocal() as session:
        act = session.get(ActivityInput, activity_id)
        if not act:
            raise HTTPException(status_code=404, detail="Activity input not found")
        run = session.get(ComplianceRun, act.run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Parent compliance run not found")

        if req.normalized_quantity is not None:
            if req.normalized_quantity < Decimal("0"):
                raise HTTPException(status_code=422, detail="normalized_quantity cannot be negative")
            act.normalized_quantity = req.normalized_quantity
            act.raw_value = req.raw_value or str(req.normalized_quantity)
        elif req.raw_value is not None:
            act.raw_value = req.raw_value

        if req.ncv_gj_per_tonne is not None:
            act.ncv_gj_per_tonne = req.ncv_gj_per_tonne

        if req.is_ppa_qualified is not None:
            # Hard PPA gate: cannot claim 0.0 EF without linked PPA_CONTRACT evidence document
            if req.is_ppa_qualified:
                ev_doc = session.get(EvidenceDocument, act.evidence_doc_id) if act.evidence_doc_id else None
                has_ppa_doc = ev_doc is not None and ev_doc.doc_type == "PPA_CONTRACT"
                if has_ppa_doc:
                    act.is_ppa_qualified = True
                    act.emission_factor = Decimal("0.000000")
                else:
                    act.is_ppa_qualified = False
                    act.emission_factor = CEA_GRID_EF_FALLBACK_TCO2_PER_MWH
                    act.lineage_note = (
                        "PPA claim rejected: no linked PPA_CONTRACT document; CEA 0.716 tCO2/MWh applied."
                    )
            else:
                act.is_ppa_qualified = False
                act.emission_factor = CEA_GRID_EF_FALLBACK_TCO2_PER_MWH

        if req.lineage_note is not None:
            act.lineage_note = req.lineage_note

        # Recompute deterministic activity emissions using pure Decimal math
        if act.input_category == "FUEL":
            ncv = act.ncv_gj_per_tonne or Decimal("0")
            gj, tco2 = fuel_to_gj_and_tco2(
                act.normalized_quantity, ncv, act.emission_factor, act.oxidation_factor
            )
            act.energy_gj = gj
            act.computed_tco2 = tco2
        elif act.input_category == "PROCESS_MATERIAL":
            act.computed_tco2 = process_material_to_tco2(
                act.normalized_quantity, act.emission_factor
            )
        elif act.input_category == "ELECTRICITY":
            act.computed_tco2 = electricity_to_tco2(
                act.normalized_quantity, act.emission_factor, is_ppa_qualified=act.is_ppa_qualified
            )

        # Editing invalidates prior sign-off attestation
        run.status = "AUDIT_REVIEW"
        run.verifier_signoff_by = None
        run.verifier_signoff_at = None
        run.signoff_sha256 = None
        session.flush()

        _recalculate_run(session, run)
        return {
            "activity_id": act.id,
            "normalized_quantity": str(act.normalized_quantity),
            "computed_tco2": str(act.computed_tco2),
            "is_ppa_qualified": act.is_ppa_qualified,
            "run_actual_direct_see": str(run.actual_direct_see),
            "run_savings_eur": str(run.savings_eur),
            "run_status": run.status,
        }


@router.post("/runs/{run_id}/recalculate")
def recalculate_run(run_id: str) -> dict:
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")
        _recalculate_run(session, run)
        return _serialize_run_summary(session, run)


class SimulateWhatsAppReplyRequest(BaseModel):
    message_body: str
    has_media_payload: bool = False


@router.post("/precursors/{item_id}/simulate-whatsapp-reply")
def simulate_whatsapp_reply(item_id: str, req: SimulateWhatsAppReplyRequest) -> dict:
    """Dev/Sandbox simulator routing a test supplier reply through the real two-way WhatsApp workflow."""
    from backend.app.main import process_inbound_whatsapp_reply

    with SyncSessionLocal() as session:
        item = session.get(PrecursorBOMItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Precursor item not found")
        res = process_inbound_whatsapp_reply(
            session,
            sender_phone=item.supplier_whatsapp,
            text_body=req.message_body,
            provider_message_id=f"wamid.sandbox.{compute_sha256(req.message_body.encode())[:8]}",
            has_media_payload=req.has_media_payload,
            precursor_item_id=item.id,
        )
        res["sandbox_mode"] = get_settings().whatsapp_provider == "mock"
        return res


@router.post("/runs/{run_id}/import-tally")
async def import_tally_export(
    run_id: str,
    file: Optional[UploadFile] = File(None),
    use_fixture: bool = Form(False),
) -> dict:
    """Import Indian Tally Prime XML or Daybook CSV, hash raw bytes into vault, and recalculate."""
    settings = get_settings()
    if file and file.filename:
        filename = Path(file.filename).name
        raw = await file.read()
    elif use_fixture:
        fixture = Path(settings.synthetic_data_dir) / "pune_steel_q4_2026_tally_vouchers.xml"
        if not fixture.exists():
            raise HTTPException(status_code=404, detail="Synthetic Tally XML fixture missing")
        filename = fixture.name
        raw = fixture.read_bytes()
    else:
        raise HTTPException(status_code=400, detail="Provide a Tally XML/CSV file or set use_fixture=true.")

    if not raw:
        raise HTTPException(status_code=400, detail="Tally file is empty.")

    lower = filename.lower()
    if lower.endswith(".xml"):
        tally = parse_tally_prime_xml(raw)
        mime = "application/xml"
    elif lower.endswith(".csv"):
        tally = parse_tally_csv(raw)
        mime = "text/csv"
    else:
        raise HTTPException(status_code=400, detail="Tally importer accepts .xml or .csv files.")

    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        storage = get_storage_provider()
        key = f"evidence/{run.installation_id}/tally/{compute_sha256(raw)[:8]}_{filename.replace(' ', '_')}"
        stored = storage.put_bytes(key, raw, mime_type=mime)
        doc = EvidenceDocument(
            installation_id=run.installation_id,
            run_id=run.id,
            doc_type="TALLY_PRIME_EXPORT",
            filename=filename,
            mime_type=mime,
            storage_key=stored.storage_key,
            storage_bucket=stored.storage_bucket,
            sha256_hash=stored.sha256_hash,
            byte_size=stored.byte_size,
            metadata_json={
                "source_format": tally.source_format,
                "company_name": tally.company_name,
                "total_vouchers_scanned": tally.total_vouchers_scanned,
                "ignored_vouchers": tally.ignored_vouchers,
            },
        )
        session.add(doc)
        session.flush()

        ef_map = {f.factor_code: f for f in session.execute(select(EmissionFactorTable)).scalars().all()}
        created_rows = []
        dispatch_entries = []

        for entry in tally.mapped_entries:
            if entry.entry_kind == "EXPORT_DISPATCH":
                dispatch_entries.append({
                    "voucher_number": entry.voucher_number,
                    "ledger_name": entry.ledger_name,
                    "quantity_tonnes": str(entry.quantity),
                    "amount_inr": str(entry.amount_inr),
                })
                continue
            code = entry.material_code or ""
            ef_key = "IN_CEA_GRID_EF" if code == "GRID_ELECTRICITY" else code
            ef_row = ef_map.get(ef_key)
            if not ef_row:
                continue

            if entry.entry_kind == "ELECTRICITY":
                mwh = normalize_electricity_to_mwh(entry.quantity, entry.unit)
                ef_val = ef_row.ef_tco2_per_mwh or Decimal("0.716000")
                tco2 = electricity_to_tco2(mwh, ef_val, is_ppa_qualified=False)
                act = ActivityInput(
                    run_id=run.id,
                    evidence_doc_id=doc.id,
                    evidence_sha256=doc.sha256_hash,
                    input_category="ELECTRICITY",
                    material_code=code,
                    raw_header=f"Tally {entry.voucher_number} — {entry.ledger_name}",
                    raw_value=str(entry.quantity),
                    raw_unit=entry.unit,
                    normalized_quantity=mwh,
                    normalized_unit="MWh",
                    emission_factor=ef_val,
                    oxidation_factor=Decimal("1.0000"),
                    computed_tco2=tco2,
                    is_ppa_qualified=False,
                    lineage_note=f"Tally {tally.source_format} voucher {entry.voucher_number} (₹{entry.amount_inr:,.2f})",
                )
            elif entry.entry_kind == "PROCESS_MATERIAL":
                tonnes = normalize_volume_to_tonnes(entry.quantity, entry.unit)
                ef_val = ef_row.process_ef_tco2_per_tonne or Decimal("0")
                tco2 = process_material_to_tco2(tonnes, ef_val)
                act = ActivityInput(
                    run_id=run.id,
                    evidence_doc_id=doc.id,
                    evidence_sha256=doc.sha256_hash,
                    input_category="PROCESS_MATERIAL",
                    material_code=code,
                    raw_header=f"Tally {entry.voucher_number} — {entry.ledger_name}",
                    raw_value=str(entry.quantity),
                    raw_unit=entry.unit,
                    normalized_quantity=tonnes,
                    normalized_unit="t",
                    emission_factor=ef_val,
                    oxidation_factor=Decimal("1.0000"),
                    computed_tco2=tco2,
                    is_ppa_qualified=False,
                    lineage_note=f"Tally {tally.source_format} voucher {entry.voucher_number} (₹{entry.amount_inr:,.2f})",
                )
            else:
                tonnes = normalize_volume_to_tonnes(
                    entry.quantity,
                    entry.unit,
                    density_t_per_1000l=ef_row.density_t_per_1000l,
                    density_t_per_m3=Decimal("0.00072") if code == "NATURAL_GAS" else None,
                )
                ncv_val = ef_row.default_ncv_gj_per_tonne or Decimal("0")
                ef_val = ef_row.ef_tco2_per_gj or Decimal("0")
                ox_val = ef_row.oxidation_factor
                gj, tco2 = fuel_to_gj_and_tco2(tonnes, ncv_val, ef_val, ox_val)
                act = ActivityInput(
                    run_id=run.id,
                    evidence_doc_id=doc.id,
                    evidence_sha256=doc.sha256_hash,
                    input_category="FUEL",
                    material_code=code,
                    raw_header=f"Tally {entry.voucher_number} — {entry.ledger_name}",
                    raw_value=str(entry.quantity),
                    raw_unit=entry.unit,
                    normalized_quantity=tonnes,
                    normalized_unit="t",
                    ncv_gj_per_tonne=ncv_val,
                    energy_gj=gj,
                    emission_factor=ef_val,
                    oxidation_factor=ox_val,
                    computed_tco2=tco2,
                    is_ppa_qualified=False,
                    lineage_note=f"Tally {tally.source_format} voucher {entry.voucher_number} (₹{entry.amount_inr:,.2f})",
                )
            session.add(act)
            session.flush()
            created_rows.append({
                "activity_id": act.id,
                "voucher_number": entry.voucher_number,
                "material_code": act.material_code,
                "normalized_quantity": str(act.normalized_quantity),
                "normalized_unit": act.normalized_unit,
                "computed_tco2": str(act.computed_tco2),
            })

        run.status = "AUDIT_REVIEW"
        run.verifier_signoff_by = None
        run.verifier_signoff_at = None
        run.signoff_sha256 = None
        session.flush()
        _recalculate_run(session, run)
        return {
            "doc_id": doc.id,
            "filename": filename,
            "sha256_hash": doc.sha256_hash,
            "source_format": tally.source_format,
            "company_name": tally.company_name,
            "total_vouchers_scanned": tally.total_vouchers_scanned,
            "ignored_vouchers": tally.ignored_vouchers,
            "imported_activity_rows": created_rows,
            "export_dispatches_detected": dispatch_entries,
            "run_actual_direct_see": str(run.actual_direct_see),
            "run_savings_eur": str(run.savings_eur),
        }


@router.post("/anomalies/{anomaly_id}/resolve")
def resolve_anomaly(anomaly_id: str, req: ResolveAnomalyRequest) -> dict:
    with SyncSessionLocal() as session:
        flag = session.get(AnomalyFlag, anomaly_id)
        if not flag:
            raise HTTPException(status_code=404, detail="Anomaly flag not found")
        flag.status = req.action
        flag.resolution_note = req.resolution_note
        flag.resolved_by = req.resolved_by
        flag.resolved_at = datetime.now(timezone.utc)
        session.commit()
        return {"id": flag.id, "status": flag.status, "resolved_by": flag.resolved_by}


@router.post("/precursors/{item_id}/chase")
def trigger_precursor_chase(item_id: str, req: PrecursorChaseRequest) -> dict:
    with SyncSessionLocal() as session:
        item = session.get(PrecursorBOMItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Precursor item not found")
        run = session.get(ComplianceRun, item.run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Parent compliance run not found")
        return dispatch_single_precursor_chase(
            session,
            item,
            run,
            channel=req.channel,
            force_outside_business_hours=req.force_outside_business_hours,
        )


@router.post("/precursors/submit-actuals")
def submit_supplier_actuals(req: SupplierActualSubmission) -> dict:
    """Accept verified Tier-2 supplier actual SEE & deterministically recompute the parent run."""
    with SyncSessionLocal() as session:
        item = session.get(PrecursorBOMItem, req.precursor_item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Precursor item not found")
        run = session.get(ComplianceRun, item.run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Parent compliance run not found")

        storage = get_storage_provider()
        attestation = (
            f"Supplier: {item.supplier_name}\n"
            f"UN/LOCODE: {req.supplier_un_locode or item.supplier_un_locode}\n"
            f"CN Code: {item.precursor_cn_code}\n"
            f"Period: {run.reporting_period}\n"
            f"Actual Direct SEE: {req.actual_direct_see} tCO2/t\n"
            f"Actual Indirect SEE: {req.actual_indirect_see} tCO2/t\n"
            f"Notes: {req.notes or 'Submitted via Compliance Portal'}\n"
            f"Timestamp: {datetime.now(timezone.utc).isoformat()}\n"
        ).encode("utf-8")
        key = f"evidence/{run.installation_id}/supplier_actual_{item.id}_{hashlib.sha256(attestation).hexdigest()[:8]}.txt"
        stored = storage.put_bytes(key, attestation, mime_type="text/plain")
        doc = EvidenceDocument(
            installation_id=run.installation_id,
            run_id=run.id,
            doc_type="SUPPLIER_SEE_SHEET",
            filename=Path(key).name,
            mime_type="text/plain",
            storage_key=stored.storage_key,
            storage_bucket=stored.storage_bucket,
            sha256_hash=stored.sha256_hash,
            byte_size=stored.byte_size,
            metadata_json={"supplier": item.supplier_name, "source": "PORTAL_SUBMISSION"},
        )
        session.add(doc)
        session.flush()

        item.actual_direct_see = req.actual_direct_see
        item.actual_indirect_see = req.actual_indirect_see
        if req.supplier_un_locode:
            item.supplier_un_locode = req.supplier_un_locode
        item.chase_status = "VERIFIED_ACTUAL"
        item.evidence_doc_id = doc.id
        item.evidence_sha256 = doc.sha256_hash
        session.flush()

        old_savings = run.savings_eur
        _recalculate_run(session, run)
        return {
            "precursor_item_id": item.id,
            "new_status": item.chase_status,
            "evidence_sha256": doc.sha256_hash,
            "run_actual_direct_see": str(run.actual_direct_see),
            "run_savings_eur": str(run.savings_eur),
            "savings_gain_eur": str(run.savings_eur - old_savings),
            "run_missing_precursor_penalty_eur": str(run.missing_precursor_penalty_eur),
        }


@router.get("/runs/{run_id}/uk-cbam")
def get_run_uk_cbam(
    run_id: str,
    period_key: str = "2027-Q1",
    eur_to_gbp: str = "0.8400",
    carbon_price_paid_gbp: str = "0.00",
    unit_customs_value_gbp: str = "750.00",
) -> dict:
    """Measure Once, Comply Everywhere: compute UK CBAM (live 1 Jan 2027) from the run's shared ledger."""
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            run = session.execute(
                select(ComplianceRun).where(ComplianceRun.run_code == run_id)
            ).scalar_one_or_none()
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
        try:
            uk_sector = normalize_uk_sector(reg.sector, cn_code=run.cn_code)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        rate_row = session.execute(
            select(UKCBAMRate).where(
                UKCBAMRate.period_key == period_key,
                UKCBAMRate.sector == uk_sector,
            )
        ).scalar_one_or_none()
        if not rate_row:
            rate_row = session.execute(
                select(UKCBAMRate)
                .where(UKCBAMRate.sector == uk_sector)
                .order_by(UKCBAMRate.effective_from)
            ).scalars().first()
        if not rate_row:
            raise HTTPException(
                status_code=404,
                detail=f"UK CBAM rate not found for sector {uk_sector} / period {period_key}",
            )

        fx = Decimal(eur_to_gbp)
        relief = Decimal(carbon_price_paid_gbp)
        unit_val = Decimal(unit_customs_value_gbp)

        res = compute_uk_cbam_liability(
            period_key=rate_row.period_key,
            sector=uk_sector,
            cn_code=run.cn_code,
            net_export_tonnes=run.total_net_output_tonnes,
            actual_direct_see=run.actual_direct_see,
            actual_indirect_see=run.actual_indirect_see,
            default_direct_see=reg.base_default_direct_see,
            uk_ets_ref_gbp_per_tco2=rate_row.uk_ets_ref_gbp_per_tco2,
            free_allowance_adj_pct=rate_row.free_allowance_adj_pct,
            effective_tax_rate_gbp_per_tco2=rate_row.effective_tax_rate_gbp_per_tco2,
            eu_actual_liability_eur=run.actual_liability_eur,
            eur_to_gbp_rate=fx,
            carbon_price_paid_gbp=relief,
            unit_customs_value_gbp_per_tonne=unit_val,
        )

        # Per-shipment EU vs UK comparison (strictly using same shared shipment tonnages)
        shipments = list(
            session.execute(select(BuyerShipment).where(BuyerShipment.run_id == run.id)).scalars().all()
        )
        shipment_comparisons = []
        for sh in shipments:
            buyer = session.get(EUBuyer, sh.buyer_id)
            sh_uk = compute_uk_cbam_liability(
                period_key=rate_row.period_key,
                sector=uk_sector,
                cn_code=run.cn_code,
                net_export_tonnes=sh.quantity_tonnes,
                actual_direct_see=run.actual_direct_see,
                actual_indirect_see=run.actual_indirect_see,
                default_direct_see=reg.base_default_direct_see,
                uk_ets_ref_gbp_per_tco2=rate_row.uk_ets_ref_gbp_per_tco2,
                free_allowance_adj_pct=rate_row.free_allowance_adj_pct,
                effective_tax_rate_gbp_per_tco2=rate_row.effective_tax_rate_gbp_per_tco2,
                eu_actual_liability_eur=sh.allocated_actual_eur,
                eur_to_gbp_rate=fx,
                unit_customs_value_gbp_per_tonne=unit_val,
            )
            shipment_comparisons.append(
                {
                    "shipment_id": sh.id,
                    "buyer_name": buyer.name if buyer else "",
                    "buyer_country": buyer.country_code if buyer else "",
                    "quantity_tonnes": str(sh.quantity_tonnes),
                    "eu_de_minimis_exempt": sh.de_minimis_exempt,
                    "eu_liability_eur": str(sh.allocated_actual_eur),
                    "eu_liability_gbp_equiv": str(sh_uk.eu_liability_gbp_equivalent),
                    "uk_customs_value_gbp": str(sh_uk.customs_value_gbp),
                    "uk_threshold_exempt": sh_uk.uk_threshold_exempt,
                    "uk_liability_gbp": str(sh_uk.net_uk_liability_gbp),
                    "delta_uk_minus_eu_gbp": str(sh_uk.delta_uk_minus_eu_gbp),
                }
            )

        return {
            "run_id": run.id,
            "run_code": run.run_code,
            "period_key": res.period_key,
            "sector": res.sector,
            "cn_code": res.cn_code,
            "live_from": res.live_from,
            "indirect_in_scope": res.indirect_in_scope,
            "net_export_tonnes": str(res.net_export_tonnes),
            "actual_direct_see": str(res.actual_direct_see),
            "actual_indirect_see_excluded": str(res.actual_indirect_see_excluded),
            "total_direct_tco2": str(res.total_direct_tco2),
            "uk_ets_ref_gbp_per_tco2": str(res.uk_ets_ref_gbp_per_tco2),
            "free_allowance_adj_pct": str(res.free_allowance_adj_pct),
            "effective_tax_rate_gbp_per_tco2": str(res.effective_tax_rate_gbp_per_tco2),
            "gross_uk_liability_gbp": str(res.gross_uk_liability_gbp),
            "carbon_price_relief_gbp": str(res.carbon_price_relief_gbp),
            "net_uk_liability_gbp": str(res.net_uk_liability_gbp),
            "customs_value_gbp": str(res.customs_value_gbp),
            "uk_threshold_gbp": str(res.uk_threshold_gbp),
            "uk_threshold_exempt": res.uk_threshold_exempt,
            "default_see_reference": str(res.default_see_reference),
            "default_uk_liability_gbp": str(res.default_uk_liability_gbp),
            "savings_vs_default_gbp": str(res.savings_vs_default_gbp),
            "eu_liability_eur_equivalent": str(res.eu_liability_eur_equivalent),
            "eu_liability_gbp_equivalent": str(res.eu_liability_gbp_equivalent),
            "eur_to_gbp_rate": str(res.eur_to_gbp_rate),
            "delta_uk_minus_eu_gbp": str(res.delta_uk_minus_eu_gbp),
            "effective_tax_per_tonne_gbp": str(res.effective_tax_per_tonne_gbp),
            "regime_notes": res.regime_notes,
            "source_ref": rate_row.source_ref,
            "shipment_comparisons": shipment_comparisons,
        }


@router.get("/regulatory/tables")
def get_regulatory_tables(year: Optional[int] = None, include_all_versions: bool = False) -> dict:
    with SyncSessionLocal() as session:
        stmt = select(CBAMRegulatoryTable)
        if year:
            stmt = stmt.where(CBAMRegulatoryTable.reporting_year == year)
        all_reg_rows = list(
            session.execute(
                stmt.order_by(
                    CBAMRegulatoryTable.cn_code,
                    CBAMRegulatoryTable.reporting_year,
                    CBAMRegulatoryTable.version_tag.desc(),
                )
            ).scalars().all()
        )
        if include_all_versions:
            reg_rows = all_reg_rows
        else:
            seen_keys: dict[tuple[str, str, int, str], CBAMRegulatoryTable] = {}
            for r in all_reg_rows:
                key = (r.cn_code, r.country_code, r.reporting_year, r.production_route)
                if key not in seen_keys:
                    seen_keys[key] = r
                elif r.source_type == "OFFICIAL" and seen_keys[key].source_type != "OFFICIAL":
                    seen_keys[key] = r
            reg_rows = list(seen_keys.values())
        ets_rows = list(session.execute(select(EUETSPrice).order_by(EUETSPrice.effective_from)).scalars().all())
        uk_rows = list(session.execute(select(UKCBAMRate).order_by(UKCBAMRate.effective_from, UKCBAMRate.sector)).scalars().all())
        ef_rows = list(session.execute(select(EmissionFactorTable)).scalars().all())

        return {
            "cbam_regulatory_tables": [
                {
                    "cn_code": r.cn_code,
                    "reporting_year": r.reporting_year,
                    "sector": r.sector,
                    "product_name": r.product_name,
                    "production_route": r.production_route,
                    "good_type": r.good_type,
                    "indirect_in_scope": r.indirect_in_scope,
                    "base_default_direct_see": str(r.base_default_direct_see),
                    "default_markup_pct": str(r.default_markup_pct),
                    "cbam_benchmark_sefa": str(r.cbam_benchmark_sefa),
                    "cbam_benchmark_sefa_actual": str(r.cbam_benchmark_sefa_actual or r.cbam_benchmark_sefa),
                    "cbam_benchmark_sefa_default": str(r.cbam_benchmark_sefa_default or r.cbam_benchmark_sefa),
                    "cbam_factor": str(r.cbam_factor),
                    "regulation_ref": r.regulation_ref,
                    "source_type": r.source_type,
                }
                for r in reg_rows
            ],
            "eu_ets_prices": [
                {
                    "period_key": p.period_key,
                    "reporting_year": p.reporting_year,
                    "cadence": p.cadence,
                    "price_eur_per_tco2": str(p.price_eur_per_tco2),
                    "effective_from": p.effective_from.isoformat(),
                    "effective_to": p.effective_to.isoformat(),
                }
                for p in ets_rows
            ],
            "uk_cbam_rates": [
                {
                    "period_key": u.period_key,
                    "reporting_year": u.reporting_year,
                    "sector": u.sector,
                    "uk_ets_ref_gbp_per_tco2": str(u.uk_ets_ref_gbp_per_tco2),
                    "free_allowance_adj_pct": str(u.free_allowance_adj_pct),
                    "effective_tax_rate_gbp_per_tco2": str(u.effective_tax_rate_gbp_per_tco2),
                    "effective_from": u.effective_from.isoformat(),
                    "effective_to": u.effective_to.isoformat(),
                    "source_ref": u.source_ref,
                    "source_type": u.source_type,
                }
                for u in uk_rows
            ],
            "emission_factors": [
                {
                    "factor_code": e.factor_code,
                    "category": e.category,
                    "display_name": e.display_name,
                    "default_ncv_gj_per_tonne": str(e.default_ncv_gj_per_tonne) if e.default_ncv_gj_per_tonne is not None else None,
                    "ef_tco2_per_gj": str(e.ef_tco2_per_gj) if e.ef_tco2_per_gj is not None else None,
                    "ef_tco2_per_mwh": str(e.ef_tco2_per_mwh) if e.ef_tco2_per_mwh is not None else None,
                    "process_ef_tco2_per_tonne": str(e.process_ef_tco2_per_tonne) if e.process_ef_tco2_per_tonne is not None else None,
                    "oxidation_factor": str(e.oxidation_factor),
                    "requires_ncv_lab_cert": e.requires_ncv_lab_cert,
                    "source_ref": e.source_ref,
                }
                for e in ef_rows
            ],
        }


@router.post("/regulatory/query")
def query_regulatory_rag(req: RegulatoryQueryRequest) -> dict:
    with SyncSessionLocal() as session:
        res = answer_regulatory_question(
            session, req.question, sector=req.sector, cn_code=req.cn_code
        )
        return res.model_dump()


@router.get("/evidence/{doc_id}/verify")
def verify_evidence_integrity(doc_id: str) -> dict:
    with SyncSessionLocal() as session:
        doc = session.get(EvidenceDocument, doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Evidence document not found")
        storage = get_storage_provider()
        try:
            raw = storage.get_bytes(doc.storage_key)
            computed = compute_sha256(raw)
            return {
                "doc_id": doc.id,
                "filename": doc.filename,
                "storage_bucket": doc.storage_bucket,
                "storage_key": doc.storage_key,
                "expected_sha256": doc.sha256_hash,
                "computed_sha256": computed,
                "integrity_verified": computed == doc.sha256_hash,
                "byte_size": len(raw),
            }
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Evidence bytes missing from vault")


def _build_fresh_buyer_bundle(session: Session, sh: BuyerShipment) -> tuple[bytes, bytes, bytes, str]:
    run = session.get(ComplianceRun, sh.run_id)
    inst = session.get(Installation, run.installation_id)
    buyer = session.get(EUBuyer, sh.buyer_id)
    reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
    acts = list(session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all())
    precursors = list(session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all())
    docs = list(session.execute(select(EvidenceDocument).where(EvidenceDocument.run_id == run.id)).scalars().all())

    storage = get_storage_provider()
    evidence_items: list[EvidenceBundleItem] = []
    for d in docs:
        if d.doc_type == "SHIPPING_BILLS":
            # Multi-buyer isolation: NEVER pack the raw combined shipping_bills.csv containing other buyers!
            continue
        if storage.exists(d.storage_key):
            evidence_items.append(
                EvidenceBundleItem(
                    filename=d.filename,
                    doc_type=d.doc_type,
                    sha256_hash=d.sha256_hash,
                    content=storage.get_bytes(d.storage_key),
                    linked_entities=[d.doc_type],
                )
            )

    ratio = (sh.quantity_tonnes / run.total_net_output_tonnes)
    payload = BuyerIsolatedExportData(
        installation_name=inst.name,
        operator_legal_name=inst.operator_legal_name,
        un_locode=inst.un_locode,
        city=inst.city,
        state=inst.state,
        country_code=inst.country_code,
        reporting_period=run.reporting_period,
        reporting_year=run.reporting_year,
        cn_code=run.cn_code,
        product_name=reg.product_name,
        production_route=run.production_route,
        system_boundary_ref=reg.system_boundary_ref,
        indirect_in_scope=reg.indirect_in_scope,
        buyer_name=buyer.name,
        buyer_eori=buyer.eori_number,
        buyer_country=buyer.country_code,
        buyer_shipping_bill_nos=[sh.shipping_bill_no],
        buyer_quantity_tonnes=sh.quantity_tonnes,
        buyer_de_minimis_exempt=sh.de_minimis_exempt,
        allocation_ratio=ratio,
        activities=[
            {
                "input_category": a.input_category,
                "material_code": a.material_code,
                "normalized_quantity": str(a.normalized_quantity),
                "normalized_unit": a.normalized_unit,
                "ncv_gj_per_tonne": str(a.ncv_gj_per_tonne or "0"),
                "emission_factor": str(a.emission_factor),
                "oxidation_factor": str(a.oxidation_factor),
                "is_ppa_qualified": a.is_ppa_qualified,
                "evidence_sha256": a.evidence_sha256 or "",
            }
            for a in acts
        ],
        precursors=[
            {
                "precursor_cn_code": p.precursor_cn_code,
                "precursor_name": p.precursor_name,
                "supplier_name": p.supplier_name,
                "supplier_un_locode": p.supplier_un_locode,
                "stock_type": p.stock_type,
                "quantity_tonnes": str(p.quantity_tonnes),
                "applied_see": str(p.applied_see),
                "used_default_fallback": p.used_default_fallback,
                "evidence_sha256": p.evidence_sha256 or "",
            }
            for p in precursors
        ],
        actual_direct_see=run.actual_direct_see,
        actual_indirect_see=run.actual_indirect_see,
        actual_total_see=run.actual_total_see,
        sefa_deduction=run.sefa_deduction,
        cbam_factor=reg.cbam_factor,
        cbam_benchmark_sefa=reg.cbam_benchmark_sefa,
        default_markup_pct=reg.default_markup_pct,
        marked_up_default_see=run.marked_up_default_see,
        chargeable_actual_see=run.chargeable_actual_see,
        chargeable_default_see=run.chargeable_default_see,
        ets_price_eur=run.ets_price_eur,
        buyer_actual_liability_eur=sh.allocated_actual_eur,
        buyer_default_liability_eur=sh.allocated_default_eur,
        buyer_savings_eur=sh.allocated_savings_eur,
    )
    zip_bytes, excel_bytes, pdf_bytes = build_verifier_evidence_zip(
        payload,
        evidence_items,
        extra_verifier_artifacts=_build_monitoring_plan_artifacts(session, run),
    )
    stem = f"{run.run_code}_{buyer.eori_number}"
    return zip_bytes, excel_bytes, pdf_bytes, stem


class MonitoringPlanElementUpdate(BaseModel):
    status: Optional[Literal["COMPLETE", "NEEDS_INPUT", "NOT_APPLICABLE_WITH_REASON"]] = None
    narrative: Optional[str] = None
    meter_id: Optional[str] = None
    meter_calibration_due_date: Optional[str] = None
    owner: Optional[str] = None
    draft_with_llm: bool = False


def _get_or_create_monitoring_plan(session: Session, run: ComplianceRun) -> dict:
    inst = session.get(Installation, run.installation_id)
    reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
    acts = list(session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all())
    precursors = list(session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all())
    docs = list(session.execute(select(EvidenceDocument).where(EvidenceDocument.run_id == run.id)).scalars().all())

    plan = session.execute(
        select(MonitoringPlan).where(MonitoringPlan.run_id == run.id)
    ).scalar_one_or_none()

    if not plan:
        elements = build_default_22_elements(
            run_code=run.run_code,
            reporting_period=run.reporting_period,
            reporting_year=run.reporting_year,
            cn_code=run.cn_code,
            product_name=reg.product_name,
            sector=reg.sector,
            production_route=run.production_route,
            system_boundary_ref=reg.system_boundary_ref,
            indirect_in_scope=reg.indirect_in_scope,
            cbam_benchmark_sefa_actual=reg.cbam_benchmark_sefa_actual or reg.cbam_benchmark_sefa,
            cbam_benchmark_sefa_default=reg.cbam_benchmark_sefa_default or reg.cbam_benchmark_sefa,
            cbam_factor=reg.cbam_factor,
            installation={
                "operator_legal_name": inst.operator_legal_name if inst else "",
                "name": inst.name if inst else "",
                "address": inst.address if inst else "",
                "un_locode": inst.un_locode if inst else "",
                "latitude": inst.latitude if inst else "",
                "longitude": inst.longitude if inst else "",
                "contact_name": inst.contact_name if inst else "Compliance Manager",
            },
            activities=[
                {
                    "input_category": a.input_category,
                    "material_code": a.material_code,
                    "is_ppa_qualified": a.is_ppa_qualified,
                    "evidence_sha256": a.evidence_sha256,
                    "ncv_cert_sha256": a.ncv_cert_sha256,
                }
                for a in acts
            ],
            precursors=[
                {
                    "used_default_fallback": p.used_default_fallback,
                    "evidence_sha256": p.evidence_sha256,
                }
                for p in precursors
            ],
            evidence_docs=[
                {
                    "doc_type": d.doc_type,
                    "sha256_hash": d.sha256_hash,
                    "metadata_json": d.metadata_json,
                }
                for d in docs
            ],
        )
        plan = MonitoringPlan(
            run_id=run.id,
            version="v1.0",
            language="en",
            retention_years=6,
            elements_json=elements,
            updated_by="System Auto-Populator",
        )
        session.add(plan)
        session.commit()
    else:
        refresh_calibration_flags(plan.elements_json)

    summary = summarize_monitoring_plan(plan.elements_json)
    return {
        "id": plan.id,
        "run_id": run.id,
        "run_code": run.run_code,
        "cn_code": run.cn_code,
        "reporting_period": run.reporting_period,
        "version": plan.version,
        "language": plan.language,
        "retention_years": plan.retention_years,
        "legal_basis": "IR (EU) 2025/2547 Art. 5(6) & Annex II point A.5",
        "updated_by": plan.updated_by,
        "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
        "summary": summary,
        "elements": plan.elements_json,
    }


def _build_monitoring_plan_artifacts(session: Session, run: ComplianceRun) -> list[tuple[str, bytes, str]]:
    plan_payload = _get_or_create_monitoring_plan(session, run)
    pdf_bytes = export_monitoring_plan_pdf(plan_payload)
    json_bytes = export_monitoring_plan_json(plan_payload)
    return [
        (f"Monitoring_Plan_{run.run_code}.pdf", pdf_bytes, "MONITORING_PLAN_PDF_IR_2025_2547"),
        (f"Monitoring_Plan_{run.run_code}.json", json_bytes, "MONITORING_PLAN_JSON_IR_2025_2547"),
    ]


@router.get("/runs/{run_id}/materiality")
def get_run_materiality(run_id: str) -> dict:
    """IR (EU) 2025/2546 Art. 5 — exact Decimal 5% materiality propagation & audit risk heatmap."""
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            run = session.execute(select(ComplianceRun).where(ComplianceRun.run_code == run_id)).scalar_one_or_none()
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
        acts_orm = list(session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all())
        activities = [
            NormalizedActivityRecord(
                input_category=a.input_category,  # type: ignore[arg-type]
                material_code=a.material_code,
                raw_header=a.raw_header,
                raw_value=a.raw_value,
                raw_unit=a.raw_unit,
                normalized_quantity=a.normalized_quantity,
                normalized_unit=a.normalized_unit,  # type: ignore[arg-type]
                ncv_gj_per_tonne=a.ncv_gj_per_tonne,
                energy_gj=a.energy_gj,
                emission_factor=a.emission_factor,
                oxidation_factor=a.oxidation_factor,
                computed_tco2=a.computed_tco2,
                is_ppa_qualified=a.is_ppa_qualified,
                evidence_doc_id=a.evidence_doc_id,
                evidence_sha256=a.evidence_sha256,
                ncv_cert_doc_id=a.ncv_cert_doc_id,
                ncv_cert_sha256=a.ncv_cert_sha256,
                lineage_note=a.lineage_note,
            )
            for a in acts_orm
        ]
        precursors_orm = list(
            session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all()
        )
        ev_precs = []
        for p in precursors_orm:
            p_reg = _get_reg_row(session, p.precursor_cn_code, run.reporting_year)
            spec = PrecursorInputSpec(
                precursor_cn_code=p.precursor_cn_code,
                precursor_name=p.precursor_name,
                supplier_name=p.supplier_name,
                supplier_un_locode=p.supplier_un_locode,
                supplier_email=p.supplier_email,
                supplier_whatsapp=p.supplier_whatsapp,
                origin_country=p.origin_country,
                stock_type=p.stock_type,  # type: ignore[arg-type]
                quantity_tonnes=p.quantity_tonnes,
                actual_direct_see=p.actual_direct_see,
                actual_indirect_see=p.actual_indirect_see,
                chase_status=p.chase_status,
                evidence_doc_id=p.evidence_doc_id,
                evidence_sha256=p.evidence_sha256,
            )
            ev_precs.append(
                evaluate_precursor_item(
                    spec,
                    reporting_year=run.reporting_year,
                    indirect_in_scope=reg.indirect_in_scope,
                    base_default_direct_see=p_reg.base_default_direct_see,
                    base_default_indirect_see=p_reg.base_default_indirect_see,
                    default_markup_pct=reg.default_markup_pct,
                    ets_price_eur=run.ets_price_eur,
                )
            )
        open_anomalies = list(
            session.execute(
                select(AnomalyFlag).where(AnomalyFlag.run_id == run.id, AnomalyFlag.status == "OPEN")
            ).scalars().all()
        )
        in_scope_see = run.actual_total_see if reg.indirect_in_scope else run.actual_direct_see
        mat = compute_materiality_risk(
            cn_code=run.cn_code,
            reporting_year=run.reporting_year,
            net_output_tonnes=run.total_net_output_tonnes,
            indirect_in_scope=reg.indirect_in_scope,
            actual_in_scope_see=in_scope_see,
            sefa_deduction=run.sefa_deduction,
            activities=activities,
            precursors=ev_precs,
            has_open_blockers=any(a.severity == "BLOCKER" for a in open_anomalies),
            has_open_warnings=any(a.severity == "WARNING" for a in open_anomalies),
        )
        return {
            "run_id": run.id,
            "run_code": run.run_code,
            "cn_code": mat.cn_code,
            "reporting_year": mat.reporting_year,
            "net_output_tonnes": str(mat.net_output_tonnes),
            "indirect_in_scope": mat.indirect_in_scope,
            "actual_in_scope_see": str(mat.actual_in_scope_see),
            "sefa_deduction": str(mat.sefa_deduction),
            "see_materiality_ceiling": str(mat.see_materiality_ceiling),
            "sefa_materiality_ceiling": str(mat.sefa_materiality_ceiling),
            "rss_combined_delta_see": str(mat.rss_combined_delta_see),
            "rss_pct_of_ceiling": str(mat.rss_pct_of_ceiling),
            "linear_worst_case_delta_see": str(mat.linear_worst_case_delta_see),
            "linear_pct_of_ceiling": str(mat.linear_pct_of_ceiling),
            "predicted_verifier_opinion": mat.predicted_verifier_opinion,
            "regulatory_basis": mat.regulatory_basis,
            "items": [
                {
                    "stream_id": i.stream_id,
                    "stream_type": i.stream_type,
                    "label": i.label,
                    "material_code": i.material_code,
                    "evidence_tier": i.evidence_tier,
                    "in_scope_for_see": i.in_scope_for_see,
                    "quantity_value": str(i.quantity_value),
                    "quantity_unit": i.quantity_unit,
                    "contribution_see_tco2_per_t": str(i.contribution_see_tco2_per_t),
                    "uncertainty_pct": str(i.uncertainty_pct),
                    "partial_derivative_formula": i.partial_derivative_formula,
                    "delta_see_tco2_per_t": str(i.delta_see_tco2_per_t),
                    "pct_of_materiality_ceiling": str(i.pct_of_materiality_ceiling),
                    "risk_band": i.risk_band,
                    "remediation_action": i.remediation_action,
                }
                for i in mat.items
            ],
            "top_corrective_actions": mat.top_corrective_actions,
        }


@router.get("/runs/{run_id}/monitoring-plan")
def get_monitoring_plan(run_id: str) -> dict:
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            run = session.execute(select(ComplianceRun).where(ComplianceRun.run_code == run_id)).scalar_one_or_none()
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")
        return _get_or_create_monitoring_plan(session, run)


@router.patch("/runs/{run_id}/monitoring-plan/elements/{element_no}")
def update_monitoring_plan_element(
    run_id: str,
    element_no: int,
    req: MonitoringPlanElementUpdate,
) -> dict:
    if not (1 <= element_no <= 22):
        raise HTTPException(status_code=422, detail="element_no must be between 1 and 22")
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")
        _get_or_create_monitoring_plan(session, run)
        plan = session.execute(
            select(MonitoringPlan).where(MonitoringPlan.run_id == run.id)
        ).scalar_one()

        elements = [dict(e) for e in plan.elements_json]
        target = next((e for e in elements if int(e["element_no"]) == element_no), None)
        if not target:
            raise HTTPException(status_code=404, detail=f"Element {element_no} not found")

        if req.status is not None:
            target["status"] = req.status
        if req.narrative is not None:
            target["narrative"] = req.narrative
        if req.meter_id is not None:
            target["meter_id"] = req.meter_id or None
        if req.meter_calibration_due_date is not None:
            target["meter_calibration_due_date"] = req.meter_calibration_due_date or None
        if req.owner is not None:
            target["owner"] = req.owner
        if req.draft_with_llm:
            target["narrative"] = draft_element_prose_with_llm(target, run.run_code, run.cn_code)
        target["updated_at"] = datetime.now(timezone.utc).isoformat()

        refresh_calibration_flags(elements)
        new_version = bump_version(plan.version)
        plan.version = new_version
        # Keep Element #1 narrative version synchronized with header/export version
        el1 = next((e for e in elements if int(e["element_no"]) == 1), None)
        if el1 and isinstance(el1.get("narrative"), str):
            import re
            el1["narrative"] = re.sub(r"Monitoring Plan v\d+\.\d+", f"Monitoring Plan {new_version}", el1["narrative"])
        plan.elements_json = elements
        plan.updated_by = req.owner or "Compliance Manager"
        session.commit()
        return _get_or_create_monitoring_plan(session, run)


@router.get("/runs/{run_id}/monitoring-plan/export/{fmt}")
def export_monitoring_plan(
    run_id: str,
    fmt: Literal["pdf", "json", "csv"],
):
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            run = session.execute(select(ComplianceRun).where(ComplianceRun.run_code == run_id)).scalar_one_or_none()
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")
        payload = _get_or_create_monitoring_plan(session, run)
        stem = f"Monitoring_Plan_{run.run_code}_{payload['version']}"
        if fmt == "pdf":
            return Response(
                content=export_monitoring_plan_pdf(payload),
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="{stem}.pdf"'},
            )
        if fmt == "csv":
            return Response(
                content=export_monitoring_plan_csv(payload),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{stem}.csv"'},
            )
        return Response(
            content=export_monitoring_plan_json(payload),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{stem}.json"'},
        )


class OptimizeSupplierInput(BaseModel):
    supplier_id: str
    supplier_name: str
    price_eur_per_t: Decimal
    min_tonnes: Decimal = Decimal("0")
    max_capacity_tonnes: Decimal
    direct_see: Decimal
    is_verified: bool = True
    baseline_tonnes: Decimal = Decimal("0")


class OptimizeRequest(BaseModel):
    regime: Literal["EU", "UK"] = "EU"
    max_ppa_share_pct: Decimal = Decimal("60")
    min_scrap_share_pct: Decimal = Decimal("10")
    max_scrap_share_pct: Decimal = Decimal("35")
    scrap_price_eur_per_t: Decimal = Decimal("320.00")
    grid_tariff_eur_per_mwh: Decimal = Decimal("95.00")
    ppa_tariff_eur_per_mwh: Decimal = Decimal("62.00")
    carbon_price_override_eur: Optional[Decimal] = None
    candidates: Optional[list[OptimizeSupplierInput]] = None


@router.post("/runs/{run_id}/optimize")
def optimize_run_procurement(run_id: str, req: OptimizeRequest) -> dict:
    with SyncSessionLocal() as session:
        run = _get_scoped_run(session, run_id, None)
        reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
        demand = run.metallic_input_tonnes if run.metallic_input_tonnes > Decimal("0") else run.total_net_output_tonnes
        precursors = list(session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all())

        elec_acts = list(
            session.execute(
                select(ActivityInput).where(ActivityInput.run_id == run.id, ActivityInput.input_category == "ELECTRICITY")
            ).scalars().all()
        )
        elec_mwh = sum((a.normalized_quantity for a in elec_acts), Decimal("0"))
        if elec_mwh <= Decimal("0"):
            elec_mwh = Decimal("400")

        if req.candidates:
            cands = [
                CandidateSupplier(
                    supplier_id=c.supplier_id,
                    supplier_name=c.supplier_name,
                    price_eur_per_t=c.price_eur_per_t,
                    min_tonnes=c.min_tonnes,
                    max_capacity_tonnes=c.max_capacity_tonnes,
                    direct_see=c.direct_see,
                    is_verified=c.is_verified,
                    baseline_tonnes=c.baseline_tonnes,
                )
                for c in req.candidates
            ]
        elif precursors:
            # Build realistic candidate pool around the run's actual Tier-2 suppliers + low-carbon verified option
            cands = []
            for idx, p in enumerate(precursors):
                cands.append(
                    CandidateSupplier(
                        supplier_id=p.id,
                        supplier_name=p.supplier_name,
                        price_eur_per_t=Decimal("435.00") if not p.used_default_fallback else Decimal("395.00"),
                        min_tonnes=Decimal("50.00"),
                        max_capacity_tonnes=max(p.quantity_tonnes * Decimal("1.8"), Decimal("600.00")),
                        direct_see=p.applied_see,
                        is_verified=not p.used_default_fallback,
                        baseline_tonnes=p.quantity_tonnes,
                    )
                )
            cands.append(
                CandidateSupplier(
                    supplier_id="ALT-GREEN-HBI",
                    supplier_name="JSW Green HBI / EAF Billet (Verified Option)",
                    price_eur_per_t=Decimal("465.00"),
                    min_tonnes=Decimal("0.00"),
                    max_capacity_tonnes=demand * Decimal("0.75"),
                    direct_see=Decimal("1.420000"),
                    is_verified=True,
                    baseline_tonnes=Decimal("0.00"),
                )
            )
        else:
            cands = [
                CandidateSupplier("ALU-PRI", "Primary Ingot (Unverified Default)", Decimal("2100.00"), Decimal("0"), demand, Decimal("2.680000"), False, demand * Decimal("0.4")),
                CandidateSupplier("ALU-SEC-A", "Pune Remelt Billet (Verified Solar)", Decimal("2140.00"), Decimal("0"), demand, Decimal("0.320000"), True, demand * Decimal("0.6")),
            ]

        carbon_price = req.carbon_price_override_eur or (
            run.ets_price_eur if req.regime == "EU" else Decimal("18.57")
        )
        res = optimize_landed_cost(
            regime=req.regime,
            demand_tonnes=demand,
            suppliers=cands,
            electricity_mwh=elec_mwh,
            grid_ef_tco2_per_mwh=Decimal("0.716000"),
            grid_tariff_eur_per_mwh=req.grid_tariff_eur_per_mwh,
            ppa_tariff_eur_per_mwh=req.ppa_tariff_eur_per_mwh,
            max_ppa_share_pct=req.max_ppa_share_pct,
            min_scrap_share_pct=req.min_scrap_share_pct,
            max_scrap_share_pct=req.max_scrap_share_pct,
            scrap_price_eur_per_t=req.scrap_price_eur_per_t,
            carbon_price_eur_per_tco2=carbon_price,
            indirect_in_scope=reg.indirect_in_scope,
            sefa_deduction_per_t=run.sefa_deduction,
            baseline_ppa_share_pct=Decimal("0"),
            baseline_scrap_share_pct=req.min_scrap_share_pct,
        )
        return {
            "run_id": run.id,
            "feasible": res.feasible,
            "status_message": res.status_message,
            "regime": res.regime,
            "demand_tonnes": str(res.demand_tonnes),
            "constraints_verified_decimal": res.constraints_verified_decimal,
            "baseline_procurement_eur": str(res.baseline_procurement_eur),
            "baseline_power_eur": str(res.baseline_power_eur),
            "baseline_cbam_eur": str(res.baseline_cbam_eur),
            "baseline_total_landed_eur": str(res.baseline_total_landed_eur),
            "baseline_emissions_tco2": str(res.baseline_emissions_tco2),
            "optimal_procurement_eur": str(res.optimal_procurement_eur),
            "optimal_power_eur": str(res.optimal_power_eur),
            "optimal_cbam_eur": str(res.optimal_cbam_eur),
            "optimal_total_landed_eur": str(res.optimal_total_landed_eur),
            "optimal_emissions_tco2": str(res.optimal_emissions_tco2),
            "procurement_delta_eur": str(res.procurement_delta_eur),
            "cbam_delta_eur": str(res.cbam_delta_eur),
            "net_savings_eur": str(res.net_savings_eur),
            "emissions_avoided_tco2": str(res.emissions_avoided_tco2),
            "marginal_abatement_cost_eur_per_tco2": str(res.marginal_abatement_cost_eur_per_tco2) if res.marginal_abatement_cost_eur_per_tco2 is not None else None,
            "optimal_ppa_share_pct": str(res.optimal_ppa_share_pct),
            "optimal_scrap_share_pct": str(res.optimal_scrap_share_pct),
            "optimal_scrap_tonnes": str(res.optimal_scrap_tonnes),
            "allocations": res.allocations,
            "pareto_frontier": res.pareto_frontier,
        }


class QuotePricingRequest(BaseModel):
    destination: str = "DE"
    delivery_year: int = 2027
    shipment_tonnes: Decimal = Decimal("250")
    base_fob_eur_per_t: Decimal = Decimal("680.00")
    target_gross_margin_pct: Decimal = Decimal("15.0")
    ets_price_override_eur: Optional[Decimal] = None
    use_actual_see: bool = True


@router.post("/runs/{run_id}/quote-pricing")
def calculate_export_quote(run_id: str, req: QuotePricingRequest) -> dict:
    with SyncSessionLocal() as session:
        run = _get_scoped_run(session, run_id, None)
        reg = _get_reg_row(session, run.cn_code, req.delivery_year, run.production_route)
        uk_sector = "ALUMINIUM" if "ALUMIN" in reg.sector.upper() else "IRON_STEEL"
        uk_rate = session.execute(
            select(UKCBAMRate).where(UKCBAMRate.sector == uk_sector).order_by(UKCBAMRate.effective_from)
        ).scalars().first()
        ets_price = req.ets_price_override_eur or run.ets_price_eur
        if req.ets_price_override_eur is None and req.delivery_year == 2027:
            ets_27 = session.execute(select(EUETSPrice).where(EUETSPrice.reporting_year == 2027).order_by(EUETSPrice.effective_from)).scalars().first()
            if ets_27:
                ets_price = ets_27.price_eur_per_tco2
        return compute_export_quote(
            destination=req.destination,
            delivery_year=req.delivery_year,
            cn_code=run.cn_code,
            shipment_tonnes=req.shipment_tonnes,
            base_fob_eur_per_t=req.base_fob_eur_per_t,
            target_gross_margin_pct=req.target_gross_margin_pct,
            actual_direct_see=run.actual_direct_see,
            base_default_direct_see=reg.base_default_direct_see,
            cbam_benchmark_sefa_actual=reg.cbam_benchmark_sefa_actual or reg.cbam_benchmark_sefa,
            cbam_benchmark_sefa_default=reg.cbam_benchmark_sefa_default or reg.cbam_benchmark_sefa,
            cbam_factor=reg.cbam_factor,
            default_markup_pct=reg.default_markup_pct,
            ets_price_eur=ets_price,
            use_actual_see=req.use_actual_see,
            uk_tax_rate_gbp_per_tco2=uk_rate.effective_tax_rate_gbp_per_tco2 if uk_rate else Decimal("15.60"),
        )


class BOMNodeIn(BaseModel):
    node_id: str
    name: str
    cn_code: str
    node_type: Literal["FINISHED_GOOD", "SUB_ASSEMBLY", "PRECURSOR", "SCRAP", "OWN_PROCESS"]
    scrap_class: Literal["NONE", "PRE_CONSUMER", "POST_CONSUMER"] = "NONE"
    own_direct_see_tco2_per_t: Decimal = Decimal("0")


class BOMEdgeIn(BaseModel):
    parent_id: str
    child_id: str
    mass_ratio_per_parent_t: Decimal


class BOMRollupRequest(BaseModel):
    use_preset: bool = True
    root_node_id: Optional[str] = None
    nodes: Optional[list[BOMNodeIn]] = None
    edges: Optional[list[BOMEdgeIn]] = None


@router.post("/runs/{run_id}/bom-rollup")
def run_bom_dag_rollup(run_id: str, req: BOMRollupRequest) -> dict:
    with SyncSessionLocal() as session:
        _get_scoped_run(session, run_id, None)
    if req.use_preset or not req.nodes:
        nodes, edges, root_id = default_fastener_bom_preset()
    else:
        nodes = [BOMNode(**n.model_dump()) for n in req.nodes]
        edges = [BOMEdge(**e.model_dump()) for e in (req.edges or [])]
        root_id = req.root_node_id or nodes[-1].node_id

    try:
        res = rollup_bom_dag(nodes, edges, root_id)
    except BOMCycleError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return {
        "topological_order": res.topological_order,
        "root_node_id": res.root_node_id,
        "root_total_see_tco2_per_t": str(res.root_total_see_tco2_per_t),
        "pre_consumer_scrap_tco2_per_t": str(res.pre_consumer_scrap_tco2_per_t),
        "post_consumer_scrap_tco2_per_t": str(res.post_consumer_scrap_tco2_per_t),
        "edges": [
            {"parent_id": e.parent_id, "child_id": e.child_id, "mass_ratio_per_parent_t": str(e.mass_ratio_per_parent_t)}
            for e in edges
        ],
        "nodes": [
            {
                "node_id": nr.node_id,
                "name": nr.name,
                "cn_code": nr.cn_code,
                "node_type": nr.node_type,
                "scrap_class": nr.scrap_class,
                "own_see_tco2_per_t": str(nr.own_see_tco2_per_t),
                "upstream_see_tco2_per_t": str(nr.upstream_see_tco2_per_t),
                "total_see_tco2_per_t": str(nr.total_see_tco2_per_t),
                "note": nr.note,
            }
            for nr in res.node_results
        ],
    }


@router.get("/runs/{run_id}/export/o3ci")
def export_o3ci_portal_pack(run_id: str):
    with SyncSessionLocal() as session:
        run = _get_scoped_run(session, run_id, None)
        inst = session.get(Installation, run.installation_id)
        reg = _get_reg_row(session, run.cn_code, run.reporting_year, run.production_route)
        mp = _get_or_create_monitoring_plan(session, run)
        docs = list(session.execute(select(EvidenceDocument).where(EvidenceDocument.run_id == run.id)).scalars().all())
        shipments = list(session.execute(select(BuyerShipment).where(BuyerShipment.run_id == run.id)).scalars().all())
        forbidden: list[str] = []
        for s in shipments:
            b = session.get(EUBuyer, s.buyer_id)
            if b:
                forbidden.extend([b.name, b.eori_number, s.shipping_bill_no])

        o3ci_bytes, _ = build_o3ci_operator_submission(
            run_code=run.run_code,
            reporting_period=run.reporting_period,
            reporting_year=run.reporting_year,
            installation={
                "operator_legal_name": inst.operator_legal_name if inst else "",
                "installation_code": inst.installation_code if inst else "",
                "name": inst.name if inst else "",
                "country_code": inst.country_code if inst else "IN",
                "un_locode": inst.un_locode if inst else "",
                "city": inst.city if inst else "",
                "state": inst.state if inst else "",
                "address": inst.address if inst else "",
                "latitude": inst.latitude if inst else "",
                "longitude": inst.longitude if inst else "",
            },
            cn_code=run.cn_code,
            product_name=reg.product_name,
            production_route=run.production_route,
            system_boundary_ref=reg.system_boundary_ref,
            indirect_in_scope=reg.indirect_in_scope,
            monitoring_plan_version=mp["version"],
            actual_direct_see=str(run.actual_direct_see),
            actual_indirect_see=str(run.actual_indirect_see),
            cbam_benchmark_sefa_actual=str(reg.cbam_benchmark_sefa_actual or reg.cbam_benchmark_sefa),
            cbam_benchmark_sefa_default=str(reg.cbam_benchmark_sefa_default or reg.cbam_benchmark_sefa),
            signoff_sha256=run.signoff_sha256,
            evidence_hashes=[d.sha256_hash for d in docs if d.doc_type != "SHIPPING_BILLS"],
            forbidden_buyer_tokens=forbidden,
        )
        return Response(
            content=o3ci_bytes,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="O3CI_Operator_Submission_{run.run_code}.json"',
                "X-CBAM-Classification": "O3CI_OPERATOR_PORTAL_NO_BUYER_PII",
            },
        )


ALLOWED_UPLOAD_EXTS = {".pdf", ".xlsx", ".xls", ".csv", ".txt", ".png", ".jpg", ".jpeg"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


@router.post("/runs/{run_id}/upload")
async def upload_evidence_document(
    run_id: str,
    file: UploadFile = File(...),
    doc_type: str = Form("UTILITY_BILL"),
    link_activity_id: Optional[str] = Form(None),
    link_precursor_id: Optional[str] = Form(None),
) -> dict:
    """Upload a raw company bill, lab cert, PPA, weighbridge log, or Excel sheet.

    Stores bytes immutably in MinIO/vault with SHA-256 hash, parses structured fields,
    links to the relevant activity/precursor row, and deterministically recalculates the run.
    """
    filename = Path(file.filename or "upload.bin").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: PDF, XLSX, CSV, TXT, PNG, JPG.",
        )
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 25 MB limit.")

    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        storage = get_storage_provider()
        digest_prefix = compute_sha256(raw)[:8]
        safe_name = filename.replace(" ", "_")
        storage_key = f"evidence/{run.installation_id}/uploads/{digest_prefix}_{safe_name}"
        stored = storage.put_bytes(
            storage_key,
            raw,
            mime_type=file.content_type or "application/octet-stream",
        )

        parser = get_parser_provider()
        extracted_fields: dict = {}
        applied_updates: list[str] = []

        # Persist manual/OCR anomaly flags so _recalculate_run keeps them visible unless resolved
        ocr_flags_to_create: list[tuple[str, str, str]] = []
        # Deterministic parse depending on file type & document role
        if ext in {".pdf", ".png", ".jpg", ".jpeg", ".txt"}:
            try:
                parsed_pdf = parser.parse_evidence_pdf(
                    raw, filename, reporting_period=run.reporting_period
                )
                extracted_fields = dict(parsed_pdf.extracted_fields)
                extracted_fields["extraction_mode"] = parsed_pdf.extraction_mode
                extracted_fields["structured_fields"] = [
                    f.to_dict() for f in parsed_pdf.structured_fields
                ]
                extracted_fields["cross_checks"] = [
                    c.to_dict() for c in parsed_pdf.cross_checks
                ]
                extracted_fields["needs_ocr_review"] = parsed_pdf.needs_ocr_review
                for cc in parsed_pdf.cross_checks:
                    if not cc.passed:
                        ocr_flags_to_create.append((cc.severity, f"OCR Check Failed: {cc.check_name}", cc.message))
            except Exception as exc:
                extracted_fields = {"parse_note": f"Stored verbatim ({type(exc).__name__})", "extraction_mode": "VERBATIM_ERROR"}
        elif ext in {".xlsx", ".xls"} and doc_type == "SUPPLIER_SEE_SHEET":
            try:
                parsed_see = parser.parse_supplier_see_sheet(raw, filename)
                extracted_fields = {
                    "supplier_name": parsed_see.supplier_name,
                    "supplier_un_locode": parsed_see.supplier_un_locode,
                    "precursor_cn_code": parsed_see.precursor_cn_code,
                    "actual_direct_see": str(parsed_see.actual_direct_see),
                    "actual_indirect_see": str(parsed_see.actual_indirect_see),
                }
            except Exception as exc:
                extracted_fields = {"parse_note": f"Stored verbatim ({type(exc).__name__})"}
        elif ext in {".xlsx", ".xls"} and doc_type == "PRODUCTION_LOG":
            try:
                parsed_wb = parser.parse_production_log(raw, filename)
                extracted_fields = {
                    "sheet_name": parsed_wb.sheet_name,
                    "rows_parsed": len(parsed_wb.rows),
                    "mapped_headers": list(parsed_wb.header_map.keys()),
                }
                applied_updates.append(
                    f"Parsed {len(parsed_wb.rows)} production rows from '{parsed_wb.sheet_name}'"
                )
            except Exception as exc:
                extracted_fields = {"parse_note": f"Stored verbatim ({type(exc).__name__})"}

        doc = EvidenceDocument(
            installation_id=run.installation_id,
            run_id=run.id,
            doc_type=doc_type,
            filename=filename,
            mime_type=file.content_type or "application/octet-stream",
            storage_key=stored.storage_key,
            storage_bucket=stored.storage_bucket,
            sha256_hash=stored.sha256_hash,
            byte_size=stored.byte_size,
            metadata_json=extracted_fields,
        )
        session.add(doc)
        session.flush()

        # Link evidence & apply verified extracted values where applicable
        if doc_type == "NCV_LAB_CERT":
            target_act = (
                session.get(ActivityInput, link_activity_id) if link_activity_id else None
            )
            if not target_act:
                # Auto-link to the first solid fuel batch missing an NCV cert
                target_act = session.execute(
                    select(ActivityInput).where(
                        ActivityInput.run_id == run.id,
                        ActivityInput.material_code.in_(
                            ["INDIAN_STEAM_COAL", "IMPORTED_COKING_COAL", "PET_COKE"]
                        ),
                        ActivityInput.ncv_cert_sha256.is_(None),
                    )
                ).scalars().first()
            if target_act:
                target_act.ncv_cert_doc_id = doc.id
                target_act.ncv_cert_sha256 = doc.sha256_hash
                if extracted_fields.get("tested_ncv_gj_per_tonne"):
                    new_ncv = Decimal(str(extracted_fields["tested_ncv_gj_per_tonne"]))
                    target_act.ncv_gj_per_tonne = new_ncv
                    gj, tco2 = fuel_to_gj_and_tco2(
                        target_act.normalized_quantity,
                        new_ncv,
                        target_act.emission_factor,
                        target_act.oxidation_factor,
                    )
                    target_act.energy_gj = gj
                    target_act.computed_tco2 = tco2
                    applied_updates.append(
                        f"Linked lab cert & updated NCV to {new_ncv} GJ/t on {target_act.raw_header}"
                    )
                else:
                    applied_updates.append(
                        f"Linked lab cert '{filename}' to {target_act.raw_header}"
                    )

        elif doc_type == "UTILITY_BILL":
            target_act = (
                session.get(ActivityInput, link_activity_id) if link_activity_id else None
            )
            if target_act:
                target_act.evidence_doc_id = doc.id
                target_act.evidence_sha256 = doc.sha256_hash
                if extracted_fields.get("consumption_kwh"):
                    mwh = normalize_electricity_to_mwh(
                        Decimal(str(extracted_fields["consumption_kwh"])), "kWh"
                    )
                    target_act.normalized_quantity = mwh
                    target_act.raw_value = str(extracted_fields["consumption_kwh"])
                    target_act.computed_tco2 = electricity_to_tco2(
                        mwh, target_act.emission_factor, is_ppa_qualified=target_act.is_ppa_qualified
                    )
                    applied_updates.append(
                        f"Updated power bill to {mwh} MWh ({extracted_fields['consumption_kwh']} kWh)"
                    )
                else:
                    applied_updates.append(f"Linked power bill to {target_act.raw_header}")
            else:
                applied_updates.append(f"Stored utility bill '{filename}' in vault")

        elif doc_type == "PPA_CONTRACT":
            target_act = (
                session.get(ActivityInput, link_activity_id) if link_activity_id else None
            )
            if target_act and target_act.input_category == "ELECTRICITY":
                target_act.evidence_doc_id = doc.id
                target_act.evidence_sha256 = doc.sha256_hash
                if extracted_fields.get("physical_direct_link", True):
                    target_act.is_ppa_qualified = True
                    target_act.emission_factor = Decimal("0.000000")
                    target_act.computed_tco2 = Decimal("0.000000")
                    applied_updates.append(
                        f"Verified solar PPA linked to {target_act.raw_header} (0.0 tCO2/MWh)"
                    )
            else:
                applied_updates.append(f"Stored solar PPA contract '{filename}' in vault")

        elif doc_type == "WEIGHBRIDGE_LOG":
            if extracted_fields.get("saleable_scrap_mt"):
                run.saleable_scrap_tonnes = Decimal(str(extracted_fields["saleable_scrap_mt"]))
                applied_updates.append(
                    f"Updated saleable scrap to {run.saleable_scrap_tonnes} t"
                )
            if extracted_fields.get("process_loss_mt"):
                run.process_loss_tonnes = Decimal(str(extracted_fields["process_loss_mt"]))
                applied_updates.append(
                    f"Updated process loss to {run.process_loss_tonnes} t"
                )
            if not applied_updates:
                applied_updates.append(f"Stored weighbridge log '{filename}' in vault")

        elif doc_type == "SUPPLIER_SEE_SHEET":
            target_p = (
                session.get(PrecursorBOMItem, link_precursor_id) if link_precursor_id else None
            )
            if not target_p and extracted_fields.get("precursor_cn_code"):
                target_p = session.execute(
                    select(PrecursorBOMItem).where(
                        PrecursorBOMItem.run_id == run.id,
                        PrecursorBOMItem.precursor_cn_code == extracted_fields["precursor_cn_code"],
                    )
                ).scalars().first()
            if target_p and extracted_fields.get("actual_direct_see"):
                target_p.actual_direct_see = Decimal(str(extracted_fields["actual_direct_see"]))
                target_p.actual_indirect_see = Decimal(
                    str(extracted_fields.get("actual_indirect_see", "0"))
                )
                target_p.chase_status = "VERIFIED_ACTUAL"
                target_p.evidence_doc_id = doc.id
                target_p.evidence_sha256 = doc.sha256_hash
                applied_updates.append(
                    f"Updated {target_p.supplier_name} with verified SEE {target_p.actual_direct_see} tCO2/t"
                )
            else:
                applied_updates.append(f"Stored supplier sheet '{filename}' in vault")

        elif link_activity_id:
            target_act = session.get(ActivityInput, link_activity_id)
            if target_act:
                target_act.evidence_doc_id = doc.id
                target_act.evidence_sha256 = doc.sha256_hash
                applied_updates.append(f"Linked '{filename}' to {target_act.raw_header}")

        if not applied_updates:
            applied_updates.append(f"Stored '{filename}' in immutable vault")

        # Any newly uploaded proof resets prior sign-off so reviewer re-approves fresh numbers
        if link_activity_id or link_precursor_id or doc_type in {
            "NCV_LAB_CERT",
            "WEIGHBRIDGE_LOG",
            "SUPPLIER_SEE_SHEET",
            "PPA_CONTRACT",
        }:
            run.status = "AUDIT_REVIEW"
            run.verifier_signoff_by = None
            run.verifier_signoff_at = None
            run.signoff_sha256 = None

        session.flush()
        _recalculate_run(session, run)

        # Persist any OCR confidence/math cross-check anomalies AFTER _recalculate_run
        for sev, title, desc in ocr_flags_to_create:
            session.add(
                AnomalyFlag(
                    run_id=run.id,
                    code="FLAG_OCR_REVIEW_REQUIRED",
                    severity=sev,
                    title=f"{title} ({filename})",
                    description=desc,
                    regulatory_citation="IR (EU) 2025/2547 Art. 5 & Verifier Data Quality Control",
                    affected_entity_id=doc.id,
                    status="OPEN",
                )
            )
        if ocr_flags_to_create:
            session.commit()

        open_warnings = len(
            list(
                session.execute(
                    select(AnomalyFlag).where(
                        AnomalyFlag.run_id == run.id,
                        AnomalyFlag.status == "OPEN",
                        AnomalyFlag.severity == "WARNING",
                    )
                ).scalars().all()
            )
        )

        return {
            "doc_id": doc.id,
            "filename": doc.filename,
            "doc_type": doc.doc_type,
            "sha256_hash": doc.sha256_hash,
            "byte_size": doc.byte_size,
            "extracted_fields": extracted_fields,
            "ocr_flags_created": len(ocr_flags_to_create),
            "applied_updates": applied_updates,
            "run_actual_direct_see": str(run.actual_direct_see),
            "run_savings_eur": str(run.savings_eur),
            "open_warnings": open_warnings,
        }


@router.post("/runs/{run_id}/activities")
async def add_activity_bill_entry(
    run_id: str,
    material_code: str = Form(...),
    quantity: str = Form(...),
    unit: str = Form("t"),
    description: str = Form(""),
    ncv_override: Optional[str] = Form(None),
    is_ppa_qualified: bool = Form(False),
    file: Optional[UploadFile] = File(None),
) -> dict:
    """Log a new company fuel/utility/process bill entry (with optional attached PDF/Excel receipt).

    Normalizes units deterministically via unit_normalizer.py using EmissionFactorTable factors.
    """
    with SyncSessionLocal() as session:
        run = session.get(ComplianceRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Compliance run not found")

        try:
            raw_qty = Decimal(quantity.replace(",", "").strip())
        except Exception:
            raise HTTPException(status_code=422, detail="Quantity must be a valid number.")
        if raw_qty <= Decimal("0"):
            raise HTTPException(status_code=422, detail="Quantity must be greater than zero.")

        ef_lookup_code = (
            "CAPTIVE_SOLAR_PPA"
            if material_code == "CAPTIVE_SOLAR_PPA"
            else "IN_CEA_GRID_EF"
            if material_code == "GRID_ELECTRICITY"
            else material_code
        )
        ef_row = session.execute(
            select(EmissionFactorTable).where(EmissionFactorTable.factor_code == ef_lookup_code)
        ).scalar_one_or_none()
        if not ef_row:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown material code '{material_code}'.",
            )

        # Store optional attached receipt/invoice in SHA-256 vault
        doc: Optional[EvidenceDocument] = None
        if file and file.filename:
            raw = await file.read()
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="File exceeds 25 MB limit.")
            if raw:
                storage = get_storage_provider()
                safe_name = Path(file.filename).name.replace(" ", "_")
                key = f"evidence/{run.installation_id}/uploads/{compute_sha256(raw)[:8]}_{safe_name}"
                stored = storage.put_bytes(
                    key, raw, mime_type=file.content_type or "application/octet-stream"
                )
                doc_type = (
                    "PPA_CONTRACT"
                    if material_code == "CAPTIVE_SOLAR_PPA"
                    else "UTILITY_BILL"
                    if material_code == "GRID_ELECTRICITY"
                    else "OTHER"
                )
                doc = EvidenceDocument(
                    installation_id=run.installation_id,
                    run_id=run.id,
                    doc_type=doc_type,
                    filename=Path(file.filename).name,
                    mime_type=file.content_type or "application/octet-stream",
                    storage_key=stored.storage_key,
                    storage_bucket=stored.storage_bucket,
                    sha256_hash=stored.sha256_hash,
                    byte_size=stored.byte_size,
                    metadata_json={"source": "MANUAL_BILL_ENTRY", "note": description},
                )
                session.add(doc)
                session.flush()

        # Pure Decimal SI unit normalization & emission math
        if ef_row.category == "GRID_EF":
            category = "ELECTRICITY"
            mwh = normalize_electricity_to_mwh(raw_qty, unit)
            # Hard PPA gate: requires attached PPA_CONTRACT proof!
            qualified = bool(is_ppa_qualified and doc is not None and doc.doc_type == "PPA_CONTRACT")
            ef_val = Decimal("0.000000") if qualified else (ef_row.ef_tco2_per_mwh or Decimal("0.716000"))
            tco2 = electricity_to_tco2(mwh, ef_val, is_ppa_qualified=qualified)
            norm_qty, norm_unit, ncv_val, energy_gj, ox_val = mwh, "MWh", None, None, Decimal("1.0000")
        elif ef_row.category == "PROCESS_MATERIAL":
            category = "PROCESS_MATERIAL"
            tonnes = normalize_volume_to_tonnes(raw_qty, unit)
            ef_val = ef_row.process_ef_tco2_per_tonne or Decimal("0")
            tco2 = process_material_to_tco2(tonnes, ef_val)
            norm_qty, norm_unit, ncv_val, energy_gj, ox_val, qualified = (
                tonnes, "t", None, None, Decimal("1.0000"), False
            )
        else:
            category = "FUEL"
            tonnes = normalize_volume_to_tonnes(
                raw_qty,
                unit,
                density_t_per_1000l=ef_row.density_t_per_1000l,
                density_t_per_m3=Decimal("0.00072") if material_code == "NATURAL_GAS" else None,
            )
            ncv_val = (
                Decimal(ncv_override)
                if ncv_override and ncv_override.strip()
                else (ef_row.default_ncv_gj_per_tonne or Decimal("0"))
            )
            ef_val = ef_row.ef_tco2_per_gj or Decimal("0")
            ox_val = ef_row.oxidation_factor
            energy_gj, tco2 = fuel_to_gj_and_tco2(tonnes, ncv_val, ef_val, ox_val)
            norm_qty, norm_unit, qualified = tonnes, "t", False

        act = ActivityInput(
            run_id=run.id,
            evidence_doc_id=doc.id if doc else None,
            evidence_sha256=doc.sha256_hash if doc else None,
            input_category=category,
            material_code=material_code,
            raw_header=description.strip() or f"Manual bill — {ef_row.display_name}",
            raw_value=str(raw_qty),
            raw_unit=unit,
            normalized_quantity=norm_qty,
            normalized_unit=norm_unit,
            ncv_gj_per_tonne=ncv_val,
            energy_gj=energy_gj,
            emission_factor=ef_val,
            oxidation_factor=ox_val,
            computed_tco2=tco2,
            is_ppa_qualified=qualified,
            lineage_note=(
                f"Attached receipt {doc.filename}"
                if doc
                else "Entered manually without receipt — upload bill to clear blocker"
            ),
        )
        session.add(act)
        run.status = "AUDIT_REVIEW"
        run.verifier_signoff_by = None
        run.verifier_signoff_at = None
        run.signoff_sha256 = None
        session.flush()

        _recalculate_run(session, run)
        return {
            "activity_id": act.id,
            "material_code": act.material_code,
            "normalized_quantity": str(act.normalized_quantity),
            "normalized_unit": act.normalized_unit,
            "computed_tco2": str(act.computed_tco2),
            "evidence_sha256": act.evidence_sha256,
            "run_actual_direct_see": str(run.actual_direct_see),
            "run_savings_eur": str(run.savings_eur),
        }


@router.get("/shipments/{shipment_id}/download/{artifact_type}")
def download_buyer_packet(
    shipment_id: str,
    artifact_type: Literal["excel", "pdf", "zip"],
):
    with SyncSessionLocal() as session:
        sh = session.get(BuyerShipment, shipment_id)
        if not sh:
            raise HTTPException(status_code=404, detail="Buyer shipment not found")

        zip_bytes, excel_bytes, pdf_bytes, stem = _build_fresh_buyer_bundle(session, sh)
        if artifact_type == "excel":
            return Response(
                content=excel_bytes,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": f'attachment; filename="Summary_Communication_{stem}.xlsx"',
                    "X-CBAM-Classification": "BUYER_SAFE",
                },
            )
        if artifact_type == "pdf":
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'attachment; filename="CBAM_Euro_Savings_{stem}.pdf"',
                    "X-CBAM-Classification": "BUYER_SAFE",
                },
            )
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="Verifier_NDA_AuditPack_{stem}.zip"',
                "X-CBAM-Classification": "ISO_14065_VERIFIER_NDA_ONLY",
            },
        )
