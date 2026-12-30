from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.app.adapters.whatsapp import MockWhatsAppProvider
from backend.app.db.schemas import NormalizedActivityRecord, PhysicsCalculationResult, PrecursorInputSpec
from backend.app.engines.anomaly_detector import detect_anomalies
from backend.app.engines.cbam_physics import evaluate_precursor_item
from backend.app.scheduler.tasks import is_ist_business_hours

IST = ZoneInfo("Asia/Kolkata")


def _base_phys(direct_see: str = "2.90", errors: list[str] | None = None) -> PhysicsCalculationResult:
    return PhysicsCalculationResult(
        cn_code="72081000", production_route="DRI-EAF", reporting_year=2026,
        indirect_in_scope=False, net_output_tonnes=Decimal("1000"),
        saleable_scrap_tonnes=Decimal("80"), process_loss_tonnes=Decimal("35"),
        metallic_input_tonnes=Decimal("1120"), mass_balance_error_pct=Decimal("-0.45"),
        mass_balance_valid=True, thermodynamic_bound_valid=True,
        direct_emissions_tco2=Decimal("2900"), indirect_emissions_tco2=Decimal("400"),
        precursor_emissions_tco2=Decimal("2700"), actual_direct_see=Decimal(direct_see),
        actual_indirect_see=Decimal("0.40"), actual_total_see=Decimal("3.30"),
        in_scope_actual_see=Decimal(direct_see), errors=errors or [],
    )


def test_anomaly_detector_flags_missing_ncv_precursor_ppa_and_qoq():
    phys = _base_phys("2.90")
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Batch 4", raw_value="12", raw_unit="MT",
            normalized_quantity=Decimal("12"), normalized_unit="t",
            emission_factor=Decimal("0.0961"), computed_tco2=Decimal("21.3"),
            evidence_sha256="hasdoc", ncv_cert_sha256=None,
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="CAPTIVE_SOLAR_PPA",
            raw_header="Solar", raw_value="50", raw_unit="MWh",
            normalized_quantity=Decimal("50"), normalized_unit="MWh",
            emission_factor=Decimal("0"), computed_tco2=Decimal("0"),
            is_ppa_qualified=True, evidence_sha256=None,
        ),
    ]
    missing_dri = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72031000", precursor_name="DRI",
            supplier_name="Raipur Sponge Iron Pvt. Ltd.",
            supplier_email="x@y.in", supplier_whatsapp="+9199",
            quantity_tonnes=Decimal("450"), chase_status="REMINDED",
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("4.20"), base_default_indirect_see=Decimal("0.19"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75"),
    )
    assert missing_dri.fallback_penalty_eur == Decimal("14175.00")

    flags = detect_anomalies(
        physics=phys, activities=acts, precursors=[missing_dri],
        prior_quarter_direct_see=Decimal("2.20"),
    )
    codes = {f.code for f in flags}
    assert "FLAG_MISSING_NCV_LAB_CERT" in codes
    assert "FLAG_MISSING_PRECURSOR_ACTUALS" in codes
    assert "FLAG_INVALID_PPA" in codes
    assert "FLAG_QOQ_SWING" in codes
    assert "INFO_ANNEX_II_INDIRECT_EXCLUDED" in codes
    ppa_flag = next(f for f in flags if f.code == "FLAG_INVALID_PPA")
    assert "0.716" in ppa_flag.description


def test_qoq_swing_not_triggered_within_15_pct():
    flags = detect_anomalies(
        physics=_base_phys("2.65"),
        activities=[],
        precursors=[],
        prior_quarter_direct_see=Decimal("2.40"),  # ~10.4% swing
    )
    assert "FLAG_QOQ_SWING" not in {f.code for f in flags}


def test_high_volume_coal_over_100t_missing_ncv_cert():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="INDIAN_STEAM_COAL",
            raw_header="Bulk Coal Lot", raw_value="150", raw_unit="MT",
            normalized_quantity=Decimal("150"), normalized_unit="t",
            emission_factor=Decimal("0.0961"), computed_tco2=Decimal("266.9"),
            evidence_sha256="coalhash", ncv_cert_sha256=None,
        )
    ]
    flags = detect_anomalies(physics=_base_phys(), activities=acts, precursors=[])
    ncv_flag = next(f for f in flags if f.code == "FLAG_MISSING_NCV_LAB_CERT")
    assert ">100t" in ncv_flag.title
    assert "exceeds 100 t" in ncv_flag.description


def test_missing_unlocode_or_gps_triggers_warning():
    flags_missing_gps = detect_anomalies(
        physics=_base_phys(), activities=[], precursors=[],
        installation_un_locode="INPNQ", installation_latitude=None, installation_longitude="73.86",
    )
    assert "FLAG_MISSING_UNLOCODE_OR_GPS" in {f.code for f in flags_missing_gps}

    flags_missing_un = detect_anomalies(
        physics=_base_phys(), activities=[], precursors=[],
        installation_un_locode="", installation_latitude="18.76", installation_longitude="73.86",
    )
    assert "FLAG_MISSING_UNLOCODE_OR_GPS" in {f.code for f in flags_missing_un}

    flags_ok = detect_anomalies(
        physics=_base_phys(), activities=[], precursors=[],
        installation_un_locode="INPNQ", installation_latitude="18.76", installation_longitude="73.86",
    )
    assert "FLAG_MISSING_UNLOCODE_OR_GPS" not in {f.code for f in flags_ok}


def test_calc_error_produces_blocker_anomaly():
    flags = detect_anomalies(
        physics=_base_phys(errors=["CALC_ERROR: Division by zero in attribution matrix."]),
        activities=[], precursors=[],
    )
    ce = next(f for f in flags if f.code == "CALC_ERROR")
    assert ce.severity == "BLOCKER"


def test_whatsapp_24h_session_vs_template_switching():
    wa = MockWhatsAppProvider()
    r_none = wa.send_precursor_chase(
        to_phone="+919826100991", supplier_name="Raipur Sponge",
        precursor_cn_code="72031000", reporting_period="2026-Q4",
        message_body="Please send SEE", last_inbound_at=None,
    )
    assert r_none.mode == "TEMPLATE"
    assert r_none.template_name == "cbam_tier2_precursor_request_v1"

    r_open = wa.send_precursor_chase(
        to_phone="+919826100991", supplier_name="Raipur Sponge",
        precursor_cn_code="72031000", reporting_period="2026-Q4",
        message_body="Thanks!", last_inbound_at=datetime.now(timezone.utc) - timedelta(hours=4),
    )
    assert r_open.mode == "SESSION"
    assert r_open.template_name is None

    r_expired = wa.send_precursor_chase(
        to_phone="+919826100991", supplier_name="Raipur Sponge",
        precursor_cn_code="72031000", reporting_period="2026-Q4",
        message_body="Reminder", last_inbound_at=datetime.now(timezone.utc) - timedelta(hours=25),
    )
    assert r_expired.mode == "TEMPLATE"
    assert r_expired.template_name == "cbam_tier2_precursor_request_v1"


def test_ist_business_hours_mon_sat_0930_to_1930():
    # Monday 09:30 IST -> OPEN
    assert is_ist_business_hours(datetime(2026, 12, 21, 9, 30, tzinfo=IST).astimezone(timezone.utc)) is True
    # Monday 09:29 IST -> QUIET HOURS
    assert is_ist_business_hours(datetime(2026, 12, 21, 9, 29, tzinfo=IST).astimezone(timezone.utc)) is False
    # Saturday 18:45 IST -> OPEN
    assert is_ist_business_hours(datetime(2026, 12, 26, 18, 45, tzinfo=IST).astimezone(timezone.utc)) is True
    # Saturday 19:30 IST -> QUIET HOURS
    assert is_ist_business_hours(datetime(2026, 12, 26, 19, 30, tzinfo=IST).astimezone(timezone.utc)) is False
    # Sunday 12:00 IST -> QUIET HOURS
    assert is_ist_business_hours(datetime(2026, 12, 27, 12, 0, tzinfo=IST).astimezone(timezone.utc)) is False
