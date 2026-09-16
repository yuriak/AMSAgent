"""Thin development entry point; no service or job orchestration."""

import argparse
import asyncio
import json
from pathlib import Path

from .demo import run_demo


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m amsagent")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Run deterministic synthetic contract demonstrations")
    demo.add_argument("--engine", choices=("llm", "agentic", "both"), default="both")
    demo.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    try:
        result = asyncio.run(run_demo(args.output, args.engine))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Demo failed: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if all(run["status"] == "completed" for run in result["runs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
