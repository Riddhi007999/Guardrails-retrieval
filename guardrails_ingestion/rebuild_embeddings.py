from __future__ import annotations

import argparse
import json
import logging
import os
from collections import Counter
from pathlib import Path
from typing import Any

try:
    import psycopg2
    from psycopg2.extras import Json, RealDictCursor
except ModuleNotFoundError:  # pragma: no cover - runtime dependency
    psycopg2 = None
    Json = None
    RealDictCursor = None

from .embeddings import GeminiEmbeddingProvider
from .ingest import (
    DEFAULT_DOTENV_FILE,
    _clean_language_codes,
    _fill_metadata_arrays,
    _fill_section_record,
    load_env_file,
    sha256_hex,
    PostgresWriter,
)
from .language import LanguageDetector


logger = logging.getLogger(__name__)
DEFAULT_REPORT_PATH = Path("embedding_rebuild_report.json")


def aggregate_document_languages(language_codes: list[str]) -> list[str]:
    counter: Counter[str] = Counter()
    for code in language_codes:
        if code == "mixed":
            counter["en"] += 1
            counter["hi"] += 1
        elif code in {"en", "hi"}:
            counter[code] += 1
    return [language for language, _count in counter.most_common()]


def is_valid_chunk_text(text: str) -> bool:
    return bool(text and text.strip())


def audit_database(cur: Any) -> dict[str, Any]:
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
            COUNT(*) FILTER (WHERE cardinality(semantic_anchor_tokens)=0) AS semantic_anchor_tokens_empty,
            COUNT(*) FILTER (WHERE retrieval_gate IS NULL OR retrieval_gate='{}'::jsonb) AS retrieval_gate_empty
        FROM guardrails_doc_metadata
        """
    )
    metadata = dict(cur.fetchone())

    cur.execute(
        """
        SELECT
            COUNT(*) FILTER (WHERE language_code IS NULL OR btrim(language_code)='') AS chunk_language_empty,
            COUNT(*) FILTER (WHERE chunk_text IS NULL OR btrim(chunk_text)='') AS chunk_text_empty,
            COUNT(*) FILTER (WHERE retrieval_text IS NULL OR btrim(retrieval_text)='') AS retrieval_text_empty
        FROM guardrails_doc_chunks
        """
    )
    chunks = dict(cur.fetchone())

    cur.execute(
        """
        SELECT
            COUNT(*) FILTER (WHERE parent_section_id IS NULL OR btrim(parent_section_id)='') AS parent_section_empty,
            COUNT(*) FILTER (WHERE body_text IS NULL OR btrim(body_text)='') AS body_text_empty
        FROM guardrails_doc_sections
        """
    )
    sections = dict(cur.fetchone())

    cur.execute("SELECT COUNT(*) AS embedding_rows FROM guardrails_doc_chunk_embeddings")
    embeddings = dict(cur.fetchone())
    return {
        "metadata": metadata,
        "chunks": chunks,
        "sections": sections,
        "embeddings": embeddings,
    }


def rebuild_embeddings(database_url: str, *, report_path: Path = DEFAULT_REPORT_PATH) -> dict[str, Any]:
    if psycopg2 is None or Json is None or RealDictCursor is None:
        raise ModuleNotFoundError("psycopg2 is required to rebuild embeddings.")

    provider = GeminiEmbeddingProvider.from_env()
    detector = LanguageDetector()
    writer = PostgresWriter(database_url)
    writer.init_schema()
    conn = writer.conn

    report: dict[str, Any] = {
        "before": {},
        "after": {},
        "updated_metadata_rows": 0,
        "updated_chunk_rows": 0,
        "updated_section_rows": 0,
        "deleted_embedding_rows": 0,
        "inserted_embedding_rows": 0,
        "skipped_invalid_chunks": 0,
    }

    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            report["before"] = audit_database(cur)

            cur.execute(
                """
                SELECT section_pk::text, doc_id::text, section_id, parent_section_id, section_label, section_title, body_text
                FROM guardrails_doc_sections
                WHERE parent_section_id IS NULL OR btrim(parent_section_id)='' OR body_text IS NULL OR btrim(body_text)=''
                """
            )
            for row in cur.fetchall():
                filled = _fill_section_record(dict(row))
                cur.execute(
                    """
                    UPDATE guardrails_doc_sections
                    SET parent_section_id = %s,
                        body_text = %s
                    WHERE section_pk = %s::uuid
                    """,
                    (filled["parent_section_id"], filled["body_text"], row["section_pk"]),
                )
                report["updated_section_rows"] += 1

            cur.execute(
                """
                SELECT chunk_id::text, doc_id::text, chunk_text, retrieval_text
                FROM guardrails_doc_chunks
                """
            )
            chunk_languages_by_doc: dict[str, list[str]] = {}
            for row in cur.fetchall():
                text = "\n".join(part for part in [row["chunk_text"], row["retrieval_text"]] if part)
                language_code = detector.detect(text).language_code
                cur.execute(
                    """
                    UPDATE guardrails_doc_chunks
                    SET language_code = %s
                    WHERE chunk_id = %s::uuid
                    """,
                    (language_code, row["chunk_id"]),
                )
                report["updated_chunk_rows"] += 1
                chunk_languages_by_doc.setdefault(row["doc_id"], []).append(language_code)

            cur.execute(
                """
                SELECT d.doc_id::text, d.file_name, d.source_rel_path, m.*
                FROM guardrails_doc d
                JOIN guardrails_doc_metadata m ON m.doc_id = d.doc_id
                """
            )
            for row in cur.fetchall():
                metadata_row = dict(row)
                raw_metadata = dict(metadata_row.get("raw_metadata") or {})
                if not _clean_language_codes(metadata_row.get("languages")):
                    detected_languages = aggregate_document_languages(chunk_languages_by_doc.get(metadata_row["doc_id"], []))
                    if detected_languages:
                        raw_metadata["languages"] = detected_languages
                        metadata_row["languages"] = detected_languages
                metadata_row["raw_metadata"] = raw_metadata
                filled = _fill_metadata_arrays(metadata_row)
                cur.execute(
                    """
                    UPDATE guardrails_doc_metadata
                    SET raw_metadata = %s,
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
                        Json(filled["raw_metadata"]),
                        filled["industry_tags"],
                        filled["sub_industry_tags"],
                        filled["occupation_tags"],
                        filled["domain_tags"],
                        filled["risk_tags"],
                        filled["service_tags"],
                        filled["content_applicability"],
                        filled["country_tags"],
                        filled["languages"],
                        filled["primary_intent"],
                        filled["negative_tokens"],
                        filled["semantic_anchor_tokens"],
                        Json(filled["retrieval_gate"]),
                        metadata_row["doc_id"],
                    ),
                )
                report["updated_metadata_rows"] += 1

            cur.execute("DELETE FROM guardrails_doc_chunk_embeddings")
            report["deleted_embedding_rows"] = cur.rowcount

            cur.execute(
                """
                SELECT
                    chunk_id::text,
                    doc_id::text,
                    section_title,
                    context_text,
                    chunk_text,
                    language_code,
                    section_path
                FROM guardrails_doc_chunks
                ORDER BY doc_id, chunk_index
                """
            )
            chunk_rows = cur.fetchall()
            jobs: list[dict[str, Any]] = []
            for row in chunk_rows:
                chunk_text = row["chunk_text"] or ""
                if not is_valid_chunk_text(chunk_text):
                    report["skipped_invalid_chunks"] += 1
                    continue
                section_path = list(row.get("section_path") or [])
                jobs.append(
                    {
                        "chunk_id": row["chunk_id"],
                        "doc_id": row["doc_id"],
                        "section_title": row["section_title"] or "",
                        "context_text": row["context_text"] or "",
                        "clean_chunk_text": chunk_text.strip(),
                        "raw_chunk_text": chunk_text,
                        "ancestor_titles": section_path[:-1] if len(section_path) > 1 else [],
                        "language_code": row["language_code"] or "unknown",
                    }
                )

            embeddings = provider.build_embeddings(jobs)
            for embedding in embeddings:
                cur.execute(
                    """
                    INSERT INTO guardrails_doc_chunk_embeddings (
                        chunk_id, doc_id, model_name, language_code, embedding_dimension,
                        embedding_text, embedding_vector, content_hash
                    )
                    VALUES (%s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        embedding.chunk_id,
                        embedding.doc_id,
                        embedding.model_name,
                        embedding.language_code,
                        embedding.embedding_dimension or len(embedding.vector),
                        embedding.embedding_text,
                        embedding.vector,
                        sha256_hex(embedding.embedding_text.encode("utf-8")),
                    ),
                )
            report["inserted_embedding_rows"] = len(embeddings)

            report["after"] = audit_database(cur)

        conn.commit()
    finally:
        writer.close()

    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Audit metadata, clear stale embeddings, and rebuild chunk embeddings.")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="Postgres DSN. Defaults to DATABASE_URL from .env.",
    )
    parser.add_argument(
        "--report-path",
        default=str(DEFAULT_REPORT_PATH),
        help="Path to write the rebuild audit report.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_env_file(DEFAULT_DOTENV_FILE)
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s", force=True)
    args = build_parser().parse_args(argv)
    if not args.database_url:
        raise SystemExit("DATABASE_URL is required.")
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is required.")

    report = rebuild_embeddings(args.database_url, report_path=Path(args.report_path))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
