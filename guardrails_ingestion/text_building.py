from __future__ import annotations

import re
from typing import Iterable


_CONTROL_RE = re.compile(r"[\u0000-\u001f\u007f-\u009f\ufffd]+")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text_component(text: str | None) -> str:
    value = "" if text is None else str(text)
    value = _CONTROL_RE.sub(" ", value)
    value = _WHITESPACE_RE.sub(" ", value)
    return value.strip()


def deduplicate_text_components(components: Iterable[str | None]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for component in components:
        normalized = normalize_text_component(component)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered


def build_retrieval_text(
    *,
    ancestor_titles: list[str] | None,
    section_title: str,
    context_text: str,
    chunk_text: str,
) -> str:
    return " ".join(
        deduplicate_text_components(
            [
                *(ancestor_titles or []),
                section_title,
                context_text,
                chunk_text,
            ]
        )
    )
