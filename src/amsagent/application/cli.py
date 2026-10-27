"""Direct Python service CLI, with no HTTP dependency for batch operation."""

import json
import time
from pathlib import Path

from .operations import batch_run, expand_packages, operate, public
from .service import ApplicationService


def add_commands(sub):
    app = sub.add_parser("app", help="Persistent local application")
    app.add_argument("--root", type=Path, help="Application root (compatible direct mode)")
    app.add_argument(
        "--deployment",
        type=Path,
        help="Deployment TOML; defaults to ./amsagent.toml without --root",
    )
    commands = app.add_subparsers(dest="app_command", required=True)
    exports = commands.add_parser("export", help="Read-only audit/evaluation evidence")
    exports.add_argument("kind", choices=("annotations", "analyses"))
    exports.add_argument("--format", choices=("csv", "jsonl"), default="jsonl")
    exports.add_argument(
        "--output", type=Path, help="New file outside Application root; otherwise stdout"
    )
    exports.add_argument("--submitted-only", action="store_true")
    migration = commands.add_parser(
        "migrate-paths", help="Normalize a stopped legacy root, preserving sealed evidence"
    )
    migration.add_argument("--from-root", type=Path)
    init = commands.add_parser("init")
    init.add_argument("--max-active-runs", type=int, default=2)
    settings = commands.add_parser("settings-apply", help="Apply application defaults from JSON")
    settings.add_argument("--config", type=Path, required=True)
    put = commands.add_parser("endpoint-put")
    put.add_argument("--config", type=Path, required=True)
    put.add_argument("--id")
    for name in ("endpoint-check", "cancel", "report"):
        p = commands.add_parser(name)
        p.add_argument("id")
    imp = commands.add_parser("import")
    imp.add_argument("paths", nargs="+", type=Path)
    for name in ("list", "show"):
        p = commands.add_parser(name)
        p.add_argument("entity", choices=sorted(ApplicationService.TABLES))
        if name == "show":
            p.add_argument("id")
    create = commands.add_parser("analysis-create")
    create.add_argument("--case", required=True)
    create.add_argument("--endpoint", required=True)
    create.add_argument("--config", type=Path)
    submit = commands.add_parser("submit")
    submit.add_argument("ids", nargs="+")
    batch = commands.add_parser("batch-run")
    batch.add_argument("--config", type=Path, required=True)
    batch.add_argument("paths", nargs="+", type=Path)
    server = commands.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)


def run(args):
    command = args.app_command
    service = ApplicationService(
        args.root, deployment=args.deployment, read_only=command == "export"
    )
    if command == "export":
        from .exports import export

        export(service, args.kind, args.format, args.output, submitted_only=args.submitted_only)
        return 0
    if command == "migrate-paths":
        print(json.dumps(service.migrate_paths(args.from_root), indent=2))
        return 0
    if command == "serve":
        from .http import serve

        serve(service, args.host, args.port)
        return 0
    if command == "batch-run":
        value = batch_run(service, json.loads(args.config.read_text()), expand_packages(args.paths))
        print(json.dumps(public(value), indent=2))
        return value["exit_code"]
    if command == "cancel":
        from .scheduler import Scheduler

        with Scheduler(service, "cli") as scheduler:
            service.cancel(args.id)
            while service.get("jobs", args.id)["state"] == "running":
                scheduler.tick(launch=False)
                time.sleep(0.1)
            value = service.get("jobs", args.id)
        print(json.dumps(public(value), indent=2))
        return 0
    operation = command.replace("-", "_")
    if command == "init":
        operation, payload = "initialize", {"max_active_runs": args.max_active_runs}
    elif command == "settings-apply":
        from .operator_config import OperatorConfigError, read_operator_file

        payload = read_operator_file(args.config)
        try:
            value = service.update_settings(payload)
        except (ValueError, TypeError, KeyError):
            raise OperatorConfigError(
                "Invalid application settings; check keys, nested types, limits and Knowledge paths "
                "against configs/reasoning.example.json and docs/configuration.md"
            ) from None
        print(json.dumps(public(value), indent=2))
        return 0
    elif command == "endpoint-put":
        from .operator_config import OperatorConfigError, read_operator_file

        config = read_operator_file(args.config)
        if not isinstance(config, dict):
            raise OperatorConfigError("Endpoint --config must be one JSON object")
        try:
            value = service.endpoint(config, args.id)
        except (ValueError, TypeError, KeyError):
            raise OperatorConfigError(
                "Invalid endpoint configuration; check URL, profile, capacity and preset name/ID "
                "against configs/endpoints.example.json and docs/configuration.md"
            ) from None
        print(json.dumps(public(value), indent=2))
        return 0
    elif command in {"endpoint-check", "cancel", "report"}:
        payload = {"id": args.id}
    elif command == "import":
        payload = {"paths": expand_packages(args.paths)}
    elif command in {"list", "show"}:
        payload = {"entity": args.entity}
        if command == "show":
            payload["id"] = args.id
    elif command == "analysis-create":
        payload = json.loads(args.config.read_text()) if args.config else {}
        payload.update(case_id=args.case, endpoint_id=args.endpoint)
    elif command == "submit":
        payload = {"ids": args.ids}
    value = operate(service, operation, payload)
    print(json.dumps(public(value), indent=2))
    return 1 if command == "import" and value["failed"] else 0
