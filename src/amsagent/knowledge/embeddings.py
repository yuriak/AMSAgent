"""Replaceable embedding boundary; the CPU implementation is an optional extra."""

from typing import Protocol

import numpy as np

from ..preparation import digest_bytes


class EmbeddingBackend(Protocol):
    @property
    def identity(self) -> dict: ...
    def count_tokens(self, text: str) -> int: ...
    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class FastEmbedBackend:
    def __init__(self, model="BAAI/bge-small-en-v1.5", *, cache_dir=None, local_files_only=False):
        from importlib.metadata import version

        from fastembed import TextEmbedding

        self.model = TextEmbedding(
            model_name=model,
            cache_dir=cache_dir,
            local_files_only=local_files_only,
            threads=2,
            providers=["CPUExecutionProvider"],
        )
        self._identity = {
            "backend": "fastembed-cpu",
            "model": model,
            "library_version": version("fastembed"),
            "encoding": "passage/query",
        }
        # The selected ONNX text model exposes the tokenizer used for encoding.
        self.tokenizer = self.model.model.tokenizer
        self._max_tokens = (
            self.tokenizer.truncation["max_length"] if self.tokenizer.truncation else 512
        )
        model_dir = self.model.model._model_dir
        self._identity["artifacts"] = {
            path.relative_to(model_dir).as_posix(): digest_bytes(path.read_bytes())
            for path in sorted(model_dir.rglob("*"))
            if path.is_file()
            and (path.suffix in {".json", ".onnx"} or path.name.endswith(".onnx_data"))
        }

    @property
    def identity(self):
        return dict(self._identity)

    def count_tokens(self, text):
        # Count without truncation so segmentation cannot silently lose input.
        from tokenizers import Tokenizer

        if not hasattr(self, "_counter"):
            self._counter = Tokenizer.from_str(self.tokenizer.to_str())
            self._counter.no_truncation()
        return len(self._counter.encode(text).ids)

    def embed_documents(self, texts):
        if any(self.count_tokens(text) > self._max_tokens - 16 for text in texts):
            raise ValueError(
                "Passage exceeds embedding input budget; rebuild with smaller sections"
            )
        return np.asarray(list(self.model.passage_embed(texts)), dtype=np.float32)

    def embed_query(self, text):
        if self.count_tokens(text) > self._max_tokens - 16:
            raise ValueError("Query exceeds embedding input budget")
        return np.asarray(list(self.model.query_embed(text)), dtype=np.float32)[0]
