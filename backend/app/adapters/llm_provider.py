from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod
from typing import Sequence

from backend.app.config import get_settings


class EmbeddingProvider(ABC):
    dim: int = 128

    @abstractmethod
    def embed_text(self, text: str) -> list[float]:
        """Generate a normalized embedding vector for a text chunk or query."""

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_text(t) for t in texts]


class LLMProvider(ABC):
    @abstractmethod
    def synthesize_citation_answer(
        self,
        question: str,
        retrieved_chunks: list[dict[str, str]],
    ) -> str:
        """Synthesize an explanation STRICTLY from retrieved citations.

        Hard architectural rule: NEVER invent or calculate numeric emission factors,
        benchmarks, or Euro liabilities from LLM prose.
        """


class DeterministicLocalEmbeddingProvider(EmbeddingProvider):
    """Offline-safe feature-hashing embedding provider (128-dim unit vectors).

    Produces stable semantic-lexical overlap vectors using unigrams and bigrams
    so pgvector cosine search works deterministically in dev, CI, and offline tests.
    """

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim
        self._stop_words = {
            "the", "and", "for", "that", "this", "with", "from", "are", "was",
            "were", "have", "has", "not", "but", "into", "under", "may", "must",
            "can", "all", "any", "per", "its", "their", "such", "when", "where",
        }

    def _tokenize(self, text: str) -> list[str]:
        cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower())
        tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in self._stop_words]
        bigrams = [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
        return tokens + bigrams

    def embed_text(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = self._tokenize(text)
        if not tokens:
            return vec
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            # Weight domain keywords slightly higher for cleaner citation recall
            weight = 1.5 if any(k in tok for k in ("annex", "cbam", "50", "minimis", "ppa", "ncv", "precursor", "scrap", "5d", "5e", "indirect", "sefa", "markup", "default", "stock", "eori", "verifier")) else 1.0
            vec[idx] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [round(v / norm, 6) for v in vec]
        return vec


class DeterministicMockLLMProvider(LLMProvider):
    """Offline deterministic synthesizer strictly grounded in retrieved EC guidance chunks."""

    def synthesize_citation_answer(
        self,
        question: str,
        retrieved_chunks: list[dict[str, str]],
    ) -> str:
        if not retrieved_chunks:
            return (
                "No matching EC CBAM guidance excerpt was found for this query. "
                "Please ingest additional official guidance PDFs into /data/official/guidance_pdfs/."
            )
        top = retrieved_chunks[0]
        parts = [
            f"Based on {top['citation']} ({top['topic']}): {top['content']}"
        ]
        if len(retrieved_chunks) > 1:
            refs = "; ".join(f"{c['citation']} ({c['topic']})" for c in retrieved_chunks[1:3])
            parts.append(f"Additional supporting guidance: {refs}.")
        return " ".join(parts)


class OpenAILLMProvider(LLMProvider):
    """Swappable OpenAI Chat Completions provider (enabled via LLM_PROVIDER=openai and OPENAI_API_KEY).

    Strict guardrail: temperature=0, grounded strictly in retrieved EC citations,
    forbidding numeric emission factor calculation or invention.
    """

    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self.api_key = api_key
        self.model = model
        self._fallback = DeterministicMockLLMProvider()

    def synthesize_citation_answer(
        self,
        question: str,
        retrieved_chunks: list[dict[str, str]],
    ) -> str:
        if not self.api_key or not retrieved_chunks:
            return self._fallback.synthesize_citation_answer(question, retrieved_chunks)
        import httpx

        context = "\n\n".join(
            f"[{c['chunk_id']}] {c['citation']} — {c['topic']}: {c['content']}"
            for c in retrieved_chunks
        )
        try:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "temperature": 0,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "You are an EU CBAM legal citation assistant. Answer ONLY from the "
                                "provided excerpts and cite chunk IDs / regulations. NEVER calculate "
                                "or invent numeric emission factors, defaults, benchmarks, or Euro amounts."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Question: {question}\n\nExcerpts:\n{context}",
                        },
                    ],
                },
                timeout=20.0,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception:
            return self._fallback.synthesize_citation_answer(question, retrieved_chunks)


def get_embedding_provider() -> EmbeddingProvider:
    return DeterministicLocalEmbeddingProvider(dim=128)


def get_llm_provider() -> LLMProvider:
    settings = get_settings()
    if settings.llm_provider == "openai" and settings.openai_api_key:
        return OpenAILLMProvider(settings.openai_api_key)
    return DeterministicMockLLMProvider()


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)
