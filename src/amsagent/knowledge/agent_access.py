"""Model-visible search capability with private per-call provenance."""

import json
from dataclasses import asdict
from threading import Lock

from .formatting import format_knowledge


class ClinicalKnowledgeSearch:
    def __init__(self, retriever, log_path):
        self._retriever = retriever
        self._log_path = log_path
        self._lock = Lock()

    def __call__(self, query: str, top_k: int = 3) -> str:
        record = {"query": query, "top_k": top_k}
        try:
            hits = self._retriever.search(query, top_k=top_k)
            record.update(
                status="hits" if hits else "zero_hits", results=[asdict(hit) for hit in hits]
            )
            return format_knowledge(hits) or "No relevant external reference passages were found."
        except Exception as exc:  # noqa: BLE001 -- tool errors stay out of model-visible text
            record.update(status="failure", error_type=type(exc).__name__)
            return "No external reference passages are available for this query."
        finally:
            with self._lock, self._log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
