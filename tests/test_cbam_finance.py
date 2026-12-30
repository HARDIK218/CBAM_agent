from __future__ import annotations

from decimal import Decimal

from backend.app.db.schemas import PrecursorInputSpec
from backend.app.engines.cbam_finance import allocate_buyer_liability, compute_cbam_finance
from backend.app.engines.cbam_physics import evaluate_precursor_item


def test_sefa_and_markup_2026():
    f26 = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=False,
        actual_direct_see=Decimal("2.500000"), actual_indirect_see=Decimal("0.500000"),
        base_default_direct_see=Decimal("4.280000"), base_default_indirect_see=Decimal("0.520000"),
        default_markup_pct=Decimal("0.10"), cbam_benchmark_sefa=Decimal("1.220000"),
        cbam_factor=Decimal("0.975"), ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("1000"),
    )
    assert f26.sefa_deduction == Decimal("1.189500")
    assert f26.marked_up_default_see == Decimal("4.708000")
    assert f26.chargeable_actual_see == Decimal("1.310500")
    assert f26.actual_liability_eur == Decimal("98287.50")
    assert f26.default_liability_eur == Decimal("263887.50")
    assert f26.savings_eur == Decimal("165600.00")


def test_sefa_and_markup_2027():
    f27 = compute_cbam_finance(
        reporting_year=2027, indirect_in_scope=False,
        actual_direct_see=Decimal("2.500000"), actual_indirect_see=Decimal("0.500000"),
        base_default_direct_see=Decimal("4.280000"), base_default_indirect_see=Decimal("0.520000"),
        default_markup_pct=Decimal("0.20"), cbam_benchmark_sefa=Decimal("1.220000"),
        cbam_factor=Decimal("0.950"), ets_price_eur=Decimal("78.40"),
        net_export_tonnes=Decimal("1000"),
    )
    assert f27.sefa_deduction == Decimal("1.159000")
    assert f27.marked_up_default_see == Decimal("5.136000")
    assert f27.chargeable_actual_see == Decimal("1.341000")
    assert f27.chargeable_default_see == Decimal("3.977000")
    assert f27.savings_eur == Decimal("206662.40")


def test_sefa_and_markup_2028():
    f28 = compute_cbam_finance(
        reporting_year=2028, indirect_in_scope=False,
        actual_direct_see=Decimal("2.500000"), actual_indirect_see=Decimal("0.500000"),
        base_default_direct_see=Decimal("4.280000"), base_default_indirect_see=Decimal("0.520000"),
        default_markup_pct=Decimal("0.30"), cbam_benchmark_sefa=Decimal("1.220000"),
        cbam_factor=Decimal("0.900"), ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("1000"),
    )
    assert f28.sefa_deduction == Decimal("1.098000")
    assert f28.marked_up_default_see == Decimal("5.564000")
    assert f28.chargeable_actual_see == Decimal("1.402000")
    assert f28.chargeable_default_see == Decimal("4.466000")
    assert f28.savings_eur == Decimal("229800.00")


def test_chargeable_see_floored_at_zero_when_below_sefa():
    fin = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=False,
        actual_direct_see=Decimal("0.200000"), actual_indirect_see=Decimal("0"),
        base_default_direct_see=Decimal("2.680000"), base_default_indirect_see=Decimal("0"),
        default_markup_pct=Decimal("0.10"), cbam_benchmark_sefa=Decimal("0.310000"),
        cbam_factor=Decimal("0.975"), ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("100"),
    )
    assert fin.chargeable_actual_see == Decimal("0.000000")
    assert fin.actual_liability_eur == Decimal("0.00")


def test_per_precursor_default_penalty_isolation():
    pig = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72011000", precursor_name="Pig Iron",
            supplier_name="Kalinga", supplier_email="a@b.in", supplier_whatsapp="+91",
            quantity_tonnes=Decimal("350"), actual_direct_see=Decimal("1.92"),
            chase_status="VERIFIED_ACTUAL", evidence_sha256="sha_pig",
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("2.53"), base_default_indirect_see=Decimal("0.14"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75.00"),
    )
    dri = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72031000", precursor_name="DRI",
            supplier_name="Raipur", supplier_email="c@d.in", supplier_whatsapp="+91",
            quantity_tonnes=Decimal("450"), chase_status="REMINDED",
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("4.20"), base_default_indirect_see=Decimal("0.19"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75.00"),
    )
    # Only the missing supplier incurs penalty!
    assert pig.fallback_penalty_eur == Decimal("0.00")
    assert dri.fallback_penalty_eur == Decimal("14175.00")


def test_third_country_carbon_price_deduction_and_floor():
    fin = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=False,
        actual_direct_see=Decimal("2.500000"), actual_indirect_see=Decimal("0"),
        base_default_direct_see=Decimal("4.280000"), base_default_indirect_see=Decimal("0"),
        default_markup_pct=Decimal("0.10"), cbam_benchmark_sefa=Decimal("1.220000"),
        cbam_factor=Decimal("0.975"), ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("1000"),
        carbon_price_paid_india_eur=Decimal("18287.50"),
    )
    assert fin.actual_liability_eur == Decimal("80000.00")
    assert fin.savings_eur == Decimal("183887.50")

    floored = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=False,
        actual_direct_see=Decimal("2.500000"), actual_indirect_see=Decimal("0"),
        base_default_direct_see=Decimal("4.280000"), base_default_indirect_see=Decimal("0"),
        default_markup_pct=Decimal("0.10"), cbam_benchmark_sefa=Decimal("1.220000"),
        cbam_factor=Decimal("0.975"), ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("1000"),
        carbon_price_paid_india_eur=Decimal("999999.00"),
    )
    assert floored.actual_liability_eur == Decimal("0.00")


def test_cement_finance_includes_indirect_in_default_and_actual():
    fin = compute_cbam_finance(
        reporting_year=2026, indirect_in_scope=True,
        actual_direct_see=Decimal("0.65"), actual_indirect_see=Decimal("0.08"),
        base_default_direct_see=Decimal("0.78"), base_default_indirect_see=Decimal("0.085"),
        default_markup_pct=Decimal("0.10"), cbam_benchmark_sefa=Decimal("0.693"),
        cbam_factor=Decimal("0.975"), ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("500"),
    )
    assert fin.actual_in_scope_see == Decimal("0.730000")
    assert fin.base_default_in_scope_see == Decimal("0.865000")
    assert fin.marked_up_default_see == Decimal("0.951500")


def test_50_tonne_de_minimis_boundary():
    # Austria 32t -> exempt
    at_32 = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("32"), cumulative_annual_tonnes=Decimal("32"),
        in_scope_actual_see=Decimal("0.413064"), chargeable_actual_see=Decimal("0.110814"),
        chargeable_default_see=Decimal("2.645750"), ets_price_eur=Decimal("75.00"),
    )
    assert at_32.de_minimis_exempt is True
    assert at_32.allocated_actual_eur == Decimal("0.00")

    # Exactly 50t -> exempt ("does not exceed 50 tonnes")
    exact_50 = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("50"), cumulative_annual_tonnes=Decimal("50"),
        in_scope_actual_see=Decimal("0.413064"), chargeable_actual_see=Decimal("0.110814"),
        chargeable_default_see=Decimal("2.645750"), ets_price_eur=Decimal("75.00"),
    )
    assert exact_50.de_minimis_exempt is True

    # 50.01t -> liable
    over_50 = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("50.01"), cumulative_annual_tonnes=Decimal("50.01"),
        in_scope_actual_see=Decimal("0.413064"), chargeable_actual_see=Decimal("0.110814"),
        chargeable_default_see=Decimal("2.645750"), ets_price_eur=Decimal("75.00"),
    )
    assert over_50.de_minimis_exempt is False

    # Germany 650t -> liable
    de_650 = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("650"), cumulative_annual_tonnes=Decimal("650"),
        in_scope_actual_see=Decimal("2.905109"), chargeable_actual_see=Decimal("1.715609"),
        chargeable_default_see=Decimal("3.518500"), ets_price_eur=Decimal("75.00"),
    )
    assert de_650.de_minimis_exempt is False
    assert de_650.allocated_savings_eur > Decimal("80000.00")
