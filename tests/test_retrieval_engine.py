from __future__ import annotations

import unittest

from guardrails_retrieval.engine import RetrievalEngine
from guardrails_retrieval.models import (
    RetrievalCandidate,
    RetrievalRequest,
)
from guardrails_retrieval.scoring import candidate_is_marketing_relevant, overlap_ratio
from guardrails_retrieval.repository import CandidateRepository


class FakeRepository(CandidateRepository):
    def __init__(self, candidates: list[RetrievalCandidate]) -> None:
        self.candidates = candidates
        self.requests: list[object] = []

    def fetch_candidates_scoped(self, profile: object, *, limit: int) -> list[RetrievalCandidate]:
        self.requests.append(profile)
        scoped: list[RetrievalCandidate] = []
        profile_industry_tags = getattr(profile, "industry_tags", [])
        profile_domain_tags = getattr(profile, "domain_tags", [])
        for candidate in self.candidates:
            if profile_industry_tags and overlap_ratio(profile_industry_tags, candidate.industry_tags + candidate.sub_industry_tags) == 0:
                continue
            if not candidate_is_marketing_relevant(candidate):
                continue
            if profile_domain_tags and overlap_ratio(profile_domain_tags, candidate.domain_tags) == 0 and overlap_ratio(profile_industry_tags, candidate.industry_tags + candidate.sub_industry_tags) == 0:
                continue
            scoped.append(candidate)
        return list(scoped[:limit])


class StubEmbeddingProvider:
    def __init__(self, vectors_by_query: dict[str, list[float]]) -> None:
        self.vectors_by_query = vectors_by_query

    def embed_query(self, query: str, *, language_code: str = "unknown") -> list[float]:
        del language_code
        return self.vectors_by_query[query]


def make_candidate(
    *,
    doc_id: str,
    title: str,
    industry_tags: list[str],
    domain_tags: list[str],
    primary_intent: list[str],
    chunk_text: str,
    retrieval_text: str | None = None,
    section_title: str = "Advertising Requirements",
    section_path: list[str] | None = None,
    score_bias: float = 0.0,
    embedding_vector: list[float] | None = None,
    model_name: str = "deterministic-sha256-v1",
    has_marketing_relevance: bool = True,
    marketing_relevance_score: float = 1.0,
    negative_tokens: list[str] | None = None,
    occupation_tags: list[str] | None = None,
    audience_tags: list[str] | None = None,
    service_tags: list[str] | None = None,
) -> RetrievalCandidate:
    return RetrievalCandidate(
        doc_id=doc_id,
        source_path=f"Data/{doc_id}.pdf",
        title=title,
        authority="Regulator",
        section_path=section_path or ["Chapter I", "Advertising"],
        section_label="Section 1",
        section_title=section_title,
        rule_text=chunk_text,
        content=f"{section_title} {chunk_text}",
        chunk_text=chunk_text,
        retrieval_text=retrieval_text or chunk_text,
        context_text="",
        parser_confidence=0.95,
        industry_tags=industry_tags,
        sub_industry_tags=[],
        occupation_tags=occupation_tags or [],
        audience_tags=audience_tags or [],
        domain_tags=domain_tags,
        risk_tags=[],
        service_tags=service_tags or [],
        content_applicability=["advertising"],
        country_tags=["india"],
        primary_intent=primary_intent,
        negative_tokens=negative_tokens or [],
        semantic_anchor_tokens=[],
        has_marketing_relevance=has_marketing_relevance,
        marketing_relevance_score=marketing_relevance_score,
        embedding_vector=embedding_vector,
        embedding_model=model_name,
        score_bias=score_bias,
    )


class RetrievalEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.request = RetrievalRequest(
            industry="Banking Financial Services",
            occupation="Bank Manager",
            description="Promoting a digital lending app with annual percentage rate disclosures",
            audience="borrowers",
            product="digital lending app",
            services=["loan origination", "interest rate promotion"],
            brand_name="Acme Finance",
            top_k=5,
        )

    def test_builds_canonical_profile_and_query_terms(self) -> None:
        engine = RetrievalEngine(repository=FakeRepository([]))

        profile = engine.build_profile(self.request)

        self.assertIn("financial_services", profile.industry_tags)
        self.assertIn("banking", profile.industry_tags)
        self.assertIn("lending", profile.industry_tags)
        self.assertIn("advertising_compliance", profile.domain_tags)
        self.assertIn("consumer_protection", profile.domain_tags)
        self.assertIn("financial_services_regulation", profile.domain_tags)
        self.assertIn("claims_regulation", profile.domain_tags)
        self.assertIn("misleading_claims", profile.risk_tags)
        self.assertIn("substantiation_required", profile.risk_tags)
        self.assertIn("lending", profile.service_tags)
        self.assertIn("borrowers", profile.audience_tags)
        self.assertIn("misleading", profile.tokens)
        self.assertIn("claims", profile.tokens)
        self.assertIn("disclosure", profile.tokens)
        self.assertLessEqual(len(profile.tokens), 10)
        self.assertLessEqual(len(profile.bigrams), 8)
        self.assertLessEqual(len(profile.trigrams), 5)

    def test_build_profile_uses_industry_signal_term(self) -> None:
        engine = RetrievalEngine(repository=FakeRepository([]))
        profile = engine.build_profile(
            RetrievalRequest(
                industry="Medical",
                occupation="Multispeciality Hospital",
                description="Promoting hospital services with patient disclosures",
                audience="patients",
                product="healthcare services",
                services=["diagnostics"],
                brand_name="Trisha Hospital",
                top_k=5,
            )
        )

        self.assertIn("healthcare provider", profile.embedding_query_text)
        self.assertIn("healthcare_regulation", profile.domain_tags)
        self.assertNotIn("hospital", profile.tokens)

    def test_builds_finance_signal_query_terms(self) -> None:
        engine = RetrievalEngine(repository=FakeRepository([]))
        profile = engine.build_profile(
            RetrievalRequest(
                industry="Financial Services",
                occupation="Founder",
                description=(
                    "A neobank offering instant loan approvals, credit, interest savings, fees, charges, "
                    "and disclosure-heavy marketing."
                ),
                audience="Gig economy workers and consumers",
                product="Digital lending and wallet app",
                services=["lending", "payments", "wallet", "Alternative credit scoring", "P2P transfers", "High-yield savings"],
                brand_name="Acme Neobank",
                top_k=5,
            )
        )

        self.assertIn("financial_services", profile.industry_tags)
        self.assertIn("banking", profile.industry_tags)
        self.assertIn("lending", profile.service_tags)
        self.assertIn("payments", profile.service_tags)
        self.assertIn("wallet", profile.service_tags)
        self.assertIn("savings", profile.service_tags)
        self.assertIn("credit_scoring", profile.service_tags)
        self.assertIn("misleading_claims", profile.risk_tags)
        self.assertIn("substantiation_required", profile.risk_tags)
        self.assertIn("returns_claims", profile.risk_tags)
        self.assertIn("consumers", profile.audience_tags)
        self.assertIn("borrowers", profile.audience_tags)
        self.assertIn("instant", profile.claim_tags)
        self.assertIn("high_yield", profile.claim_tags)
        self.assertIn("loan", profile.tokens)
        self.assertIn("credit", profile.tokens)
        self.assertIn("interest", profile.tokens)
        self.assertIn("fees", profile.tokens)
        self.assertIn("charges", profile.tokens)
        self.assertIn("disclosure", profile.embedding_query_text)
        self.assertIn("misleading claims", profile.embedding_query_text)
        self.assertIn("financial_services_regulation", profile.domain_tags)

    def test_filters_non_marketing_and_mismatched_candidates(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="good-doc",
                    title="Advertising Code",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text="Advertisements must not make misleading claims and must clearly disclose material terms.",
                ),
                make_candidate(
                    doc_id="admin-doc",
                    title="Administrative Powers",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["banking_conduct_compliance"],
                    primary_intent=["operational_compliance"],
                    chunk_text="The authority may inspect records and appoint officers for administrative supervision.",
                    section_title="Administrative Procedures",
                    has_marketing_relevance=False,
                    marketing_relevance_score=0.0,
                ),
                make_candidate(
                    doc_id="wrong-industry",
                    title="Food Claims",
                    industry_tags=["food_beverages"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    chunk_text="Advertisements must not mislead consumers about product benefits.",
                    has_marketing_relevance=False,
                    marketing_relevance_score=0.0,
                ),
            ]
        )
        engine = RetrievalEngine(repository=repository)

        response = engine.retrieve(self.request)

        self.assertEqual(response.count, 1)
        self.assertEqual([result.doc_id for result in response.results], ["good-doc"])

    def test_allows_audience_match_without_service_overlap(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="audience-only",
                    title="Patient Disclosure Rule",
                    industry_tags=["healthcare"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    audience_tags=["patients"],
                    chunk_text="Advertisements must clearly disclose treatment outcomes to patients.",
                )
            ]
        )
        engine = RetrievalEngine(repository=repository)

        response = engine.retrieve(
            RetrievalRequest(
                industry="Medical",
                occupation="Multispeciality Hospital",
                description="Promoting hospital services with patient disclosures",
                audience="patients",
                product="healthcare services",
                services=["diagnostics"],
                brand_name="Trisha Hospital",
                top_k=5,
            )
        )

        self.assertEqual(response.count, 1)
        self.assertEqual(response.results[0].doc_id, "audience-only")

    def test_scores_token_bigram_and_trigram_matches(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="token-doc",
                    title="APR Advertising Rule",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text="Advertisements must not make misleading claims and must clearly disclose material terms in all promotions.",
                )
            ]
        )
        engine = RetrievalEngine(repository=repository)

        response = engine.retrieve(self.request)

        self.assertEqual(response.count, 1)
        self.assertIn("misleading", response.results[0].matched_terms)
        self.assertIn("claims", response.results[0].matched_terms)
        self.assertGreater(response.results[0].score, 0.0)

    def test_applies_negative_token_exclusion(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="excluded-doc",
                    title="Excluded",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    chunk_text="Advertisements must not make misleading claims.",
                    negative_tokens=["misleading claims"],
                ),
                make_candidate(
                    doc_id="included-doc",
                    title="Included",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text="Advertisements must clearly disclose material terms and must not make misleading claims.",
                ),
            ]
        )
        engine = RetrievalEngine(repository=repository)

        response = engine.retrieve(self.request)

        self.assertEqual([result.doc_id for result in response.results], ["included-doc"])

    def test_deduplicates_same_rule_from_same_section(self) -> None:
        duplicate_text = "Advertisements must not make misleading claims and must clearly disclose material terms."
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="doc-1",
                    title="Rulebook",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text=duplicate_text,
                    score_bias=0.2,
                ),
                make_candidate(
                    doc_id="doc-1",
                    title="Rulebook",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text=duplicate_text,
                    score_bias=0.1,
                ),
            ]
        )
        engine = RetrievalEngine(repository=repository)

        response = engine.retrieve(self.request)

        self.assertEqual(response.count, 1)

    def test_uses_embedding_ranking_when_provider_is_available(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="dense-best",
                    title="Best Match",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text="Advertisements must not make misleading claims and must clearly disclose material terms.",
                    embedding_vector=[1.0, 0.0],
                ),
                make_candidate(
                    doc_id="dense-worse",
                    title="Worse Match",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text="Advertisements must not make misleading claims and must clearly disclose material terms.",
                    embedding_vector=[0.0, 1.0],
                ),
            ]
        )
        query_text = RetrievalEngine(repository=repository).build_profile(self.request).embedding_query_text
        provider = StubEmbeddingProvider(vectors_by_query={query_text: [1.0, 0.0]})
        engine = RetrievalEngine(
            repository=repository,
            embedding_providers={"deterministic-sha256-v1": provider},
        )

        response = engine.retrieve(self.request)

        self.assertEqual(response.results[0].doc_id, "dense-best")
        self.assertGreaterEqual(response.results[0].confidence_score, response.results[1].confidence_score)

    def test_prefers_healthcare_specific_rules_over_generic_advertising_rules(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="generic-ad",
                    title="Generic Advertising Rule",
                    industry_tags=["healthcare"],
                    domain_tags=["advertising_compliance", "consumer_protection"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["business_owner"],
                    audience_tags=["patients"],
                    service_tags=["hospital_services"],
                    section_title="Health and Nutrition Advertising",
                    chunk_text="Health and nutrition advertisements must disclose endorsements and sponsorships.",
                    embedding_vector=[0.2, 0.8],
                ),
                make_candidate(
                    doc_id="healthcare-med",
                    title="Medical Claims Rule",
                    industry_tags=["healthcare"],
                    domain_tags=["healthcare_regulation", "consumer_protection"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["doctor"],
                    audience_tags=["patients"],
                    service_tags=["hospital_services"],
                    section_title="Medical Claims",
                    chunk_text="Medical claims must be supported by evidence and must not guarantee cure or treatment outcomes.",
                    embedding_vector=[1.0, 0.0],
                ),
            ]
        )
        query = RetrievalRequest(
            industry="Medical",
            occupation="Hospital",
            description="Advertising treatment outcomes for patients",
            audience="patients",
            product="hospital services",
            services=["diagnostics", "hospital services"],
            brand_name="Trisha Hospital",
            top_k=5,
        )
        query_text = RetrievalEngine(repository=repository).build_profile(query).embedding_query_text
        provider = StubEmbeddingProvider(vectors_by_query={query_text: [1.0, 0.0]})
        engine = RetrievalEngine(
            repository=repository,
            embedding_providers={"deterministic-sha256-v1": provider},
        )

        response = engine.retrieve(query)

        self.assertGreaterEqual(response.count, 2)
        self.assertEqual(response.results[0].doc_id, "healthcare-med")
        self.assertIn("medical", response.results[0].matched_terms)
        self.assertIn("claims", response.results[0].matched_terms)

    def test_returns_results_without_embedding_provider(self) -> None:
        repository = FakeRepository(
            [
                make_candidate(
                    doc_id="sparse-only",
                    title="Sparse Rule",
                    industry_tags=["banking_financial_services"],
                    domain_tags=["advertising"],
                    primary_intent=["advertising_compliance"],
                    occupation_tags=["bank_manager"],
                    audience_tags=["borrowers"],
                    service_tags=["digital_lending_app"],
                    chunk_text="Advertisements must not make misleading claims and must clearly disclose material terms.",
                    embedding_vector=[1.0, 0.0],
                )
            ]
        )
        engine = RetrievalEngine(repository=repository, embedding_providers={})

        response = engine.retrieve(self.request)

        self.assertEqual(response.count, 1)
        self.assertGreater(response.results[0].score, 0.0)

    def test_returns_empty_response_when_no_candidates_match(self) -> None:
        repository = FakeRepository([])
        engine = RetrievalEngine(repository=repository)

        response = engine.retrieve(self.request)

        self.assertEqual(response.count, 0)
        self.assertEqual(response.results, [])


if __name__ == "__main__":
    unittest.main()
