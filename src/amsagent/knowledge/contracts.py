"""Source-faithful passages and system-side retrieval records."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Passage:
    passage_id: str
    document_id: str
    document_title: str
    document_version: str | None
    document_date: str | None
    source_url: str | None
    document_path: str
    section_path: tuple[str, ...]
    text: str
    search_text: str


@dataclass(frozen=True)
class SearchHit:
    passage: Passage
    query: str
    rank: int
    lexical_rank: int | None
    dense_rank: int | None
    lexical_score: float | None
    dense_score: float | None
    fused_score: float
    matched_queries: tuple[str, ...] = ()
