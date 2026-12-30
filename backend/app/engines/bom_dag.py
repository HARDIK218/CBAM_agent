from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")


class BOMCycleError(ValueError):
    """Raised when a downstream Bill-of-Materials graph contains a cycle."""


@dataclass
class BOMNode:
    node_id: str
    name: str
    cn_code: str
    node_type: Literal["FINISHED_GOOD", "SUB_ASSEMBLY", "PRECURSOR", "SCRAP", "OWN_PROCESS"]
    scrap_class: Literal["NONE", "PRE_CONSUMER", "POST_CONSUMER"] = "NONE"
    own_direct_see_tco2_per_t: Decimal = Decimal("0.000000")


@dataclass
class BOMEdge:
    parent_id: str  # Output / downstream node
    child_id: str   # Input / upstream node
    mass_ratio_per_parent_t: Decimal


@dataclass
class BOMRollupNodeResult:
    node_id: str
    name: str
    cn_code: str
    node_type: str
    scrap_class: str
    own_see_tco2_per_t: Decimal
    upstream_see_tco2_per_t: Decimal
    total_see_tco2_per_t: Decimal
    note: str


@dataclass
class BOMRollupResult:
    topological_order: list[str]
    root_node_id: str
    root_total_see_tco2_per_t: Decimal
    node_results: list[BOMRollupNodeResult] = field(default_factory=list)
    pre_consumer_scrap_tco2_per_t: Decimal = Decimal("0.000000")
    post_consumer_scrap_tco2_per_t: Decimal = Decimal("0.000000")


def rollup_bom_dag(
    nodes: list[BOMNode],
    edges: list[BOMEdge],
    root_node_id: str,
) -> BOMRollupResult:
    """Topological roll-up of multi-level downstream CBAM BOM DAG with strict cycle detection.

    Enforces CBAM scrap rules:
    - PRE_CONSUMER (manufacturing) scrap carries upstream embedded emissions as a precursor.
    - POST_CONSUMER (end-of-life) scrap enters with ZERO upstream embedded emissions.
    """
    node_map = {n.node_id: n for n in nodes}
    if root_node_id not in node_map:
        raise ValueError(f"Root node '{root_node_id}' not found in BOM DAG")

    # Build dependency graph: child -> parent (upstream flows into downstream)
    children_of: dict[str, list[BOMEdge]] = {n.node_id: [] for n in nodes}
    parents_of: dict[str, list[str]] = {n.node_id: [] for n in nodes}
    in_degree: dict[str, int] = {n.node_id: 0 for n in nodes}

    for e in edges:
        if e.parent_id not in node_map or e.child_id not in node_map:
            raise ValueError(f"Edge references unknown node: {e.parent_id} <- {e.child_id}")
        if e.mass_ratio_per_parent_t < Decimal("0"):
            raise ValueError(f"Negative mass ratio not allowed: {e.mass_ratio_per_parent_t}")
        children_of[e.parent_id].append(e)
        parents_of[e.child_id].append(e.parent_id)
        in_degree[e.parent_id] += 1  # parent depends on child

    # Kahn's topological sort (upstream leaves first -> finished good last)
    queue: deque[str] = deque([nid for nid, deg in in_degree.items() if deg == 0])
    topo: list[str] = []
    while queue:
        curr = queue.popleft()
        topo.append(curr)
        for p_id in parents_of[curr]:
            in_degree[p_id] -= 1
            if in_degree[p_id] == 0:
                queue.append(p_id)

    if len(topo) != len(nodes):
        cyclic_nodes = sorted(nid for nid, deg in in_degree.items() if deg > 0)
        raise BOMCycleError(
            f"ERR_BOM_CYCLE: Circular dependency detected in BOM DAG involving nodes: {', '.join(cyclic_nodes)}"
        )

    total_see: dict[str, Decimal] = {}
    results: list[BOMRollupNodeResult] = []
    pre_scrap_total = Decimal("0.000000")
    post_scrap_total = Decimal("0.000000")

    for nid in topo:
        node = node_map[nid]
        upstream = Decimal("0.000000")
        for edge in children_of[nid]:
            child = node_map[edge.child_id]
            child_see = total_see[edge.child_id]
            contrib = (edge.mass_ratio_per_parent_t * child_see).quantize(QUANT_6, rounding=ROUND_HALF_UP)
            if child.scrap_class == "PRE_CONSUMER":
                pre_scrap_total += contrib
            elif child.scrap_class == "POST_CONSUMER":
                post_scrap_total += contrib
            upstream += contrib

        # Enforce hard post-consumer scrap zero upstream rule
        if node.scrap_class == "POST_CONSUMER":
            own = Decimal("0.000000")
            upstream = Decimal("0.000000")
            tot = Decimal("0.000000")
            note = "Post-consumer (end-of-life) scrap enters CBAM boundary at 0.000000 tCO2e/t."
        elif node.scrap_class == "PRE_CONSUMER":
            own = node.own_direct_see_tco2_per_t.quantize(QUANT_6, rounding=ROUND_HALF_UP)
            tot = (own + upstream).quantize(QUANT_6, rounding=ROUND_HALF_UP)
            note = "Pre-consumer (manufacturing) scrap carries upstream embedded emissions as a precursor."
        else:
            own = node.own_direct_see_tco2_per_t.quantize(QUANT_6, rounding=ROUND_HALF_UP)
            tot = (own + upstream).quantize(QUANT_6, rounding=ROUND_HALF_UP)
            note = f"{len(children_of[nid])} upstream input edge(s) rolled up."

        total_see[nid] = tot
        results.append(
            BOMRollupNodeResult(
                node_id=node.node_id,
                name=node.name,
                cn_code=node.cn_code,
                node_type=node.node_type,
                scrap_class=node.scrap_class,
                own_see_tco2_per_t=own,
                upstream_see_tco2_per_t=upstream,
                total_see_tco2_per_t=tot,
                note=note,
            )
        )

    return BOMRollupResult(
        topological_order=topo,
        root_node_id=root_node_id,
        root_total_see_tco2_per_t=total_see[root_node_id],
        node_results=results,
        pre_consumer_scrap_tco2_per_t=pre_scrap_total.quantize(QUANT_6, rounding=ROUND_HALF_UP),
        post_consumer_scrap_tco2_per_t=post_scrap_total.quantize(QUANT_6, rounding=ROUND_HALF_UP),
    )


def default_fastener_bom_preset() -> tuple[list[BOMNode], list[BOMEdge], str]:
    """Realistic 2028-ready multi-level CN 73181500 steel fastener BOM DAG preset."""
    nodes = [
        BOMNode("DRI", "Direct Reduced Iron (Sponge)", "72031000", "PRECURSOR", "NONE", Decimal("2.450000")),
        BOMNode("PRE_SCRAP", "Mill Trimming Offcuts (Pre-Consumer)", "72044100", "SCRAP", "PRE_CONSUMER", Decimal("1.850000")),
        BOMNode("POST_SCRAP", "End-of-Life Shredded Scrap (Post-Consumer)", "72044900", "SCRAP", "POST_CONSUMER", Decimal("0.000000")),
        BOMNode("HRC_COIL", "Hot-Rolled Wire/Coil Intermediate", "72081000", "SUB_ASSEMBLY", "NONE", Decimal("0.280000")),
        BOMNode("FASTENER", "Threaded Steel Fasteners / Bolts", "73181500", "FINISHED_GOOD", "NONE", Decimal("0.145000")),
    ]
    edges = [
        BOMEdge("HRC_COIL", "DRI", Decimal("0.55")),
        BOMEdge("HRC_COIL", "PRE_SCRAP", Decimal("0.20")),
        BOMEdge("HRC_COIL", "POST_SCRAP", Decimal("0.30")),
        BOMEdge("FASTENER", "HRC_COIL", Decimal("1.08")),
    ]
    return nodes, edges, "FASTENER"
