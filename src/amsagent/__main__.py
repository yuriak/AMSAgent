"""CLI adapters for core utilities and the shared application service."""

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path

from .demo import run_demo
from .knowledge.cli import add_commands
from .knowledge.cli import run as run_knowledge


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m amsagent")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Run deterministic synthetic contract demonstrations")
    demo.add_argument("--engine", choices=("llm", "agentic", "both"), default="both")
    demo.add_argument("--output", type=Path, required=True, help="New output directory")
    package = sub.add_parser("prepare-package", help="Prepare a validated single-case ZIP")
    package.add_argument("package", type=Path)
    package.add_argument("--output", type=Path, required=True)
    package.add_argument("--max-table-rows", type=int, default=50)
    for source in ("mimic", "alf"):
        export = sub.add_parser(f"export-{source}", help=f"Export one {source} source case")
        export.add_argument("--review-time", type=datetime.fromisoformat, required=True)
        export.add_argument("--output", type=Path, required=True)
        if source == "mimic":
            export.add_argument("--project", required=True)
            export.add_argument("--maximum-bytes-billed", type=int, default=100_000_000_000)
            for name in ("subject-id", "hadm-id", "micro-specimen-id"):
                export.add_argument(f"--{name}", type=int, required=True)
        else:
            export.add_argument("--workbook", type=Path, required=True)
            export.add_argument("--cohort-accession", required=True)
    add_commands(sub)
    from .application.cli import add_commands as add_app_commands

    add_app_commands(sub)
    args = parser.parse_args()
    try:
        if args.command == "app":
            from .application.cli import run

            try:
                return run(args)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                from .application.operator_config import OperatorConfigError
                from .application.paths import DeploymentPathError

                if isinstance(exc, OperatorConfigError):
                    parser.exit(2, f"Application configuration error: {exc}\n")

                if isinstance(exc, DeploymentPathError):
                    parser.exit(2, f"Application location error: {exc}\n")
                message = (
                    "model_endpoint_unavailable"
                    if str(exc) == "model_endpoint_unavailable"
                    else type(exc).__name__
                )
                parser.exit(2, f"Application operation failed: {message}\n")
            except KeyboardInterrupt:
                parser.exit(
                    130, "Scheduler stopped; active workers may continue. Restart to reconcile.\n"
                )
        if args.command == "knowledge":
            return run_knowledge(args)
        if args.command == "prepare-package":
            from .case_package import prepare_from_case_package

            result = prepare_from_case_package(
                args.package, output=args.output, max_table_rows=args.max_table_rows
            )
            print(result.root)
            return 0
        if args.command == "export-mimic":
            from .adapters.mimic.bigquery import BigQueryMimicSource
            from .adapters.mimic.package import export_mimic_case_package

            source = BigQueryMimicSource(
                project=args.project, maximum_bytes_billed=args.maximum_bytes_billed
            )
            export_mimic_case_package(
                source,
                subject_id=args.subject_id,
                hadm_id=args.hadm_id,
                micro_specimen_id=args.micro_specimen_id,
                review_time=args.review_time,
                output=args.output,
            )
            print(args.output)
            return 0
        if args.command == "export-alf":
            from .adapters.alf.package import export_alf_case_package

            export_alf_case_package(
                args.workbook,
                cohort_accession=args.cohort_accession,
                review_time=args.review_time,
                output=args.output,
            )
            print(args.output)
            return 0
        result = asyncio.run(run_demo(args.output, args.engine))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{args.command} failed: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if all(run["status"] == "completed" for run in result["runs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
