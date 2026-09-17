"""Manual knowledge build and diagnostic search commands."""

import json
from dataclasses import asdict
from pathlib import Path

from .build import KnowledgeSnapshot, build_knowledge
from .embeddings import FastEmbedBackend
from .ingestion import SegmentationConfig
from .retrieval import HybridRetriever


def add_commands(sub):
    parser = sub.add_parser(
        "knowledge", help="Build or search a fixed clinical reference collection"
    )
    commands = parser.add_subparsers(dest="knowledge_command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--source", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--model", default="BAAI/bge-small-en-v1.5")
    build.add_argument("--max-tokens", type=int, default=384)
    search = commands.add_parser("search")
    search.add_argument("--index", type=Path, required=True)
    search.add_argument("--query", required=True)
    search.add_argument("--top-k", type=int, choices=(1, 2, 3), default=3)
    for command in (build, search):
        command.add_argument("--cache-dir", type=Path)
        command.add_argument("--local-files-only", action="store_true")


def run(args):
    if args.knowledge_command == "build":
        if args.output.exists():
            raise FileExistsError(args.output)
        backend = FastEmbedBackend(
            args.model, cache_dir=args.cache_dir, local_files_only=args.local_files_only
        )
        result = build_knowledge(
            args.source,
            args.output,
            backend,
            segmentation=SegmentationConfig(max_tokens=args.max_tokens),
        )
        print(
            json.dumps(
                {
                    "build_id": result.identity,
                    "passages": len(result.passages),
                    "output": str(result.root),
                },
                indent=2,
            )
        )
    else:
        snapshot = KnowledgeSnapshot.load(args.index)
        backend = FastEmbedBackend(
            snapshot.manifest["embedding"]["model"],
            cache_dir=args.cache_dir,
            local_files_only=args.local_files_only,
        )
        hits = HybridRetriever(snapshot, backend).search(args.query, top_k=args.top_k)
        print(json.dumps([asdict(hit) for hit in hits], ensure_ascii=False, indent=2))
    return 0
