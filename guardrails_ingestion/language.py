from __future__ import annotations

import re
from dataclasses import dataclass


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
_LATIN_RE = re.compile(r"[A-Za-z]")


@dataclass(frozen=True)
class LanguageProfile:
    language_code: str
    languages: list[str]
    devanagari_chars: int
    latin_chars: int


class LanguageDetector:
    def detect(self, text: str) -> LanguageProfile:
        if not text.strip():
            return LanguageProfile(language_code="unknown", languages=[], devanagari_chars=0, latin_chars=0)

        devanagari_chars = len(_DEVANAGARI_RE.findall(text))
        latin_chars = len(_LATIN_RE.findall(text))

        languages: list[str] = []
        if latin_chars:
            languages.append("en")
        if devanagari_chars:
            languages.append("hi")

        if len(languages) > 1:
            language_code = "mixed"
        elif languages:
            language_code = languages[0]
        else:
            language_code = "unknown"

        return LanguageProfile(
            language_code=language_code,
            languages=languages,
            devanagari_chars=devanagari_chars,
            latin_chars=latin_chars,
        )
