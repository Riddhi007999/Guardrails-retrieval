from __future__ import annotations

import hashlib

from .models import Chunk, SectionNode
from .text_building import build_retrieval_text


class ChunkingEngine:
    def __init__(self, min_words: int = 120, max_words: int = 400) -> None:
        self.min_words = min_words
        self.max_words = max_words

    def chunk(self, sections: list[SectionNode]) -> list[Chunk]:
        nodes_by_id = {node.section_id: node for node in sections}
        chunks: list[Chunk] = []

        for node in sections:
            if not node.body_text:
                continue

            if node.child_ids:
                continue

            chunk_texts = self._split_text(node.body_text)
            context_text = self._build_context_text(node, nodes_by_id)
            ancestor_titles = self._build_ancestor_titles(node, nodes_by_id)
            for index, chunk_text in enumerate(chunk_texts, start=1):
                retrieval_text = build_retrieval_text(
                    ancestor_titles=ancestor_titles,
                    section_title=node.section_title,
                    context_text=context_text,
                    chunk_text=chunk_text,
                )
                chunk_id = hashlib.sha1(f"{node.section_id}:{index}:{chunk_text}".encode("utf-8")).hexdigest()
                chunks.append(
                    Chunk(
                        chunk_id=chunk_id,
                        section_id=node.section_id,
                        section_label=node.section_label,
                        section_title=node.section_title,
                        ancestor_titles=ancestor_titles,
                        section_path=list(node.section_path),
                        context_text=context_text,
                        chunk_text=chunk_text,
                        retrieval_text=retrieval_text,
                        chunk_index=index,
                    )
                )

        return chunks

    def _build_context_text(self, node: SectionNode, nodes_by_id: dict[str, SectionNode]) -> str:
        parts: list[str] = []
        parent_id = node.parent_section_id
        while parent_id is not None:
            parent = nodes_by_id[parent_id]
            if parent.body_text:
                parts.append(parent.body_text)
            else:
                parts.append(parent.section_title)
            parent_id = parent.parent_section_id

        parts.reverse()
        return " ".join(part for part in parts if part).strip()

    def _build_ancestor_titles(self, node: SectionNode, nodes_by_id: dict[str, SectionNode]) -> list[str]:
        titles: list[str] = []
        parent_id = node.parent_section_id
        while parent_id is not None:
            parent = nodes_by_id[parent_id]
            titles.append(parent.section_title)
            parent_id = parent.parent_section_id

        titles.reverse()
        return titles

    def _split_text(self, text: str) -> list[str]:
        words = text.split()
        if not words:
            return []
        if len(words) <= self.max_words:
            return [text.strip()]

        sentences = [segment.strip() for segment in text.replace("?", ".").replace("!", ".").split(".") if segment.strip()]
        chunks: list[str] = []
        current: list[str] = []
        current_len = 0

        for sentence in sentences:
            sentence_words = sentence.split()
            sentence_len = len(sentence_words)
            if current and current_len + sentence_len > self.max_words:
                chunks.append(" ".join(current).strip())
                current = [sentence]
                current_len = sentence_len
                continue

            current.append(sentence)
            current_len += sentence_len

        if current:
            chunks.append(" ".join(current).strip())

        return chunks
