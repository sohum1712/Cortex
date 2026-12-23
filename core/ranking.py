"""core/ranking.py — Keyword scoring (BM25) and reciprocal rank fusion."""

import math
import re
from collections import Counter

_WORD = re.compile(r"\w+(?:[-.]\w+)*", re.UNICODE)
_STOP = frozenset(
    "a an and are as at be by can do does for from get how i in is it of on or per "
    "that the there this to was what when where which who will with you".split())


def tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


def bm25(query: str, documents: dict, k1: float = 1.5, b: float = 0.75) -> list:
    """Keys of documents that share a word with the query, best first."""
    counts = {key: Counter(tokens(text)) for key, text in documents.items()}
    if not counts:
        return []
    lengths = {key: sum(c.values()) for key, c in counts.items()}
    average = sum(lengths.values()) / len(lengths) or 1
    scores: Counter = Counter()
    for term in set(tokens(query)):
        matching = [key for key, c in counts.items() if term in c]
        idf = math.log(1 + (len(counts) - len(matching) + 0.5) / (len(matching) + 0.5))
        for key in matching:
            tf = counts[key][term]
            scores[key] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * lengths[key] / average))
    return [key for key, _ in scores.most_common()]


def fuse(rankings: list[list], constant: int = 60) -> list:
    """Reciprocal rank fusion: reward items ranked high in any list."""
    scores: Counter = Counter()
    for ranking in rankings:
        for position, key in enumerate(ranking):
            scores[key] += 1 / (constant + position + 1)
    return [key for key, _ in scores.most_common()]
