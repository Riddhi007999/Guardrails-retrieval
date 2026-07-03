from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
from typing import Any

try:
    import psycopg2
    from psycopg2.extras import Json, RealDictCursor
except ModuleNotFoundError:  # pragma: no cover - runtime dependency
    psycopg2 = None
    Json = None
    RealDictCursor = None

from .ingest import DEFAULT_DOTENV_FILE, load_env_file, PostgresWriter, _clean_language_codes
from .ingest import _fill_metadata_arrays
from .metadata import canonicalize_metadata, match_metadata


logger = logging.getLogger(__name__)
DEFAULT_DATA_ROOT = Path("Data")
DEFAULT_METADATA_FILE = Path("Document-details.json")
DEFAULT_REPORT_PATH = Path("metadata_sync_report.json")


def _json_value(value: Any) -> Any:
    return Json(value) if Json is not None else value


def source_path_from_row(row: dict[str, Any]) -> str:
    for key in ("new_path", "original_path"):
        value = row.get(key)
        if not value:
            continue
        normalized = str(value).strip().replace("\\", "/")
        if normalized.startswith(":"):
            normalized = normalized[1:]
        return normalized.lstrip("./")
    return ""


def metadata_params(normalized: Any) -> tuple[Any, ...]:
    payload = normalized.canonical_payload
    return (
        _json_value(normalized.raw_metadata),
        normalized.metadata_hash,
        normalized.metadata_version,
        payload.get("industry_tags", []),
        payload.get("sub_industry_tags", []),
        payload.get("occupation_tags", []),
        payload.get("domain_tags", []),
        payload.get("risk_tags", []),
        payload.get("service_tags", []),
        payload.get("content_applicability", []),
        payload.get("country_tags", []),
        _clean_language_codes(payload.get("languages")),
        payload.get("primary_intent", []),
        payload.get("negative_tokens", []),
        payload.get("semantic_anchor_tokens", []),
        _json_value(payload.get("retrieval_gate")),
    )


def aggregate_languages(values: list[str]) -> list[str]:
    ordered: list[str] = []
    for value in values:
        if value == "mixed":
            for code in ("en", "hi"):
                if code not in ordered:
                    ordered.append(code)
            continue
        if value and value not in ordered:
            ordered.append(value)
    return ordered


def audit_metadata_rows(cur: Any) -> dict[str, int]:
    cur.execute(
        """
        SELECT
            COUNT(*) FILTER (WHERE cardinality(industry_tags)=0) AS industry_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(sub_industry_tags)=0) AS sub_industry_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(occupation_tags)=0) AS occupation_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(domain_tags)=0) AS domain_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(risk_tags)=0) AS risk_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(service_tags)=0) AS service_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(content_applicability)=0) AS content_applicability_empty,
            COUNT(*) FILTER (WHERE cardinality(country_tags)=0) AS country_tags_empty,
            COUNT(*) FILTER (WHERE cardinality(languages)=0) AS languages_empty,
            COUNT(*) FILTER (WHERE cardinality(primary_intent)=0) AS primary_intent_empty,
            COUNT(*) FILTER (WHERE cardinality(negative_tokens)=0) AS negative_tokens_empty,
            COUNT(*) FILTER (WHERE cardinality(semantic_anchor_tokens)=0) AS semantic_anchor_tokens_empty
        FROM guardrails_doc_metadata
        """
    )
    return dict(cur.fetchone())


def sync_metadata(database_url: str, metadata_file: Path, *, report_path: Path = DEFAULT_REPORT_PATH) -> dict[str, Any]:
    if psycopg2 is None or Json is None or RealDictCursor is None:
        raise ModuleNotFoundError("psycopg2 is required for metadata sync.")

    metadata_rows = json.loads(metadata_file.read_text(encoding="utf-8"))
    if not isinstance(metadata_rows, list):
        raise ValueError("Document-details.json must contain a list.")

    writer = PostgresWriter(database_url)
    writer.init_schema()
    conn = writer.conn
    report: dict[str, Any] = {
        "before": {},
        "after": {},
        "updated_rows": 0,
        "unmatched_docs": [],
        "sample_updates": [],
    }

    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            report["before"] = audit_metadata_rows(cur)

            cur.execute(
                """
                SELECT d.doc_id::text, d.file_name, d.source_rel_path, d.doc_hash
                FROM guardrails_doc d
                ORDER BY d.file_name
                """
            )
            docs = cur.fetchall()
            cur.execute(
                """
                SELECT doc_id::text, array_agg(DISTINCT language_code) AS languages
                FROM guardrails_doc_chunks
                GROUP BY doc_id
                """
            )
            chunk_languages_by_doc = {row["doc_id"]: aggregate_languages(row["languages"] or []) for row in cur.fetchall()}
            for doc in docs:
                matched = match_metadata(
                    metadata_rows=metadata_rows,
                    source_rel_path=doc["source_rel_path"],
                    file_name=doc["file_name"],
                    doc_hash=doc["doc_hash"],
                    source_path_hash=doc.get("source_path_hash"),
                )
                if matched is None:
                    report["unmatched_docs"].append(
                        {
                            "doc_id": doc["doc_id"],
                            "file_name": doc["file_name"],
                            "source_rel_path": doc["source_rel_path"],
                        }
                    )
                    continue

                source_metadata = dict(matched.metadata)
                if not _clean_language_codes(source_metadata.get("languages")):
                    source_metadata["languages"] = chunk_languages_by_doc.get(doc["doc_id"], [])
                normalized = canonicalize_metadata(source_metadata)
                enriched_payload = _fill_metadata_arrays(
                    {
                        "doc_id": doc["doc_id"],
                        "raw_metadata": dict(normalized.raw_metadata),
                        "metadata_hash": normalized.metadata_hash,
                        "metadata_version": normalized.metadata_version,
                        **normalized.canonical_payload,
                    }
                )
                cur.execute(
                    """
                    UPDATE guardrails_doc_metadata
                    SET raw_metadata = %s,
                        metadata_hash = %s,
                        metadata_version = %s,
                        industry_tags = %s,
                        sub_industry_tags = %s,
                        occupation_tags = %s,
                        domain_tags = %s,
                        risk_tags = %s,
                        service_tags = %s,
                        content_applicability = %s,
                        country_tags = %s,
                        languages = %s,
                        primary_intent = %s,
                        negative_tokens = %s,
                        semantic_anchor_tokens = %s,
                        retrieval_gate = %s,
                        processed_at = NOW()
                    WHERE doc_id = %s::uuid
                    """,
                    (
                        _json_value(enriched_payload["raw_metadata"]),
                        normalized.metadata_hash,
                        normalized.metadata_version,
                        enriched_payload.get("industry_tags", []),
                        enriched_payload.get("sub_industry_tags", []),
                        enriched_payload.get("occupation_tags", []),
                        enriched_payload.get("domain_tags", []),
                        enriched_payload.get("risk_tags", []),
                        enriched_payload.get("service_tags", []),
                        enriched_payload.get("content_applicability", []),
                        enriched_payload.get("country_tags", []),
                        _clean_language_codes(enriched_payload.get("languages")),
                        enriched_payload.get("primary_intent", []),
                        enriched_payload.get("negative_tokens", []),
                        enriched_payload.get("semantic_anchor_tokens", []),
                        _json_value(enriched_payload.get("retrieval_gate")),
                        doc["doc_id"],
                    ),
                )
                report["updated_rows"] += 1
                if len(report["sample_updates"]) < 20:
                    report["sample_updates"].append(
                        {
                            "doc_id": doc["doc_id"],
                            "file_name": doc["file_name"],
                            "source_rel_path": doc["source_rel_path"],
                            "matched_by": matched.match_reason,
                            "metadata_path": source_path_from_row(matched.metadata),
                        }
                    )

            report["after"] = audit_metadata_rows(cur)
        conn.commit()
    finally:
        writer.close()

    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync guardrails_doc_metadata from Document-details.json.")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""), help="Postgres DSN.")
    parser.add_argument("--metadata-file", default=str(DEFAULT_METADATA_FILE), help="Path to Document-details.json.")
    parser.add_argument("--report-path", default=str(DEFAULT_REPORT_PATH), help="Path to write sync audit report.")
    return parser


def main(argv: list[str] | None = None) -> int:
    load_env_file(DEFAULT_DOTENV_FILE)
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s", force=True)
    args = build_parser().parse_args(argv)
    if not args.database_url:
        raise SystemExit("DATABASE_URL is required.")
    report = sync_metadata(args.database_url, Path(args.metadata_file), report_path=Path(args.report_path))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
