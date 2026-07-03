from __future__ import annotations

from .constants import ADMIN_SECTION_HINTS, SECTION_BOOST_HINTS
from .normalization import normalize_phrase


_PROHIBITION_TERMS = (
    "must not",
    "shall not",
    "may not",
    "prohibited",
    "not advertise",
    "not claim",
    "not represent",
    "not mislead",
)
_DISCLOSURE_TERMS = (
    "disclose",
    "disclosure",
    "disclaimer",
    "clear and conspicuous",
    "clearly disclose",
    "prominently disclose",
    "warning",
)
_SUBSTANTIATION_TERMS = (
    "substantiation",
    "substantiated",
    "evidence",
    "scientific evidence",
    "clinical evidence",
    "proof",
    "verifiable",
)
_CLAIM_TERMS = (
    "advertisement",
    "advertising",
    "claim",
    "claims",
    "marketing",
    "promotion",
    "representation",
)
_DEFINITION_TERMS = ("definition", "definitions", "for the purposes of", "means")


def compute_chunk_features(
    *,
    section_title: str,
    section_path: list[str],
    chunk_text: str,
    context_text: str,
) -> dict[str, bool | float]:
    section_text = normalize_phrase(" ".join([section_title, *section_path]))
    content_text = normalize_phrase(" ".join([section_title, context_text, chunk_text]))

    has_marketing_terms = any(term in content_text for term in SECTION_BOOST_HINTS)
    has_prohibition_terms = any(term in content_text for term in _PROHIBITION_TERMS)
    has_disclosure_terms = any(term in content_text for term in _DISCLOSURE_TERMS)
    has_substantiation_terms = any(term in content_text for term in _SUBSTANTIATION_TERMS)
    has_claim_terms = any(term in content_text for term in _CLAIM_TERMS)
    section_is_definition = any(term in section_text or term in content_text for term in _DEFINITION_TERMS)
    section_is_admin = any(term in section_text or term in content_text for term in ADMIN_SECTION_HINTS)

    score = 0.0
    if has_marketing_terms:
        score += 0.30
    if has_prohibition_terms:
        score += 0.20
    if has_disclosure_terms:
        score += 0.20
    if has_substantiation_terms:
        score += 0.15
    if has_claim_terms:
        score += 0.15
    if section_is_definition:
        score -= 0.25
    if section_is_admin:
        score -= 0.25

    return {
        "has_marketing_terms": has_marketing_terms,
        "has_prohibition_terms": has_prohibition_terms,
        "has_disclosure_terms": has_disclosure_terms,
        "has_substantiation_terms": has_substantiation_terms,
        "has_claim_terms": has_claim_terms,
        "section_is_definition": section_is_definition,
        "section_is_admin": section_is_admin,
        "communication_relevance_score": max(0.0, min(score, 1.0)),
    }
