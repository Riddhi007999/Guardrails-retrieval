from __future__ import annotations

import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from .chunking import ChunkingEngine
from .embeddings import DeterministicEmbeddingProvider
from .language import LanguageDetector
from .metadata import canonicalize_metadata
from .models import IngestionDocument, IngestionRunResult, MetadataMatch
from .section_parser import SectionParser
from .storage import InMemoryStorage
from .tokenization import Tokenizer


logger = logging.getLogger(__name__)


class IngestionError(Exception):
    """Raised when ingestion cannot proceed safely."""


class ValidationIngestionError(IngestionError):
    """Raised when input metadata or document structure is invalid."""


@dataclass
class IngestionCheckpoint:
    run_id: str
    stage: str


class IngestionController:
    def __init__(
        self,
        storage: InMemoryStorage | None = None,
        parser: SectionParser | None = None,
        chunker: ChunkingEngine | None = None,
        tokenizer: Tokenizer | None = None,
        embedding_provider: DeterministicEmbeddingProvider | None = None,
        language_detector: LanguageDetector | None = None,
        max_retries: int = 2,
    ) -> None:
        self.storage = storage or InMemoryStorage()
        self.parser = parser or SectionParser()
        self.chunker = chunker or ChunkingEngine()
        self.tokenizer = tokenizer or Tokenizer()
        self.embedding_provider = embedding_provider or DeterministicEmbeddingProvider()
        self.language_detector = language_detector or LanguageDetector()
        self.max_retries = max_retries
        self.checkpoints: dict[str, IngestionCheckpoint] = {}

    def validate_metadata_match(self, match: MetadataMatch | None) -> MetadataMatch:
        if match is None:
            raise ValidationIngestionError("Missing metadata match for document.")
        logger.debug("Validated metadata match: %s", match.match_reason)
        return match

    def ingest_document(self, document: IngestionDocument, metadata_row: dict[str, Any]) -> IngestionRunResult:
        run_id = str(uuid.uuid4())
        last_error: Exception | None = None
        logger.debug("Starting ingestion run %s for %s", run_id, document.source_rel_path)

        for attempt in range(1, self.max_retries + 2):
            snapshot = self.storage.snapshot_content()
            try:
                logger.debug("Run %s attempt %s/%s", run_id, attempt, self.max_retries + 1)
                return self._run_pipeline(run_id, document, metadata_row)
            except ValidationIngestionError as error:
                self.storage.restore_content(snapshot)
                self._record_failure(run_id, attempt, error, retryable=False)
                return self._failed_result(run_id, error)
            except Exception as error:
                self.storage.restore_content(snapshot)
                last_error = error
                self._record_failure(run_id, attempt, error, retryable=True)
                if attempt > self.max_retries:
                    logger.debug("Run %s exhausted retries after attempt %s", run_id, attempt)
                    return self._failed_result(run_id, error)

        raise IngestionError(str(last_error) if last_error else "Unknown ingestion failure.")

    def _run_pipeline(self, run_id: str, document: IngestionDocument, metadata_row: dict[str, Any]) -> IngestionRunResult:
        self._checkpoint(run_id, "metadata")
        metadata_row = self._enrich_metadata_languages(document, metadata_row)
        try:
            normalized_metadata = canonicalize_metadata(metadata_row)
        except (ValueError, TypeError) as error:
            raise ValidationIngestionError(str(error)) from error
        logger.debug("Run %s normalized metadata", run_id)

        self._checkpoint(run_id, "documents")
        doc_id = hashlib.sha1(f"{document.source_rel_path}:{document.doc_hash}".encode("utf-8")).hexdigest()
        self.storage.store_document(
            {
                "doc_id": doc_id,
                "source_rel_path": document.source_rel_path,
                "file_name": document.file_name,
                "title": document.title,
                "authority": document.authority,
                "doc_hash": document.doc_hash,
                "metadata_hash": normalized_metadata.metadata_hash,
                "metadata_version": normalized_metadata.metadata_version,
            }
        )
        self.storage.store_metadata(normalized_metadata, doc_id=doc_id)
        logger.debug("Run %s stored document and metadata for %s", run_id, doc_id)

        self._checkpoint(run_id, "sections")
        sections = self.parser.parse(document.content)
        if not sections:
            raise ValidationIngestionError("Section parser produced no sections.")
        self.storage.store_sections(doc_id, sections)
        logger.debug("Run %s parsed %s sections", run_id, len(sections))

        self._checkpoint(run_id, "chunks")
        chunks = self.chunker.chunk(sections)
        if not chunks:
            raise ValidationIngestionError("Chunking engine produced no chunks.")
        chunk_languages = {chunk.chunk_id: self.language_detector.detect(chunk.chunk_text).language_code for chunk in chunks}
        self.storage.store_chunks(doc_id, chunks, chunk_languages=chunk_languages)
        logger.debug("Run %s generated %s chunks", run_id, len(chunks))

        self._checkpoint(run_id, "tokenization")
        for chunk in chunks:
            lexical = self.tokenizer.tokenize(chunk.retrieval_text)
            self.storage.store_lexical_index(
                chunk_id=chunk.chunk_id,
                token_surfaces=lexical.tokens_surface,
                token_normalized=lexical.tokens_normalized,
                bigrams_surface=lexical.bigrams_surface,
                bigrams_normalized=lexical.bigrams_normalized,
                trigrams_surface=lexical.trigrams_surface,
                trigrams_normalized=lexical.trigrams_normalized,
            )
        logger.debug("Run %s completed tokenization for %s chunks", run_id, len(chunks))

        self._checkpoint(run_id, "embeddings")
        jobs = [
            {
                "chunk_id": chunk.chunk_id,
                "doc_id": doc_id,
                "section_title": chunk.section_title,
                "context_text": chunk.context_text,
                "clean_chunk_text": chunk.chunk_text,
                "raw_chunk_text": chunk.chunk_text,
                "ancestor_titles": chunk.ancestor_titles,
                "language_code": chunk_languages[chunk.chunk_id],
            }
            for chunk in chunks
        ]
        if hasattr(self.embedding_provider, "build_embeddings"):
            embeddings = self.embedding_provider.build_embeddings(jobs)
        else:
            embeddings = [
                self.embedding_provider.build_embedding(
                    chunk_id=job["chunk_id"],
                    doc_id=job["doc_id"],
                    section_title=job["section_title"],
                    context_text=job["context_text"],
                    clean_chunk_text=job["clean_chunk_text"],
                    raw_chunk_text=job["raw_chunk_text"],
                    ancestor_titles=job["ancestor_titles"],
                    language_code=job["language_code"],
                )
                for job in jobs
            ]
        self.storage.store_embeddings(embeddings)
        logger.debug("Run %s generated %s embeddings", run_id, len(embeddings))

        self._checkpoint(run_id, "completed")
        self.storage.store_run(
            {
                "run_id": run_id,
                "status": "completed",
                "checkpoint_stage": "completed",
                "error_message": None,
                "finished_at": time.time(),
            }
        )
        return IngestionRunResult(run_id=run_id, status="completed", checkpoint_stage="completed")

    def _record_failure(self, run_id: str, attempt: int, error: Exception, retryable: bool) -> None:
        stage = self.checkpoints.get(run_id, IngestionCheckpoint(run_id, "unknown")).stage
        self.storage.store_error(
            {
                "run_id": run_id,
                "stage": stage,
                "error_message": str(error),
                "attempt": attempt,
                "retryable": retryable,
            }
        )
        logger.debug(
            "Recorded %s failure for run %s at stage %s on attempt %s: %s",
            "retryable" if retryable else "validation",
            run_id,
            stage,
            attempt,
            error,
        )

    def _failed_result(self, run_id: str, error: Exception) -> IngestionRunResult:
        stage = self.checkpoints.get(run_id, IngestionCheckpoint(run_id, "unknown")).stage
        self.storage.store_run(
            {
                "run_id": run_id,
                "status": "failed",
                "checkpoint_stage": stage,
                "error_message": str(error),
                "finished_at": time.time(),
            }
        )
        logger.debug("Returning failed result for run %s at stage %s", run_id, stage)
        return IngestionRunResult(run_id=run_id, status="failed", checkpoint_stage=stage, error_message=str(error))

    def _checkpoint(self, run_id: str, stage: str) -> None:
        self.checkpoints[run_id] = IngestionCheckpoint(run_id=run_id, stage=stage)
        logger.debug("Run %s checkpoint -> %s", run_id, stage)

    def _enrich_metadata_languages(self, document: IngestionDocument, metadata_row: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(metadata_row)
        raw_languages = metadata_row.get("languages")
        if raw_languages:
            return enriched

        profile = self.language_detector.detect("\n".join(part for part in [document.title, document.content] if part))
        if profile.languages:
            enriched["languages"] = profile.languages
        logger.debug("Detected document languages for %s: %s", document.source_rel_path, enriched.get("languages", []))
        return enriched
