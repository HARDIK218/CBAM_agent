from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.engines.cbam_finance import (
    allocate_buyer_liability,
    compute_cbam_finance,
    get_statutory_default_markup_pct,
    is_exempt_from_de_minimis_rule,
    validate_cbam_destination_country,
)
from backend.app.engines.uk_cbam import compute_uk_cbam_liability, normalize_uk_sector
from backend.app.main import app


def test_fertilizer_1pct_default_markup_across_2026_2028():
    for yr, wrong_markup in [(2026, "0.10"), (2027, "0.20"), (2028, "0.30")]:
        assert get_statutory_default_markup_pct("31021010", yr, Decimal(wrong_markup)) == Decimal("0.0100")
        fin = compute_cbam_finance(
            reporting_year=yr,
            indirect_in_scope=True,
            actual_direct_see=Decimal("1.70"),
            actual_indirect_see=Decimal("0.18"),
            base_default_direct_see=Decimal("1.95"),
            base_default_indirect_see=Decimal("0.21"),
            default_markup_pct=Decimal(wrong_markup),
            cbam_benchmark_sefa=Decimal("1.52"),
            cbam_factor=Decimal("0.975"),
            ets_price_eur=Decimal("75.00"),
            net_export_tonnes=Decimal("100"),
            cn_code="31021010",
        )
        assert fin.default_markup_pct == Decimal("0.0100")
        assert fin.marked_up_default_see == Decimal("2.181600")  # (1.95 + 0.21) * 1.01

    # Non-fertilizer keeps 10%/20%/30%
    assert get_statutory_default_markup_pct("72081000", 2028, Decimal("0.30")) == Decimal("0.3000")
    assert get_statutory_default_markup_pct("28041000", 2027, Decimal("0.20")) == Decimal("0.2000")


def test_hydrogen_and_electricity_excluded_from_50t_de_minimis():
    assert is_exempt_from_de_minimis_rule("28041000") is True
    assert is_exempt_from_de_minimis_rule("27160000") is True
    assert is_exempt_from_de_minimis_rule("72081000") is False

    h2 = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("0.5000"),
        cumulative_annual_tonnes=Decimal("0.5000"),
        in_scope_actual_see=Decimal("9.000000"),
        chargeable_actual_see=Decimal("2.331000"),
        chargeable_default_see=Decimal("4.000000"),
        ets_price_eur=Decimal("75.00"),
        cn_code="28041000",
    )
    assert h2.de_minimis_exempt is False
    assert h2.allocated_actual_eur > Decimal("0.00")
    assert "2025/2083" in (h2.de_minimis_exclusion_reason or "")

    elec = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("10.0000"),
        cumulative_annual_tonnes=Decimal("10.0000"),
        in_scope_actual_see=Decimal("0.716000"),
        chargeable_actual_see=Decimal("0.500000"),
        chargeable_default_see=Decimal("0.800000"),
        ets_price_eur=Decimal("75.00"),
        cn_code="27160000",
    )
    assert elec.de_minimis_exempt is False


def test_eea_countries_no_and_is_accepted():
    assert validate_cbam_destination_country("DE") == "DE"
    assert validate_cbam_destination_country("NO") == "NO"
    assert validate_cbam_destination_country("is") == "IS"
    with pytest.raises(ValueError):
        validate_cbam_destination_country("US")

    no_alloc = allocate_buyer_liability(
        buyer_quantity_tonnes=Decimal("100"),
        cumulative_annual_tonnes=Decimal("100"),
        in_scope_actual_see=Decimal("2.50"),
        chargeable_actual_see=Decimal("1.31"),
        chargeable_default_see=Decimal("3.50"),
        ets_price_eur=Decimal("75.00"),
        cn_code="72081000",
        destination_country="NO",
    )
    assert no_alloc.de_minimis_exempt is False


def test_carbon_price_deduction_blocked_on_default_basis():
    fin_def = compute_cbam_finance(
        reporting_year=2026,
        indirect_in_scope=False,
        actual_direct_see=Decimal("2.50"),
        actual_indirect_see=Decimal("0.0"),
        base_default_direct_see=Decimal("4.28"),
        base_default_indirect_see=Decimal("0.0"),
        default_markup_pct=Decimal("0.10"),
        cbam_benchmark_sefa=Decimal("1.22"),
        cbam_factor=Decimal("0.975"),
        ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("100"),
        carbon_price_paid_india_eur=Decimal("2500.00"),
        declaration_basis="DEFAULT",
    )
    assert fin_def.carbon_price_deduction_blocked is True
    assert fin_def.carbon_price_paid_india_eur == Decimal("0.00")
    assert "2026/2498" in (fin_def.carbon_price_block_reason or "")


def test_actual_vs_default_sefa_split():
    fin = compute_cbam_finance(
        reporting_year=2026,
        indirect_in_scope=False,
        actual_direct_see=Decimal("2.500000"),
        actual_indirect_see=Decimal("0.000000"),
        base_default_direct_see=Decimal("4.280000"),
        base_default_indirect_see=Decimal("0.000000"),
        default_markup_pct=Decimal("0.10"),
        cbam_benchmark_sefa=Decimal("1.220000"),
        cbam_benchmark_sefa_actual=Decimal("1.220000"),
        cbam_benchmark_sefa_default=Decimal("1.180000"),
        cbam_factor=Decimal("0.975"),
        ets_price_eur=Decimal("75.00"),
        net_export_tonnes=Decimal("1000"),
    )
    assert fin.sefa_deduction_actual == Decimal("1.189500")
    assert fin.sefa_deduction_default == Decimal("1.150500")
    assert fin.chargeable_actual_see == Decimal("1.310500")
    assert fin.chargeable_default_see == Decimal("3.557500")  # 4.7080 - 1.1505


def test_seed_metadata_lists_all_required_eu_citations():
    seed = json.loads(Path("data/seed/cbam_regulatory_2026_india.json").read_text(encoding="utf-8"))
    citations = set(seed["metadata"]["citations"])
    expected = {
        "Reg (EU) 2023/956",
        "Reg (EU) 2025/2083",
        "IR (EU) 2025/2546",
        "IR (EU) 2025/2547",
        "IR (EU) 2025/2620",
        "IR (EU) 2025/2621",
        "IR (EU) 2026/1740",
        "IR (EU) 2026/2498",
    }
    assert expected.issubset(citations)


def test_uk_cbam_direct_only_threshold_and_electricity_exclusion():
    with pytest.raises(ValueError):
        normalize_uk_sector("ELECTRICITY")
    with pytest.raises(ValueError):
        normalize_uk_sector("IRON_STEEL", cn_code="27160000")

    # Above £50,000 threshold
    steel_uk = compute_uk_cbam_liability(
        period_key="2027-Q1",
        sector="IRON_STEEL",
        cn_code="72081000",
        net_export_tonnes=Decimal("1000"),
        actual_direct_see=Decimal("2.500000"),
        actual_indirect_see=Decimal("0.450000"),
        default_direct_see=Decimal("4.280000"),
        uk_ets_ref_gbp_per_tco2=Decimal("52.00"),
        free_allowance_adj_pct=Decimal("0.70"),
        effective_tax_rate_gbp_per_tco2=Decimal("15.60"),
        eu_actual_liability_eur=Decimal("98287.50"),
        eur_to_gbp_rate=Decimal("0.8400"),
        carbon_price_paid_gbp=Decimal("1000.00"),
    )
    assert steel_uk.indirect_in_scope is False
    assert steel_uk.uk_threshold_exempt is False
    assert steel_uk.gross_uk_liability_gbp == Decimal("39000.00")  # 2500 * 15.60
    assert steel_uk.net_uk_liability_gbp == Decimal("38000.00")  # minus £1,000 relief

    # Below £50,000 threshold (50t * £750 = £37,500)
    small_uk = compute_uk_cbam_liability(
        period_key="2027-Q1",
        sector="ALUMINUM",
        cn_code="76042100",
        net_export_tonnes=Decimal("50"),
        actual_direct_see=Decimal("0.400000"),
        actual_indirect_see=Decimal("0.200000"),
        default_direct_see=Decimal("2.680000"),
        uk_ets_ref_gbp_per_tco2=Decimal("52.00"),
        free_allowance_adj_pct=Decimal("0.72"),
        effective_tax_rate_gbp_per_tco2=Decimal("14.56"),
        eu_actual_liability_eur=Decimal("0.00"),
    )
    assert small_uk.sector == "ALUMINIUM"
    assert small_uk.uk_threshold_exempt is True
    assert small_uk.net_uk_liability_gbp == Decimal("0.00")


def test_uk_cbam_api_endpoint_and_regulatory_tables():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        res = client.get(f"/api/runs/{steel_run['id']}/uk-cbam?period_key=2027-Q1")
        assert res.status_code == 200
        body = res.json()
        assert body["sector"] == "IRON_STEEL"
        assert body["indirect_in_scope"] is False
        assert Decimal(body["net_uk_liability_gbp"]) > Decimal("0")
        assert len(body["shipment_comparisons"]) >= 2

        tables = client.get("/api/regulatory/tables").json()
        assert len(tables["uk_cbam_rates"]) >= 15
