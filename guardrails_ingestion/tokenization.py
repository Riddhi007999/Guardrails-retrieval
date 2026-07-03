from __future__ import annotations

import re

from .models import TokenizationResult


_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*|[\u0900-\u097f]+", re.UNICODE)


class Tokenizer:
    def tokenize(self, text: str) -> TokenizationResult:
        surface_tokens = _TOKEN_RE.findall(text)
        normalized_tokens = [token.casefold() for token in surface_tokens]

        bigrams_surface = self._ngrams(surface_tokens, 2)
        bigrams_normalized = self._ngrams(normalized_tokens, 2)
        trigrams_surface = self._ngrams(surface_tokens, 3)
        trigrams_normalized = self._ngrams(normalized_tokens, 3)

        return TokenizationResult(
            tokens_surface=surface_tokens,
            tokens_normalized=normalized_tokens,
            bigrams_surface=bigrams_surface,
            bigrams_normalized=bigrams_normalized,
            trigrams_surface=trigrams_surface,
            trigrams_normalized=trigrams_normalized,
        )

    def _ngrams(self, tokens: list[str], size: int) -> list[str]:
        if len(tokens) < size:
            return []
        return [" ".join(tokens[index : index + size]) for index in range(len(tokens) - size + 1)]
