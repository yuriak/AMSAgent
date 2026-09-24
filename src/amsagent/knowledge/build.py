"""Explicit snapshot build/load. Never compares against or refreshes live sources."""

import json
import shutil
import warnings
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import yaml

from ..preparation import (
    InputIntegrityError,
    artifact_path,
    canonical_json,
    digest_bytes,
    file_inventory,
)
from .contracts import Passage
from .eligibility import EligibilityConfig
from .ingestion import SegmentationConfig
from .lexical import build_lexical
from .sources import SOURCE_HANDLERS

SCHEMA = 2


def normalized_vectors(values, rows):
    values = np.asarray(values, dtype=np.float32)
    if (
        values.ndim != 2
        or values.shape[0] != rows
        or not values.shape[1]
        or not np.isfinite(values).all()
    ):
        raise ValueError("Invalid embedding matrix")
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    if (norms == 0).any():
        raise ValueError("Zero embedding vector")
    return values / norms


@dataclass(frozen=True)
class KnowledgeSnapshot:
    root: Path
    manifest: dict
    passages: tuple[Passage, ...]

    @property
    def identity(self):
        return self.manifest["build_id"]

    def verify(self):
        inventory = dict(file_inventory(self.root))
        inventory.pop("manifest.json", None)
        if inventory != self.manifest["artifacts"]:
            raise InputIntegrityError("Knowledge artifacts differ from the completed build")
        payload = {k: v for k, v in self.manifest.items() if k not in {"created_at", "build_id"}}
        if digest_bytes(canonical_json(payload).encode()) != self.identity:
            raise InputIntegrityError("Knowledge manifest identity mismatch")
        disk = json.loads((self.root / "manifest.json").read_text())
        if disk != self.manifest:
            raise InputIntegrityError("Knowledge manifest changed")

    @classmethod
    def load(cls, root):
        root = Path(root).resolve()
        manifest = json.loads(artifact_path(root, "manifest.json").read_text())
        if manifest.get("schema_version") not in {1, SCHEMA}:
            raise ValueError("Unsupported knowledge snapshot schema")
        result = cls(root, manifest, ())
        result.verify()
        passages = []
        for line in (root / "passages.jsonl").read_text().splitlines():
            row = json.loads(line)
            row["section_path"] = tuple(row["section_path"])
            passages.append(Passage(**row))
        if len(passages) != manifest["passage_count"] or not passages:
            raise ValueError("Knowledge passage count mismatch")
        if len({p.passage_id for p in passages}) != len(passages):
            raise ValueError("Duplicate passage identifiers")
        return cls(root, manifest, tuple(passages))


def build_knowledge(source, output, backend, *, segmentation=None, eligibility=None):
    source = Path(source).resolve()
    output = Path(output).resolve()
    if not source.is_dir():
        raise ValueError("Knowledge source must be a directory")
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("Source and build directories must not overlap")
    if output.exists():
        raise FileExistsError(output)
    config = segmentation or SegmentationConfig()
    eligibility = eligibility or EligibilityConfig()
    documents = []
    passages = []
    frozen = {}
    skipped = []
    for path in sorted(source.rglob("*")):
        if path.is_dir():
            continue
        relative = path.relative_to(source).as_posix()
        handler = SOURCE_HANDLERS.get(path.suffix.casefold())
        if handler is None:
            reason = "Unsupported source extension"
            skipped.append({"path": relative, "reason": reason})
            warnings.warn(f"Skipping {relative}: {reason}", UserWarning, stacklevel=2)
            continue
        # Refuse symlinks in any path component, including linked source directories.
        artifact_path(source, relative)
        try:
            raw = path.read_bytes()
            ingested = handler.ingest(
                relative, raw, config=config, count_tokens=backend.count_tokens
            )
            metadata, extracted = ingested.metadata, ingested.passages
            if not extracted:
                raise ValueError("No passages")
        except (UnicodeError, ValueError, yaml.YAMLError) as exc:
            reason = type(exc).__name__ + ": " + str(exc)
            skipped.append({"path": relative, "reason": reason})
            warnings.warn(f"Skipping {relative}: {reason}", UserWarning, stacklevel=2)
            continue
        frozen[relative] = raw
        passages.extend(extracted)
        documents.append(
            {
                "path": relative,
                "sha256": digest_bytes(raw),
                "document_id": extracted[0].document_id,
                "metadata": json.loads(json.dumps(metadata, default=str)),
                "source_format": path.suffix.casefold().lstrip("."),
                "handler": {"name": handler.name, "version": handler.version},
                "ingestion": ingested.diagnostics,
                "passage_count": len({p.passage_id for p in extracted}),
            }
        )
    if not passages:
        raise ValueError("No valid knowledge documents remain")
    passages = list({p.passage_id: p for p in passages}.values())
    indexed = [p for p in passages if eligibility.allows(p)]
    vectors = (
        normalized_vectors(backend.embed_documents([p.search_text for p in indexed]), len(indexed))
        if indexed
        else np.empty((0, 0), dtype=np.float32)
    )
    output.mkdir(parents=True, exist_ok=False)
    try:
        (output / "documents").mkdir()
        (output / "index").mkdir()
        for name, raw in frozen.items():
            target = output / "documents" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        (output / "passages.jsonl").write_text(
            "".join(canonical_json(asdict(p)) + "\n" for p in passages), encoding="utf-8"
        )
        (output / "index/passage_ids.json").write_text(
            canonical_json([p.passage_id for p in indexed]) + "\n", encoding="utf-8"
        )
        lexical = build_lexical(indexed)
        (output / "index/lexical.json").write_text(canonical_json(lexical) + "\n", encoding="utf-8")
        np.save(output / "index/dense.npy", vectors, allow_pickle=False)
        manifest = {
            "schema_version": SCHEMA,
            "documents": documents,
            "skipped": skipped,
            "passage_count": len(passages),
            "indexed_passage_count": len(indexed),
            "eligibility": asdict(eligibility),
            "segmentation": asdict(config),
            "lexical": {
                "algorithm": "BM25",
                "tokenizer": "unicode-casefold-words-1",
                "k1": 1.5,
                "b": 0.75,
            },
            "embedding": backend.identity,
            "dimensions": vectors.shape[1],
            "hybrid": {
                "rrf_k": 60,
                "candidate_limit": 20,
                "max_per_query": 3,
                "dense_min_score": 0.0,
            },
            "artifacts": dict(file_inventory(output)),
        }
        manifest["build_id"] = digest_bytes(canonical_json(manifest).encode())
        manifest["created_at"] = datetime.now(UTC).isoformat()
        # Manifest is the completion marker; partial builds are never loadable.
        (output / "manifest.json").write_text(canonical_json(manifest) + "\n", encoding="utf-8")
        return KnowledgeSnapshot.load(output)
    except BaseException:
        shutil.rmtree(output)
        raise
