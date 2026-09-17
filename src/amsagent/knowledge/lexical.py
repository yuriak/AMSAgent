"""Small local BM25 index; no retrieval service or executable serialization."""

import math
import re
from collections import Counter


def tokenize(text):
    return re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE)


def build_lexical(passages):
    counts = [dict(Counter(tokenize(p.search_text))) for p in passages]
    return {"version": 1, "k1": 1.5, "b": 0.75, "counts": counts}


def lexical_scores(index, query):
    counts = index["counts"]
    n = len(counts)
    lengths = [sum(c.values()) for c in counts]
    avg = sum(lengths) / n if n else 1
    scores = [0.0] * n
    for term in set(tokenize(query)):
        df = sum(term in c for c in counts)
        idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
        for i, c in enumerate(counts):
            freq = c.get(term, 0)
            if freq:
                denom = freq + index["k1"] * (1 - index["b"] + index["b"] * lengths[i] / avg)
                scores[i] += idf * freq * (index["k1"] + 1) / denom
    return scores
