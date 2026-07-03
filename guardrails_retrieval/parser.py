from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any

from .models import RetrievalRequest
from .normalization import canonical_tag_list, normalize_phrase, normalize_text, unique_preserve_order


logger = logging.getLogger(__name__)

_PRIMARY_INDUSTRY_RULES: list[tuple[tuple[str, ...], str]] = [
    (("hospital", "clinic", "medical", "healthcare", "treatment", "surgery", "patient", "diagnostic"), "healthcare"),
    (("neobank", "bank", "banking", "loan", "credit", "lending", "nbfc", "interest"), "financial_services"),
    (("wallet", "payments", "p2p", "fintech"), "fintech"),
    (("insurance",), "insurance"),
    (("privacy", "personal data", "data protection"), "data_protection"),
    (("software", "saas", "platform", "technology", "ai"), "technology"),
    (("advertising", "ad agency", "marketing agency", "brand campaign"), "advertising"),
    (("school", "college", "university", "education", "coaching"), "education"),
    (("consumer goods", "fmcg", "packaged goods"), "consumer_goods"),
    (("property", "real estate"), "real_estate"),
    (("gaming", "betting", "casino"), "gaming"),
    (("consulting", "law firm", "accounting", "professional services"), "professional_services"),
]

_INDUSTRY_TAG_MAP: dict[str, list[str]] = {
    "healthcare": ["healthcare", "medical", "clinical"],
    "financial_services": ["financial_services", "banking", "lending"],
    "fintech": ["fintech", "payments", "wallet"],
    "insurance": ["insurance"],
    "technology": ["technology"],
    "data_protection": ["data_protection"],
    "advertising": ["advertising"],
    "education": ["education"],
    "consumer_goods": ["consumer_goods"],
    "real_estate": ["real_estate"],
    "gaming": ["gaming"],
    "professional_services": ["professional_services"],
}

_DOMAIN_TAG_MAP: dict[str, list[str]] = {
    "healthcare": ["claims_regulation", "consumer_protection", "disclosure", "healthcare_regulation"],
    "financial_services": ["advertising_compliance", "marketing_compliance", "claims_regulation", "consumer_protection", "disclosure", "financial_services_regulation"],
    "fintech": ["advertising_compliance", "marketing_compliance", "claims_regulation", "consumer_protection", "disclosure", "financial_services_regulation"],
    "insurance": ["advertising_compliance", "claims_regulation", "consumer_protection", "disclosure"],
    "technology": ["advertising_compliance", "consumer_protection", "data_protection"],
    "data_protection": ["data_protection", "disclosure"],
    "advertising": ["advertising_compliance", "marketing_compliance", "claims_regulation", "consumer_protection", "disclosure"],
    "education": ["advertising_compliance", "claims_regulation", "consumer_protection", "disclosure"],
    "consumer_goods": ["advertising_compliance", "claims_regulation", "consumer_protection", "disclosure"],
    "real_estate": ["advertising_compliance", "claims_regulation", "consumer_protection", "disclosure"],
    "gaming": ["advertising_compliance", "claims_regulation", "consumer_protection", "disclosure"],
    "professional_services": ["advertising_compliance", "claims_regulation", "consumer_protection", "disclosure"],
}

_SERVICE_RULES: list[tuple[tuple[str, ...], list[str]]] = [
    (("diagnostic", "diagnostics", "imaging", "lab"), ["diagnostics"]),
    (("surgery", "operation"), ["surgery"]),
    (("treatment", "therapy", "care"), ["treatment"]),
    (("consultation", "consulting", "teleconsultation", "telemedicine"), ["consultation"]),
    (("hospital", "clinic", "healthcare services"), ["hospital_services"]),
    (("loan", "lending", "credit", "repayment", "emi"), ["lending"]),
    (("payments", "payment", "transfer", "upi", "p2p"), ["payments"]),
    (("wallet", "digital wallet", "e wallet"), ["wallet"]),
    (("savings", "deposit", "yield"), ["savings"]),
    (("credit scoring", "alternative data", "credit assessment"), ["credit_scoring"]),
]

_AUDIENCE_RULES: list[tuple[tuple[str, ...], str]] = [
    (("patient", "patients", "caregiver", "family"), "patients"),
    (("consumer", "consumers", "customer", "customers", "public"), "consumers"),
    (("borrower", "borrowers", "loan applicant", "loan", "loans", "lending", "credit"), "borrowers"),
    (("investor", "investors"), "investors"),
    (("user", "users"), "users"),
    (("minor", "minors", "child", "children"), "minors"),
    (("elderly", "senior"), "elderly"),
]

_CLAIM_RULES: list[tuple[tuple[str, ...], str]] = [
    (("advanced", "state of the art", "cutting edge"), "advanced"),
    (("trusted", "trust", "secure", "safe"), "trust"),
    (("high yield", "high-yield"), "high_yield"),
    (("instant", "fast approval", "quick approval"), "instant"),
    (("best", "best in class", "leading"), "superiority"),
]

_RISK_TAG_MAP: dict[str, list[str]] = {
    "advanced": ["performance_claims"],
    "trust": ["substantiation_required"],
    "high_yield": ["returns_claims", "substantiation_required"],
    "instant": ["misleading_claims"],
    "superiority": ["misleading_claims", "substantiation_required"],
}

_HEALTHCARE_RISK_TERMS = ("treatment", "clinical", "medical", "patient", "outcome", "cure", "guarantee")
_FINANCE_RISK_TERMS = ("loan", "credit", "interest", "fees", "charges", "returns", "yield")

_TOKEN_RULES: dict[str, list[str]] = {
    "healthcare": ["medical", "patient", "treatment", "clinical", "diagnosis", "therapy", "evidence", "substantiation", "misleading", "claims", "disclosure"],
    "financial_services": ["loan", "credit", "interest", "fees", "charges", "returns", "misleading", "advertising", "claims", "disclosure"],
    "fintech": ["payments", "wallet", "loan", "credit", "fees", "disclosure", "misleading", "advertising", "claims"],
}


class ContextParser:
    def __init__(self, api_key: str = "") -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self.model = "gemini-1.5-flash"
        self.endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        self.use_llm = os.environ.get("ENABLE_CONTEXT_LLM", "").strip().lower() in {"1", "true", "yes", "on"}

    def parse(self, request: RetrievalRequest) -> dict[str, Any]:
        deterministic = self._deterministic_parse(request)
        if not self.use_llm or not self.api_key:
            return deterministic

        try:
            llm_profile = self._parse_with_llm(request)
            return self._merge_profiles(deterministic, llm_profile)
        except Exception as exc:
            logger.warning("ContextParser LLM extraction failed: %s", exc)
            return deterministic

    def _parse_with_llm(self, request: RetrievalRequest) -> dict[str, Any]:
        prompt = f"""# ROLE
You are a Retrieval Profile Generator for a regulatory guardrails system.
Your task is to transform a business context into a structured retrieval profile.

---

# CORE OBJECTIVE
Your output will directly control which documents are retrieved from the database.
Precision > creativity
Canonical tags > descriptive text

---

# CRITICAL RULES
1. NEVER generate long phrases
2. NEVER copy sentences from input
3. NEVER include names, locations, or years
4. NEVER invent new taxonomy
5. ALWAYS normalize to generic reusable terms
6. ALL outputs must be usable for database matching

---

# INPUT CONTEXT
Industry: {request.industry}
Occupation: {request.occupation}
Description: {request.description}
Audience: {request.audience}
Product: {request.product}
Services: {", ".join(request.services)}

---

# STEP-BY-STEP WORKFLOW

1. IDENTIFY PRIMARY INDUSTRY (STRICT): Choose one primary industry from: healthcare, financial_services, fintech, insurance, technology, data_protection, advertising, education, consumer_goods, real_estate, gaming, professional_services.
2. INDUSTRY TAGS: Generate canonical tags (e.g., healthcare, medical, clinical).
3. SUB-INDUSTRY TAGS: More specific classification (e.g., hospital, clinic, diagnostics, fintech, lending, payments).
4. OCCUPATION TAGS: Map to roles involved (e.g., doctor, hospital_administrator, lender, financial_service_provider).
5. SERVICE TAGS: Extract normalized services (1-2 words only).
6. AUDIENCE TAGS: Collapse into canonical categories (e.g., patients, consumers, borrowers, users).
7. CLAIM TAGS: Extract ONLY marketing claims (e.g., advanced, trust, instant, high_yield).
8. RISK TAGS: Map claims to compliance risks (e.g., performance_claims, substantiation_required, false_medical_claims, returns_claims).
9. RETRIEVAL TOKENS: Generate high-signal keyword tokens (e.g., medical, patient, treatment, loan, interest, misleading, claims, disclosure).
10. EMBEDDING QUERY: Generate ONE clean semantic query starting with the industry and compliance intent.

---

# OUTPUT FORMAT (STRICT JSON)
{{
  "industry_tags": [],
  "sub_industry_tags": [],
  "occupation_tags": [],
  "service_tags": [],
  "audience_tags": [],
  "claim_tags": [],
  "risk_tags": [],
  "tokens": [],
  "embedding_query_text": ""
}}"""
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"response_mime_type": "application/json"},
        }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            body = json.loads(response.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
        if text.startswith("```json"):
            text = text.replace("```json", "", 1).strip()
        if text.endswith("```"):
            text = text[:-3].strip()
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response did not return a JSON object.")
        return parsed

    def _deterministic_parse(self, request: RetrievalRequest) -> dict[str, Any]:
        text = normalize_phrase(
            " ".join(
                [
                    request.industry,
                    request.occupation,
                    request.description,
                    request.audience,
                    request.product,
                    *request.services,
                ]
            )
        )
        primary_industry = self._primary_industry(text)
        industry_tags = list(_INDUSTRY_TAG_MAP[primary_industry])
        domain_tags = list(_DOMAIN_TAG_MAP[primary_industry])
        service_tags = self._service_tags(text, primary_industry)
        audience_tags = self._audience_tags(text)
        claim_tags = self._claim_tags(text)
        risk_tags = self._risk_tags(text, primary_industry, claim_tags)
        tokens = self._tokens(text, primary_industry, service_tags, claim_tags)
        embedding_query_text = normalize_text(self._embedding_query_text(primary_industry, service_tags, claim_tags, risk_tags))

        return {
            "industry_tags": unique_preserve_order(industry_tags),
            "occupation_tags": [],
            "domain_tags": unique_preserve_order(domain_tags),
            "service_tags": unique_preserve_order(service_tags),
            "audience_tags": unique_preserve_order(audience_tags),
            "claim_tags": unique_preserve_order(claim_tags),
            "risk_tags": unique_preserve_order(risk_tags),
            "tokens": unique_preserve_order(tokens)[:10],
            "embedding_query_text": embedding_query_text,
            "intents": ["marketing", "claims_review"],
        }

    def _merge_profiles(self, base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
        merged = dict(base)
        for field in ("industry_tags", "domain_tags", "service_tags", "audience_tags", "claim_tags", "risk_tags", "tokens"):
            merged[field] = unique_preserve_order(
                [*self._normalize_field(field, merged.get(field, [])), *self._normalize_field(field, extra.get(field, []))]
            )
        embedding_query = normalize_phrase(str(extra.get("embedding_query_text") or "")).strip()
        if embedding_query:
            merged["embedding_query_text"] = embedding_query
        return merged

    def _normalize_field(self, field: str, values: Any) -> list[str]:
        if field == "tokens":
            return unique_preserve_order(self._normalize_token(str(value)) for value in values or [] if self._normalize_token(str(value)))
        normalized: list[str] = []
        for value in values or []:
            canonical = self._canonical_field_value(field, normalize_phrase(str(value)))
            if canonical:
                normalized.append(canonical)
        return unique_preserve_order(normalized)

    def _canonical_field_value(self, field: str, value: str) -> str | None:
        mapping: dict[str, set[str]] = {
            "industry_tags": {
                "healthcare", "medical", "clinical", "financial_services", "banking", "lending", "fintech", "payments", "wallet",
                "insurance", "technology", "data_protection", "advertising", "education", "consumer_goods", "real_estate", "gaming", "professional_services",
            },
            "domain_tags": {
                "advertising_compliance", "marketing_compliance", "consumer_protection", "disclosure", "claims_regulation", "data_protection",
                "financial_services_regulation", "healthcare_regulation",
            },
            "service_tags": {
                "diagnostics", "surgery", "treatment", "consultation", "hospital_services", "lending", "payments", "wallet", "savings", "credit_scoring",
            },
            "audience_tags": {"patients", "consumers", "borrowers", "investors", "users", "minors", "elderly"},
            "claim_tags": {"advanced", "trust", "high_yield", "instant", "superiority"},
            "risk_tags": {"performance_claims", "returns_claims", "misleading_claims", "substantiation_required", "false_medical_claims"},
        }
        candidate = re.sub(r"[^a-z0-9_ ]", "", value).strip().replace(" ", "_")
        if candidate in mapping.get(field, set()):
            return candidate
        return None

    def _primary_industry(self, text: str) -> str:
        for phrases, industry in _PRIMARY_INDUSTRY_RULES:
            if any(self._contains_phrase(text, phrase) for phrase in phrases):
                return industry
        return "advertising"

    def _service_tags(self, text: str, primary_industry: str) -> list[str]:
        output: list[str] = []
        for phrases, tags in _SERVICE_RULES:
            if any(self._contains_phrase(text, phrase) for phrase in phrases):
                output.extend(tags)
        if primary_industry == "healthcare" and not output:
            output.append("hospital_services")
        if primary_industry in {"financial_services", "fintech"} and not output:
            output.append("lending")
        return unique_preserve_order(output)

    def _audience_tags(self, text: str) -> list[str]:
        output: list[str] = []
        for phrases, tag in _AUDIENCE_RULES:
            if any(self._contains_phrase(text, phrase) for phrase in phrases):
                output.append(tag)
        return output or ["consumers"]

    def _claim_tags(self, text: str) -> list[str]:
        output: list[str] = []
        for phrases, tag in _CLAIM_RULES:
            if any(self._contains_phrase(text, phrase) for phrase in phrases):
                output.append(tag)
        if self._contains_any(text, ("trusted", "trust")) and "trust" not in output:
            output.append("trust")
        return unique_preserve_order(output)

    def _risk_tags(self, text: str, primary_industry: str, claim_tags: list[str]) -> list[str]:
        output: list[str] = []
        for claim_tag in claim_tags:
            output.extend(_RISK_TAG_MAP.get(claim_tag, []))
        if primary_industry in {"healthcare", "financial_services", "fintech"}:
            output.append("misleading_claims")
        if self._contains_any(text, ("misleading", "false", "deceptive", "guaranteed", "guarantee")):
            output.append("misleading_claims")
        if self._contains_any(text, ("evidence", "substantiated", "proven", "clinical proof", "scientific")):
            output.append("substantiation_required")
        if primary_industry == "healthcare" and self._contains_any(text, _HEALTHCARE_RISK_TERMS):
            output.append("false_medical_claims")
        if primary_industry in {"financial_services", "fintech"} and self._contains_any(text, _FINANCE_RISK_TERMS):
            output.append("substantiation_required")
        return unique_preserve_order(output)

    def _tokens(self, text: str, primary_industry: str, service_tags: list[str], claim_tags: list[str]) -> list[str]:
        output = list(_TOKEN_RULES.get(primary_industry, ["advertising", "claims", "misleading", "disclosure"]))
        service_token_map = {
            "diagnostics": "diagnosis",
            "surgery": "treatment",
            "treatment": "treatment",
            "consultation": "clinical",
            "hospital_services": "patient",
            "lending": "loan",
            "payments": "payments",
            "wallet": "wallet",
            "savings": "returns",
            "credit_scoring": "credit",
        }
        claim_token_map = {
            "advanced": "clinical",
            "trust": "evidence",
            "high_yield": "returns",
            "instant": "misleading",
            "superiority": "claims",
        }
        output.extend(service_token_map[tag] for tag in service_tags if tag in service_token_map)
        output.extend(claim_token_map[tag] for tag in claim_tags if tag in claim_token_map)
        return unique_preserve_order(output)

    def _embedding_query_text(
        self,
        primary_industry: str,
        service_tags: list[str],
        claim_tags: list[str],
        risk_tags: list[str],
    ) -> str:
        if primary_industry == "healthcare":
            return (
                "Healthcare provider promoting medical services and patient care. "
                "Retrieve regulations governing medical claims, patient communication, cure or guarantee restrictions, "
                "evidence requirements, and disclosure obligations."
            )
        if primary_industry in {"financial_services", "fintech"}:
            return (
                "Financial services provider promoting lending, payments, and savings. "
                "Retrieve regulations governing financial advertising, misleading claims, disclosure obligations, "
                "substantiation requirements, and consumer communications."
            )
        claims_text = ", ".join(tag.replace("_", " ") for tag in claim_tags) or "marketing claims"
        risks_text = ", ".join(tag.replace("_", " ") for tag in risk_tags) or "misleading claims"
        return (
            f"{primary_industry.replace('_', ' ').title()} business promoting {claims_text}. "
            f"Retrieve regulations governing advertising, {risks_text}, and disclosure obligations."
        )

    def _normalize_token(self, value: str) -> str:
        token = normalize_phrase(value)
        if not token or len(token.split()) > 2:
            return ""
        return token.replace(" ", "_")

    def _contains_phrase(self, text: str, phrase: str) -> bool:
        pattern = r"(?<!\w)" + re.escape(normalize_phrase(phrase)) + r"(?!\w)"
        return re.search(pattern, text) is not None

    def _contains_any(self, text: str, phrases: tuple[str, ...]) -> bool:
        return any(self._contains_phrase(text, phrase) for phrase in phrases)
