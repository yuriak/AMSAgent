"""Invented reference text and deterministic embeddings, never clinical guidance."""

import re

import numpy as np

from amsagent.knowledge import HybridRetriever, build_knowledge


class TinyEmbedding:
    def __init__(self):
        self.identity = {"backend": "invented-test-embedding", "model": "two-topics-1"}

    def count_tokens(self, text):
        return len(re.findall(r"\w+|[^\w\s]", text))

    def embed_documents(self, texts):
        return np.asarray([self.embed_query(t) for t in texts], dtype=np.float32)

    def embed_query(self, text):
        if text == "unrelated":
            return np.array([0, 0, -1], dtype=np.float32)
        if text == "semantic synonym":
            return np.array([3, 0, 0], dtype=np.float32)
        words = text.lower().split()
        return np.array(
            [words.count("alpha") + words.count("ampicillin"), words.count("renal"), 1],
            dtype=np.float32,
        )


def collection(root):
    root.mkdir()
    (root / "alpha.md").write_text(
        '---\ntitle: Reference Alpha\nversion: "2"\ndate: "2026-01"\nsource_url: https://example.org/reference\n---\n# Reference Alpha\n\n## First topic\n\nalpha ampicillin reference statement one.\n\n## Second topic\n\nalpha ampicillin reference statement two.\n\n## Third topic\n\nalpha reference statement three.\n\n## Fourth topic\n\nalpha reference statement four.\n'
    )
    (root / "renal.md").write_text(
        "# Kidney reference\n\n## Observations\n\nrenal renal renal reference statement.\n"
    )
    return root


def knowledge(tmp_path):
    source = collection(tmp_path / "source")
    backend = TinyEmbedding()
    snapshot = build_knowledge(source, tmp_path / "build", backend)
    return source, HybridRetriever(snapshot, backend)


def useful_judgments(payload, useful=True):
    return {
        "judgments": [
            {"query_id": q["query_id"], "passage_id": pid, "useful": useful}
            for q in payload["queries"]
            for pid in q["candidate_passage_ids"]
        ]
    }
