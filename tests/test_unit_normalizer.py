from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from backend.app.engines.unit_normalizer import (
    electricity_to_tco2,
    fuel_to_gj_and_tco2,
    map_itchs_to_eu_cn,
    normalize_electricity_to_mwh,
    normalize_mass_to_tonnes,
    normalize_volume_to_tonnes,
    parse_indian_date,
    parse_indian_decimal,
    resolve_header_3tier,
)


def test_3tier_header_resolution():
    field, tier, unit = resolve_header_3tier("Qty MT")
    assert field == "net_output_tonnes"
    assert tier == "TIER_1_EXACT"
    assert unit == "t"

    field, tier, unit = resolve_header_3tier("Net Wt (Kgs)")
    assert field == "net_output_tonnes"
    assert unit == "kg"

    field, tier, unit = resolve_header_3tier("Coal Cons.")
    assert field == "indian_steam_coal"

    field, tier, unit = resolve_header_3tier("Furnace Oil Ltrs")
    assert field == "furnace_oil"
    assert unit == "L"

    field, tier, unit = resolve_header_3tier("Grid Power KWH")
    assert field == "grid_electricity"
    assert unit == "kWh"

    # Tier-3 fallback on unseen messy Indian shop-floor wording
    field, tier, unit = resolve_header_3tier("Kiln Thermal Steam Coal Burn (MT)")
    assert field == "indian_steam_coal"
    assert tier in {"TIER_2_FUZZY", "TIER_3_UNIT_TOKEN"}


def test_indian_lakh_number_and_date_parsing():
    assert parse_indian_decimal("1,25,000.50") == Decimal("125000.50")
    assert parse_indian_decimal("2,50,000.00") == Decimal("250000.00")
    assert parse_indian_decimal("₹ 12,34,567.89") == Decimal("1234567.89")
    assert parse_indian_decimal("-") == Decimal("0")

    assert parse_indian_date("15/10/2026") == date(2026, 10, 15)
    assert parse_indian_date("31-12-2026") == date(2026, 12, 31)
    assert parse_indian_date("2026-11-05") == date(2026, 11, 5)


def test_si_conversions_exact_decimal():
    assert normalize_mass_to_tonnes(Decimal("250000"), "kg") == Decimal("250.000000")
    assert normalize_mass_to_tonnes(Decimal("12.5"), "qtl") == Decimal("1.250000")
    assert normalize_electricity_to_mwh(Decimal("620000"), "kWh") == Decimal("620.000000")
    assert normalize_electricity_to_mwh(Decimal("360"), "GJ") == Decimal("100.000000")

    fo_t = normalize_volume_to_tonnes(
        Decimal("10000"), "Ltrs", density_t_per_1000l=Decimal("0.9500")
    )
    assert fo_t == Decimal("9.500000")

    gj, tco2 = fuel_to_gj_and_tco2(
        quantity_tonnes=Decimal("10"),
        ncv_gj_per_tonne=Decimal("19.20"),
        ef_tco2_per_gj=Decimal("0.0961"),
        oxidation_factor=Decimal("0.98"),
    )
    assert isinstance(gj, Decimal) and isinstance(tco2, Decimal)
    assert gj == Decimal("192.000000")
    assert tco2 == Decimal("18.082176")

    assert electricity_to_tco2(Decimal("100"), Decimal("0.716"), is_ppa_qualified=True) == Decimal("0.000000")
    assert electricity_to_tco2(Decimal("100"), Decimal("0.716"), is_ppa_qualified=False) == Decimal("71.600000")


def test_itchs_to_eu_cn_mapping():
    cn, covered = map_itchs_to_eu_cn("72081010")
    assert cn == "72081000" and covered is True

    cn2, covered2 = map_itchs_to_eu_cn("76042190")
    assert cn2 == "76042100" and covered2 is True

    with pytest.raises(ValueError):
        map_itchs_to_eu_cn("7208")
