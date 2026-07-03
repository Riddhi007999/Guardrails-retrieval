from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from .models import MetadataMatch, NormalizedMetadata


logger = logging.getLogger(__name__)


REQUIRED_METADATA_FIELDS = ("file_name", "title", "authority", "industry", "domainSignals", "country")


def _normalize_scalar(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(value.strip().split())
    return value


def _normalize_string_list(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        scalar = _normalize_scalar(value)
        if not isinstance(scalar, str):
            continue
        lowered = scalar.lower()
        if lowered not in seen:
            seen.add(lowered)
            normalized.append(lowered)
    return normalized


def _canonical_country_tags(metadata: dict[str, Any]) -> list[str]:
    return _normalize_string_list(metadata.get("country"))


def _build_retrieval_gate(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "must_match": ["industry", "domain"],
        "should_match": ["risk", "content_scope"],
        "min_anchor_match": 2,
        "industry": payload.get("industry_tags", []),
        "domain": payload.get("domain_tags", []),
        "risk": payload.get("risk_tags", []),
        "content_scope": payload.get("content_applicability", []),
    }


def build_canonical_payload(metadata: dict[str, Any]) -> dict[str, Any]:
    missing = [field for field in REQUIRED_METADATA_FIELDS if field not in metadata or metadata[field] in (None, "", [])]
    if missing:
        raise ValueError(f"Missing required metadata fields: {', '.join(missing)}")

    payload: dict[str, Any] = {
        "file_name": _normalize_scalar(metadata["file_name"]),
        "title": _normalize_scalar(metadata["title"]),
        "authority": _normalize_scalar(metadata["authority"]),
        "industry": _normalize_scalar(metadata["industry"]),
        "sub_industry": _normalize_scalar(metadata.get("sub_industry", "")),
        "industry_tags": _normalize_string_list(
            metadata.get("industry_tags") or metadata.get("industry_tags_normalized") or metadata.get("industry")
        ),
        "sub_industry_tags": _normalize_string_list(metadata.get("sub_industry_tags") or metadata.get("sub_industry")),
        "occupation_tags": _normalize_string_list(metadata.get("occupation_tags") or metadata.get("occupations")),
        "audience_tags": _normalize_string_list(metadata.get("audience_tags") or metadata.get("audience_type")),
        "domain_tags": _normalize_string_list(metadata.get("domain_tags") or metadata.get("domain_tags_normalized") or metadata.get("domainSignals")),
        "risk_tags": _normalize_string_list(metadata.get("risk_tags") or metadata.get("risk_tags_normalized") or metadata.get("riskSignals")),
        "service_tags": _normalize_string_list(metadata.get("service_tags") or metadata.get("serviceSignals")),
        "content_applicability": _normalize_string_list(
            metadata.get("content_applicability") or metadata.get("content_scope") or metadata.get("contentApplicability")
        ),
        "country_tags": _canonical_country_tags(metadata),
        "domainSignals": _normalize_string_list(metadata.get("domainSignals")),
        "riskSignals": _normalize_string_list(metadata.get("riskSignals")),
        "serviceSignals": _normalize_string_list(metadata.get("serviceSignals")),
        "content_scope": _normalize_string_list(metadata.get("content_scope")),
        "contentApplicability": _normalize_string_list(metadata.get("contentApplicability")),
        "industry_tags_normalized": _normalize_string_list(metadata.get("industry_tags_normalized")),
        "domain_tags_normalized": _normalize_string_list(metadata.get("domain_tags_normalized")),
        "risk_tags_normalized": _normalize_string_list(metadata.get("risk_tags_normalized")),
        "occupations": _normalize_string_list(metadata.get("occupations")),
        "audience_type": _normalize_string_list(metadata.get("audience_type")),
        "languages": _normalize_string_list(metadata.get("languages")),
    }

    payload["retrieval_gate"] = _build_retrieval_gate(payload)

    if "new_path" in metadata:
        payload["new_path"] = str(metadata["new_path"]).strip().replace("\\", "/")
    if "original_path" in metadata:
        payload["original_path"] = str(metadata["original_path"]).strip().replace("\\", "/")

    for key in (
        "primary_intent",
        "regulatory_type",
        "negative_tokens",
        "semantic_anchor_tokens",
        "priority_weight",
    ):
        if key in metadata:
            value = metadata[key]
            payload[key] = _normalize_string_list(value) if isinstance(value, (list, tuple, str)) else value

    return payload


def hash_metadata(canonical_payload: dict[str, Any]) -> str:
    encoded = json.dumps(canonical_payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonicalize_metadata(metadata: dict[str, Any]) -> NormalizedMetadata:
    canonical_payload = build_canonical_payload(metadata)
    metadata_version = int(metadata.get("metadata_version", 1))
    return NormalizedMetadata(
        raw_metadata=dict(metadata),
        canonical_payload=canonical_payload,
        metadata_hash=hash_metadata(canonical_payload),
        metadata_version=metadata_version,
    )


def _normalize_path(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().replace("\\", "/")
    if normalized.startswith(":"):
        normalized = normalized[1:]
    return normalized.lstrip("./")


def _metadata_specificity_score(row: dict[str, Any]) -> tuple[int, int, int]:
    def _len(key: str) -> int:
        value = row.get(key)
        if isinstance(value, (list, tuple, set)):
            return len([item for item in value if item not in (None, "", [])])
        return 1 if value not in (None, "", []) else 0

    authority_bonus = 1 if _normalize_scalar(row.get("authority")) not in (None, "", "Unknown", "unknown") else 0
    signal_count = sum(
        _len(key)
        for key in (
            "domainSignals",
            "riskSignals",
            "serviceSignals",
            "content_scope",
            "contentApplicability",
            "languages",
        )
    )
    return (
        authority_bonus,
        signal_count,
        _len("title"),
    )


def match_metadata(
    metadata_rows: list[dict[str, Any]],
    source_rel_path: str,
    file_name: str,
    doc_hash: str,
    source_path_hash: str | None = None,
) -> MetadataMatch | None:
    normalized_path = _normalize_path(source_rel_path)
    normalized_path_hash = hashlib.sha256((normalized_path or "").encode("utf-8")).hexdigest() if normalized_path else ""
    normalized_source_path_hash = (source_path_hash or "").strip().lower()
    logger.debug("Matching metadata for path=%s file_name=%s doc_hash=%s", normalized_path, file_name, doc_hash)
    path_matches: list[dict[str, Any]] = []
    path_hash_matches: list[dict[str, Any]] = []
    fallback_matches: list[dict[str, Any]] = []
    hash_matches: list[dict[str, Any]] = []

    for row in metadata_rows:
        for path_key in ("new_path", "original_path"):
            if _normalize_path(row.get(path_key)) == normalized_path:
                path_matches.append(row)
                break

        row_source_path = _normalize_path(row.get("source_path")) or _normalize_path(row.get("source_rel_path"))
        row_source_path_hash = str(row.get("source_path_hash", "")).strip().lower()
        if normalized_source_path_hash and row_source_path_hash == normalized_source_path_hash:
            path_hash_matches.append(row)
        elif normalized_path_hash:
            if row_source_path_hash == normalized_path_hash:
                path_hash_matches.append(row)
            elif row_source_path and hashlib.sha256(row_source_path.encode("utf-8")).hexdigest() == normalized_path_hash:
                path_hash_matches.append(row)

        if row.get("file_name") == file_name:
            fallback_matches.append(row)

        if row.get("doc_hash") == doc_hash:
            hash_matches.append(row)

    if len(path_matches) == 1:
        logger.debug("Metadata matched by path for %s", normalized_path)
        return MetadataMatch(metadata=path_matches[0], match_reason="path")
    if len(path_matches) > 1:
        best_match = max(path_matches, key=_metadata_specificity_score)
        logger.debug("Metadata matched by best path candidate for %s", normalized_path)
        return MetadataMatch(metadata=best_match, match_reason="path_best")
    if len(path_hash_matches) == 1:
        logger.debug("Metadata matched by source path hash for %s", normalized_path)
        return MetadataMatch(metadata=path_hash_matches[0], match_reason="source_path_hash")
    if len(path_hash_matches) > 1:
        best_match = max(path_hash_matches, key=_metadata_specificity_score)
        logger.debug("Metadata matched by best source path hash candidate for %s", normalized_path)
        return MetadataMatch(metadata=best_match, match_reason="source_path_hash_best")
    if len(hash_matches) == 1:
        logger.debug("Metadata matched by hash for %s", file_name)
        return MetadataMatch(metadata=hash_matches[0], match_reason="doc_hash")
    if len(fallback_matches) == 1:
        logger.debug("Metadata matched by file name for %s", file_name)
        return MetadataMatch(metadata=fallback_matches[0], match_reason="file_name")

    logger.debug("No metadata match found for %s", normalized_path)
    return None
