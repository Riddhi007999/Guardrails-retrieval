from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import uuid
import warnings
from pathlib import Path
from typing import Any, Iterable
from contextlib import contextmanager

try:
    import psycopg2
    from psycopg2.extras import Json
except ModuleNotFoundError:  # pragma: no cover - optional dependency in tests
    psycopg2 = None
    Json = None

try:
    from pypdf import PdfReader
except ModuleNotFoundError:  # pragma: no cover - fallback for the repo venv
    from PyPDF2 import PdfReader

from .controller import IngestionController
from .embeddings import DeterministicEmbeddingProvider, GeminiEmbeddingProvider
from .metadata import match_metadata
from .models import IngestionDocument
from .storage import load_schema_sql

DEFAULT_DATA_ROOT = Path("Data")
DEFAULT_METADATA_FILE = Path("Document-details.json")
DEFAULT_DOTENV_FILE = Path(__file__).resolve().parent.parent / ".env"
PDF_LOGGER_NAMES = ("PyPDF2", "pypdf")
logger = logging.getLogger(__name__)


class PDFExtractionError(Exception):
    """Raised when a PDF cannot be read safely enough for ingestion."""


def _log_document_outcome(pdf: Path, *, completed: bool, reason: str | None = None) -> None:
    if completed:
        logger.info("Completed file: %s", pdf)
        return
    logger.error("Failed file: %s (%s)", pdf, reason or "unknown reason")


def load_env_file(env_file: Path = DEFAULT_DOTENV_FILE, env: dict[str, str] | None = None) -> None:
    target_env = os.environ if env is None else env
    if not env_file.exists():
        logger.debug("Environment file not found: %s", env_file)
        return

    logger.debug("Loading environment file: %s", env_file)

    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in target_env:
            continue
        value = value.strip()
        if (value.startswith("'") and value.endswith("'")) or (value.startswith('"') and value.endswith('"')):
            value = value[1:-1]
        target_env[key] = value
        logger.debug("Loaded environment variable from .env: %s", key)


load_env_file()


@contextmanager
def suppress_pdf_warnings() -> Iterable[None]:
    loggers = [logging.getLogger(name) for name in PDF_LOGGER_NAMES]
    previous_levels = [logger.level for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.ERROR)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        for logger, level in zip(loggers, previous_levels, strict=False):
            logger.setLevel(level)


def discover_pdfs(roots: Iterable[Path]) -> list[Path]:
    pdfs: list[Path] = []
    for root in roots:
        if not root.exists():
            logger.debug("Skipping missing crawl root: %s", root)
            continue
        logger.debug("Crawling root for PDFs: %s", root)
        for path in root.rglob("*"):
            if path.is_file() and path.suffix.lower() == ".pdf":
                pdfs.append(path)
                logger.debug("Discovered PDF: %s", path)
    return sorted(pdfs)


def load_metadata_rows(metadata_file: Path) -> list[dict[str, Any]]:
    data = json.loads(metadata_file.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Document-details.json must contain a list of metadata rows.")
    logger.debug("Loaded %s metadata rows from %s", len(data), metadata_file)
    return data


def pdf_text(path: Path) -> str:
    last_error: Exception | None = None
    for strict in (False, True):
        try:
            logger.debug("Extracting PDF text from %s with strict=%s", path, strict)
            with suppress_pdf_warnings():
                reader = PdfReader(str(path), strict=strict)
                pages: list[str] = []
                for page in reader.pages:
                    try:
                        text = page.extract_text() or ""
                        text = "".join(c for c in text if not (0xD800 <= ord(c) <= 0xDFFF))
                    except Exception as error:  # pragma: no cover - parser fallback
                        last_error = error
                        continue
                    if text.strip():
                        pages.append(text)

                if pages:
                    logger.debug("Extracted %s pages of text from %s", len(pages), path)
                    return "\n".join(pages).strip()
        except Exception as error:
            last_error = error
            logger.debug("PDF extraction failed for %s with strict=%s: %s", path, strict, error)

    logger.debug("Unable to extract readable text from %s after both parser modes", path)
    raise PDFExtractionError(f"Could not extract readable text from {path.name}") from last_error


def source_rel_path_for(pdf_path: Path, root: Path) -> str:
    rel_path = pdf_path.relative_to(root.parent).as_posix()
    logger.debug("Resolved source_rel_path for %s -> %s", pdf_path, rel_path)
    return rel_path


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _uuid_from_seed(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _sanitize_db_value(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_sanitize_db_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_db_value(item) for item in value)
    if isinstance(value, dict):
        return {key: _sanitize_db_value(item) for key, item in value.items()}
    return value


def _sanitize_params(params: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(_sanitize_db_value(item) for item in params)


def _text_array(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item) for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def _first_non_empty_array(*values: Any) -> list[str]:
    for value in values:
        array = _text_array(value)
        if array:
            return array
    return []


def _build_retrieval_gate_from_values(
    *,
    industry_tags: list[str],
    domain_tags: list[str],
    risk_tags: list[str],
    content_applicability: list[str],
) -> dict[str, Any]:
    return {
        "must_match": ["industry", "domain"],
        "should_match": ["risk", "content_scope"],
        "min_anchor_match": 2,
        "industry": industry_tags,
        "domain": domain_tags,
        "risk": risk_tags,
        "content_scope": content_applicability,
    }


def _clean_language_codes(values: Any) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in _text_array(values):
        lowered = value.strip().lower()
        if lowered and lowered not in seen:
            seen.add(lowered)
            cleaned.append(lowered)
    return cleaned


def _fill_metadata_arrays(metadata_row: dict[str, Any]) -> dict[str, Any]:
    raw_metadata = metadata_row.get("raw_metadata", {}) or {}
    title = str(raw_metadata.get("title") or metadata_row.get("title") or "").strip()

    industry_tags = _first_non_empty_array(
        metadata_row.get("industry_tags"),
        raw_metadata.get("industry_tags_normalized"),
        raw_metadata.get("industry_tags"),
        raw_metadata.get("industry"),
    )
    sub_industry_tags = _first_non_empty_array(
        metadata_row.get("sub_industry_tags"),
        raw_metadata.get("sub_industry_tags"),
        raw_metadata.get("sub_industry"),
    )
    occupation_tags = _first_non_empty_array(
        metadata_row.get("occupation_tags"),
        raw_metadata.get("occupations"),
        raw_metadata.get("audience_type"),
    )
    audience_tags = _first_non_empty_array(
        metadata_row.get("audience_tags"),
        raw_metadata.get("audience_tags"),
        raw_metadata.get("audience_type"),
    )
    domain_tags = _first_non_empty_array(
        metadata_row.get("domain_tags"),
        raw_metadata.get("domain_tags_normalized"),
        raw_metadata.get("domain_tags"),
        raw_metadata.get("domainSignals"),
    )
    semantic_anchor_tokens = _first_non_empty_array(
        metadata_row.get("semantic_anchor_tokens"),
        raw_metadata.get("semantic_anchor_tokens"),
        raw_metadata.get("domainSignals"),
        [title] if title else [],
    )
    risk_tags = _first_non_empty_array(
        metadata_row.get("risk_tags"),
        raw_metadata.get("risk_tags_normalized"),
        raw_metadata.get("risk_tags"),
        raw_metadata.get("riskSignals"),
        semantic_anchor_tokens,
        domain_tags,
    )
    service_tags = _first_non_empty_array(
        metadata_row.get("service_tags"),
        raw_metadata.get("service_tags"),
        raw_metadata.get("serviceSignals"),
    )
    content_applicability = _first_non_empty_array(
        metadata_row.get("content_applicability"),
        raw_metadata.get("content_applicability"),
        raw_metadata.get("contentApplicability"),
        raw_metadata.get("content_scope"),
        domain_tags,
    )
    country_tags = _first_non_empty_array(
        metadata_row.get("country_tags"),
        raw_metadata.get("country_tags"),
        raw_metadata.get("country"),
    )
    primary_intent = _first_non_empty_array(
        metadata_row.get("primary_intent"),
        raw_metadata.get("primary_intent"),
        raw_metadata.get("document_intent_type"),
        raw_metadata.get("allowed_use_cases"),
        ["general_compliance"],
    )
    negative_tokens = _first_non_empty_array(
        metadata_row.get("negative_tokens"),
        raw_metadata.get("negative_tokens"),
    )
    languages = _clean_language_codes(
        metadata_row.get("languages")
        or raw_metadata.get("languages")
    )

    filled = dict(metadata_row)
    filled["industry_tags"] = industry_tags
    filled["sub_industry_tags"] = sub_industry_tags
    filled["occupation_tags"] = occupation_tags
    filled["audience_tags"] = audience_tags
    filled["domain_tags"] = domain_tags
    filled["risk_tags"] = risk_tags
    filled["service_tags"] = service_tags
    filled["content_applicability"] = content_applicability
    filled["country_tags"] = country_tags
    filled["primary_intent"] = primary_intent
    filled["negative_tokens"] = negative_tokens
    filled["semantic_anchor_tokens"] = semantic_anchor_tokens
    filled["languages"] = languages
    filled["retrieval_gate"] = _build_retrieval_gate_from_values(
        industry_tags=industry_tags,
        domain_tags=domain_tags,
        risk_tags=risk_tags,
        content_applicability=content_applicability,
    )
    return filled


def _fill_section_record(section: dict[str, Any]) -> dict[str, Any]:
    filled = dict(section)
    filled["parent_section_id"] = section.get("parent_section_id") or "ROOT"
    filled["body_text"] = str(section.get("body_text") or section.get("section_title") or section.get("section_label") or "").strip()
    return filled


def build_default_embedding_provider(prefer_remote: bool = True) -> Any:
    if prefer_remote and os.environ.get("GEMINI_API_KEY"):
        logger.debug("Using Gemini embedding provider")
        return GeminiEmbeddingProvider.from_env()
    logger.debug("Using deterministic embedding provider")
    return DeterministicEmbeddingProvider()


def schema_migration_sql() -> str:
    return """
DROP TABLE IF EXISTS chunk_bigrams CASCADE;
DROP TABLE IF EXISTS chunk_embeddings CASCADE;
DROP TABLE IF EXISTS chunk_tokens CASCADE;
DROP TABLE IF EXISTS chunk_trigrams CASCADE;
DROP TABLE IF EXISTS ingestion_errors CASCADE;
DROP TABLE IF EXISTS ingestion_runs CASCADE;

ALTER TABLE IF EXISTS guardrails_doc_metadata DROP COLUMN IF EXISTS jurisdictions;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'documents'
    ) THEN
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'guardrails_doc'
        ) THEN
            EXECUTE 'DROP TABLE documents CASCADE';
        ELSE
            EXECUTE 'ALTER TABLE documents RENAME TO guardrails_doc';
        END IF;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'document_chunks'
    ) THEN
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'guardrails_doc_chunks'
        ) THEN
            EXECUTE 'DROP TABLE document_chunks CASCADE';
        ELSE
            EXECUTE 'ALTER TABLE document_chunks RENAME TO guardrails_doc_chunks';
        END IF;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'document_sections'
    ) THEN
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'guardrails_doc_sections'
        ) THEN
            EXECUTE 'DROP TABLE document_sections CASCADE';
        ELSE
            EXECUTE 'ALTER TABLE document_sections RENAME TO guardrails_doc_sections';
        END IF;
    END IF;
END $$;

ALTER TABLE IF EXISTS guardrails_doc
    ADD COLUMN IF NOT EXISTS source_rel_path TEXT,
    ADD COLUMN IF NOT EXISTS file_name TEXT,
    ADD COLUMN IF NOT EXISTS title TEXT,
    ADD COLUMN IF NOT EXISTS authority TEXT,
    ADD COLUMN IF NOT EXISTS doc_hash CHAR(64),
    ADD COLUMN IF NOT EXISTS source_path_hash CHAR(64),
    ADD COLUMN IF NOT EXISTS metadata_hash CHAR(64),
    ADD COLUMN IF NOT EXISTS metadata_version INTEGER,
    ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'pending',
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();

ALTER TABLE IF EXISTS guardrails_doc_metadata
    ADD COLUMN IF NOT EXISTS raw_metadata JSONB,
    ADD COLUMN IF NOT EXISTS metadata_hash CHAR(64),
    ADD COLUMN IF NOT EXISTS metadata_version INTEGER,
    ADD COLUMN IF NOT EXISTS industry_tags TEXT[],
    ADD COLUMN IF NOT EXISTS sub_industry_tags TEXT[],
    ADD COLUMN IF NOT EXISTS occupation_tags TEXT[],
    ADD COLUMN IF NOT EXISTS audience_tags TEXT[],
    ADD COLUMN IF NOT EXISTS domain_tags TEXT[],
    ADD COLUMN IF NOT EXISTS risk_tags TEXT[],
    ADD COLUMN IF NOT EXISTS service_tags TEXT[],
    ADD COLUMN IF NOT EXISTS content_applicability TEXT[],
    ADD COLUMN IF NOT EXISTS country_tags TEXT[],
    ADD COLUMN IF NOT EXISTS languages TEXT[],
    ADD COLUMN IF NOT EXISTS primary_intent TEXT[],
    ADD COLUMN IF NOT EXISTS negative_tokens TEXT[],
    ADD COLUMN IF NOT EXISTS semantic_anchor_tokens TEXT[],
    ADD COLUMN IF NOT EXISTS retrieval_gate JSONB,
    ADD COLUMN IF NOT EXISTS processed_at TIMESTAMPTZ DEFAULT NOW();

ALTER TABLE IF EXISTS guardrails_doc_metadata
    ALTER COLUMN industry_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN sub_industry_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN occupation_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN audience_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN domain_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN risk_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN service_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN content_applicability SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN country_tags SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN languages SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN primary_intent SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN negative_tokens SET DEFAULT ARRAY[]::TEXT[],
    ALTER COLUMN semantic_anchor_tokens SET DEFAULT ARRAY[]::TEXT[];

ALTER TABLE IF EXISTS guardrails_doc_sections
    ADD COLUMN IF NOT EXISTS section_pk UUID,
    ADD COLUMN IF NOT EXISTS doc_id UUID,
    ADD COLUMN IF NOT EXISTS section_id TEXT,
    ADD COLUMN IF NOT EXISTS parent_section_id TEXT,
    ADD COLUMN IF NOT EXISTS section_label TEXT,
    ADD COLUMN IF NOT EXISTS section_title TEXT,
    ADD COLUMN IF NOT EXISTS section_level INTEGER,
    ADD COLUMN IF NOT EXISTS normalized_hierarchy_level INTEGER,
    ADD COLUMN IF NOT EXISTS section_path TEXT[],
    ADD COLUMN IF NOT EXISTS parser_confidence DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS body_text TEXT,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW();

ALTER TABLE IF EXISTS guardrails_doc_chunks
    ADD COLUMN IF NOT EXISTS chunk_id UUID,
    ADD COLUMN IF NOT EXISTS doc_id UUID,
    ADD COLUMN IF NOT EXISTS section_id TEXT,
    ADD COLUMN IF NOT EXISTS chunk_index INTEGER,
    ADD COLUMN IF NOT EXISTS section_label TEXT,
    ADD COLUMN IF NOT EXISTS section_title TEXT,
    ADD COLUMN IF NOT EXISTS section_path TEXT[],
    ADD COLUMN IF NOT EXISTS context_text TEXT,
    ADD COLUMN IF NOT EXISTS chunk_text TEXT,
    ADD COLUMN IF NOT EXISTS retrieval_text TEXT,
    ADD COLUMN IF NOT EXISTS language_code TEXT DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW();
""".strip()


def schema_backfill_sql() -> str:
    return """
UPDATE guardrails_doc_metadata SET
    industry_tags = COALESCE(industry_tags, ARRAY[]::TEXT[]),
    sub_industry_tags = COALESCE(sub_industry_tags, ARRAY[]::TEXT[]),
    occupation_tags = COALESCE(occupation_tags, ARRAY[]::TEXT[]),
    audience_tags = COALESCE(audience_tags, ARRAY[]::TEXT[]),
    domain_tags = COALESCE(domain_tags, ARRAY[]::TEXT[]),
    risk_tags = COALESCE(risk_tags, ARRAY[]::TEXT[]),
    service_tags = COALESCE(service_tags, ARRAY[]::TEXT[]),
    content_applicability = COALESCE(content_applicability, ARRAY[]::TEXT[]),
    country_tags = COALESCE(country_tags, ARRAY[]::TEXT[]),
    languages = COALESCE(languages, ARRAY[]::TEXT[]),
    primary_intent = COALESCE(primary_intent, ARRAY[]::TEXT[]),
    negative_tokens = COALESCE(negative_tokens, ARRAY[]::TEXT[]),
    semantic_anchor_tokens = COALESCE(semantic_anchor_tokens, ARRAY[]::TEXT[])
WHERE
    industry_tags IS NULL OR
    sub_industry_tags IS NULL OR
    occupation_tags IS NULL OR
    audience_tags IS NULL OR
    domain_tags IS NULL OR
    risk_tags IS NULL OR
    service_tags IS NULL OR
    content_applicability IS NULL OR
    country_tags IS NULL OR
    languages IS NULL OR
    primary_intent IS NULL OR
    negative_tokens IS NULL OR
    semantic_anchor_tokens IS NULL;
""".strip()


class PostgresWriter:
    def __init__(self, dsn: str) -> None:
        if psycopg2 is None or Json is None:
            raise ModuleNotFoundError("psycopg2 is required for Postgres ingestion.")
        self.conn = psycopg2.connect(dsn)
        self.conn.autocommit = False

    def _execute(self, cur: Any, sql: str, params: tuple[Any, ...] = ()) -> None:
        cur.execute(sql, _sanitize_params(params))

    def close(self) -> None:
        self.conn.close()

    def init_schema(self) -> None:
        with self.conn.cursor() as cur:
            logger.info("Applying schema migration and table definitions")
            self._execute(cur, schema_migration_sql())
            self._execute(cur, load_schema_sql())
            self._execute(cur, schema_backfill_sql())
        self.conn.commit()
        logger.info("Schema initialization complete")

    def document_is_fully_ingested(self, *, source_rel_path: str, doc_hash: str) -> bool:
        with self.conn.cursor() as cur:
            self._execute(
                cur,
                """
                SELECT 1
                FROM guardrails_doc d
                JOIN guardrails_doc_chunk_embeddings e ON e.doc_id = d.doc_id
                WHERE d.source_rel_path = %s
                  AND d.doc_hash = %s
                  AND d.status = 'completed'
                LIMIT 1
                """,
                (source_rel_path, doc_hash),
            )
            fetchone = getattr(cur, "fetchone", None)
            if callable(fetchone):
                return fetchone() is not None
            return False

    def write_controller_batch(self, batch: Any, *, source_path_hash: str) -> None:
        with self.conn.cursor() as cur:
            logger.info("Persisting document batch: %s documents, %s sections, %s chunks", len(batch.documents), len(batch.sections), len(batch.chunks))
            for document in batch.documents:
                doc_pk = _uuid_from_seed(document["doc_id"])
                self._execute(cur, "DELETE FROM guardrails_doc_chunk_embeddings WHERE doc_id = %s", (doc_pk,))
                self._execute(cur, "DELETE FROM guardrails_doc_chunks WHERE doc_id = %s", (doc_pk,))
                self._execute(cur, "DELETE FROM guardrails_doc_sections WHERE doc_id = %s", (doc_pk,))
                self._execute(cur, "DELETE FROM guardrails_doc_metadata WHERE doc_id = %s", (doc_pk,))
                self._execute(cur, "DELETE FROM guardrails_doc WHERE doc_id = %s", (doc_pk,))
                logger.info("Writing document: %s", document["source_rel_path"])
                self._execute(
                    cur,
                    """
                    INSERT INTO guardrails_doc (
                        doc_id, source_rel_path, file_name, title, authority,
                        doc_hash, source_path_hash, metadata_hash, metadata_version, status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'completed')
                    ON CONFLICT (doc_id) DO UPDATE SET
                        source_rel_path = EXCLUDED.source_rel_path,
                        file_name = EXCLUDED.file_name,
                        title = EXCLUDED.title,
                        authority = EXCLUDED.authority,
                        doc_hash = EXCLUDED.doc_hash,
                        source_path_hash = EXCLUDED.source_path_hash,
                        metadata_hash = EXCLUDED.metadata_hash,
                        metadata_version = EXCLUDED.metadata_version,
                        status = EXCLUDED.status,
                        updated_at = NOW()
                    """,
                    (
                        doc_pk,
                        document["source_rel_path"],
                        document["file_name"],
                        document["title"],
                        document["authority"],
                        document["doc_hash"],
                        source_path_hash,
                        document["metadata_hash"],
                        document["metadata_version"],
                    ),
                )
                logger.debug("Upserted guardrails_doc row for %s", document["source_rel_path"])

            for metadata_row in batch.metadata_rows:
                metadata_row = _fill_metadata_arrays(metadata_row)
                doc_pk = _uuid_from_seed(metadata_row["doc_id"])
                raw_metadata = _sanitize_db_value(metadata_row["raw_metadata"])
                self._execute(
                    cur,
                    """
                    INSERT INTO guardrails_doc_metadata (
                        doc_id, raw_metadata, metadata_hash, metadata_version,
                        industry_tags, sub_industry_tags, occupation_tags, audience_tags, domain_tags,
                        risk_tags, service_tags, content_applicability, country_tags, languages,
                        primary_intent, negative_tokens, semantic_anchor_tokens,
                        retrieval_gate
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s,
                        %s
                    )
                    ON CONFLICT (doc_id) DO UPDATE SET
                        raw_metadata = EXCLUDED.raw_metadata,
                        metadata_hash = EXCLUDED.metadata_hash,
                        metadata_version = EXCLUDED.metadata_version,
                        industry_tags = EXCLUDED.industry_tags,
                        sub_industry_tags = EXCLUDED.sub_industry_tags,
                        occupation_tags = EXCLUDED.occupation_tags,
                        audience_tags = EXCLUDED.audience_tags,
                        domain_tags = EXCLUDED.domain_tags,
                        risk_tags = EXCLUDED.risk_tags,
                        service_tags = EXCLUDED.service_tags,
                        content_applicability = EXCLUDED.content_applicability,
                        country_tags = EXCLUDED.country_tags,
                        languages = EXCLUDED.languages,
                        primary_intent = EXCLUDED.primary_intent,
                        negative_tokens = EXCLUDED.negative_tokens,
                        semantic_anchor_tokens = EXCLUDED.semantic_anchor_tokens,
                        retrieval_gate = EXCLUDED.retrieval_gate,
                        processed_at = NOW()
                    """,
                    (
                        doc_pk,
                        Json(raw_metadata),
                        metadata_row["metadata_hash"],
                        metadata_row["metadata_version"],
                        _text_array(metadata_row.get("industry_tags")),
                        _text_array(metadata_row.get("sub_industry_tags")),
                        _text_array(metadata_row.get("occupation_tags")),
                        _text_array(metadata_row.get("audience_tags")),
                        _text_array(metadata_row.get("domain_tags")),
                        _text_array(metadata_row.get("risk_tags")),
                        _text_array(metadata_row.get("service_tags")),
                        _text_array(metadata_row.get("content_applicability")),
                        _text_array(metadata_row.get("country_tags")),
                        _clean_language_codes(metadata_row.get("languages")),
                        _text_array(metadata_row.get("primary_intent")),
                        _text_array(metadata_row.get("negative_tokens")),
                        _text_array(metadata_row.get("semantic_anchor_tokens")),
                        Json(_sanitize_db_value(metadata_row.get("retrieval_gate"))),
                    ),
                )
                logger.debug("Upserted guardrails_doc_metadata row for %s", metadata_row["doc_id"])

            section_pk_by_id: dict[str, str] = {}
            for section in batch.sections:
                section = _fill_section_record(section)
                doc_pk = _uuid_from_seed(section["doc_id"])
                section_pk = _uuid_from_seed(f"{doc_pk}:{section['section_id']}")
                section_pk_by_id[section["section_id"]] = section_pk
                self._execute(
                    cur,
                    """
                    INSERT INTO guardrails_doc_sections (
                        section_pk, doc_id, section_id, parent_section_id, section_label,
                        section_title, section_level, normalized_hierarchy_level, section_path,
                        parser_confidence, body_text
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (doc_id, section_id) DO UPDATE SET
                        parent_section_id = EXCLUDED.parent_section_id,
                        section_label = EXCLUDED.section_label,
                        section_title = EXCLUDED.section_title,
                        section_level = EXCLUDED.section_level,
                        normalized_hierarchy_level = EXCLUDED.normalized_hierarchy_level,
                        section_path = EXCLUDED.section_path,
                        parser_confidence = EXCLUDED.parser_confidence,
                        body_text = EXCLUDED.body_text
                    """,
                    (
                        section_pk,
                        doc_pk,
                        section["section_id"],
                        section["parent_section_id"],
                        section["section_label"],
                        section["section_title"],
                        section["section_level"],
                        section["normalized_hierarchy_level"],
                        section["section_path"],
                        section["parser_confidence"],
                        section["body_text"],
                    ),
                )
                logger.debug("Upserted guardrails_doc_sections row for %s", section["section_id"])

            chunk_pk_by_id: dict[str, str] = {}
            for chunk in batch.chunks:
                doc_pk = _uuid_from_seed(chunk["doc_id"])
                chunk_pk = _uuid_from_seed(f"{doc_pk}:{chunk['chunk_id']}")
                chunk_pk_by_id[chunk["chunk_id"]] = chunk_pk
                self._execute(
                    cur,
                    """
                    INSERT INTO guardrails_doc_chunks (
                        chunk_id, doc_id, section_id, chunk_index, section_label,
                        section_title, section_path, context_text, chunk_text, retrieval_text, language_code
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (doc_id, chunk_id) DO UPDATE SET
                        section_id = EXCLUDED.section_id,
                        chunk_index = EXCLUDED.chunk_index,
                        section_label = EXCLUDED.section_label,
                        section_title = EXCLUDED.section_title,
                        section_path = EXCLUDED.section_path,
                        context_text = EXCLUDED.context_text,
                        chunk_text = EXCLUDED.chunk_text,
                        retrieval_text = EXCLUDED.retrieval_text,
                        language_code = EXCLUDED.language_code
                    """,
                    (
                        chunk_pk,
                        doc_pk,
                        chunk["section_id"],
                        chunk["chunk_index"],
                        chunk["section_label"],
                        chunk["section_title"],
                        chunk["section_path"],
                        chunk["context_text"],
                        chunk["chunk_text"],
                        chunk["retrieval_text"],
                        chunk.get("language_code", "unknown"),
                    ),
                )
                logger.debug("Upserted guardrails_doc_chunks row for %s", chunk["chunk_id"])

            for embedding in batch.embeddings:
                chunk_pk = chunk_pk_by_id.get(embedding["chunk_id"])
                if chunk_pk is None:
                    continue
                doc_pk = _uuid_from_seed(embedding["doc_id"])
                self._execute(
                    cur,
                    """
                    INSERT INTO guardrails_doc_chunk_embeddings (
                        chunk_id, doc_id, model_name, language_code, embedding_dimension,
                        embedding_text, embedding_vector, content_hash
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (chunk_id) DO UPDATE SET
                        doc_id = EXCLUDED.doc_id,
                        model_name = EXCLUDED.model_name,
                        language_code = EXCLUDED.language_code,
                        embedding_dimension = EXCLUDED.embedding_dimension,
                        embedding_text = EXCLUDED.embedding_text,
                        embedding_vector = EXCLUDED.embedding_vector,
                        content_hash = EXCLUDED.content_hash,
                        updated_at = NOW()
                    """,
                    (
                        chunk_pk,
                        doc_pk,
                        embedding["model_name"],
                        embedding.get("language_code", "unknown"),
                        int(embedding.get("embedding_dimension") or len(embedding["vector"])),
                        embedding["embedding_text"],
                        embedding["vector"],
                        sha256_hex(embedding["embedding_text"].encode("utf-8")),
                    ),
                )
                logger.debug("Upserted guardrails_doc_chunk_embeddings row for %s", embedding["chunk_id"])

        self.conn.commit()
        logger.info("Batch persistence complete")


def ingest_directory(data_root: Path, metadata_file: Path, database_url: str, *, embedding_provider: Any | None = None) -> dict[str, int]:
    metadata_rows = load_metadata_rows(metadata_file)
    pdfs = discover_pdfs([data_root])
    writer = PostgresWriter(database_url)
    writer.init_schema()
    provider = embedding_provider or build_default_embedding_provider(prefer_remote=False)

    counts = {"discovered": len(pdfs), "matched": 0, "ingested": 0, "skipped": 0}
    skipped_documents: list[str] = []
    logger.info("Discovered %s PDF files under %s", counts["discovered"], data_root)
    try:
        for pdf in pdfs:
            logger.info("Processing PDF: %s", pdf)
            source_rel_path = source_rel_path_for(pdf, data_root)
            file_name = pdf.name
            file_bytes = pdf.read_bytes()
            doc_hash = sha256_hex(file_bytes)
            logger.debug("Computed doc hash for %s", pdf)
            metadata_match = match_metadata(
                metadata_rows,
                source_rel_path,
                file_name,
                doc_hash,
                source_path_hash=sha256_hex(source_rel_path.encode("utf-8")),
            )
            if metadata_match is None:
                counts["skipped"] += 1
                reason = "no metadata match"
                skipped_documents.append(f"{pdf} ({reason})")
                _log_document_outcome(pdf, completed=False, reason=reason)
                continue

            counts["matched"] += 1
            is_fully_ingested = getattr(writer, "document_is_fully_ingested", None)
            if callable(is_fully_ingested) and is_fully_ingested(source_rel_path=source_rel_path, doc_hash=doc_hash):
                counts["skipped"] += 1
                reason = "already ingested"
                logger.info("Skipping already ingested PDF: %s", pdf)
                skipped_documents.append(f"{pdf} ({reason})")
                _log_document_outcome(pdf, completed=False, reason=reason)
                continue

            metadata = metadata_match.metadata
            logger.debug("Matched metadata for %s by %s", pdf, getattr(metadata_match, "match_reason", "unknown"))
            try:
                content = pdf_text(pdf)
            except PDFExtractionError:
                counts["skipped"] += 1
                reason = "unreadable PDF content"
                skipped_documents.append(f"{pdf} ({reason})")
                _log_document_outcome(pdf, completed=False, reason=reason)
                continue

            document = IngestionDocument(
                source_rel_path=source_rel_path,
                file_name=file_name,
                title=str(metadata["title"]),
                authority=str(metadata.get("authority", "")),
                content=content,
                doc_hash=doc_hash,
            )

            controller = IngestionController(embedding_provider=provider)
            result = controller.ingest_document(document, metadata)
            if result.status != "completed":
                counts["skipped"] += 1
                reason = f"ingestion failed at stage {result.checkpoint_stage}"
                skipped_documents.append(f"{pdf} ({reason})")
                _log_document_outcome(
                    pdf,
                    completed=False,
                    reason=reason,
                )
                continue

            logger.info("Writing %s to database", pdf)
            try:
                writer.write_controller_batch(
                    controller.storage.batch,
                    source_path_hash=sha256_hex(source_rel_path.encode("utf-8")),
                )
            except Exception as error:
                counts["skipped"] += 1
                reason = f"database write failed: {error}"
                skipped_documents.append(f"{pdf} ({reason})")
                _log_document_outcome(pdf, completed=False, reason=reason)
                continue

            logger.debug("Controller batch written for %s", pdf)
            counts["ingested"] += 1
            _log_document_outcome(pdf, completed=True)
    finally:
        writer.close()

    logger.info(
        "Ingestion summary: discovered=%s matched=%s ingested=%s skipped=%s",
        counts["discovered"],
        counts["matched"],
        counts["ingested"],
        counts["skipped"],
    )
    if skipped_documents:
        logger.info("Skipped PDFs:")
        for entry in skipped_documents:
            logger.info("Skipped PDF: %s", entry)
    return counts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Crawl Data/ and ingest PDFs with embeddings into Postgres.")
    parser.add_argument("--data-root", default=str(DEFAULT_DATA_ROOT), help="Root directory to crawl recursively for PDFs.")
    parser.add_argument("--metadata-file", default=str(DEFAULT_METADATA_FILE), help="Path to Document-details.json.")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="Postgres DSN. Defaults to DATABASE_URL from .env.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s", force=True)
    args = build_parser().parse_args(argv)
    if not args.database_url:
        raise SystemExit("DATABASE_URL is required.")

    counts = ingest_directory(
        Path(args.data_root),
        Path(args.metadata_file),
        args.database_url,
        embedding_provider=build_default_embedding_provider(prefer_remote=True),
    )
    print(counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
