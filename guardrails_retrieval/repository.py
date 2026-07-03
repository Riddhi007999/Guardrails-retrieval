from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Any

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ModuleNotFoundError:  # pragma: no cover - runtime dependency
    psycopg2 = None
    RealDictCursor = None



from .constants import MARKETING_INTENTS
from .models import RetrievalCandidate, RetrievalProfile
from .normalization import expand_tag_aliases


class CandidateRepository(ABC):
    @abstractmethod
    def fetch_candidates_scoped(self, profile: RetrievalProfile, *, limit: int) -> list[RetrievalCandidate]:
        raise NotImplementedError

    def fetch_candidates(self, profile: RetrievalProfile, *, limit: int) -> list[RetrievalCandidate]:
        return self.fetch_candidates_scoped(profile, limit=limit)

    def fetch_candidates_relaxed(self, profile: RetrievalProfile, *, limit: int) -> list[RetrievalCandidate]:
        return self.fetch_candidates_scoped(profile, limit=limit)


class PostgresCandidateRepository(CandidateRepository):
    def __init__(self, dsn: str) -> None:
        if psycopg2 is None or RealDictCursor is None:
            raise ModuleNotFoundError("psycopg2 is required for the Postgres retrieval repository.")
        self._dsn = dsn

    _MIN_STRICT_THRESHOLD = 5

    def fetch_candidates_scoped(self, profile: RetrievalProfile, *, limit: int) -> list[RetrievalCandidate]:
        strict_candidates = self._fetch_candidates_by_scope(profile, limit=limit, scope="industry")
        if len(strict_candidates) >= self._MIN_STRICT_THRESHOLD:
            return strict_candidates[:limit]

        relaxed_candidates = self._fetch_candidates_by_scope(profile, limit=limit, scope="domain")
        return self._merge_candidates(strict_candidates, relaxed_candidates)[:limit]

    def fetch_candidates_relaxed(self, profile: RetrievalProfile, *, limit: int) -> list[RetrievalCandidate]:
        return self._fetch_candidates_by_scope(profile, limit=limit, scope="domain")

    def _fetch_candidates_by_scope(self, profile: RetrievalProfile, *, limit: int, scope: str) -> list[RetrievalCandidate]:
        fetch_limit = max(limit * 15, 250)
        where_clauses = ["d.status IN ('completed', 'processed')"]
        params: list[Any] = []
        industry_tags = expand_tag_aliases(profile.industry_tags)
        domain_tags = expand_tag_aliases(profile.domain_tags)

        if profile.country_tags:
            where_clauses.append("(cardinality(m.country_tags) = 0 OR m.country_tags && %s::text[])")
            params.append(profile.country_tags)

        if scope == "industry":
            if industry_tags:
                where_clauses.append("(m.industry_tags && %s::text[] OR m.sub_industry_tags && %s::text[])")
                params.extend([industry_tags, industry_tags])
        elif scope == "domain":
            intent_tags = expand_tag_aliases(profile.primary_intent)
            if domain_tags:
                where_clauses.append("(m.domain_tags && %s::text[] OR m.primary_intent && %s::text[])")
                params.extend([domain_tags, intent_tags or domain_tags])
            elif intent_tags:
                where_clauses.append("m.primary_intent && %s::text[]")
                params.append(intent_tags)
        else:
            raise ValueError(f"Unknown scope: {scope}")

        where_clauses.append(
            "("
            "COALESCE((m.raw_metadata ->> 'has_marketing_relevance')::boolean, false) = true "
            "OR COALESCE((m.raw_metadata ->> 'marketing_relevance_score')::double precision, 0) > 0.5 "
            "OR m.primary_intent && %s::text[]"
            ")"
        )
        params.append(sorted(MARKETING_INTENTS))

        if profile.raw_phrases:
            where_clauses.append("NOT (m.negative_tokens && %s::text[])")
            params.append(profile.raw_phrases)

        sql = self._build_fetch_sql(where_clauses)
        params.append(fetch_limit)

        with psycopg2.connect(self._dsn) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()

        return [self._row_to_candidate(dict(row)) for row in rows]

    def _merge_candidates(self, left: list[RetrievalCandidate], right: list[RetrievalCandidate]) -> list[RetrievalCandidate]:
        merged: list[RetrievalCandidate] = []
        seen: set[tuple[str, tuple[str, ...], str]] = set()
        for candidate in [*left, *right]:
            key = (candidate.doc_id, tuple(candidate.section_path), candidate.rule_text[:200])
            if key in seen:
                continue
            seen.add(key)
            merged.append(candidate)
        return merged

    def _build_fetch_sql(self, where_clauses: list[str]) -> str:
        return f"""
            SELECT
                d.doc_id::text AS doc_id,
                d.source_rel_path AS source_path,
                d.title,
                COALESCE(d.authority, '') AS authority,
                c.section_path,
                c.section_label,
                c.section_title,
                c.chunk_text AS rule_text,
                CONCAT_WS(' ', c.context_text, c.chunk_text) AS content,
                c.chunk_text,
                c.retrieval_text,
                COALESCE(c.context_text, '') AS context_text,
                COALESCE(s.parser_confidence, 0.0) AS parser_confidence,
                m.industry_tags,
                m.sub_industry_tags,
                m.occupation_tags,
                m.domain_tags,
                m.risk_tags,
                m.service_tags,
                COALESCE(m.raw_metadata -> 'audience_tags', m.raw_metadata -> 'audience_type', '[]'::jsonb) AS audience_tags,
                m.content_applicability,
                m.country_tags,
                m.primary_intent,
                m.negative_tokens,
                m.semantic_anchor_tokens,
                COALESCE((m.raw_metadata ->> 'has_marketing_relevance')::boolean, false) AS has_marketing_relevance,
                COALESCE((m.raw_metadata ->> 'marketing_relevance_score')::double precision, 0.0) AS marketing_relevance_score,
                COALESCE(e.embedding_vector, ARRAY[]::double precision[]) AS embedding_vector,
                COALESCE(e.model_name, '') AS embedding_model,
                m.raw_metadata
            FROM guardrails_doc d
            JOIN guardrails_doc_metadata m ON m.doc_id = d.doc_id
            JOIN guardrails_doc_chunks c ON c.doc_id = d.doc_id
            LEFT JOIN guardrails_doc_sections s ON s.doc_id = d.doc_id AND s.section_id = c.section_id
            LEFT JOIN guardrails_doc_chunk_embeddings e ON e.chunk_id = c.chunk_id
            WHERE {" AND ".join(where_clauses)}
            ORDER BY d.updated_at DESC, c.chunk_index ASC
            LIMIT %s
        """

    def _row_to_candidate(self, row: dict[str, Any]) -> RetrievalCandidate:
        embedding_vector = row.get("embedding_vector") or None
        raw_metadata = dict(row.get("raw_metadata") or {})
        audience_tags = list(row.get("audience_tags") or raw_metadata.get("audience_tags") or raw_metadata.get("audience_type") or [])
        return RetrievalCandidate(
            doc_id=row["doc_id"],
            source_path=row.get("source_path", ""),
            title=row.get("title", ""),
            authority=row.get("authority", ""),
            section_path=list(row.get("section_path") or []),
            section_label=row.get("section_label", ""),
            section_title=row.get("section_title", ""),
            rule_text=row.get("rule_text", "") or "",
            content=row.get("content", "") or "",
            chunk_text=row.get("chunk_text", "") or "",
            retrieval_text=row.get("retrieval_text", "") or "",
            context_text=row.get("context_text", "") or "",
            parser_confidence=float(row.get("parser_confidence") or 0.0),
            industry_tags=list(row.get("industry_tags") or []),
            sub_industry_tags=list(row.get("sub_industry_tags") or []),
            occupation_tags=list(row.get("occupation_tags") or []),
            audience_tags=audience_tags,
            domain_tags=list(row.get("domain_tags") or []),
            risk_tags=list(row.get("risk_tags") or []),
            service_tags=list(row.get("service_tags") or []),
            content_applicability=list(row.get("content_applicability") or []),
            country_tags=list(row.get("country_tags") or []),
            primary_intent=list(row.get("primary_intent") or []),
            negative_tokens=list(row.get("negative_tokens") or []),
            semantic_anchor_tokens=list(row.get("semantic_anchor_tokens") or []),
            has_marketing_relevance=bool(row.get("has_marketing_relevance")),
            marketing_relevance_score=float(row.get("marketing_relevance_score") or 0.0),
            embedding_vector=list(embedding_vector) if embedding_vector else None,
            embedding_model=row.get("embedding_model", "") or "",
            raw_metadata=raw_metadata,
        )


def build_default_repository() -> PostgresCandidateRepository:
    from guardrails_ingestion.ingest import DEFAULT_DOTENV_FILE, load_env_file
    load_env_file(DEFAULT_DOTENV_FILE)
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required to run the retrieval API.")
    return PostgresCandidateRepository(database_url)
