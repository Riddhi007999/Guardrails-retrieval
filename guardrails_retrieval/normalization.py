from __future__ import annotations

import re
from collections.abc import Iterable

from guardrails_ingestion.tokenization import Tokenizer


_SEPARATOR_RE = re.compile(r"[\s\-_/]+")
_NON_TAG_RE = re.compile(r"[^a-z0-9_]")
_WHITESPACE_RE = re.compile(r"\s+")
_UNDERSCORE_RE = re.compile(r"_+")
_STOPWORDS = {
    "a",
    "an",
    "and",
    "by",
    "for",
    "from",
    "given",
    "of",
    "or",
    "return",
    "the",
    "to",
    "using",
    "with",
}

_TOKENIZER = Tokenizer()
_CANONICAL_ALIASES = {
    "banking_financial_services": "financial_services",
    "digital_lending_fintech": "fintech",
}
_QUERY_TAG_ALIASES = {
    "financial_services": ("banking_financial_services",),
    "fintech": ("digital_lending_fintech",),
    "lending": ("digital_lending_apps", "digital_lending_fintech", "fair_lending_practices", "loan_recovery_agents_conduct"),
    "payments": ("credit_cards_payments", "payment_settlement_systems", "e_mandates_recurring_payments", "payment_system_grievance_redressal", "electronic_transaction_customer_protection"),
}


def normalize_text(value: str) -> str:
    lowered = value.strip().lower()
    return _WHITESPACE_RE.sub(" ", lowered).strip()


def normalize_phrase(value: str) -> str:
    cleaned = normalize_text(value).replace("_", " ")
    cleaned = _SEPARATOR_RE.sub(" ", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def canonicalize_tag(value: str) -> str:
    normalized = normalize_text(value)
    normalized = _SEPARATOR_RE.sub("_", normalized)
    normalized = _NON_TAG_RE.sub("", normalized)
    normalized = _UNDERSCORE_RE.sub("_", normalized)
    normalized = normalized.strip("_")
    return _CANONICAL_ALIASES.get(normalized, normalized)


def unique_preserve_order(values: Iterable[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def canonical_tag_list(values: Iterable[str]) -> list[str]:
    return unique_preserve_order(canonicalize_tag(value) for value in values if value and canonicalize_tag(value))


def expand_tag_aliases(values: Iterable[str]) -> list[str]:
    expanded: list[str] = []
    for value in canonical_tag_list(values):
        expanded.append(value)
        expanded.extend(_QUERY_TAG_ALIASES.get(value, ()))
    return unique_preserve_order(expanded)


def phrase_list(values: Iterable[str]) -> list[str]:
    return unique_preserve_order(normalize_phrase(value) for value in values if value and normalize_phrase(value))


def tokenize_query_terms(text: str) -> tuple[list[str], list[str], list[str]]:
    lexical = _TOKENIZER.tokenize(normalize_text(text))
    tokens = unique_preserve_order(token for token in lexical.tokens_normalized if token not in _STOPWORDS)
    bigrams = unique_preserve_order(bigram for bigram in lexical.bigrams_normalized if _keep_ngram(bigram))
    trigrams = unique_preserve_order(trigram for trigram in lexical.trigrams_normalized if _keep_ngram(trigram))
    return tokens, bigrams, trigrams


def _keep_ngram(value: str) -> bool:
    parts = value.split()
    return any(part not in _STOPWORDS for part in parts)
