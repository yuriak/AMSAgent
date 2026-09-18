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
        if snapshot.manifest["schema_version"] >= 2:
            ids = json.loads((snapshot.root / "index/passage_ids.json").read_text())
            by_id = {p.passage_id: p for p in snapshot.passages}
            from .eligibility import EligibilityConfig

            expected = [
                p.passage_id
                for p in snapshot.passages
                if EligibilityConfig(**snapshot.manifest["eligibility"]).allows(p)
            ]
            if ids != expected or len(ids) != snapshot.manifest["indexed_passage_count"]:
                raise ValueError("Knowledge index membership mismatch")
            self.passages = tuple(by_id[key] for key in ids)
        else:
            self.passages = snapshot.passages
        self.lexical = json.loads((snapshot.root / "index/lexical.json").read_text())
        self.vectors = np.load(snapshot.root / "index/dense.npy", allow_pickle=False)
        if self.vectors.shape != (len(self.passages), snapshot.manifest["dimensions"]):
            raise ValueError("Dense index shape mismatch")
        if len(self.lexical["counts"]) != len(self.passages):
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
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be positive")
        return self.candidates(query, candidate_k=min(top_k, self.config.max_per_query))

    def candidates(self, query, candidate_k=6):
        """Internal raw candidates; ordinary model-facing search stays capped at three."""
        if not isinstance(query, str):
            raise TypeError("Query must be text")
        if type(candidate_k) is not int or not 1 <= candidate_k <= 6:
            raise ValueError("candidate_k must be between one and six")
        query = query.strip()
        if not query or not self.passages:
            return ()
        with self._embedding_lock:
            vector = normalized_vectors([self.backend.embed_query(query)], 1)[0]
        if vector.shape[0] != self.vectors.shape[1]:
            raise ValueError("Query embedding dimension mismatch")
        lexical = lexical_scores(self.lexical, query)
        dense = self.vectors @ vector
        passages = self.passages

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
        order = sorted(fused, key=lambda i: (-fused[i], passages[i].passage_id))[:candidate_k]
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
    per_query = []
    groups = []
    for query in queries:
        try:
            hits = retriever.search(query, top_k=top_k_per_query)
        except Exception as exc:
            per_query.append(
                {"query": query, "status": "failure", "error_type": type(exc).__name__}
            )
            raise RetrievalFailure(per_query, type(exc).__name__) from exc
        groups.append((query, hits))
        per_query.append(
            {
                "query": query,
                "status": "hits" if hits else "zero_hits",
                "results": [asdict(h) for h in hits],
            }
        )
    return merge_hits(groups, rrf_k=retriever.config.rrf_k, limit=max_total_passages), per_query


def merge_hits(groups, *, rrf_k=60, limit=8):
    """Deterministic cross-query fusion, retaining original per-query rank weights."""
    matches, scores = {}, {}
    for query, hits in groups:
        for hit in hits:
            key = hit.passage.passage_id
            scores[key] = scores.get(key, 0) + 1 / (rrf_k + hit.rank)
            if key in matches:
                matches[key] = replace(
                    matches[key], matched_queries=(*matches[key].matched_queries, query)
                )
            else:
                matches[key] = replace(hit, query=query, matched_queries=(query,))
    order = sorted(matches, key=lambda key: (-scores[key], key))[:limit]
    return tuple(replace(matches[key], rank=i) for i, key in enumerate(order, 1))


def retrieve_candidates(retriever, queries):
    """Up to three independent query records; no cross-query merge before filtering."""
    groups, records = [], []
    for query in list(dict.fromkeys(q.strip() for q in queries if q.strip()))[:3]:
        try:
            hits = retriever.candidates(query, candidate_k=6)
        except Exception as exc:
            records.append({"query": query, "status": "failure", "error_type": type(exc).__name__})
            raise RetrievalFailure(records, type(exc).__name__) from exc
        groups.append((query, hits))
        records.append(
            {
                "query": query,
                "status": "hits" if hits else "zero_hits",
                "results": [asdict(h) for h in hits],
            }
        )
    return groups, records
