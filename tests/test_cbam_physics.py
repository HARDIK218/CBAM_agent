from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from backend.app.adapters.parser_base import DeterministicLocalParser
from backend.app.db.schemas import NormalizedActivityRecord, PrecursorInputSpec
from backend.app.engines.cbam_physics import (
    PrecursorRollupSummary,
    compute_cbam_physics,
    evaluate_precursor_item,
)
from scripts.generate_synthetic_factory_data import generate_bad_mass_balance_xlsx


def test_steel_physics_annex_ii_excludes_indirect():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Cons.", raw_value="40", raw_unit="MT",
            normalized_quantity=Decimal("40"), normalized_unit="t",
            ncv_gj_per_tonne=Decimal("19.2"), energy_gj=Decimal("768"),
            emission_factor=Decimal("0.0961"), oxidation_factor=Decimal("0.98"),
            computed_tco2=Decimal("72.328704"), evidence_sha256="abc123",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="GRID_ELECTRICITY",
            raw_header="Grid Power KWH", raw_value="500000", raw_unit="kWh",
            normalized_quantity=Decimal("500"), normalized_unit="MWh",
            emission_factor=Decimal("0.716"), oxidation_factor=Decimal("1"),
            computed_tco2=Decimal("358.000000"), evidence_sha256="def456",
        ),
    ]
    precursor_res = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72011000", precursor_name="Pig Iron",
            supplier_name="Kalinga", supplier_email="a@b.in", supplier_whatsapp="+9199",
            quantity_tonnes=Decimal("500"), actual_direct_see=Decimal("1.92"),
            chase_status="VERIFIED_ACTUAL", evidence_sha256="pigsha",
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("2.53"), base_default_indirect_see=Decimal("0.14"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75.00"),
    )
    rollup = PrecursorRollupSummary(
        items=[precursor_res],
        total_precursor_direct_tco2=precursor_res.emissions_direct_tco2,
        total_precursor_indirect_tco2=precursor_res.emissions_indirect_tco2,
    )
    phys = compute_cbam_physics(
        cn_code="72081000", production_route="DRI-EAF", reporting_year=2026,
        indirect_in_scope=False,
        net_output_tonnes=Decimal("1000"), saleable_scrap_tonnes=Decimal("60"),
        process_loss_tonnes=Decimal("40"), metallic_input_tonnes=Decimal("1100"),
        activities=acts, precursor_rollup=rollup,
        thermodynamic_min_see=Decimal("0.85"), thermodynamic_max_see=Decimal("5.80"),
    )
    assert phys.mass_balance_valid is True
    assert phys.thermodynamic_bound_valid is True
    assert phys.in_scope_actual_see == phys.actual_direct_see
    assert phys.actual_indirect_see == Decimal("0.358000")
    assert phys.actual_direct_see == Decimal("1.032329")


def test_aluminum_annex_ii_excludes_indirect():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="NATURAL_GAS",
            raw_header="NG", raw_value="10", raw_unit="MT",
            normalized_quantity=Decimal("10"), normalized_unit="t",
            emission_factor=Decimal("0.0561"), computed_tco2=Decimal("26.79"),
            evidence_sha256="nghash",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="GRID_ELECTRICITY",
            raw_header="Grid", raw_value="100", raw_unit="MWh",
            normalized_quantity=Decimal("100"), normalized_unit="MWh",
            emission_factor=Decimal("0.716"), computed_tco2=Decimal("71.60"),
            evidence_sha256="gridhash",
        ),
    ]
    phys = compute_cbam_physics(
        cn_code="76042100", production_route="SECONDARY_RECYCLED", reporting_year=2026,
        indirect_in_scope=False,
        net_output_tonnes=Decimal("100"), saleable_scrap_tonnes=Decimal("3"),
        process_loss_tonnes=Decimal("2"), metallic_input_tonnes=Decimal("105"),
        activities=acts, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.08"), thermodynamic_max_see=Decimal("2.50"),
    )
    assert phys.indirect_in_scope is False
    assert phys.in_scope_actual_see == Decimal("0.267900")
    assert phys.actual_indirect_see == Decimal("0.716000")


def test_cement_and_fertilizer_include_indirect_scope():
    acts = [
        NormalizedActivityRecord(
            input_category="PROCESS_MATERIAL", material_code="LIMESTONE_FLUX",
            raw_header="Clinker", raw_value="100", raw_unit="MT",
            normalized_quantity=Decimal("100"), normalized_unit="t",
            emission_factor=Decimal("0.55"), computed_tco2=Decimal("55"),
            evidence_sha256="x",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="GRID_ELECTRICITY",
            raw_header="Grid", raw_value="10000", raw_unit="kWh",
            normalized_quantity=Decimal("10"), normalized_unit="MWh",
            emission_factor=Decimal("0.716"), computed_tco2=Decimal("7.16"),
            evidence_sha256="y",
        ),
    ]
    phys = compute_cbam_physics(
        cn_code="25232900", production_route="DRY_KILN", reporting_year=2026,
        indirect_in_scope=True,
        net_output_tonnes=Decimal("100"), saleable_scrap_tonnes=Decimal("0"),
        process_loss_tonnes=Decimal("0"), metallic_input_tonnes=Decimal("100"),
        activities=acts, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.40"), thermodynamic_max_see=Decimal("1.30"),
    )
    assert phys.in_scope_actual_see == phys.actual_total_see
    assert phys.in_scope_actual_see == Decimal("0.621600")


def test_unverified_ppa_forces_cea_0716_fallback_in_physics():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="NATURAL_GAS",
            raw_header="NG", raw_value="10", raw_unit="MT",
            normalized_quantity=Decimal("10"), normalized_unit="t",
            emission_factor=Decimal("0.0561"), computed_tco2=Decimal("26.79"),
            evidence_sha256="nghash",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="CAPTIVE_SOLAR_PPA",
            raw_header="Solar PPA", raw_value="100", raw_unit="MWh",
            normalized_quantity=Decimal("100"), normalized_unit="MWh",
            emission_factor=Decimal("0.000"), computed_tco2=Decimal("0.000"),
            is_ppa_qualified=True, evidence_sha256=None,  # Missing PPA_CONTRACT hash!
        ),
    ]
    phys = compute_cbam_physics(
        cn_code="25232900", production_route="DRY_KILN", reporting_year=2026,
        indirect_in_scope=True,
        net_output_tonnes=Decimal("50"), saleable_scrap_tonnes=Decimal("0"),
        process_loss_tonnes=Decimal("0"), metallic_input_tonnes=Decimal("50"),
        activities=acts, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.40"), thermodynamic_max_see=Decimal("1.30"),
    )
    # 100 MWh * 0.716 CEA Grid EF = 71.60 tCO2 forced even though activity claimed 0.000!
    assert phys.indirect_emissions_tco2 == Decimal("71.600000")
    assert phys.actual_indirect_see == Decimal("1.432000")


def test_verified_ppa_with_evidence_keeps_zero_emissions():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="NATURAL_GAS",
            raw_header="NG", raw_value="10", raw_unit="MT",
            normalized_quantity=Decimal("10"), normalized_unit="t",
            emission_factor=Decimal("0.0561"), computed_tco2=Decimal("26.79"),
            evidence_sha256="nghash",
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY", material_code="CAPTIVE_SOLAR_PPA",
            raw_header="Solar PPA", raw_value="100", raw_unit="MWh",
            normalized_quantity=Decimal("100"), normalized_unit="MWh",
            emission_factor=Decimal("0.000"), computed_tco2=Decimal("0.000"),
            is_ppa_qualified=True, evidence_sha256="ppa_sha256_verified",
        ),
    ]
    phys = compute_cbam_physics(
        cn_code="76042100", production_route="SECONDARY_RECYCLED", reporting_year=2026,
        indirect_in_scope=False,
        net_output_tonnes=Decimal("100"), saleable_scrap_tonnes=Decimal("0"),
        process_loss_tonnes=Decimal("0"), metallic_input_tonnes=Decimal("100"),
        activities=acts, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.08"), thermodynamic_max_see=Decimal("2.50"),
    )
    assert phys.indirect_emissions_tco2 == Decimal("0.000000")


def test_2026_pre_existing_stock_self_proxy_vs_purchased_default():
    self_prod = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72011000", precursor_name="Pig Iron",
            supplier_name="Self Plant", supplier_email="a@b.in", supplier_whatsapp="+91",
            stock_type="PRE_2026_SELF_PRODUCED", quantity_tonnes=Decimal("100"),
            actual_direct_see=Decimal("2.10"), chase_status="PENDING",
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("2.53"), base_default_indirect_see=Decimal("0.14"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75"),
    )
    assert self_prod.used_default_fallback is False
    assert self_prod.default_reason == "SELF_PROXY_2026"
    assert self_prod.applied_see == Decimal("2.100000")

    purchased_forced_default = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72031000", precursor_name="DRI",
            supplier_name="Old Yard", supplier_email="a@b.in", supplier_whatsapp="+91",
            stock_type="PRE_2026_PURCHASED", quantity_tonnes=Decimal("100"),
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("4.20"), base_default_indirect_see=Decimal("0.19"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75"),
        pre_2026_transition_verified=False,
    )
    assert purchased_forced_default.used_default_fallback is True
    assert purchased_forced_default.applied_see == Decimal("4.620000")
    assert purchased_forced_default.fallback_penalty_eur == Decimal("3150.00")

    purchased_exempt = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72031000", precursor_name="DRI",
            supplier_name="Old Yard", supplier_email="a@b.in", supplier_whatsapp="+91",
            stock_type="PRE_2026_PURCHASED", quantity_tonnes=Decimal("100"),
        ),
        reporting_year=2026, indirect_in_scope=False,
        base_default_direct_see=Decimal("4.20"), base_default_indirect_see=Decimal("0.19"),
        default_markup_pct=Decimal("0.10"), ets_price_eur=Decimal("75"),
        pre_2026_transition_verified=True,
    )
    assert purchased_exempt.applied_see == Decimal("4.200000")
    assert purchased_exempt.fallback_penalty_eur == Decimal("0.00")


def test_2027_pre_existing_stock_loses_2026_transition_rule():
    res_2027 = evaluate_precursor_item(
        PrecursorInputSpec(
            precursor_cn_code="72011000", precursor_name="Pig Iron",
            supplier_name="Self Plant", supplier_email="a@b.in", supplier_whatsapp="+91",
            stock_type="PRE_2026_SELF_PRODUCED", quantity_tonnes=Decimal("100"),
            actual_direct_see=Decimal("2.10"), chase_status="PENDING",
        ),
        reporting_year=2027, indirect_in_scope=False,
        base_default_direct_see=Decimal("2.53"), base_default_indirect_see=Decimal("0.14"),
        default_markup_pct=Decimal("0.20"), ets_price_eur=Decimal("75"),
    )
    assert res_2027.used_default_fallback is True
    assert res_2027.applied_see == Decimal("3.036000")


def test_thermodynamic_bound_violation_below_min():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="NATURAL_GAS",
            raw_header="NG", raw_value="1", raw_unit="MT",
            normalized_quantity=Decimal("1"), normalized_unit="t",
            emission_factor=Decimal("0.0561"), computed_tco2=Decimal("2.0"),
            evidence_sha256="x",
        )
    ]
    phys = compute_cbam_physics(
        cn_code="72081000", production_route="DRI-EAF", reporting_year=2026,
        indirect_in_scope=False,
        net_output_tonnes=Decimal("100"), saleable_scrap_tonnes=Decimal("0"),
        process_loss_tonnes=Decimal("0"), metallic_input_tonnes=Decimal("100"),
        activities=acts, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.85"), thermodynamic_max_see=Decimal("5.80"),
    )
    assert phys.thermodynamic_bound_valid is False
    assert any("ERR_THERMODYNAMIC_BOUND" in e for e in phys.errors)


def test_zero_metallic_input_fails_mass_balance():
    phys = compute_cbam_physics(
        cn_code="72081000", production_route="DRI-EAF", reporting_year=2026,
        indirect_in_scope=False,
        net_output_tonnes=Decimal("100"), saleable_scrap_tonnes=Decimal("0"),
        process_loss_tonnes=Decimal("0"), metallic_input_tonnes=Decimal("0"),
        activities=[], precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.85"), thermodynamic_max_see=Decimal("5.80"),
    )
    assert phys.mass_balance_valid is False
    assert any("ERR_MASS_BALANCE_VIOLATION" in e for e in phys.errors)


def test_broken_mass_balance_fixture_triggers_physics_errors(tmp_path: Path):
    bad_path = generate_bad_mass_balance_xlsx(tmp_path)
    parser = DeterministicLocalParser()
    parsed = parser.parse_production_log(bad_path.read_bytes(), bad_path.name)
    row = parsed.rows[0].canonical_values
    out_t = row["net_output_tonnes"][0]
    metal_in = row["metallic_input_tonnes"][0]
    coal_t = row["indian_steam_coal"][0]
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL", material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Cons.", raw_value=str(coal_t), raw_unit="MT",
            normalized_quantity=coal_t, normalized_unit="t",
            emission_factor=Decimal("0.0961"),
            computed_tco2=coal_t * Decimal("18.9") * Decimal("0.0961") * Decimal("0.98"),
            evidence_sha256="bad",
        )
    ]
    phys = compute_cbam_physics(
        cn_code="72081000", production_route="DRI-EAF", reporting_year=2026,
        indirect_in_scope=False,
        net_output_tonnes=out_t, saleable_scrap_tonnes=row["saleable_scrap_tonnes"][0],
        process_loss_tonnes=row["process_loss_tonnes"][0], metallic_input_tonnes=metal_in,
        activities=acts, precursor_rollup=PrecursorRollupSummary(),
        thermodynamic_min_see=Decimal("0.85"), thermodynamic_max_see=Decimal("5.80"),
    )
    assert phys.mass_balance_valid is False
    assert phys.thermodynamic_bound_valid is False
    assert any("ERR_MASS_BALANCE_VIOLATION" in e for e in phys.errors)
    assert any("ERR_THERMODYNAMIC_BOUND" in e for e in phys.errors)
