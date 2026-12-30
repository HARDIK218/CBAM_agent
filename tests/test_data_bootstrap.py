from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import (
    Base,
    CBAMRegulatoryTable,
    EUETSPrice,
    EmissionFactorTable,
    RegulatoryChunk,
)
from scripts.bootstrap_regulatory_data import bootstrap_all
from scripts.generate_synthetic_factory_data import generate_all_synthetic_files


def _make_memory_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_bootstrap_regulatory_data_idempotent_and_complete():
    session = _make_memory_session()
    first = bootstrap_all(session)
    second = bootstrap_all(session)

    # Idempotency check
    assert first["regulatory_rows"] == second["regulatory_rows"]
    rows = list(session.execute(select(CBAMRegulatoryTable)).scalars().all())
    assert len(rows) == first["regulatory_rows"]

    # Verify required CN codes & 2026-2028 phase-in parameters
    cns = {r.cn_code for r in rows}
    for required_cn in (
        "72011000", "72031000", "72071100", "72081000", "72131000",
        "73181500", "76011000", "76042100", "76061200", "25232900", "31021010",
    ):
        assert required_cn in cns

    # Annex II indirect scope check
    steel = session.execute(
        select(CBAMRegulatoryTable).where(
            CBAMRegulatoryTable.cn_code == "72081000",
            CBAMRegulatoryTable.reporting_year == 2026,
            CBAMRegulatoryTable.production_route == "DRI-EAF",
        )
    ).scalar_one()
    assert steel.indirect_in_scope is False
    assert str(steel.base_default_direct_see) == "4.280000"
    assert str(steel.cbam_factor) == "0.9750"
    assert str(steel.default_markup_pct) == "0.1000"

    # Cement & Fertilizer indirect_in_scope == True
    cement = session.execute(
        select(CBAMRegulatoryTable).where(
            CBAMRegulatoryTable.cn_code == "25232900",
            CBAMRegulatoryTable.reporting_year == 2027,
        )
    ).scalar_one()
    assert cement.indirect_in_scope is True
    assert str(cement.cbam_factor) == "0.9500"
    assert str(cement.default_markup_pct) == "0.2000"

    fert_2028 = session.execute(
        select(CBAMRegulatoryTable).where(
            CBAMRegulatoryTable.cn_code == "31021010",
            CBAMRegulatoryTable.reporting_year == 2028,
        )
    ).scalar_one()
    assert fert_2028.indirect_in_scope is True
    assert str(fert_2028.cbam_factor) == "0.9000"
    # Statutory correction per IR (EU) 2025/2621 & 2026/1740: Fertilizers carry 1% default mark-up
    assert str(fert_2028.default_markup_pct) == "0.0100"
    assert str(fert_2028.cbam_benchmark_sefa_actual) == "1.520000"
    assert str(fert_2028.cbam_benchmark_sefa_default) == "1.480000"
    assert first["uk_cbam_rates"] >= 15

    # EU ETS price Q4 2026
    ets = session.execute(
        select(EUETSPrice).where(EUETSPrice.period_key == "2026-Q4")
    ).scalar_one()
    assert str(ets.price_eur_per_tco2) == "75.0000"

    # CEA Grid EF
    cea = session.execute(
        select(EmissionFactorTable).where(EmissionFactorTable.factor_code == "IN_CEA_GRID_EF")
    ).scalar_one()
    assert str(cea.ef_tco2_per_mwh) == "0.716000"

    # Embedded RAG chunks
    chunks = list(session.execute(select(RegulatoryChunk)).scalars().all())
    assert 15 <= len(chunks) <= 25
    assert all(c.embedding and len(c.embedding) == 128 for c in chunks)


def test_generate_synthetic_factory_files(tmp_path: Path):
    manifest = generate_all_synthetic_files(tmp_path)
    expected_keys = {
        "steel_production_xlsx",
        "aluminum_production_xlsx",
        "bad_mass_balance_xlsx",
        "shipping_bills_csv",
        "tier2_pig_iron_see_xlsx",
        "msedcl_electricity_bill_q4_2026",
        "sgs_coal_ncv_lab_cert_q4_2026",
        "weighbridge_scrap_log_q4_2026",
        "captive_solar_ppa_contract",
    }
    assert expected_keys.issubset(manifest.keys())
    for p in manifest.values():
        assert Path(p).exists()
        assert Path(p).stat().st_size > 200
