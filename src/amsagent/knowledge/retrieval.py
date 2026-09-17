"""Shared BM25 + dense + reciprocal-rank fusion, with bounded multi-query use."""

import json
from dataclasses import asdict, dataclass, replace
from threading import Lock

import numpy as np

from ..preparation import canonical_json, digest_bytes
from .build import normalized_vectors
from .contracts import SearchHit
from .lexical import lexical_scores


@dataclass(frozen=True)
class RetrievalConfig:
    rrf_k: int = 60
    candidate_limit: int = 20
    max_per_query: int = 3
    dense_min_score: float = 0.0

    def __post_init__(self):
        if self.rrf_k < 1 or self.candidate_limit < 1 or not 1 <= self.max_per_query <= 3:
            raise ValueError("Invalid retrieval bounds (at most three passages per query)")
        if not np.isfinite(self.dense_min_score):
            raise ValueError("Invalid dense threshold")


class HybridRetriever:
    def __init__(self, snapshot, backend, *, config=None):
        snapshot.verify()
        if backend.identity != snapshot.manifest["embedding"]:
            raise ValueError("Query embedding backend must match the build")
        self.snapshot = snapshot
        self.backend = backend
        self._embedding_lock = Lock()
        self.config = config or RetrievalConfig(**snapshot.manifest["hybrid"])
        self.lexical = json.loads((snapshot.root / "index/lexical.json").read_text())
        self.vectors = np.load(snapshot.root / "index/dense.npy", allow_pickle=False)
        if self.vectors.shape != (len(snapshot.passages), snapshot.manifest["dimensions"]):
            raise ValueError("Dense index shape mismatch")
        if len(self.lexical["counts"]) != len(snapshot.passages):
            raise ValueError("Lexical index count mismatch")
        if not np.isfinite(self.vectors).all():
            raise ValueError("Nonfinite dense index")

    @property
    def identity(self):
        return digest_bytes(
            canonical_json(
                {
                    "build": self.snapshot.identity,
                    "config": asdict(self.config),
                    "embedding": self.backend.identity,
                }
            ).encode()
        )

    def search(self, query, top_k=3):
        if not isinstance(query, str):
            raise TypeError("Query must be text")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be positive")
        query = query.strip()
        if not query:
            return ()
        with self._embedding_lock:
            vector = normalized_vectors([self.backend.embed_query(query)], 1)[0]
        if vector.shape[0] != self.vectors.shape[1]:
            raise ValueError("Query embedding dimension mismatch")
        lexical = lexical_scores(self.lexical, query)
        dense = self.vectors @ vector
        passages = self.snapshot.passages

        def ranks(values, predicate):
            selected = sorted(
                (i for i, v in enumerate(values) if predicate(v)),
                key=lambda i: (-float(values[i]), passages[i].passage_id),
            )[: self.config.candidate_limit]
            return {i: rank for rank, i in enumerate(selected, 1)}

        lr = ranks(lexical, lambda v: v > 0)
        dr = ranks(dense, lambda v: v > self.config.dense_min_score)
        fused = {
            i: sum(1 / (self.config.rrf_k + r[i]) for r in (lr, dr) if i in r)
            for i in lr.keys() | dr.keys()
        }
        order = sorted(fused, key=lambda i: (-fused[i], passages[i].passage_id))[
            : min(top_k, self.config.max_per_query)
        ]
        return tuple(
            SearchHit(
                passages[i],
                query,
                rank,
                lr.get(i),
                dr.get(i),
                float(lexical[i]) if i in lr else None,
                float(dense[i]) if i in dr else None,
                fused[i],
                (query,),
            )
            for rank, i in enumerate(order, 1)
        )


class RetrievalFailure(RuntimeError):
    """Retain successful and failed query records without leaking backend messages."""

    def __init__(self, records, error_type):
        super().__init__("Clinical reference retrieval failed")
        self.records = records
        self.error_type = error_type


def retrieve_many(retriever, queries, *, max_queries=3, top_k_per_query=3, max_total_passages=8):
    if max_queries < 1 or not 1 <= top_k_per_query <= 3 or max_total_passages < 1:
        raise ValueError("Invalid multi-query bounds")
    queries = list(dict.fromkeys(q.strip() for q in queries if q.strip()))[:max_queries]
    matches = {}
    scores = {}
    per_query = []
    # Failure propagates so callers distinguish it from a valid zero-hit result.
    for query in queries:
        try:
            hits = retriever.search(query, top_k=top_k_per_query)
        except Exception as exc:
            per_query.append(
                {"query": query, "status": "failure", "error_type": type(exc).__name__}
            )
            raise RetrievalFailure(per_query, type(exc).__name__) from exc
        per_query.append(
            {
                "query": query,
                "status": "hits" if hits else "zero_hits",
                "results": [asdict(h) for h in hits],
            }
        )
        for hit in hits:
            key = hit.passage.passage_id
            scores[key] = scores.get(key, 0) + 1 / (retriever.config.rrf_k + hit.rank)
            if key in matches:
                matches[key] = replace(
                    matches[key], matched_queries=(*matches[key].matched_queries, query)
                )
            else:
                matches[key] = hit
    order = sorted(matches, key=lambda key: (-scores[key], key))[:max_total_passages]
    merged = tuple(replace(matches[key], rank=i) for i, key in enumerate(order, 1))
    return merged, per_query
