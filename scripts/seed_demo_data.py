from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.adapters.ec_excel_exporter import BuyerIsolatedExportData
from backend.app.adapters.packet_packager import EvidenceBundleItem, build_verifier_evidence_zip
from backend.app.adapters.parser_base import DeterministicLocalParser
from backend.app.adapters.storage import StorageProvider, get_storage_provider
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
    PrecursorBOMItem,
)
from backend.app.db.schemas import NormalizedActivityRecord, PrecursorInputSpec
from backend.app.db.session import SyncSessionLocal, init_db_sync
from backend.app.engines.anomaly_detector import detect_anomalies
from backend.app.engines.cbam_finance import allocate_buyer_liability, compute_cbam_finance
from backend.app.engines.cbam_physics import (
    PrecursorRollupSummary,
    compute_cbam_physics,
    evaluate_precursor_item,
)
from backend.app.engines.unit_normalizer import (
    electricity_to_tco2,
    fuel_to_gj_and_tco2,
    normalize_electricity_to_mwh,
    normalize_mass_to_tonnes,
    normalize_volume_to_tonnes,
    process_material_to_tco2,
)
from backend.app.graph.supervisor import supervisor_graph
from scripts.bootstrap_regulatory_data import bootstrap_all
from scripts.generate_synthetic_factory_data import generate_all_synthetic_files


def _store_evidence(
    session: Session,
    storage: StorageProvider,
    installation_id: str,
    run_id: str | None,
    file_path: Path,
    doc_type: str,
    mime_type: str,
    metadata_json: dict | None = None,
) -> tuple[EvidenceDocument, bytes]:
    raw = file_path.read_bytes()
    key = f"evidence/{installation_id}/{file_path.name}"
    stored = storage.put_bytes(key, raw, mime_type=mime_type)
    existing = session.execute(
        select(EvidenceDocument).where(
            EvidenceDocument.storage_key == stored.storage_key,
            EvidenceDocument.sha256_hash == stored.sha256_hash,
            EvidenceDocument.run_id == run_id,
        )
    ).scalar_one_or_none()
    if existing:
        return existing, raw
    doc = EvidenceDocument(
        installation_id=installation_id,
        run_id=run_id,
        doc_type=doc_type,
        filename=file_path.name,
        mime_type=mime_type,
        storage_key=stored.storage_key,
        storage_bucket=stored.storage_bucket,
        sha256_hash=stored.sha256_hash,
        byte_size=stored.byte_size,
        metadata_json=metadata_json or {},
    )
    session.add(doc)
    session.flush()
    return doc, raw


def _get_reg_row(session: Session, cn_code: str, year: int, route: str) -> CBAMRegulatoryTable:
    from sqlalchemy import case

    source_rank = case((CBAMRegulatoryTable.source_type == "OFFICIAL", 0), else_=1)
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
        raise ValueError(f"Missing regulatory row for CN {cn_code}, year {year}, route {route}")
    return row


def _get_ef_map(session: Session) -> dict[str, EmissionFactorTable]:
    return {
        f.factor_code: f
        for f in session.execute(select(EmissionFactorTable)).scalars().all()
    }


def _persist_buyer_packets(
    session: Session,
    storage: StorageProvider,
    run: ComplianceRun,
    inst: Installation,
    reg: CBAMRegulatoryTable,
    evidence_items: list[EvidenceBundleItem],
    exports_dir: Path,
) -> list[dict[str, str]]:
    exports_dir.mkdir(parents=True, exist_ok=True)
    activities = [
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
        for a in session.execute(select(ActivityInput).where(ActivityInput.run_id == run.id)).scalars().all()
    ]
    precursors = [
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
        for p in session.execute(select(PrecursorBOMItem).where(PrecursorBOMItem.run_id == run.id)).scalars().all()
    ]

    shipments = list(
        session.execute(select(BuyerShipment).where(BuyerShipment.run_id == run.id)).scalars().all()
    )
    exported: list[dict[str, str]] = []
    for sh in shipments:
        buyer = session.get(EUBuyer, sh.buyer_id)
        if not buyer:
            continue
        ratio = (sh.quantity_tonnes / run.total_net_output_tonnes).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )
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
            activities=activities,
            precursors=precursors,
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
        zip_bytes, excel_bytes, pdf_bytes = build_verifier_evidence_zip(payload, evidence_items)
        stem = f"{run.run_code}_{buyer.eori_number}"
        xl_path = exports_dir / f"{stem}.xlsx"
        pdf_path = exports_dir / f"{stem}.pdf"
        zip_path = exports_dir / f"{stem}_verifier.zip"
        xl_path.write_bytes(excel_bytes)
        pdf_path.write_bytes(pdf_bytes)
        zip_path.write_bytes(zip_bytes)

        sh.excel_export_path = str(xl_path)
        sh.savings_pdf_path = str(pdf_path)
        sh.verifier_zip_path = str(zip_path)
        exported.append(
            {
                "buyer_eori": buyer.eori_number,
                "excel": str(xl_path),
                "pdf": str(pdf_path),
                "zip": str(zip_path),
            }
        )
    session.commit()
    return exported


def seed_all_demo_data(session: Session, storage: StorageProvider | None = None) -> dict:
    settings = get_settings()
    storage = storage or get_storage_provider()
    parser = DeterministicLocalParser()

    reg_summary = bootstrap_all(session)
    files = generate_all_synthetic_files()

    # Ensure idempotency: skip if flagship runs already seeded
    existing_steel = session.execute(
        select(ComplianceRun).where(ComplianceRun.run_code == "RUN-2026Q4-STEEL-7208")
    ).scalar_one_or_none()
    if existing_steel:
        return {
            "status": "ALREADY_SEEDED",
            "regulatory": reg_summary,
            "runs": ["RUN-2026Q4-STEEL-7208", "RUN-2026Q4-ALUM-7604"],
        }

    ef_map = _get_ef_map(session)
    ets_q4 = session.execute(
        select(EUETSPrice).where(EUETSPrice.period_key == "2026-Q4")
    ).scalar_one()

    # 1. Seed Installation
    inst = session.execute(
        select(Installation).where(Installation.installation_code == "INST-PUNE-CHAKAN-01")
    ).scalar_one_or_none()
    if not inst:
        inst = Installation(
            installation_code="INST-PUNE-CHAKAN-01",
            name="BharatForge Specialty Steel & Alloys Works (Chakan)",
            operator_legal_name="BharatForge Industrial Exports Pvt. Ltd.",
            country_code="IN",
            un_locode="INPNQ",
            city="Pune",
            state="Maharashtra",
            address="Plot B-14, Chakan MIDC Phase II, Pune 410501, India",
            latitude="18.7606",
            longitude="73.8636",
            contact_name="Rajesh Deshmukh",
            contact_email="rajesh.deshmukh@bharatforge-demo.in",
            contact_phone="+919820011223",
        )
        session.add(inst)
        session.flush()

    # 2. Seed EU Buyers from real export shipping bills CSV
    csv_path = Path(files["shipping_bills_csv"])
    shipping_bills = parser.parse_shipping_bills(csv_path.read_bytes(), csv_path.name)
    buyers_by_eori: dict[str, EUBuyer] = {}
    for sb in shipping_bills:
        existing_b = session.execute(
            select(EUBuyer).where(EUBuyer.eori_number == sb.buyer_eori)
        ).scalar_one_or_none()
        if not existing_b:
            existing_b = EUBuyer(
                buyer_code=f"BUY-{sb.buyer_country}-{sb.buyer_eori[-4:]}",
                name=sb.buyer_name,
                eori_number=sb.buyer_eori,
                country_code=sb.buyer_country,
                contact_email=sb.buyer_email,
            )
            session.add(existing_b)
            session.flush()
        buyers_by_eori[sb.buyer_eori] = existing_b

    # ── RUN 1: STEEL HRC (CN 72081000, DRI-EAF, 1,000t) ─────────────────────────
    steel_xlsx = Path(files["steel_production_xlsx"])
    steel_parsed = parser.parse_production_log(steel_xlsx.read_bytes(), steel_xlsx.name)
    steel_reg = _get_reg_row(session, "72081000", 2026, "DRI-EAF")
    pig_iron_reg = _get_reg_row(session, "72011000", 2026, "BF-BOF")
    dri_reg = _get_reg_row(session, "72031000", 2026, "DRI-COAL")

    steel_run = ComplianceRun(
        run_code="RUN-2026Q4-STEEL-7208",
        installation_id=inst.id,
        reporting_year=2026,
        reporting_period="2026-Q4",
        cn_code="72081000",
        itc_hs_code="72081010",
        production_route="DRI-EAF",
        status="AUDIT_REVIEW",
    )
    session.add(steel_run)
    session.flush()

    ev_steel_log, b_steel_log = _store_evidence(
        session, storage, inst.id, steel_run.id, steel_xlsx, "PRODUCTION_LOG",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        {"header_map": steel_parsed.header_map},
    )
    ev_bills, b_bills = _store_evidence(
        session, storage, inst.id, steel_run.id, csv_path, "SHIPPING_BILLS", "text/csv"
    )
    msedcl_path = Path(files["msedcl_electricity_bill_q4_2026"])
    parsed_msedcl = parser.parse_evidence_pdf(msedcl_path.read_bytes(), msedcl_path.name)
    ev_msedcl, b_msedcl = _store_evidence(
        session, storage, inst.id, steel_run.id, msedcl_path, "UTILITY_BILL", "application/pdf",
        parsed_msedcl.extracted_fields,
    )
    sgs_path = Path(files["sgs_coal_ncv_lab_cert_q4_2026"])
    parsed_sgs = parser.parse_evidence_pdf(sgs_path.read_bytes(), sgs_path.name)
    ev_sgs, b_sgs = _store_evidence(
        session, storage, inst.id, steel_run.id, sgs_path, "NCV_LAB_CERT", "application/pdf",
        parsed_sgs.extracted_fields,
    )
    wb_path = Path(files["weighbridge_scrap_log_q4_2026"])
    parsed_wb = parser.parse_evidence_pdf(wb_path.read_bytes(), wb_path.name)
    ev_wb, b_wb = _store_evidence(
        session, storage, inst.id, steel_run.id, wb_path, "WEIGHBRIDGE_LOG", "application/pdf",
        parsed_wb.extracted_fields,
    )
    pig_path = Path(files["tier2_pig_iron_see_xlsx"])
    parsed_pig = parser.parse_supplier_see_sheet(pig_path.read_bytes(), pig_path.name)
    ev_pig, b_pig = _store_evidence(
        session, storage, inst.id, steel_run.id, pig_path, "SUPPLIER_SEE_SHEET",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        {"supplier": parsed_pig.supplier_name, "un_locode": parsed_pig.supplier_un_locode},
    )

    # Sum parsed rows from the REAL messy Excel file
    net_out = Decimal("0")
    scrap = Decimal("0")
    loss = Decimal("0")
    metal_in = Decimal("0")
    coal_certified = Decimal("0")
    coal_uncertified = Decimal("0")
    fo_litres = Decimal("0")
    grid_kwh = Decimal("0")
    limestone = Decimal("0")
    graphite = Decimal("0")

    for row in steel_parsed.rows:
        cv = row.canonical_values
        net_out += normalize_mass_to_tonnes(cv["net_output_tonnes"][0], cv["net_output_tonnes"][1])
        scrap += normalize_mass_to_tonnes(cv["saleable_scrap_tonnes"][0], cv["saleable_scrap_tonnes"][1])
        loss += normalize_mass_to_tonnes(cv["process_loss_tonnes"][0], cv["process_loss_tonnes"][1])
        metal_in += normalize_mass_to_tonnes(cv["metallic_input_tonnes"][0], cv["metallic_input_tonnes"][1])
        c_val = normalize_mass_to_tonnes(cv["indian_steam_coal"][0], cv["indian_steam_coal"][1])
        if row.raw_fields.get("NCV Cert Ref"):
            coal_certified += c_val
        else:
            coal_uncertified += c_val
        fo_litres += cv["furnace_oil"][0]
        grid_kwh += cv["grid_electricity"][0]
        limestone += normalize_mass_to_tonnes(cv["limestone_flux"][0], cv["limestone_flux"][1])
        graphite += normalize_mass_to_tonnes(cv["graphite_electrodes"][0], cv["graphite_electrodes"][1])

    # Build normalized SI activity inputs with strict Decimal math
    tested_ncv = Decimal(str(parsed_sgs.extracted_fields.get("tested_ncv_gj_per_tonne", "19.20")))
    coal_ef = ef_map["INDIAN_STEAM_COAL"]
    fo_ef = ef_map["FURNACE_OIL"]
    ls_ef = ef_map["LIMESTONE_FLUX"]
    gr_ef = ef_map["GRAPHITE_ELECTRODES"]
    grid_ef = ef_map["IN_CEA_GRID_EF"]

    gj_coal_cert, tco2_coal_cert = fuel_to_gj_and_tco2(
        coal_certified, tested_ncv, coal_ef.ef_tco2_per_gj, coal_ef.oxidation_factor
    )
    gj_coal_uncert, tco2_coal_uncert = fuel_to_gj_and_tco2(
        coal_uncertified, coal_ef.default_ncv_gj_per_tonne, coal_ef.ef_tco2_per_gj, coal_ef.oxidation_factor
    )
    fo_tonnes = normalize_volume_to_tonnes(fo_litres, "L", density_t_per_1000l=fo_ef.density_t_per_1000l)
    gj_fo, tco2_fo = fuel_to_gj_and_tco2(
        fo_tonnes, fo_ef.default_ncv_gj_per_tonne, fo_ef.ef_tco2_per_gj, fo_ef.oxidation_factor
    )
    tco2_ls = process_material_to_tco2(limestone, ls_ef.process_ef_tco2_per_tonne)
    tco2_gr = process_material_to_tco2(graphite, gr_ef.process_ef_tco2_per_tonne)
    grid_mwh = normalize_electricity_to_mwh(grid_kwh, "kWh")
    tco2_grid = electricity_to_tco2(grid_mwh, grid_ef.ef_tco2_per_mwh, is_ppa_qualified=False)

    steel_activities = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Cons. (Batches 1-3)", raw_value=str(coal_certified), raw_unit="MT",
            normalized_quantity=coal_certified, normalized_unit="t",
            ncv_gj_per_tonne=tested_ncv, energy_gj=gj_coal_cert,
            emission_factor=coal_ef.ef_tco2_per_gj, oxidation_factor=coal_ef.oxidation_factor,
            computed_tco2=tco2_coal_cert,
            evidence_doc_id=ev_steel_log.id, evidence_sha256=ev_steel_log.sha256_hash,
            ncv_cert_doc_id=ev_sgs.id, ncv_cert_sha256=ev_sgs.sha256_hash,
            lineage_note="SGS Cert SGS-2026-Q4-001 (Tested NCV 19.20 GJ/t)",
        ),
        NormalizedActivityRecord(
            input_category="FUEL", material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Cons. (Batch 4 — Missing NCV Cert)", raw_value=str(coal_uncertified), raw_unit="MT",
            normalized_quantity=coal_uncertified, normalized_unit="t",
            ncv_gj_per_tonne=coal_ef.default_ncv_gj_per_tonne, energy_gj=gj_coal_uncert,
            emission_factor=coal_ef.ef_tco2_per_gj, oxidation_factor=coal_ef.oxidation_factor,
            computed_tco2=tco2_coal_uncert,
            evidence_doc_id=ev_steel_log.id, evidence_sha256=ev_steel_log.sha256_hash,
            ncv_cert_doc_id=None, ncv_cert_sha256=None,
            lineage_note="IPCC default NCV used; missing lab cert triggers FLAG_MISSING_NCV_LAB_CERT",
        ),
        NormalizedActivityRecord(
            input_category="FUEL", material_code="FURNACE_OIL",
            raw_header="Furnace Oil Ltrs", raw_value=str(fo_litres), raw_unit="Ltrs",
            normalized_quantity=fo_tonnes, normalized_unit="t",
            ncv_gj_per_tonne=fo_ef.default_ncv_gj_per_tonne, energy_gj=gj_fo,
            emission_factor=fo_ef.ef_tco2_per_gj, oxidation_factor=fo_ef.oxidation_factor,
            computed_tco2=tco2_fo,
            evidence_doc_id=ev_steel_log.id, evidence_sha256=ev_steel_log.sha256_hash,
            lineage_note="Converted via 0.950 t/1000L density",
        ),
        NormalizedActivityRecord(
            input_category="PROCESS_MATERIAL", material_code="LIMESTONE_FLUX",
            raw_header="Limestone Flux", raw_value=str(limestone), raw_unit="MT",
            normalized_quantity=limestone, normalized_unit="t",
            emission_factor=ls_ef.process_ef_tco2_per_tonne, oxidation_factor=Decimal("1.0000"),
            computed_tco2=tco2_ls,
            evidence_doc_id=ev_wb.id, evidence_sha256=ev_wb.sha256_hash,
            lineage_note="CaCO3 calcination EF 0.418 tCO2/t",
        ),
        NormalizedActivityRecord(
            input_category="PROCESS_MATERIAL", material_code="GRAPHITE_ELECTRODES",
            raw_header="Graphite Electrodes", raw_value=str(graphite), raw_unit="MT",
            normalized_quantity=graphite, normalized_unit="t",
            emission_factor=gr_ef.process_ef_tco2_per_tonne, oxidation_factor=Decimal("1.0000"),
            computed_tco2=tco2_gr,
            evidence_doc_id=ev_steel_log.id, evidence_sha256=ev_steel_log.sha256_hash,
            lineage_note="EAF electrode carbon stoichiometry",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="GRID_ELECTRICITY",
            raw_header="Grid Power KWH", raw_value=str(grid_kwh), raw_unit="kWh",
            normalized_quantity=grid_mwh, normalized_unit="MWh",
            emission_factor=grid_ef.ef_tco2_per_mwh, oxidation_factor=Decimal("1.0000"),
            computed_tco2=tco2_grid, is_ppa_qualified=False,
            evidence_doc_id=ev_msedcl.id, evidence_sha256=ev_msedcl.sha256_hash,
            lineage_note="MSEDCL meter MSEDCL-HT-PNQ-44029 (Indirect excluded under Annex II)",
        ),
    ]

    # Tier-2 precursors: Kalinga Pig Iron (VERIFIED_ACTUAL) + Raipur Sponge Iron (REMINDED / missing actuals!)
    pig_spec = PrecursorInputSpec(
        precursor_cn_code="72011000",
        precursor_name="Non-alloy Pig Iron",
        supplier_name=parsed_pig.supplier_name,
        supplier_un_locode=parsed_pig.supplier_un_locode,
        supplier_email="esg@kalingapigiron.example.in",
        supplier_whatsapp="+919437011220",
        stock_type="CURRENT_PERIOD",
        quantity_tonnes=Decimal("350.00"),
        actual_direct_see=parsed_pig.actual_direct_see,
        actual_indirect_see=parsed_pig.actual_indirect_see,
        chase_status="VERIFIED_ACTUAL",
        evidence_doc_id=ev_pig.id,
        evidence_sha256=ev_pig.sha256_hash,
    )
    dri_spec = PrecursorInputSpec(
        precursor_cn_code="72031000",
        precursor_name="Direct Reduced Iron (DRI / Sponge Iron)",
        supplier_name="Raipur Sponge Iron Pvt. Ltd.",
        supplier_un_locode="INRPR",
        supplier_email="exports@raipursponge.example.in",
        supplier_whatsapp="+919826100991",
        stock_type="CURRENT_PERIOD",
        quantity_tonnes=Decimal("450.00"),
        actual_direct_see=None,
        actual_indirect_see=None,
        chase_status="REMINDED",
        evidence_doc_id=None,
        evidence_sha256=None,
    )

    ev_pig_res = evaluate_precursor_item(
        pig_spec, reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=pig_iron_reg.base_default_direct_see,
        base_default_indirect_see=pig_iron_reg.base_default_indirect_see,
        default_markup_pct=steel_reg.default_markup_pct, ets_price_eur=ets_q4.price_eur_per_tco2,
    )
    ev_dri_res = evaluate_precursor_item(
        dri_spec, reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=dri_reg.base_default_direct_see,
        base_default_indirect_see=dri_reg.base_default_indirect_see,
        default_markup_pct=steel_reg.default_markup_pct, ets_price_eur=ets_q4.price_eur_per_tco2,
    )
    steel_rollup = PrecursorRollupSummary(
        items=[ev_pig_res, ev_dri_res],
        total_precursor_direct_tco2=ev_pig_res.emissions_direct_tco2 + ev_dri_res.emissions_direct_tco2,
        total_precursor_indirect_tco2=ev_pig_res.emissions_indirect_tco2 + ev_dri_res.emissions_indirect_tco2,
        total_fallback_penalty_eur=ev_pig_res.fallback_penalty_eur + ev_dri_res.fallback_penalty_eur,
    )

    steel_physics = compute_cbam_physics(
        cn_code="72081000", production_route="DRI-EAF", reporting_year=2026,
        indirect_in_scope=False, net_output_tonnes=net_out, saleable_scrap_tonnes=scrap,
        process_loss_tonnes=loss, metallic_input_tonnes=metal_in,
        activities=steel_activities, precursor_rollup=steel_rollup,
        thermodynamic_min_see=steel_reg.thermodynamic_min_see,
        thermodynamic_max_see=steel_reg.thermodynamic_max_see,
    )
    steel_finance = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=False,
        actual_direct_see=steel_physics.actual_direct_see,
        actual_indirect_see=steel_physics.actual_indirect_see,
        base_default_direct_see=steel_reg.base_default_direct_see,
        base_default_indirect_see=steel_reg.base_default_indirect_see,
        default_markup_pct=steel_reg.default_markup_pct,
        cbam_benchmark_sefa=steel_reg.cbam_benchmark_sefa,
        cbam_factor=steel_reg.cbam_factor,
        ets_price_eur=ets_q4.price_eur_per_tco2,
        net_export_tonnes=net_out,
        missing_precursor_penalty_eur=steel_rollup.total_fallback_penalty_eur,
    )
    steel_anomalies = detect_anomalies(
        physics=steel_physics,
        activities=steel_activities,
        precursors=steel_rollup.items,
        prior_quarter_direct_see=Decimal("2.4200"),  # Triggers realistic QoQ >15% swing warning too
    )

    # Execute LangGraph Supervisor trace
    steel_graph_out = supervisor_graph.invoke(
        {
            "run_id": steel_run.id,
            "run_code": steel_run.run_code,
            "itc_hs_code": "72081010",
            "cn_code": "72081000",
            "reporting_year": 2026,
            "reporting_period": "2026-Q4",
            "production_route": "DRI-EAF",
            "normalized_activities": [a.model_dump(mode="json") for a in steel_activities],
            "precursor_items": [
                {
                    "precursor_cn_code": "72011000", "supplier_name": pig_spec.supplier_name,
                    "chase_status": "VERIFIED_ACTUAL", "used_default_fallback": False,
                    "fallback_penalty_eur": "0.00",
                },
                {
                    "precursor_cn_code": "72031000", "supplier_name": dri_spec.supplier_name,
                    "chase_status": "REMINDED", "used_default_fallback": True,
                    "fallback_penalty_eur": str(ev_dri_res.fallback_penalty_eur),
                },
            ],
            "physics_result": steel_physics.model_dump(mode="json"),
            "finance_result": steel_finance.model_dump(mode="json"),
            "anomalies": [a.__dict__ for a in steel_anomalies],
            "has_blockers": any(a.severity == "BLOCKER" for a in steel_anomalies),
            "hitl_required": True,
            "status": "AUDIT_REVIEW",
            "agent_trace": [],
            "errors": [],
        }
    )

    # Persist Steel run values
    steel_run.total_net_output_tonnes = steel_physics.net_output_tonnes
    steel_run.saleable_scrap_tonnes = steel_physics.saleable_scrap_tonnes
    steel_run.process_loss_tonnes = steel_physics.process_loss_tonnes
    steel_run.metallic_input_tonnes = steel_physics.metallic_input_tonnes
    steel_run.direct_emissions_tco2 = steel_physics.direct_emissions_tco2
    steel_run.indirect_emissions_tco2 = steel_physics.indirect_emissions_tco2
    steel_run.precursor_emissions_tco2 = steel_physics.precursor_emissions_tco2
    steel_run.actual_direct_see = steel_physics.actual_direct_see
    steel_run.actual_indirect_see = steel_physics.actual_indirect_see
    steel_run.actual_total_see = steel_physics.actual_total_see
    steel_run.default_total_see = steel_finance.base_default_in_scope_see
    steel_run.marked_up_default_see = steel_finance.marked_up_default_see
    steel_run.sefa_deduction = steel_finance.sefa_deduction
    steel_run.chargeable_actual_see = steel_finance.chargeable_actual_see
    steel_run.chargeable_default_see = steel_finance.chargeable_default_see
    steel_run.ets_price_eur = steel_finance.ets_price_eur
    steel_run.actual_liability_eur = steel_finance.actual_liability_eur
    steel_run.default_liability_eur = steel_finance.default_liability_eur
    steel_run.savings_eur = steel_finance.savings_eur
    steel_run.missing_precursor_penalty_eur = steel_finance.missing_precursor_penalty_eur
    steel_run.mass_balance_error_pct = steel_physics.mass_balance_error_pct
    steel_run.graph_state_json = {"agent_trace": steel_graph_out.get("agent_trace", [])}

    for act in steel_activities:
        session.add(ActivityInput(run_id=steel_run.id, **act.model_dump()))

    pig_row = PrecursorBOMItem(
        run_id=steel_run.id,
        precursor_cn_code=pig_spec.precursor_cn_code,
        precursor_name=pig_spec.precursor_name,
        supplier_name=pig_spec.supplier_name,
        supplier_un_locode=pig_spec.supplier_un_locode,
        supplier_email=pig_spec.supplier_email,
        supplier_whatsapp=pig_spec.supplier_whatsapp,
        stock_type=pig_spec.stock_type,
        quantity_tonnes=pig_spec.quantity_tonnes,
        actual_direct_see=pig_spec.actual_direct_see,
        actual_indirect_see=pig_spec.actual_indirect_see,
        applied_see=ev_pig_res.applied_see,
        used_default_fallback=ev_pig_res.used_default_fallback,
        fallback_penalty_eur=ev_pig_res.fallback_penalty_eur,
        chase_status="VERIFIED_ACTUAL",
        reminder_count=0,
        evidence_doc_id=ev_pig.id,
        evidence_sha256=ev_pig.sha256_hash,
    )
    dri_row = PrecursorBOMItem(
        run_id=steel_run.id,
        precursor_cn_code=dri_spec.precursor_cn_code,
        precursor_name=dri_spec.precursor_name,
        supplier_name=dri_spec.supplier_name,
        supplier_un_locode=dri_spec.supplier_un_locode,
        supplier_email=dri_spec.supplier_email,
        supplier_whatsapp=dri_spec.supplier_whatsapp,
        stock_type=dri_spec.stock_type,
        quantity_tonnes=dri_spec.quantity_tonnes,
        actual_direct_see=None,
        actual_indirect_see=None,
        applied_see=ev_dri_res.applied_see,
        used_default_fallback=True,
        fallback_penalty_eur=ev_dri_res.fallback_penalty_eur,
        chase_status="REMINDED",
        reminder_count=2,
        last_chased_at=datetime.now(timezone.utc),
    )
    session.add_all([pig_row, dri_row])
    session.flush()

    session.add(
        CommunicationLog(
            run_id=steel_run.id,
            precursor_item_id=dri_row.id,
            channel="WHATSAPP",
            direction="OUTBOUND",
            recipient=dri_row.supplier_whatsapp,
            template_name="cbam_tier2_precursor_request_v1",
            message_body=f"Reminder #2 sent to Raipur Sponge Iron Pvt. Ltd. for CN 72031000 Q4 2026 actual SEE (fallback penalty €{ev_dri_res.fallback_penalty_eur}).",
            provider_message_id="wamid.seed.dri002",
            status="DELIVERED",
        )
    )

    for af in steel_anomalies:
        session.add(
            AnomalyFlag(
                run_id=steel_run.id,
                code=af.code,
                severity=af.severity,
                title=af.title,
                description=af.description,
                regulatory_citation=af.regulatory_citation,
                affected_entity_id=af.affected_entity_id,
                status="OPEN",
            )
        )

    for sb in shipping_bills:
        if sb.eu_cn_code != "72081000":
            continue
        buyer = buyers_by_eori[sb.buyer_eori]
        alloc = allocate_buyer_liability(
            buyer_quantity_tonnes=sb.quantity_tonnes,
            cumulative_annual_tonnes=sb.quantity_tonnes,
            in_scope_actual_see=steel_physics.in_scope_actual_see,
            chargeable_actual_see=steel_finance.chargeable_actual_see,
            chargeable_default_see=steel_finance.chargeable_default_see,
            ets_price_eur=ets_q4.price_eur_per_tco2,
            cn_code=sb.eu_cn_code,
            destination_country=buyer.country_code,
        )
        session.add(
            BuyerShipment(
                run_id=steel_run.id, buyer_id=buyer.id,
                shipping_bill_no=sb.shipping_bill_no, shipment_date=sb.shipment_date,
                itc_hs_code=sb.itc_hs_code, cn_code=sb.eu_cn_code,
                quantity_tonnes=sb.quantity_tonnes,
                cumulative_annual_tonnes=alloc.cumulative_annual_tonnes,
                de_minimis_exempt=alloc.de_minimis_exempt,
                allocated_actual_tco2=alloc.allocated_actual_tco2,
                allocated_chargeable_tco2=alloc.allocated_chargeable_tco2,
                allocated_actual_eur=alloc.allocated_actual_eur,
                allocated_default_eur=alloc.allocated_default_eur,
                allocated_savings_eur=alloc.allocated_savings_eur,
            )
        )
    session.commit()

    exports_dir = Path(settings.exports_dir)
    steel_evidence_bundle = [
        EvidenceBundleItem(ev_steel_log.filename, ev_steel_log.doc_type, ev_steel_log.sha256_hash, b_steel_log, ["COAL", "FURNACE_OIL", "GRAPHITE"]),
        EvidenceBundleItem(ev_msedcl.filename, ev_msedcl.doc_type, ev_msedcl.sha256_hash, b_msedcl, ["GRID_ELECTRICITY"]),
        EvidenceBundleItem(ev_sgs.filename, ev_sgs.doc_type, ev_sgs.sha256_hash, b_sgs, ["INDIAN_STEAM_COAL (Batches 1-3)"]),
        EvidenceBundleItem(ev_wb.filename, ev_wb.doc_type, ev_wb.sha256_hash, b_wb, ["LIMESTONE_FLUX", "MASS_BALANCE"]),
        EvidenceBundleItem(ev_pig.filename, ev_pig.doc_type, ev_pig.sha256_hash, b_pig, ["PRECURSOR CN 72011000 — Kalinga Pig Iron"]),
    ]
    steel_packets = _persist_buyer_packets(session, storage, steel_run, inst, steel_reg, steel_evidence_bundle, exports_dir)

    # ── RUN 2: ALUMINUM EXTRUSIONS (CN 76042100, SECONDARY_RECYCLED, 120t) ──────
    alu_xlsx = Path(files["aluminum_production_xlsx"])
    alu_parsed = parser.parse_production_log(alu_xlsx.read_bytes(), alu_xlsx.name)
    alu_reg = _get_reg_row(session, "76042100", 2026, "SECONDARY_RECYCLED")

    alu_run = ComplianceRun(
        run_code="RUN-2026Q4-ALUM-7604",
        installation_id=inst.id,
        reporting_year=2026,
        reporting_period="2026-Q4",
        cn_code="76042100",
        itc_hs_code="76042190",
        production_route="SECONDARY_RECYCLED",
        status="APPROVED",
        verifier_signoff_by="Ananya Kulkarni (Accredited Reviewer)",
        verifier_signoff_at=datetime.now(timezone.utc),
        verifier_notes="Captive solar direct-line PPA verified; Alpine MicroParts flagged DE_MINIMIS_EXEMPT (<50t).",
    )
    session.add(alu_run)
    session.flush()

    ev_alu_log, b_alu_log = _store_evidence(
        session, storage, inst.id, alu_run.id, alu_xlsx, "PRODUCTION_LOG",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        {"header_map": alu_parsed.header_map},
    )
    ppa_path = Path(files["captive_solar_ppa_contract"])
    parsed_ppa = parser.parse_evidence_pdf(ppa_path.read_bytes(), ppa_path.name)
    ev_ppa, b_ppa = _store_evidence(
        session, storage, inst.id, alu_run.id, ppa_path, "PPA_CONTRACT", "application/pdf",
        parsed_ppa.extracted_fields,
    )

    alu_out = Decimal("0")
    alu_ng = Decimal("0")
    alu_solar_mwh = Decimal("0")
    alu_grid_kwh = Decimal("0")
    alu_scrap = Decimal("0")
    alu_loss = Decimal("0")
    alu_metal_in = Decimal("0")
    for row in alu_parsed.rows:
        cv = row.canonical_values
        alu_out += cv["net_output_tonnes"][0]
        alu_ng += cv["natural_gas"][0]
        alu_solar_mwh += cv["captive_solar_ppa"][0]
        alu_grid_kwh += cv["grid_electricity"][0]
        alu_scrap += cv["saleable_scrap_tonnes"][0]
        alu_loss += cv["process_loss_tonnes"][0]
        alu_metal_in += cv["metallic_input_tonnes"][0]

    ng_ef = ef_map["NATURAL_GAS"]
    ppa_ef = ef_map["CAPTIVE_SOLAR_PPA"]
    gj_ng, tco2_ng = fuel_to_gj_and_tco2(
        alu_ng, ng_ef.default_ncv_gj_per_tonne, ng_ef.ef_tco2_per_gj, ng_ef.oxidation_factor
    )
    alu_grid_mwh = normalize_electricity_to_mwh(alu_grid_kwh, "kWh")
    tco2_solar = electricity_to_tco2(alu_solar_mwh, ppa_ef.ef_tco2_per_mwh, is_ppa_qualified=True)
    tco2_alu_grid = electricity_to_tco2(alu_grid_mwh, grid_ef.ef_tco2_per_mwh, is_ppa_qualified=False)

    alu_activities = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="NATURAL_GAS",
            raw_header="Natural Gas (MT)", raw_value=str(alu_ng), raw_unit="MT",
            normalized_quantity=alu_ng, normalized_unit="t",
            ncv_gj_per_tonne=ng_ef.default_ncv_gj_per_tonne, energy_gj=gj_ng,
            emission_factor=ng_ef.ef_tco2_per_gj, oxidation_factor=ng_ef.oxidation_factor,
            computed_tco2=tco2_ng,
            evidence_doc_id=ev_alu_log.id, evidence_sha256=ev_alu_log.sha256_hash,
            lineage_note="Secondary aluminum remelting furnace natural gas",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="CAPTIVE_SOLAR_PPA",
            raw_header="Solar PPA MWh", raw_value=str(alu_solar_mwh), raw_unit="MWh",
            normalized_quantity=alu_solar_mwh, normalized_unit="MWh",
            emission_factor=Decimal("0.0000"), oxidation_factor=Decimal("1.0000"),
            computed_tco2=tco2_solar, is_ppa_qualified=True,
            evidence_doc_id=ev_ppa.id, evidence_sha256=ev_ppa.sha256_hash,
            lineage_note="Direct-line captive solar PPA (PPA-DECCAN-SOLAR-2025-09)",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="GRID_ELECTRICITY",
            raw_header="Grid Power KWH", raw_value=str(alu_grid_kwh), raw_unit="kWh",
            normalized_quantity=alu_grid_mwh, normalized_unit="MWh",
            emission_factor=grid_ef.ef_tco2_per_mwh, oxidation_factor=Decimal("1.0000"),
            computed_tco2=tco2_alu_grid, is_ppa_qualified=False,
            evidence_doc_id=ev_alu_log.id, evidence_sha256=ev_alu_log.sha256_hash,
            lineage_note="Auxiliary plant lighting/load (Annex II indirect excluded)",
        ),
    ]

    alu_physics = compute_cbam_physics(
        cn_code="76042100", production_route="SECONDARY_RECYCLED", reporting_year=2026,
        indirect_in_scope=False, net_output_tonnes=alu_out, saleable_scrap_tonnes=alu_scrap,
        process_loss_tonnes=alu_loss, metallic_input_tonnes=alu_metal_in,
        activities=alu_activities, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=alu_reg.thermodynamic_min_see,
        thermodynamic_max_see=alu_reg.thermodynamic_max_see,
    )
    alu_finance = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=False,
        actual_direct_see=alu_physics.actual_direct_see,
        actual_indirect_see=alu_physics.actual_indirect_see,
        base_default_direct_see=alu_reg.base_default_direct_see,
        base_default_indirect_see=alu_reg.base_default_indirect_see,
        default_markup_pct=alu_reg.default_markup_pct,
        cbam_benchmark_sefa=alu_reg.cbam_benchmark_sefa,
        cbam_factor=alu_reg.cbam_factor,
        ets_price_eur=ets_q4.price_eur_per_tco2,
        net_export_tonnes=alu_out,
    )
    alu_anomalies = detect_anomalies(
        physics=alu_physics,
        activities=alu_activities,
        precursors=[],
        has_de_minimis_buyers=True,
        de_minimis_buyer_names=["Alpine MicroParts GmbH (AT1122334455, 32t)"],
    )

    alu_run.total_net_output_tonnes = alu_physics.net_output_tonnes
    alu_run.saleable_scrap_tonnes = alu_physics.saleable_scrap_tonnes
    alu_run.process_loss_tonnes = alu_physics.process_loss_tonnes
    alu_run.metallic_input_tonnes = alu_physics.metallic_input_tonnes
    alu_run.direct_emissions_tco2 = alu_physics.direct_emissions_tco2
    alu_run.indirect_emissions_tco2 = alu_physics.indirect_emissions_tco2
    alu_run.precursor_emissions_tco2 = Decimal("0")
    alu_run.actual_direct_see = alu_physics.actual_direct_see
    alu_run.actual_indirect_see = alu_physics.actual_indirect_see
    alu_run.actual_total_see = alu_physics.actual_total_see
    alu_run.default_total_see = alu_finance.base_default_in_scope_see
    alu_run.marked_up_default_see = alu_finance.marked_up_default_see
    alu_run.sefa_deduction = alu_finance.sefa_deduction
    alu_run.chargeable_actual_see = alu_finance.chargeable_actual_see
    alu_run.chargeable_default_see = alu_finance.chargeable_default_see
    alu_run.ets_price_eur = alu_finance.ets_price_eur
    alu_run.actual_liability_eur = alu_finance.actual_liability_eur
    alu_run.default_liability_eur = alu_finance.default_liability_eur
    alu_run.savings_eur = alu_finance.savings_eur
    alu_run.missing_precursor_penalty_eur = Decimal("0.00")
    alu_run.mass_balance_error_pct = alu_physics.mass_balance_error_pct
    alu_run.graph_state_json = {
        "agent_trace": [
            "supervisor: dispatching Sub-Graph 1 (Ingestion & SI Normalization)",
            "ingestion.cn_scope: ITC-HS 76042190 -> CN 76042100 (covered=True, indirect_in_scope=False)",
            "ingestion.normalize_hash: verified 3 SI activity streams (0 missing hashes)",
            "supervisor: dispatching Sub-Graph 2 (Precursor BOM & Chase)",
            "precursor.detect: 0 purchased Tier-2 precursors (closed-loop post-consumer scrap)",
            "supervisor: dispatching Sub-Graph 3 (Physics/Finance/Audit/Export)",
            f"audit.physics_finance: SEE={alu_physics.actual_direct_see} tCO2/t, savings=€{alu_finance.savings_eur}, status=APPROVED",
        ]
    }

    for act in alu_activities:
        session.add(ActivityInput(run_id=alu_run.id, **act.model_dump()))
    for af in alu_anomalies:
        session.add(
            AnomalyFlag(
                run_id=alu_run.id, code=af.code, severity=af.severity,
                title=af.title, description=af.description,
                regulatory_citation=af.regulatory_citation, status="OPEN",
            )
        )

    for sb in shipping_bills:
        if sb.eu_cn_code != "76042100":
            continue
        buyer = buyers_by_eori[sb.buyer_eori]
        alloc = allocate_buyer_liability(
            buyer_quantity_tonnes=sb.quantity_tonnes,
            cumulative_annual_tonnes=sb.quantity_tonnes,
            in_scope_actual_see=alu_physics.in_scope_actual_see,
            chargeable_actual_see=alu_finance.chargeable_actual_see,
            chargeable_default_see=alu_finance.chargeable_default_see,
            ets_price_eur=ets_q4.price_eur_per_tco2,
            cn_code=sb.eu_cn_code,
            destination_country=buyer.country_code,
        )
        session.add(
            BuyerShipment(
                run_id=alu_run.id, buyer_id=buyer.id,
                shipping_bill_no=sb.shipping_bill_no, shipment_date=sb.shipment_date,
                itc_hs_code=sb.itc_hs_code, cn_code=sb.eu_cn_code,
                quantity_tonnes=sb.quantity_tonnes,
                cumulative_annual_tonnes=alloc.cumulative_annual_tonnes,
                de_minimis_exempt=alloc.de_minimis_exempt,
                allocated_actual_tco2=alloc.allocated_actual_tco2,
                allocated_chargeable_tco2=alloc.allocated_chargeable_tco2,
                allocated_actual_eur=alloc.allocated_actual_eur,
                allocated_default_eur=alloc.allocated_default_eur,
                allocated_savings_eur=alloc.allocated_savings_eur,
            )
        )
    session.commit()

    alu_evidence_bundle = [
        EvidenceBundleItem(ev_alu_log.filename, ev_alu_log.doc_type, ev_alu_log.sha256_hash, b_alu_log, ["NATURAL_GAS", "GRID_ELECTRICITY"]),
        EvidenceBundleItem(ev_ppa.filename, ev_ppa.doc_type, ev_ppa.sha256_hash, b_ppa, ["CAPTIVE_SOLAR_PPA"]),
    ]
    alu_packets = _persist_buyer_packets(session, storage, alu_run, inst, alu_reg, alu_evidence_bundle, exports_dir)

    return {
        "status": "SEEDED",
        "regulatory": reg_summary,
        "synthetic_files": len(files),
        "steel_run": {
            "run_code": steel_run.run_code,
            "actual_direct_see": str(steel_run.actual_direct_see),
            "savings_eur": str(steel_run.savings_eur),
            "missing_precursor_penalty_eur": str(steel_run.missing_precursor_penalty_eur),
            "packets": len(steel_packets),
        },
        "aluminum_run": {
            "run_code": alu_run.run_code,
            "actual_direct_see": str(alu_run.actual_direct_see),
            "savings_eur": str(alu_run.savings_eur),
            "packets": len(alu_packets),
        },
    }


def main() -> None:
    init_db_sync()
    with SyncSessionLocal() as session:
        result = seed_all_demo_data(session)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
