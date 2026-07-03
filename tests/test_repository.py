from __future__ import annotations

import unittest
from dataclasses import replace

from guardrails_retrieval.models import RetrievalCandidate, RetrievalProfile
from guardrails_retrieval.repository import PostgresCandidateRepository


class _FakeCursor:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows
        self.sql: str = ""
        self.params: list[object] = []

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # type: ignore[override]
        del exc_type, exc, tb

    def execute(self, sql: str, params: list[object]) -> None:
        self.sql = sql
        self.params = list(params)

    def fetchall(self) -> list[dict[str, object]]:
        return list(self.rows)


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self.cursor_obj = cursor

    def __enter__(self) -> "_FakeConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # type: ignore[override]
        del exc_type, exc, tb

    def cursor(self, cursor_factory=None) -> _FakeCursor:
        del cursor_factory
        return self.cursor_obj


class RepositoryTests(unittest.TestCase):
    def test_fetch_candidates_scoped_uses_industry_filter_first(self) -> None:
        cursor = _FakeCursor(rows=[])
        connection = _FakeConnection(cursor)
        repository = PostgresCandidateRepository.__new__(PostgresCandidateRepository)
        repository._dsn = "postgresql://example"  # type: ignore[attr-defined]

        original_connect = repository.__class__.__module__
        import guardrails_retrieval.repository as repository_module

        original_connect_fn = repository_module.psycopg2.connect
        repository_module.psycopg2.connect = lambda dsn: connection  # type: ignore[assignment]
        try:
            profile = RetrievalProfile(
                industry_tags=["financial_services"],
                occupation_tags=[],
                audience_tags=["consumers", "borrowers"],
                service_tags=["lending", "payments", "wallet"],
                domain_tags=["advertising_compliance", "consumer_protection", "financial_services_regulation"],
                claim_tags=[],
                risk_tags=["misleading_claims"],
                primary_intent=["marketing"],
                country_tags=["india"],
                tokens=[],
                bigrams=[],
                trigrams=[],
                raw_phrases=[],
                embedding_query_text="financial_services loan credit disclosure",
            )

            repository._fetch_candidates_by_scope(profile, limit=5, scope="industry")
        finally:
            repository_module.psycopg2.connect = original_connect_fn  # type: ignore[assignment]

        self.assertIn("m.industry_tags && %s::text[]", cursor.sql)
        self.assertNotIn("m.domain_tags && %s::text[]", cursor.sql)

    def test_fetch_candidates_scoped_relaxes_to_domain_when_strict_pool_is_small(self) -> None:
        repository = PostgresCandidateRepository.__new__(PostgresCandidateRepository)
        calls: list[str] = []

        strict = [
            RetrievalCandidate(
                doc_id="strict-1",
                source_path="Data/strict-1.pdf",
                title="Strict 1",
                authority="RBI",
                section_path=["Chapter I"],
                section_label="Section 1",
                section_title="Advertising",
                rule_text="Advertisements must not mislead.",
                content="Advertisements must not mislead.",
                chunk_text="Advertisements must not mislead.",
                retrieval_text="Advertisements must not mislead.",
                context_text="",
                parser_confidence=0.9,
                industry_tags=["financial_services"],
                sub_industry_tags=[],
                occupation_tags=[],
                audience_tags=["borrowers"],
                domain_tags=["advertising_compliance"],
                risk_tags=[],
                service_tags=["lending"],
                content_applicability=["advertising"],
                country_tags=["india"],
                primary_intent=["marketing"],
                negative_tokens=[],
                semantic_anchor_tokens=[],
                has_marketing_relevance=True,
                marketing_relevance_score=0.9,
            ),
            RetrievalCandidate(
                doc_id="strict-2",
                source_path="Data/strict-2.pdf",
                title="Strict 2",
                authority="RBI",
                section_path=["Chapter I"],
                section_label="Section 1",
                section_title="Advertising",
                rule_text="Advertisements must clearly disclose terms.",
                content="Advertisements must clearly disclose terms.",
                chunk_text="Advertisements must clearly disclose terms.",
                retrieval_text="Advertisements must clearly disclose terms.",
                context_text="",
                parser_confidence=0.9,
                industry_tags=["financial_services"],
                sub_industry_tags=[],
                occupation_tags=[],
                audience_tags=["borrowers"],
                domain_tags=["advertising_compliance"],
                risk_tags=[],
                service_tags=["lending"],
                content_applicability=["advertising"],
                country_tags=["india"],
                primary_intent=["marketing"],
                negative_tokens=[],
                semantic_anchor_tokens=[],
                has_marketing_relevance=True,
                marketing_relevance_score=0.9,
            ),
        ]
        relaxed = [
            RetrievalCandidate(
                doc_id="relaxed-1",
                source_path="Data/relaxed-1.pdf",
                title="Relaxed 1",
                authority="RBI",
                section_path=["Chapter II"],
                section_label="Section 2",
                section_title="Domain",
                rule_text="Domain rule.",
                content="Domain rule.",
                chunk_text="Domain rule.",
                retrieval_text="Domain rule.",
                context_text="",
                parser_confidence=0.8,
                industry_tags=["financial_services"],
                sub_industry_tags=[],
                occupation_tags=[],
                audience_tags=["borrowers"],
                domain_tags=["consumer_protection"],
                risk_tags=[],
                service_tags=["lending"],
                content_applicability=["advertising"],
                country_tags=["india"],
                primary_intent=["marketing"],
                negative_tokens=[],
                semantic_anchor_tokens=[],
                has_marketing_relevance=True,
                marketing_relevance_score=0.8,
            ),
            RetrievalCandidate(
                doc_id="relaxed-2",
                source_path="Data/relaxed-2.pdf",
                title="Relaxed 2",
                authority="RBI",
                section_path=["Chapter II"],
                section_label="Section 2",
                section_title="Domain",
                rule_text="Another domain rule.",
                content="Another domain rule.",
                chunk_text="Another domain rule.",
                retrieval_text="Another domain rule.",
                context_text="",
                parser_confidence=0.8,
                industry_tags=["financial_services"],
                sub_industry_tags=[],
                occupation_tags=[],
                audience_tags=["borrowers"],
                domain_tags=["consumer_protection"],
                risk_tags=[],
                service_tags=["lending"],
                content_applicability=["advertising"],
                country_tags=["india"],
                primary_intent=["marketing"],
                negative_tokens=[],
                semantic_anchor_tokens=[],
                has_marketing_relevance=True,
                marketing_relevance_score=0.8,
            ),
            RetrievalCandidate(
                doc_id="strict-1",
                source_path="Data/strict-1.pdf",
                title="Strict 1",
                authority="RBI",
                section_path=["Chapter I"],
                section_label="Section 1",
                section_title="Advertising",
                rule_text="Advertisements must not mislead.",
                content="Advertisements must not mislead.",
                chunk_text="Advertisements must not mislead.",
                retrieval_text="Advertisements must not mislead.",
                context_text="",
                parser_confidence=0.9,
                industry_tags=["financial_services"],
                sub_industry_tags=[],
                occupation_tags=[],
                audience_tags=["borrowers"],
                domain_tags=["advertising_compliance"],
                risk_tags=[],
                service_tags=["lending"],
                content_applicability=["advertising"],
                country_tags=["india"],
                primary_intent=["marketing"],
                negative_tokens=[],
                semantic_anchor_tokens=[],
                has_marketing_relevance=True,
                marketing_relevance_score=0.9,
            ),
        ]

        def fake_fetch(profile: RetrievalProfile, *, limit: int, scope: str):
            del profile, limit
            calls.append(scope)
            return strict if scope == "industry" else relaxed

        repository._fetch_candidates_by_scope = fake_fetch  # type: ignore[attr-defined]

        profile = RetrievalProfile(
            industry_tags=["financial_services"],
            occupation_tags=[],
            audience_tags=["consumers", "borrowers"],
            service_tags=["lending", "payments", "wallet"],
            domain_tags=["advertising_compliance", "consumer_protection", "financial_services_regulation"],
            claim_tags=[],
            risk_tags=["misleading_claims"],
            primary_intent=["marketing"],
            country_tags=["india"],
            tokens=[],
            bigrams=[],
            trigrams=[],
            raw_phrases=[],
            embedding_query_text="financial_services loan credit disclosure",
        )

        candidates = repository.fetch_candidates_scoped(profile, limit=5)

        self.assertEqual(calls, ["industry", "domain"])
        self.assertEqual([candidate.doc_id for candidate in candidates], ["strict-1", "strict-2", "relaxed-1", "relaxed-2"])

    def test_row_to_candidate_uses_raw_metadata_audience_fallback(self) -> None:
        repository = PostgresCandidateRepository.__new__(PostgresCandidateRepository)
        row = {
            "doc_id": "doc-1",
            "source_path": "Data/doc-1.pdf",
            "title": "Advertising Code",
            "authority": "RBI",
            "section_path": ["Chapter I"],
            "section_label": "Section 1",
            "section_title": "Advertising",
            "rule_text": "Advertisements must not mislead.",
            "content": "Advertising Advertisements must not mislead.",
            "chunk_text": "Advertisements must not mislead.",
            "retrieval_text": "Advertisements must not mislead.",
            "context_text": "",
            "parser_confidence": 0.9,
            "industry_tags": ["financial_services"],
            "sub_industry_tags": [],
            "occupation_tags": [],
            "domain_tags": ["advertising"],
            "risk_tags": ["misleading_claims"],
            "service_tags": ["lending"],
            "content_applicability": ["advertising"],
            "country_tags": ["india"],
            "primary_intent": ["marketing"],
            "negative_tokens": [],
            "semantic_anchor_tokens": [],
            "has_marketing_relevance": True,
            "marketing_relevance_score": 0.9,
            "embedding_vector": None,
            "embedding_model": "",
            "raw_metadata": {"audience_type": ["borrowers"]},
        }

        candidate = repository._row_to_candidate(row)

        self.assertEqual(candidate.audience_tags, ["borrowers"])


if __name__ == "__main__":
    unittest.main()
