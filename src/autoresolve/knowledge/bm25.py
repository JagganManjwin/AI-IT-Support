"""A small BM25 index. Embeddings could replace it behind the same two methods (ADR-004)."""

from __future__ import annotations

import re

from rank_bm25 import BM25Plus

_STOPWORDS = frozenset(
    """
    a an and any are as at be been but by can could do does don for from had has have he her his how i if in
    is it its just like me my no not of on or our she should so some than that the their them then there
    they this to too up us was we were what when which who will with would you your
    """.split()
)


def tokenize(text: str) -> list[str]:
    """Lower-case words without stopwords, with plural and verb endings trimmed so variants match."""
    # Straight and curly apostrophes (U+2019): phones and Word type the curly one.
    plain = text.lower().replace("'", "").replace(chr(0x2019), "").replace("wi-fi", "wifi")
    words = re.findall(r"[a-z0-9]+", plain)
    return [_stem(word) for word in words if word not in _STOPWORDS]


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not word.endswith("ss"):
            return word[: -len(suffix)]
    return word


class BM25Index:
    """BM25Plus rather than Okapi: with ten runbooks, Okapi's IDF goes negative for common terms."""

    def __init__(self, documents: list[str]) -> None:
        self._tokens = [set(tokenize(document)) for document in documents]
        self._bm25 = BM25Plus([tokenize(document) for document in documents])

    def search(self, query: str, k: int) -> list[tuple[int, float]]:
        """(document position, score), best first. Documents that share no word with the query are left out."""
        terms = tokenize(query)
        scores = self._bm25.get_scores(terms)
        hits = [(i, float(scores[i])) for i, tokens in enumerate(self._tokens) if tokens.intersection(terms)]
        return sorted(hits, key=lambda hit: (-hit[1], hit[0]))[:k]
