from __future__ import annotations

from decimal import Decimal
from langgraph.graph import END, START, StateGraph

from backend.app.engines.unit_normalizer import map_itchs_to_eu_cn
from backend.app.graph.state import CBAMState


def check_cn_scope_node(state: CBAMState) -> dict:
    raw_code = state.get("itc_hs_code") or state.get("cn_code") or "72081000"
    eu_cn, covered = map_itchs_to_eu_cn(raw_code)
    indirect_in_scope = eu_cn.startswith(("2523", "3102"))
    sector = (
        "IRON_STEEL"
        if eu_cn.startswith(("72", "73"))
        else "ALUMINUM"
        if eu_cn.startswith("76")
        else "CEMENT"
        if eu_cn.startswith("2523")
        else "FERTILIZER"
        if eu_cn.startswith("3102")
        else "OTHER"
    )
    trace = list(state.get("agent_trace", []))
    trace.append(f"ingestion.cn_scope: ITC-HS {raw_code} -> CN {eu_cn} (covered={covered}, indirect_in_scope={indirect_in_scope})")
    return {
        "cn_code": eu_cn,
        "sector": sector,
        "is_cbam_covered": covered,
        "indirect_in_scope": indirect_in_scope,
        "agent_trace": trace,
    }


def normalize_and_hash_node(state: CBAMState) -> dict:
    activities = state.get("normalized_activities", [])
    hashes = dict(state.get("evidence_hashes", {}))
    errors = list(state.get("errors", []))
    missing_hashes = 0
    for act in activities:
        if act.get("evidence_sha256"):
            hashes[act["material_code"]] = act["evidence_sha256"]
        else:
            missing_hashes += 1
            errors.append(f"Activity {act.get('material_code')} missing SHA-256 evidence hash")
        # Ensure strict decimal-string serializability
        Decimal(str(act.get("normalized_quantity", "0")))
    trace = list(state.get("agent_trace", []))
    trace.append(
        f"ingestion.normalize_hash: verified {len(activities)} SI activity streams ({missing_hashes} missing hashes)"
    )
    return {
        "evidence_hashes": hashes,
        "errors": errors,
        "agent_trace": trace,
    }


def build_ingestion_subgraph():
    sg = StateGraph(CBAMState)
    sg.add_node("check_cn_scope", check_cn_scope_node)
    sg.add_node("normalize_and_hash", normalize_and_hash_node)
    sg.add_edge(START, "check_cn_scope")
    sg.add_edge("check_cn_scope", "normalize_and_hash")
    sg.add_edge("normalize_and_hash", END)
    return sg.compile()
