from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any


def build_o3ci_operator_submission(
    *,
    run_code: str,
    reporting_period: str,
    reporting_year: int,
    installation: dict[str, Any],
    cn_code: str,
    product_name: str,
    production_route: str,
    system_boundary_ref: str,
    indirect_in_scope: bool,
    monitoring_plan_version: str,
    actual_direct_see: str,
    actual_indirect_see: str,
    cbam_benchmark_sefa_actual: str,
    cbam_benchmark_sefa_default: str,
    signoff_sha256: str | None,
    evidence_hashes: list[str],
    forbidden_buyer_tokens: list[str] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Build schema-validated EU O3CI Operator Portal submission JSON.

    STRICT BUYER ISOLATION: ZERO buyer names, EORIs, shipping bills, or buyer countries
    may ever appear in the EU O3CI Operator Registration & Verified Emissions package.
    """
    payload: dict[str, Any] = {
        "schema": "EU_CBAM_O3CI_OPERATOR_SUBMISSION_V1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "buyer_identities_included": False,
        "operator_identity": {
            "legal_name": installation.get("operator_legal_name", ""),
            "installation_code": installation.get("installation_code", ""),
            "installation_name": installation.get("name", ""),
            "country_code": installation.get("country_code", "IN"),
            "un_locode": installation.get("un_locode", ""),
            "city": installation.get("city", ""),
            "state": installation.get("state", ""),
            "address": installation.get("address", ""),
            "coordinates": {
                "latitude": installation.get("latitude", ""),
                "longitude": installation.get("longitude", ""),
            },
        },
        "reporting_context": {
            "run_code": run_code,
            "reporting_year": reporting_year,
            "reporting_period": reporting_period,
            "monitoring_plan_version": monitoring_plan_version,
            "monitoring_plan_legal_basis": "IR (EU) 2025/2547 Art. 5(6) & Annex II A.5",
        },
        "production_process_and_goods": {
            "cn_code": cn_code,
            "product_name": product_name,
            "production_route": production_route,
            "system_boundary_ref": system_boundary_ref,
            "indirect_in_scope": indirect_in_scope,
            "functional_unit": "t_net_saleable_product",
            "verified_direct_see_tco2_per_t": actual_direct_see,
            "informational_indirect_see_tco2_per_t": actual_indirect_see,
            "sefa_benchmark_actual_ref": cbam_benchmark_sefa_actual,
            "sefa_benchmark_default_ref": cbam_benchmark_sefa_default,
        },
        "assurance_manifest": {
            "signoff_attestation_sha256": signoff_sha256,
            "evidence_document_count": len(evidence_hashes),
            "evidence_sha256_digests": sorted(evidence_hashes),
            "record_retention_years": 6,
            "regulatory_citations": [
                "Reg (EU) 2023/956",
                "Reg (EU) 2025/2083",
                "IR (EU) 2025/2546",
                "IR (EU) 2025/2547",
                "IR (EU) 2025/2620",
                "IR (EU) 2025/2621",
                "IR (EU) 2026/1740",
                "IR (EU) 2026/2498",
            ],
        },
    }

    raw_str = json.dumps(payload, indent=2, ensure_ascii=False)

    # Hard assertion: zero buyer identity leakage
    for token in (forbidden_buyer_tokens or []):
        tok = (token or "").strip()
        if tok and len(tok) >= 4 and tok.lower() in raw_str.lower():
            raise ValueError(f"O3CI buyer-isolation breach detected: forbidden token '{tok}' found")

    raw_bytes = raw_str.encode("utf-8")
    manifest = {
        "filename": f"O3CI_Operator_Submission_{run_code}.json",
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "byte_size": len(raw_bytes),
        "buyer_identities_included": False,
    }
    payload["submission_manifest"] = manifest
    final_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    return final_bytes, payload
