from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.adapters.llm_provider import (
    cosine_similarity,
    get_embedding_provider,
    get_llm_provider,
)
from backend.app.db.models import RegulatoryChunk
from backend.app.db.schemas import RegulatoryCitationResponse

NUMERIC_GUARDRAIL_DISCLAIMER = (
    "Numeric emission factors, defaults, mark-ups, SEFA benchmarks, and CBAM factors are "
    "never taken from RAG prose; all numbers are fetched deterministically from versioned "
    "rows in cbam_regulatory_tables and emission_factor_tables."
)


def retrieve_regulatory_chunks(
    session: Session,
    question: str,
    *,
    sector: Optional[str] = None,
    top_k: int = 4,
) -> list[dict[str, str]]:
    """Retrieve citation-tagged EC Guidance chunks via pgvector (or SQLite cosine fallback)."""
    embedder = get_embedding_provider()
    query_vec = embedder.embed_text(question)

    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "sqlite"

    if dialect_name == "postgresql":
        stmt = select(RegulatoryChunk)
        if sector:
            stmt = stmt.where(
                (RegulatoryChunk.sector == "ALL") | (RegulatoryChunk.sector.contains(sector))
            )
        stmt = stmt.order_by(RegulatoryChunk.embedding.cosine_distance(query_vec)).limit(top_k)
        rows = list(session.execute(stmt).scalars().all())
        return [
            {
                "chunk_id": r.chunk_id,
                "citation": r.citation,
                "topic": r.topic,
                "sector": r.sector,
                "source_file": r.source_file,
                "content": r.content,
            }
            for r in rows
        ]

    # SQLite fallback: exact Python cosine similarity over stored embeddings
    all_rows = list(session.execute(select(RegulatoryChunk)).scalars().all())
    scored: list[tuple[float, RegulatoryChunk]] = []
    # Mild lexical overlap boost to improve deterministic offline recall
    q_lower = question.lower()
    q_norm = q_lower.replace("taxed", "excluded included scope").replace("exempt", "exemption de minimis").replace("solar", "ppa renewable").replace("steel", "iron steel annex ii").replace("aluminum", "aluminum annex ii")
    words = [w for w in q_norm.split() if len(w) >= 3]
    for row in all_rows:
        if sector and row.sector != "ALL" and sector not in row.sector:
            continue
        vec = row.embedding or []
        sim = cosine_similarity(query_vec, vec)
        haystack = f"{row.chunk_id} {row.topic} {row.citation} {row.content}".lower()
        overlap = sum(1 for w in words if w in haystack)
        topic_boost = 0.0
        if "annex ii" in q_lower and "annex-ii" in row.chunk_id.lower():
            topic_boost += 0.25
        if ("excluded" in q_lower or "exclusion" in q_lower) and "exclusion" in row.topic.lower():
            topic_boost += 0.22
        score = sim + (0.08 * overlap) + topic_boost
        scored.append((score, row))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {
            "chunk_id": r.chunk_id,
            "citation": r.citation,
            "topic": r.topic,
            "sector": r.sector,
            "source_file": r.source_file,
            "content": r.content,
        }
        for _, r in scored[:top_k]
    ]


def answer_regulatory_question(
    session: Session,
    question: str,
    *,
    sector: Optional[str] = None,
    cn_code: Optional[str] = None,
) -> RegulatoryCitationResponse:
    """RAG Regulatory Q&A strictly for legal citations and edge-case explanations."""
    effective_sector = sector
    if not effective_sector and cn_code:
        if cn_code.startswith(("72", "73")):
            effective_sector = "IRON_STEEL"
        elif cn_code.startswith("76"):
            effective_sector = "ALUMINUM"
        elif cn_code.startswith("2523"):
            effective_sector = "CEMENT"
        elif cn_code.startswith("3102"):
            effective_sector = "FERTILIZER"

    chunks = retrieve_regulatory_chunks(session, question, sector=effective_sector, top_k=4)
    llm = get_llm_provider()
    answer = llm.synthesize_citation_answer(question, chunks)

    citations = [
        {
            "chunk_id": c["chunk_id"],
            "citation": c["citation"],
            "topic": c["topic"],
            "source_file": c["source_file"],
            "excerpt": c["content"][:280] + ("..." if len(c["content"]) > 280 else ""),
        }
        for c in chunks
    ]
    return RegulatoryCitationResponse(
        answer=answer,
        citations=citations,
        numeric_disclaimer=NUMERIC_GUARDRAIL_DISCLAIMER,
    )
