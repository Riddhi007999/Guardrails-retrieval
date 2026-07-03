from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Chunk, EmbeddingRecord, NormalizedMetadata, SectionNode


SCHEMA_PATH = Path(__file__).resolve().parent / "sql" / "guardrails_schema.sql"


def load_schema_sql() -> str:
    return SCHEMA_PATH.read_text(encoding="utf-8")


@dataclass
class StorageBatch:
    documents: list[dict[str, Any]] = field(default_factory=list)
    metadata_rows: list[dict[str, Any]] = field(default_factory=list)
    sections: list[dict[str, Any]] = field(default_factory=list)
    chunks: list[dict[str, Any]] = field(default_factory=list)
    tokens: list[dict[str, Any]] = field(default_factory=list)
    bigrams: list[dict[str, Any]] = field(default_factory=list)
    trigrams: list[dict[str, Any]] = field(default_factory=list)
    embeddings: list[dict[str, Any]] = field(default_factory=list)
    runs: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


class InMemoryStorage:
    def __init__(self) -> None:
        self.batch = StorageBatch()

    def snapshot_content(self) -> dict[str, Any]:
        return {
            "documents": copy.deepcopy(self.batch.documents),
            "metadata_rows": copy.deepcopy(self.batch.metadata_rows),
            "sections": copy.deepcopy(self.batch.sections),
            "chunks": copy.deepcopy(self.batch.chunks),
            "tokens": copy.deepcopy(self.batch.tokens),
            "bigrams": copy.deepcopy(self.batch.bigrams),
            "trigrams": copy.deepcopy(self.batch.trigrams),
            "embeddings": copy.deepcopy(self.batch.embeddings),
        }

    def restore_content(self, snapshot: dict[str, Any]) -> None:
        self.batch.documents = snapshot["documents"]
        self.batch.metadata_rows = snapshot["metadata_rows"]
        self.batch.sections = snapshot["sections"]
        self.batch.chunks = snapshot["chunks"]
        self.batch.tokens = snapshot["tokens"]
        self.batch.bigrams = snapshot["bigrams"]
        self.batch.trigrams = snapshot["trigrams"]
        self.batch.embeddings = snapshot["embeddings"]

    def store_document(self, document: dict[str, Any]) -> None:
        self.batch.documents.append(document)

    def store_metadata(self, metadata: NormalizedMetadata, doc_id: str) -> None:
        row = {
            "doc_id": doc_id,
            "metadata_hash": metadata.metadata_hash,
            "metadata_version": metadata.metadata_version,
            "raw_metadata": metadata.raw_metadata,
            **metadata.canonical_payload,
        }
        self.batch.metadata_rows.append(row)

    def store_sections(self, doc_id: str, sections: list[SectionNode]) -> None:
        for section in sections:
            self.batch.sections.append(
                {
                    "doc_id": doc_id,
                    "section_id": section.section_id,
                    "section_label": section.section_label,
                    "section_title": section.section_title,
                    "section_level": section.section_level,
                    "normalized_hierarchy_level": section.normalized_hierarchy_level,
                    "section_path": section.section_path,
                    "parent_section_id": section.parent_section_id,
                    "parser_confidence": section.parser_confidence,
                    "body_text": section.body_text,
                }
            )

    def store_chunks(self, doc_id: str, chunks: list[Chunk], *, chunk_languages: dict[str, str] | None = None) -> None:
        for chunk in chunks:
            self.batch.chunks.append(
                {
                    "doc_id": doc_id,
                    "chunk_id": chunk.chunk_id,
                    "section_id": chunk.section_id,
                    "section_label": chunk.section_label,
                    "section_title": chunk.section_title,
                    "ancestor_titles": chunk.ancestor_titles,
                    "section_path": chunk.section_path,
                    "context_text": chunk.context_text,
                    "chunk_text": chunk.chunk_text,
                    "retrieval_text": chunk.retrieval_text,
                    "chunk_index": chunk.chunk_index,
                    "language_code": (chunk_languages or {}).get(chunk.chunk_id, "unknown"),
                }
            )

    def store_lexical_index(
        self,
        chunk_id: str,
        token_surfaces: list[str],
        token_normalized: list[str],
        bigrams_surface: list[str],
        bigrams_normalized: list[str],
        trigrams_surface: list[str],
        trigrams_normalized: list[str],
    ) -> None:
        for position, (surface, normalized) in enumerate(zip(token_surfaces, token_normalized)):
            self.batch.tokens.append(
                {
                    "chunk_id": chunk_id,
                    "token_surface": surface,
                    "token_normalized": normalized,
                    "token_position": position,
                }
            )

        for position, (surface, normalized) in enumerate(zip(bigrams_surface, bigrams_normalized)):
            self.batch.bigrams.append(
                {
                    "chunk_id": chunk_id,
                    "bigram_surface": surface,
                    "bigram_normalized": normalized,
                    "start_position": position,
                }
            )

        for position, (surface, normalized) in enumerate(zip(trigrams_surface, trigrams_normalized)):
            self.batch.trigrams.append(
                {
                    "chunk_id": chunk_id,
                    "trigram_surface": surface,
                    "trigram_normalized": normalized,
                    "start_position": position,
                }
            )

    def store_embeddings(self, embeddings: list[EmbeddingRecord]) -> None:
        for embedding in embeddings:
            self.batch.embeddings.append(
                {
                    "chunk_id": embedding.chunk_id,
                    "doc_id": embedding.doc_id,
                    "model_name": embedding.model_name,
                    "vector": embedding.vector,
                    "embedding_text": embedding.embedding_text,
                    "language_code": embedding.language_code,
                    "embedding_dimension": embedding.embedding_dimension or len(embedding.vector),
                }
            )

    def store_run(self, row: dict[str, Any]) -> None:
        self.batch.runs.append(row)

    def store_error(self, row: dict[str, Any]) -> None:
        self.batch.errors.append(row)
