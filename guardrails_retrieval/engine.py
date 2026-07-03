from __future__ import annotations

from typing import Any

from guardrails_ingestion.embeddings import DeterministicEmbeddingProvider, GeminiEmbeddingProvider

from .models import RankedCandidate, RetrievalCandidate, RetrievalProfile, RetrievalRequest, RetrievalResponse, RetrievalResult
from .normalization import canonical_tag_list, normalize_text, phrase_list, tokenize_query_terms, unique_preserve_order
from .repository import CandidateRepository
from .scoring import (
    actionability_score,
    candidate_is_excluded,
    candidate_is_marketing_relevant,
    confidence_from_score,
    cosine_similarity,
    lexical_score,
    metadata_score,
    section_score,
    sector_alignment_score,
)


class RetrievalEngine:
    _MAX_TOKENS = 10
    _MAX_BIGRAMS = 8
    _MAX_TRIGRAMS = 5

    def __init__(
        self,
        repository: CandidateRepository,
        *,
        embedding_providers: dict[str, Any] | None = None,
    ) -> None:
        self.repository = repository
        self.embedding_providers = embedding_providers or self._build_default_embedding_providers()

    def build_profile(self, request: RetrievalRequest) -> RetrievalProfile:
        from .parser import ContextParser
        parser = ContextParser()
        print(f"[DEBUG] [RetrievalEngine] Parsing business context using LLM...")
        parsed_data = parser.parse(request)
        print(f"[DEBUG] [RetrievalEngine] ContextParser Extracted Metadata: {parsed_data}")

        industry_tags = canonical_tag_list(parsed_data.get("industry_tags") or [])
        occupation_tags = canonical_tag_list(parsed_data.get("occupation_tags") or [])
        audience_tags = canonical_tag_list(parsed_data.get("audience_tags") or [])
        service_tags = canonical_tag_list(parsed_data.get("service_tags") or [])
        domain_tags = canonical_tag_list(parsed_data.get("domain_tags") or ["advertising_compliance", "consumer_protection"])
        claim_tags = canonical_tag_list(parsed_data.get("claim_tags") or [])
        risk_tags = canonical_tag_list(parsed_data.get("risk_tags") or [])
        intents = canonical_tag_list(parsed_data.get("intents") or ["marketing", "claims_review"])
        parser_tokens = [normalize_text(str(token)).replace("_", " ") for token in parsed_data.get("tokens") or []]
        embedding_query_text = normalize_text(str(parsed_data.get("embedding_query_text") or ""))

        semantic_terms = unique_preserve_order(
            term
            for term in [
                *industry_tags,
                *service_tags,
                *claim_tags,
                *risk_tags,
                *domain_tags,
                *parser_tokens,
            ]
            if term
        )
        if not embedding_query_text:
            embedding_query_text = normalize_text(" ".join(semantic_terms or [request.description]))

        tokens, bigrams, trigrams = tokenize_query_terms(embedding_query_text)
        if parser_tokens:
            tokens = unique_preserve_order([*parser_tokens, *tokens])
        tokens = tokens[: self._MAX_TOKENS]
        bigrams = bigrams[: self._MAX_BIGRAMS]
        trigrams = trigrams[: self._MAX_TRIGRAMS]
        raw_phrases = phrase_list([*semantic_terms, *tokens, *bigrams, *trigrams])

        return RetrievalProfile(
            industry_tags=industry_tags,
            occupation_tags=occupation_tags,
            audience_tags=audience_tags,
            service_tags=service_tags,
            domain_tags=domain_tags,
            claim_tags=claim_tags,
            risk_tags=risk_tags,
            primary_intent=intents,
            country_tags=["india"],
            tokens=tokens,
            bigrams=bigrams,
            trigrams=trigrams,
            raw_phrases=raw_phrases,
            embedding_query_text=embedding_query_text,
        )

    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        print(f"[DEBUG] [RetrievalEngine] Received RetrievalRequest: {request.model_dump()}")
        profile = self.build_profile(request)
        print(f"[DEBUG] [RetrievalEngine] Generated Context Profile: {profile}")
        
        candidates = self.repository.fetch_candidates_scoped(profile, limit=max(request.top_k * 10, request.top_k))
        print(f"[DEBUG] [RetrievalEngine] Fetched {len(candidates)} candidates from repository")

        if not candidates:
            print("[DEBUG] [RetrievalEngine] No candidates found, returning empty response")
            return RetrievalResponse(count=0, results=[])

        ranked = self._rank_candidates(profile, candidates)
        filtered_out = len(candidates) - len(ranked)
        print(f"[DEBUG] [RetrievalEngine] Filtered out {filtered_out} candidates in gating")
        print(f"[DEBUG] [RetrievalEngine] Ranked {len(ranked)} candidates")
        
        deduplicated = self._deduplicate(ranked)
        print(f"[DEBUG] [RetrievalEngine] Deduplicated to {len(deduplicated)} candidates")
        
        top_results = deduplicated[: request.top_k]
        print(f"[DEBUG] [RetrievalEngine] Returning top {len(top_results)} results")
        
        return RetrievalResponse(
            count=len(top_results),
            results=[
                RetrievalResult(
                    doc_id=item.candidate.doc_id,
                    source_path=item.candidate.source_path,
                    title=item.candidate.title,
                    authority=item.candidate.authority,
                    section_path=item.candidate.section_path,
                    section_label=item.candidate.section_label,
                    rule_text=item.candidate.rule_text,
                    content=item.candidate.content,
                    score=round(item.score, 6),
                    confidence_score=round(item.confidence_score, 6),
                    matched_terms=item.matched_terms,
                )
                for item in top_results
            ],
        )

    def _rank_candidates(self, profile: RetrievalProfile, candidates: list[RetrievalCandidate]) -> list[RankedCandidate]:
        embedding_cache: dict[str, list[float] | None] = {}
        ranked: list[RankedCandidate] = []
        for candidate in candidates:
            if not self._passes_gate(profile, candidate):
                continue

            sparse_score, matched_terms = lexical_score(profile, candidate)
            metadata_component = metadata_score(profile, candidate)
            actionability_component = actionability_score(candidate)
            section_component = section_score(candidate)
            sector_component = sector_alignment_score(profile, candidate)
            dense_component = self._dense_score(profile, candidate, cache=embedding_cache)

            if actionability_component < 0.1:
                continue

            final_score = (
                (metadata_component * 0.30)
                + (sparse_score * 0.30)
                + (dense_component * 0.15)
                + (actionability_component * 0.15)
                + (section_component * 0.05)
                + sector_component
                + (min(max(candidate.parser_confidence, 0.0), 1.0) * 0.03)
                + (min(max(candidate.marketing_relevance_score, 0.0), 1.0) * 0.02)
                + candidate.score_bias
            )
            confidence = confidence_from_score(final_score)
            ranked.append(
                RankedCandidate(
                    candidate=candidate,
                    score=final_score,
                    confidence_score=confidence,
                    matched_terms=matched_terms[:25],
                )
            )

        ranked.sort(key=lambda item: (item.score, item.confidence_score), reverse=True)
        return ranked

    def _passes_gate(self, profile: RetrievalProfile, candidate: RetrievalCandidate) -> bool:
        if not candidate_is_marketing_relevant(candidate):
            return False
        if candidate_is_excluded(profile, candidate):
            return False

        return True

    def _dense_score(
        self,
        profile: RetrievalProfile,
        candidate: RetrievalCandidate,
        *,
        cache: dict[str, list[float] | None],
    ) -> float:
        if not candidate.embedding_vector or not candidate.embedding_model:
            return 0.0

        provider = self._embedding_provider_for_model(candidate.embedding_model)
        if provider is None:
            return 0.0

        if candidate.embedding_model not in cache:
            try:
                cache[candidate.embedding_model] = provider.embed_query(profile.embedding_query_text)
            except Exception as e:
                print(f"[ERROR] Embedding failed for model {candidate.embedding_model}: {e}")
                cache[candidate.embedding_model] = None
        return cosine_similarity(cache[candidate.embedding_model], candidate.embedding_vector)

    def _embedding_provider_for_model(self, model_name: str) -> Any | None:
        if model_name in self.embedding_providers:
            return self.embedding_providers[model_name]
        if model_name.startswith("deterministic"):
            return self.embedding_providers.get("deterministic-sha256-v1")
        if model_name.startswith("gemini"):
            return self.embedding_providers.get(model_name) or self.embedding_providers.get("gemini-embedding-2")
        return None

    def _deduplicate(self, ranked: list[RankedCandidate]) -> list[RankedCandidate]:
        deduplicated: list[RankedCandidate] = []
        seen: set[tuple[str, tuple[str, ...], str]] = set()
        for item in ranked:
            key = (
                item.candidate.doc_id,
                tuple(item.candidate.section_path),
                item.candidate.rule_text[:200],
            )
            if key in seen:
                continue
            seen.add(key)
            deduplicated.append(item)
        return deduplicated

    def _build_default_embedding_providers(self) -> dict[str, Any]:
        providers: dict[str, Any] = {"deterministic-sha256-v1": DeterministicEmbeddingProvider()}
        try:
            gemini_provider = GeminiEmbeddingProvider.from_env()
        except Exception:
            gemini_provider = None
        if gemini_provider is not None:
            providers[gemini_provider.model_name] = gemini_provider
        return providers
