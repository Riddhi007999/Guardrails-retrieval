from __future__ import annotations

import math
from collections.abc import Iterable

from guardrails_ingestion.tokenization import Tokenizer

from .constants import ACTIONABILITY_TERMS, ADMIN_SECTION_HINTS, MARKETING_DOMAIN_HINTS, SECTION_BOOST_HINTS
from .features import compute_chunk_features
from .models import RetrievalCandidate, RetrievalProfile
from .normalization import canonicalize_tag, normalize_phrase, unique_preserve_order


_TOKENIZER = Tokenizer()


def cosine_similarity(left: list[float] | None, right: list[float] | None) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    numerator = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return max(0.0, numerator / (left_norm * right_norm))


def metadata_score(profile: RetrievalProfile, candidate: RetrievalCandidate) -> float:
    score = 0.0
    score += overlap_ratio(profile.industry_tags, candidate.industry_tags + candidate.sub_industry_tags) * 0.32
    score += overlap_ratio(profile.domain_tags, candidate.domain_tags) * 0.22
    score += overlap_ratio(profile.risk_tags, candidate.risk_tags) * 0.18
    score += overlap_ratio(profile.primary_intent, candidate.primary_intent) * 0.12
    score += overlap_ratio(profile.service_tags, candidate.service_tags) * 0.08
    score += overlap_ratio(profile.audience_tags, candidate.audience_tags) * 0.05
    score += overlap_ratio(profile.occupation_tags, candidate.occupation_tags) * 0.03
    return min(score, 1.0)


def matched_terms(profile: RetrievalProfile, candidate: RetrievalCandidate) -> list[str]:
    lexical = _TOKENIZER.tokenize(normalize_phrase(candidate.retrieval_text or candidate.chunk_text or candidate.content))
    candidate_tokens = set(lexical.tokens_normalized)
    candidate_bigrams = set(lexical.bigrams_normalized)
    candidate_trigrams = set(lexical.trigrams_normalized)
    matches = [
        *[token for token in profile.tokens if token in candidate_tokens],
        *[bigram for bigram in profile.bigrams if bigram in candidate_bigrams],
        *[trigram for trigram in profile.trigrams if trigram in candidate_trigrams],
    ]
    return unique_preserve_order(matches)


def lexical_score(profile: RetrievalProfile, candidate: RetrievalCandidate) -> tuple[float, list[str]]:
    terms = matched_terms(profile, candidate)
    if not terms:
        return 0.0, []
    token_matches = len([term for term in terms if " " not in term])
    bigram_matches = len([term for term in terms if term.count(" ") == 1])
    trigram_matches = len([term for term in terms if term.count(" ") >= 2])
    numerator = token_matches + (bigram_matches * 1.5) + (trigram_matches * 2.0)
    denominator = max(1.0, len(profile.tokens) + (len(profile.bigrams) * 1.5) + (len(profile.trigrams) * 2.0))
    return min(numerator / denominator, 1.0), terms


def actionability_score(candidate: RetrievalCandidate) -> float:
    features = compute_chunk_features(
        section_title=candidate.section_title,
        section_path=candidate.section_path,
        chunk_text=candidate.rule_text,
        context_text=candidate.context_text,
    )
    text = normalize_phrase(" ".join([candidate.section_title, candidate.content, candidate.rule_text]))
    directive_hits = sum(1 for term in ACTIONABILITY_TERMS if term in text)
    lexical_score = min(directive_hits / 4.0, 1.0)
    return min(1.0, max(features["communication_relevance_score"], lexical_score))


def section_score(candidate: RetrievalCandidate) -> float:
    features = compute_chunk_features(
        section_title=candidate.section_title,
        section_path=candidate.section_path,
        chunk_text=candidate.rule_text,
        context_text=candidate.context_text,
    )
    section_text = normalize_phrase(" ".join([candidate.section_title, *candidate.section_path]))
    boost_hits = sum(1 for term in SECTION_BOOST_HINTS if term in section_text)
    penalty_hits = sum(1 for term in ADMIN_SECTION_HINTS if term in section_text)
    score = min(boost_hits * 0.2, 1.0)
    if penalty_hits:
        score = max(0.0, score - min(penalty_hits * 0.2, 0.8))
    return max(score, float(features["communication_relevance_score"]) * 0.25)


def sector_alignment_score(profile: RetrievalProfile, candidate: RetrievalCandidate) -> float:
    profile_industries = {canonicalize_tag(value) for value in profile.industry_tags}
    candidate_industries = {canonicalize_tag(value) for value in candidate.industry_tags + candidate.sub_industry_tags}
    candidate_domains = {canonicalize_tag(value) for value in candidate.domain_tags}
    candidate_terms = normalize_phrase(" ".join([candidate.section_title, candidate.content, candidate.rule_text]))
    has_healthcare_anchor = any(term in candidate_terms for term in ("medical", "patient", "treatment", "clinical", "diagnosis", "therapy", "cure", "guarantee", "evidence", "substantiation"))
    has_generic_ad_anchor = any(term in candidate_terms for term in ("advertising", "endorsement", "sponsorship", "influencer", "promotion", "marketing"))
    score = 0.0

    if "healthcare" in profile_industries:
        if "healthcare" in candidate_industries:
            score += 0.20
        if "healthcare_regulation" in candidate_domains:
            score += 0.30
        if "consumer_protection" in candidate_domains or "disclosure" in candidate_domains:
            score += 0.10
        if has_healthcare_anchor:
            score += 0.28
        if has_generic_ad_anchor and not has_healthcare_anchor:
            score -= 0.45
        if "advertising_compliance" in candidate_domains or "marketing_compliance" in candidate_domains:
            score -= 0.20
        if "healthcare_regulation" not in candidate_domains and has_generic_ad_anchor:
            score -= 0.10

    if "financial_services" in profile_industries or "fintech" in profile_industries or "banking" in profile_industries:
        if any(domain in candidate_domains for domain in {"financial_services_regulation", "consumer_protection"}):
            score += 0.15
        if any(term in candidate_terms for term in ("loan", "credit", "interest", "apr", "fee", "fees", "charges", "returns", "yield", "disclosure")):
            score += 0.15

    if "healthcare" not in profile_industries and has_healthcare_anchor:
        score -= 0.10

    if any(term in candidate_terms for term in ("definition", "definitions", "for the purposes of", "administrative", "schedule", "forms")):
        score -= 0.20

    return max(-0.5, min(score, 0.5))


def confidence_from_score(score: float) -> float:
    bounded = max(0.0, min(score, 1.5))
    return round(min(1.0, bounded / 1.15), 6)


def candidate_is_marketing_relevant(candidate: RetrievalCandidate) -> bool:
    if candidate.has_marketing_relevance or candidate.marketing_relevance_score > 0.5:
        return True
    intents = {canonicalize_tag(value) for value in candidate.primary_intent}
    if any("advertising" in value or "marketing" in value or "communication" in value for value in intents):
        return True
    domains = {canonicalize_tag(value) for value in candidate.domain_tags}
    return any(any(hint in value for hint in MARKETING_DOMAIN_HINTS) for value in domains)


def candidate_is_excluded(profile: RetrievalProfile, candidate: RetrievalCandidate) -> bool:
    candidate_negatives = {normalize_phrase(token) for token in candidate.negative_tokens if token}
    profile_terms = set(profile.raw_phrases) | set(profile.tokens) | set(profile.bigrams) | set(profile.trigrams)
    return bool(candidate_negatives & profile_terms)


def overlap_ratio(left: Iterable[str], right: Iterable[str]) -> float:
    left_set = {canonicalize_tag(value) for value in left if value}
    right_set = {canonicalize_tag(value) for value in right if value}
    if not left_set or not right_set:
        return 0.0
    return len(left_set & right_set) / len(left_set)
