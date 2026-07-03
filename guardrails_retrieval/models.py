from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from .constants import DEFAULT_RETRIEVAL_QUERY


class RetrievalRequest(BaseModel):
    industry: str = Field(..., min_length=1)
    occupation: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    audience: str = Field(..., min_length=1)
    product: str = Field(..., min_length=1)
    services: list[str] = Field(..., min_length=1)
    brand_name: str = Field(..., min_length=1)
    query: str = Field(default=DEFAULT_RETRIEVAL_QUERY, min_length=1)
    top_k: int = Field(default=30, ge=1, le=100)


class RetrievalResult(BaseModel):
    doc_id: str
    source_path: str
    title: str
    authority: str
    section_path: list[str]
    section_label: str
    rule_text: str
    content: str
    score: float
    confidence_score: float
    matched_terms: list[str]


class RetrievalResponse(BaseModel):
    count: int
    results: list[RetrievalResult]


@dataclass(frozen=True)
class RetrievalProfile:
    industry_tags: list[str]
    occupation_tags: list[str]
    audience_tags: list[str]
    service_tags: list[str]
    domain_tags: list[str]
    claim_tags: list[str]
    risk_tags: list[str]
    primary_intent: list[str]
    country_tags: list[str]
    tokens: list[str]
    bigrams: list[str]
    trigrams: list[str]
    raw_phrases: list[str]
    embedding_query_text: str


@dataclass(frozen=True)
class RetrievalCandidate:
    doc_id: str
    source_path: str
    title: str
    authority: str
    section_path: list[str]
    section_label: str
    section_title: str
    rule_text: str
    content: str
    chunk_text: str
    retrieval_text: str
    context_text: str
    parser_confidence: float
    industry_tags: list[str]
    sub_industry_tags: list[str]
    occupation_tags: list[str]
    audience_tags: list[str]
    domain_tags: list[str]
    risk_tags: list[str]
    service_tags: list[str]
    content_applicability: list[str]
    country_tags: list[str]
    primary_intent: list[str]
    negative_tokens: list[str]
    semantic_anchor_tokens: list[str]
    has_marketing_relevance: bool = False
    marketing_relevance_score: float = 0.0
    embedding_vector: list[float] | None = None
    embedding_model: str = ""
    score_bias: float = 0.0
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RankedCandidate:
    candidate: RetrievalCandidate
    score: float
    confidence_score: float
    matched_terms: list[str]
