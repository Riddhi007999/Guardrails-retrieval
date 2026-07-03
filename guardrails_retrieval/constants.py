from __future__ import annotations


DEFAULT_RETRIEVAL_QUERY = (
    "Generate structured regulatory guardrails for the given business context by extracting "
    "applicable rules using metadata filtering (industry, domain, risk), token-based matching "
    "(tokens, bigrams, trigrams), and embedding-based ranking, and return section-aware, legally "
    "complete rules with authority, section path, and confidence score."
)

MARKETING_INTENTS = {
    "advertising_and_marketing_compliance",
    "advertising_compliance",
    "advertising_disclosure",
    "advertising_regulation",
    "advertising_restrictions",
    "advertising_standards",
    "direct_advertising_regulation",
    "indirect_advertising_regulation",
    "marketing_and_advertising_compliance",
    "marketing_and_consumer_disclosure",
    "marketing_and_disclosure_compliance",
    "marketing_compliance",
    "marketing_disclosure_compliance",
    "marketing_regulation",
    "public_communications_and_marketing_compliance",
}

MARKETING_DOMAIN_HINTS = {
    "advertising",
    "advertisement",
    "branding",
    "claim",
    "communication",
    "consumer_protection",
    "disclosure",
    "endorsement",
    "influencer",
    "marketing",
    "misleading",
    "promotion",
    "publicity",
}

ACTIONABILITY_TERMS = {
    "must",
    "must not",
    "shall",
    "shall not",
    "required",
    "prohibited",
    "disclose",
    "disclosure",
    "substantiation",
    "evidence",
    "warning",
    "claim",
    "advertisement",
    "advertising",
    "promotion",
    "representation",
}

ADMIN_SECTION_HINTS = {
    "administration",
    "administrative",
    "authority",
    "definitions",
    "fees",
    "form",
    "forms",
    "inspection",
    "licence",
    "licensing",
    "procedure",
    "procedural",
    "schedule",
}

SECTION_BOOST_HINTS = {
    "advertising",
    "claim",
    "claims",
    "communication",
    "consumer",
    "disclosure",
    "endorsement",
    "marketing",
    "misleading",
    "promotion",
    "substantiation",
}
