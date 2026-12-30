from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

import httpx
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.adapters.llm_provider import get_embedding_provider
from backend.app.config import get_settings
from backend.app.db.models import (
    CBAMRegulatoryTable,
    EUETSPrice,
    EmissionFactorTable,
    RegulatoryChunk,
    UKCBAMRate,
)
from backend.app.db.session import SyncSessionLocal, init_db_sync


OFFICIAL_REFERENCE_URLS = {
    # Best-effort placeholder endpoints — offline/blocked failures degrade gracefully to /data/seed/
    "ec_cbam_portal": "https://taxation-customs.ec.europa.eu/carbon-border-adjustment-mechanism_en",
}


def try_fetch_official(official_dir: Path) -> dict[str, str]:
    """Optional best-effort download check with graceful offline fallback."""
    official_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, str] = {}
    for name, url in OFFICIAL_REFERENCE_URLS.items():
        try:
            resp = httpx.get(url, timeout=8.0, follow_redirects=True)
            results[name] = f"REACHABLE (HTTP {resp.status_code})"
        except Exception as exc:
            results[name] = f"OFFLINE_FALLBACK ({type(exc).__name__})"
    return results


def _load_json_official_first(filename: str, official_filename: Optional[str] = None) -> tuple[dict | list, str]:
    settings = get_settings()
    official_dir = Path(settings.official_data_dir)
    seed_dir = Path(settings.seed_data_dir)

    if official_filename and (official_dir / official_filename).exists():
        path = official_dir / official_filename
        return json.loads(path.read_text(encoding="utf-8")), "OFFICIAL"
    if (official_dir / filename).exists():
        path = official_dir / filename
        return json.loads(path.read_text(encoding="utf-8")), "OFFICIAL"
    path = seed_dir / filename
    return json.loads(path.read_text(encoding="utf-8")), "SEED"


def load_regulatory_tables(session: Session) -> int:
    data, source_type = _load_json_official_first(
        "cbam_regulatory_2026_india.json",
        official_filename="cbam_regulatory_2026_official.json",
    )
    version_tag = data.get("metadata", {}).get("version", "2026.1.0")
    inserted_or_updated = 0

    for row in data["regulatory_rows"]:
        existing = session.execute(
            select(CBAMRegulatoryTable).where(
                CBAMRegulatoryTable.cn_code == row["cn_code"],
                CBAMRegulatoryTable.country_code == row["country_code"],
                CBAMRegulatoryTable.reporting_year == int(row["reporting_year"]),
                CBAMRegulatoryTable.production_route == row["production_route"],
                CBAMRegulatoryTable.version_tag == version_tag,
            )
        ).scalar_one_or_none()

        values = {
            "sector": row["sector"],
            "product_name": row["product_name"],
            "good_type": row["good_type"],
            "system_boundary_ref": row["system_boundary_ref"],
            "indirect_in_scope": bool(row["indirect_in_scope"]),
            "eligible_precursor_cns": list(row.get("eligible_precursor_cns", [])),
            "base_default_direct_see": Decimal(str(row["base_default_direct_see"])),
            "base_default_indirect_see": Decimal(str(row["base_default_indirect_see"])),
            "default_markup_pct": Decimal(str(row["default_markup_pct"])),
            "cbam_benchmark_sefa": Decimal(str(row["cbam_benchmark_sefa"])),
            "cbam_benchmark_sefa_actual": Decimal(
                str(row.get("cbam_benchmark_sefa_actual", row["cbam_benchmark_sefa"]))
            ),
            "cbam_benchmark_sefa_default": Decimal(
                str(row.get("cbam_benchmark_sefa_default", row["cbam_benchmark_sefa"]))
            ),
            "cbam_factor": Decimal(str(row["cbam_factor"])),
            "thermodynamic_min_see": Decimal(str(row["thermodynamic_min_see"])),
            "thermodynamic_max_see": Decimal(str(row["thermodynamic_max_see"])),
            "regulation_ref": row["regulation_ref"],
            "source_type": source_type,
            "version_tag": version_tag,
        }
        if existing:
            for k, v in values.items():
                setattr(existing, k, v)
        else:
            session.add(
                CBAMRegulatoryTable(
                    cn_code=row["cn_code"],
                    country_code=row["country_code"],
                    reporting_year=int(row["reporting_year"]),
                    production_route=row["production_route"],
                    **values,
                )
            )
        inserted_or_updated += 1

    session.commit()
    return inserted_or_updated


def load_eu_ets_prices(session: Session) -> int:
    data, source_type = _load_json_official_first("eu_ets_prices.json")
    count = 0
    for row in data["prices"]:
        existing = session.execute(
            select(EUETSPrice).where(EUETSPrice.period_key == row["period_key"])
        ).scalar_one_or_none()
        vals = {
            "reporting_year": int(row["reporting_year"]),
            "cadence": row["cadence"],
            "price_eur_per_tco2": Decimal(str(row["price_eur_per_tco2"])),
            "effective_from": date.fromisoformat(row["effective_from"]),
            "effective_to": date.fromisoformat(row["effective_to"]),
            "source_type": source_type,
        }
        if existing:
            for k, v in vals.items():
                setattr(existing, k, v)
        else:
            session.add(EUETSPrice(period_key=row["period_key"], **vals))
        count += 1
    session.commit()
    return count


def load_emission_factors(session: Session) -> int:
    data, _ = _load_json_official_first("india_cea_ipcc_factors.json")
    count = 0

    for g in data["grid_emission_factors"]:
        existing = session.execute(
            select(EmissionFactorTable).where(EmissionFactorTable.factor_code == g["factor_code"])
        ).scalar_one_or_none()
        vals = {
            "category": "GRID_EF",
            "display_name": g["grid_region"],
            "country_code": g["country_code"],
            "default_ncv_gj_per_tonne": None,
            "ef_tco2_per_gj": None,
            "ef_tco2_per_mwh": Decimal(str(g["ef_tco2_per_mwh"])),
            "process_ef_tco2_per_tonne": None,
            "oxidation_factor": Decimal("1.0000"),
            "density_t_per_1000l": None,
            "requires_ncv_lab_cert": False,
            "source_ref": g["source_ref"],
        }
        if existing:
            for k, v in vals.items():
                setattr(existing, k, v)
        else:
            session.add(EmissionFactorTable(factor_code=g["factor_code"], **vals))
        count += 1

    for f in data["fuel_and_process_factors"]:
        existing = session.execute(
            select(EmissionFactorTable).where(EmissionFactorTable.factor_code == f["fuel_code"])
        ).scalar_one_or_none()
        vals = {
            "category": f["category"],
            "display_name": f["display_name"],
            "country_code": "IN",
            "default_ncv_gj_per_tonne": Decimal(str(f["default_ncv_gj_per_tonne"])),
            "ef_tco2_per_gj": Decimal(str(f["ef_tco2_per_gj"])),
            "ef_tco2_per_mwh": None,
            "process_ef_tco2_per_tonne": (
                Decimal(str(f["process_ef_tco2_per_tonne"]))
                if f.get("process_ef_tco2_per_tonne") is not None
                else None
            ),
            "oxidation_factor": Decimal(str(f["oxidation_factor"])),
            "density_t_per_1000l": (
                Decimal(str(f["density_t_per_1000l"]))
                if f.get("density_t_per_1000l") is not None
                else None
            ),
            "requires_ncv_lab_cert": bool(f.get("requires_ncv_lab_cert", False)),
            "source_ref": f["source_ref"],
        }
        if existing:
            for k, v in vals.items():
                setattr(existing, k, v)
        else:
            session.add(EmissionFactorTable(factor_code=f["fuel_code"], **vals))
        count += 1

    session.commit()
    return count


def load_uk_cbam_rates(session: Session) -> int:
    data, source_type = _load_json_official_first(
        "uk_cbam_rates_2027.json",
        official_filename="uk_cbam_rates_official.json",
    )
    count = 0
    for row in data["rates"]:
        existing = session.execute(
            select(UKCBAMRate).where(
                UKCBAMRate.period_key == row["period_key"],
                UKCBAMRate.sector == row["sector"],
            )
        ).scalar_one_or_none()
        vals = {
            "reporting_year": int(row["reporting_year"]),
            "uk_ets_ref_gbp_per_tco2": Decimal(str(row["uk_ets_ref_gbp_per_tco2"])),
            "free_allowance_adj_pct": Decimal(str(row["free_allowance_adj_pct"])),
            "effective_tax_rate_gbp_per_tco2": Decimal(str(row["effective_tax_rate_gbp_per_tco2"])),
            "effective_from": date.fromisoformat(row["effective_from"]),
            "effective_to": date.fromisoformat(row["effective_to"]),
            "source_ref": row["source_ref"],
            "source_type": source_type,
        }
        if existing:
            for k, v in vals.items():
                setattr(existing, k, v)
        else:
            session.add(
                UKCBAMRate(
                    period_key=row["period_key"],
                    sector=row["sector"],
                    **vals,
                )
            )
        count += 1
    session.commit()
    return count


def load_guidance_chunks(session: Session) -> int:
    data, _ = _load_json_official_first("ec_guidance_excerpts.json")
    embedder = get_embedding_provider()
    count = 0
    for item in data:
        vec = embedder.embed_text(f"{item['topic']} {item['citation']} {item['content']}")
        existing = session.execute(
            select(RegulatoryChunk).where(RegulatoryChunk.chunk_id == item["chunk_id"])
        ).scalar_one_or_none()
        if existing:
            existing.citation = item["citation"]
            existing.topic = item["topic"]
            existing.sector = item.get("sector", "ALL")
            existing.content = item["content"]
            existing.embedding = vec
            existing.source_file = "ec_guidance_excerpts.json"
        else:
            session.add(
                RegulatoryChunk(
                    chunk_id=item["chunk_id"],
                    citation=item["citation"],
                    topic=item["topic"],
                    sector=item.get("sector", "ALL"),
                    source_file="ec_guidance_excerpts.json",
                    content=item["content"],
                    embedding=vec,
                )
            )
        count += 1
    session.commit()
    return count


def ingest_official_guidance_pdfs(session: Session) -> int:
    """CLI loader to chunk & embed real EC Guidance PDFs dropped into /data/official/guidance_pdfs/."""
    settings = get_settings()
    pdf_dir = Path(settings.official_data_dir) / "guidance_pdfs"
    if not pdf_dir.exists():
        return 0
    embedder = get_embedding_provider()
    added = 0
    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        reader = PdfReader(str(pdf_path))
        for page_num, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if len(text) < 80:
                continue
            chunk_id = f"OFFICIAL-PDF-{pdf_path.stem.upper()}-P{page_num:03d}"
            snippet = text[:1800]
            vec = embedder.embed_text(snippet)
            existing = session.execute(
                select(RegulatoryChunk).where(RegulatoryChunk.chunk_id == chunk_id)
            ).scalar_one_or_none()
            if existing:
                existing.content = snippet
                existing.embedding = vec
            else:
                session.add(
                    RegulatoryChunk(
                        chunk_id=chunk_id,
                        citation=f"{pdf_path.name}, p. {page_num}",
                        topic=f"Official EC Guidance PDF ({pdf_path.stem})",
                        sector="ALL",
                        source_file=pdf_path.name,
                        content=snippet,
                        embedding=vec,
                    )
                )
            added += 1
    session.commit()
    return added


def bootstrap_all(
    session: Session,
    *,
    fetch_official: bool = False,
    ingest_pdfs: bool = False,
) -> dict[str, int | dict[str, str]]:
    settings = get_settings()
    summary: dict[str, int | dict[str, str]] = {}
    if fetch_official:
        summary["fetch_official"] = try_fetch_official(Path(settings.official_data_dir))
    summary["regulatory_rows"] = load_regulatory_tables(session)
    summary["eu_ets_prices"] = load_eu_ets_prices(session)
    summary["uk_cbam_rates"] = load_uk_cbam_rates(session)
    summary["emission_factors"] = load_emission_factors(session)
    summary["guidance_chunks"] = load_guidance_chunks(session)
    if ingest_pdfs:
        summary["official_pdf_chunks"] = ingest_official_guidance_pdfs(session)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap EU CBAM regulatory datasets into DB + pgvector.")
    parser.add_argument("--fetch-official", action="store_true", help="Attempt best-effort official EC fetch.")
    parser.add_argument("--ingest-official-pdfs", action="store_true", help="Ingest PDFs from /data/official/guidance_pdfs/.")
    args = parser.parse_args()

    init_db_sync()
    with SyncSessionLocal() as session:
        summary = bootstrap_all(
            session,
            fetch_official=args.fetch_official,
            ingest_pdfs=args.ingest_official_pdfs,
        )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
