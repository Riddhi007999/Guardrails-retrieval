from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any

from .models import EmbeddingRecord
from .text_building import build_retrieval_text, normalize_text_component


logger = logging.getLogger(__name__)
_DEFAULT_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents?key={api_key}"


class EmbeddingProviderError(RuntimeError):
    """Raised when an embedding provider cannot produce a usable vector."""


class EmbeddingInputBuilder:
    def build_text(
        self,
        section_title: str,
        context_text: str,
        clean_chunk_text: str,
        raw_chunk_text: str,
        ancestor_titles: list[str] | None = None,
        language_code: str = "unknown",
    ) -> str:
        del language_code
        del raw_chunk_text
        return build_retrieval_text(
            ancestor_titles=ancestor_titles,
            section_title=section_title,
            context_text=context_text,
            chunk_text=clean_chunk_text,
        )

    def build_query_text(self, query: str, language_code: str = "unknown") -> str:
        del language_code
        return normalize_text_component(query)


class DeterministicEmbeddingProvider:
    def __init__(self, model_name: str = "deterministic-sha256-v1", dimensions: int = 16) -> None:
        self.model_name = model_name
        self.dimensions = dimensions
        self.builder = EmbeddingInputBuilder()

    def build_embedding(
        self,
        chunk_id: str,
        section_title: str,
        context_text: str,
        clean_chunk_text: str,
        raw_chunk_text: str,
        ancestor_titles: list[str] | None = None,
        language_code: str = "unknown",
        doc_id: str = "",
    ) -> EmbeddingRecord:
        embedding_text = self.builder.build_text(
            section_title=section_title,
            context_text=context_text,
            clean_chunk_text=clean_chunk_text,
            raw_chunk_text=raw_chunk_text,
            ancestor_titles=ancestor_titles,
            language_code=language_code,
        )
        vector = self._vector_for_text(embedding_text)
        return EmbeddingRecord(
            chunk_id=chunk_id,
            model_name=self.model_name,
            vector=vector,
            embedding_text=embedding_text,
            doc_id=doc_id,
            language_code=language_code,
            embedding_dimension=len(vector),
        )

    def build_embeddings(self, jobs: list[dict[str, Any]]) -> list[EmbeddingRecord]:
        return [
            self.build_embedding(
                chunk_id=job["chunk_id"],
                section_title=job["section_title"],
                context_text=job["context_text"],
                clean_chunk_text=job["clean_chunk_text"],
                raw_chunk_text=job["raw_chunk_text"],
                ancestor_titles=job.get("ancestor_titles"),
                language_code=job.get("language_code", "unknown"),
                doc_id=job.get("doc_id", ""),
            )
            for job in jobs
        ]

    def embed_query(self, query: str, *, language_code: str = "unknown") -> list[float]:
        return self._vector_for_text(self.builder.build_query_text(query, language_code=language_code))

    def _vector_for_text(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        return [round(byte / 255.0, 6) for byte in digest[: self.dimensions]]


class GeminiEmbeddingProvider:
    def __init__(
        self,
        api_key: str,
        *,
        model_name: str = "gemini-embedding-2",
        dimensions: int = 768,
        batch_size: int = 32,
        endpoint_template: str = _DEFAULT_GEMINI_ENDPOINT,
        max_retries: int = 3,
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required for Gemini embeddings.")
        self.api_key = api_key
        self.model_name = model_name
        self.dimensions = dimensions
        self.batch_size = batch_size
        self.endpoint_template = endpoint_template
        self.max_retries = max_retries
        self.builder = EmbeddingInputBuilder()

    @classmethod
    def from_env(cls) -> "GeminiEmbeddingProvider":
        return cls(
            api_key=os.environ.get("GEMINI_API_KEY", ""),
            model_name=os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-2"),
            dimensions=int(os.environ.get("GEMINI_EMBEDDING_DIMENSIONS", "768")),
            batch_size=int(os.environ.get("GEMINI_EMBED_BATCH_SIZE", "32")),
        )

    def build_embedding(
        self,
        chunk_id: str,
        section_title: str,
        context_text: str,
        clean_chunk_text: str,
        raw_chunk_text: str,
        ancestor_titles: list[str] | None = None,
        language_code: str = "unknown",
        doc_id: str = "",
    ) -> EmbeddingRecord:
        return self.build_embeddings(
            [
                {
                    "chunk_id": chunk_id,
                    "section_title": section_title,
                    "context_text": context_text,
                    "clean_chunk_text": clean_chunk_text,
                    "raw_chunk_text": raw_chunk_text,
                    "ancestor_titles": ancestor_titles or [],
                    "language_code": language_code,
                    "doc_id": doc_id,
                }
            ]
        )[0]

    def build_embeddings(self, jobs: list[dict[str, Any]]) -> list[EmbeddingRecord]:
        records: list[EmbeddingRecord] = []
        for start in range(0, len(jobs), self.batch_size):
            batch = jobs[start : start + self.batch_size]
            texts = [
                self.builder.build_text(
                    section_title=job["section_title"],
                    context_text=job["context_text"],
                    clean_chunk_text=job["clean_chunk_text"],
                    raw_chunk_text=job["raw_chunk_text"],
                    ancestor_titles=job.get("ancestor_titles"),
                    language_code=job.get("language_code", "unknown"),
                )
                for job in batch
            ]
            vectors = self._embed_texts(texts)
            for job, text, vector in zip(batch, texts, vectors, strict=False):
                records.append(
                    EmbeddingRecord(
                        chunk_id=job["chunk_id"],
                        model_name=self.model_name,
                        vector=vector,
                        embedding_text=text,
                        doc_id=job.get("doc_id", ""),
                        language_code=job.get("language_code", "unknown"),
                        embedding_dimension=len(vector),
                    )
                )
        return records

    def embed_query(self, query: str, *, language_code: str = "unknown") -> list[float]:
        query_text = self.builder.build_query_text(query, language_code=language_code)
        return self._embed_texts([query_text])[0]

    def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        payload = {
            "requests": [
                {
                    "model": f"models/{self.model_name}",
                    "content": {
                        "parts": [
                            {
                                "text": text,
                            }
                        ]
                    },
                    "outputDimensionality": self.dimensions,
                }
                for text in texts
            ]
        }

        endpoint = self.endpoint_template.format(model=self.model_name, api_key=self.api_key)
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                request = urllib.request.Request(
                    endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=120) as response:
                    body = json.loads(response.read().decode("utf-8"))
                embeddings = body.get("embeddings", [])
                vectors = [self._extract_vector(item) for item in embeddings]
                if len(vectors) != len(texts):
                    raise EmbeddingProviderError(
                        f"Gemini embedding count mismatch: expected {len(texts)}, got {len(vectors)}."
                    )
                return vectors
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, EmbeddingProviderError, ValueError) as error:
                last_error = error
                logger.warning("Gemini embedding batch failed on attempt %s/%s: %s", attempt, self.max_retries, error)
                if attempt < self.max_retries:
                    time.sleep(min(8, 2**attempt))

        raise EmbeddingProviderError(f"Gemini embedding request failed after {self.max_retries} attempts.") from last_error

    def _extract_vector(self, payload: dict[str, Any]) -> list[float]:
        vector = payload.get("values")
        if vector is None and "embedding" in payload:
            vector = payload["embedding"].get("values")
        if not isinstance(vector, list) or not vector:
            raise EmbeddingProviderError("Gemini embedding response did not contain a vector.")
        return [float(value) for value in vector]
