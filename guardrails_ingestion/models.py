from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class NormalizedMetadata:
    raw_metadata: dict[str, Any]
    canonical_payload: dict[str, Any]
    metadata_hash: str
    metadata_version: int


@dataclass(frozen=True)
class MetadataMatch:
    metadata: dict[str, Any]
    match_reason: str


@dataclass
class SectionNode:
    section_id: str
    section_label: str
    section_title: str
    section_level: int
    normalized_hierarchy_level: int
    section_path: list[str]
    parent_section_id: str | None
    parser_confidence: float
    text_lines: list[str] = field(default_factory=list)
    child_ids: list[str] = field(default_factory=list)

    @property
    def body_text(self) -> str:
        return " ".join(line.strip() for line in self.text_lines if line.strip()).strip()


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    section_id: str
    section_label: str
    section_title: str
    ancestor_titles: list[str]
    section_path: list[str]
    context_text: str
    chunk_text: str
    retrieval_text: str
    chunk_index: int


@dataclass(frozen=True)
class TokenizationResult:
    tokens_surface: list[str]
    tokens_normalized: list[str]
    bigrams_surface: list[str]
    bigrams_normalized: list[str]
    trigrams_surface: list[str]
    trigrams_normalized: list[str]


@dataclass(frozen=True)
class EmbeddingRecord:
    chunk_id: str
    model_name: str
    vector: list[float]
    embedding_text: str
    doc_id: str = ""
    language_code: str = "unknown"
    embedding_dimension: int = 0


@dataclass(frozen=True)
class IngestionDocument:
    source_rel_path: str
    file_name: str
    title: str
    authority: str
    content: str
    doc_hash: str


@dataclass(frozen=True)
class IngestionRunResult:
    run_id: str
    status: str
    checkpoint_stage: str | None
    error_message: str | None = None
