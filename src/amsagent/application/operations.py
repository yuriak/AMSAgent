"""Transport-independent operation dispatch and blocking batch workflow."""

import time
from pathlib import Path

from .configuration import probe
from .scheduler import Scheduler
from .storage import atomic


def public(value):
    """Ordinary inspection never prints credentials; storage keeps complete snapshots."""
    if isinstance(value, dict):
        return {k: ("[redacted]" if k == "api_key" else public(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [public(v) for v in value]
    return value


def operate(service, operation, payload):
    review_operations = {
        "review_payload",
        "workspace_inventory",
        "workspace_page",
        "knowledge_passage",
        "annotation_get",
        "annotation_save",
        "annotation_statuses",
        "annotation_progress",
        "diagnostics_index",
        "diagnostics_trace",
    }
    if operation in review_operations:
        return getattr(service, operation)(**payload)
    if operation == "management":
        return service.management_snapshot()
    if operation == "settings_update":
        return service.update_settings(payload)
    if operation == "endpoint_patch":
        return service.patch_endpoint(payload["id"], payload["changes"])
    if operation == "case_management":
        return service.case_management(payload["id"])
    if operation == "analysis_management":
        return service.analysis_management(payload["id"])
    if operation == "bulk_analysis":
        return service.bulk_analysis(**payload)
    if operation == "cancel_analysis":
        return service.cancel_analysis(payload["id"])
    if operation == "retry_analysis":
        return service.retry_analysis(payload["id"])
    if operation == "initialize":
        service.configure(**payload)
        return service.settings
    if operation == "endpoint_put":
        return service.endpoint(payload["config"], payload.get("id"))
    if operation == "endpoint_check":
        return service.check_endpoint(payload["id"])
    if operation == "import":
        return service.import_packages(payload["paths"])
    if operation == "list":
        return service.listing(payload["entity"])
    if operation == "show":
        return service.get(payload["entity"], payload["id"])
    if operation == "analysis_create":
        return service.create_analysis(**payload)
    if operation == "submit":
        return service.enqueue(payload["ids"])
    if operation == "cancel":
        return service.cancel(payload["id"])
    if operation == "report":
        return {"markdown": service.report(payload["id"])}
    raise ValueError("Unknown operation")


def batch_run(service, config, paths):
    """Own the root before preflight/import/enqueue; summarize only this invocation."""
    with Scheduler(service, "cli") as scheduler:
        if "application" in config:
            service.configure(**config["application"])
        endpoint_ids = {}
        for name, definition in config["endpoints"].items():
            record = service.endpoint(definition)
            probe(record)
            endpoint_ids[name] = record["id"]
        plans = config["analyses"]
        if not plans or any(p["endpoint"] not in endpoint_ids for p in plans):
            raise ValueError("Analysis plans must select configured endpoints")
        imported = service.import_packages(paths)
        selected = list(dict.fromkeys(o["case_id"] for o in imported["outcomes"] if "case_id" in o))
        if not selected:
            return {"import_batch": imported, "analyses": [], "exit_code": 2}
        analyses, failures = [], []
        for case_id in selected:
            for plan in plans:
                options = {k: v for k, v in plan.items() if k != "endpoint"}
                try:
                    a = service.create_analysis(case_id, endpoint_ids[plan["endpoint"]], **options)
                    analyses.append(a["id"])
                    service.enqueue([a["id"]])
                except Exception as exc:  # noqa: BLE001 -- independent batch item
                    failures.append({"case_id": case_id, "failure_code": type(exc).__name__})
        while True:
            scheduler.tick()
            current = [j for j in service.listing("jobs") if j["analysis_id"] in analyses]
            if all(j["state"] not in {"queued", "running"} for j in current):
                break
            time.sleep(0.1)
        results = [service.get("analyses", i) for i in analyses]
        summary = {
            "import_batch": imported,
            "analyses": [
                {"id": a["id"], "status": a["status"], "run_path": a["run_path"]} for a in results
            ],
            "submission_failures": failures,
            "exit_code": 0
            if not failures
            and not imported["failed"]
            and all(a["status"] == "completed" for a in results)
            else 1,
        }
        atomic(service.root / "imports" / (imported["id"] + "-summary.json"), summary)
        return summary


def expand_packages(paths):
    result = []
    for path in paths:
        path = Path(path)
        result.extend(sorted(path.glob("*.zip")) if path.is_dir() else [path])
    return result
