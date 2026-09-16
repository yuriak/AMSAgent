"""Small synthetic source contract; not a schema for other Site Adapters."""

import json
from datetime import datetime
from pathlib import Path

from ..preparation import (
    AdapterIdentity,
    CaseWorkspace,
    CompiledPatientContext,
    PreparedRun,
    canonical_json,
    seal_prepared_run,
)


def _time(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Synthetic source timestamps must include a timezone")
    return result


def prepare_synthetic(
    source: Path,
    *,
    case_id: str,
    specimen_id: str,
    review_time: datetime,
    output: Path,
) -> PreparedRun:
    """Resolve a caller-selected synthetic case and filter on its availability time."""
    if review_time.utcoffset() is None:
        raise ValueError("Review time must include a timezone")
    payload = json.loads(source.read_text(encoding="utf-8"))
    if payload.get("synthetic") is not True:
        raise ValueError("This adapter accepts explicitly synthetic fixtures only")
    matches = [case for case in payload["cases"] if case["case_id"] == case_id]
    if len(matches) != 1:
        raise ValueError("Case locator must resolve uniquely")
    case = matches[0]
    specimens = [s for s in case["specimens"] if s["id"] == specimen_id]
    if len(specimens) != 1:
        raise ValueError("Specimen locator must resolve uniquely within the case")
    specimen = specimens[0]
    if specimen["type"] != "blood" or specimen["positive"] is not True:
        raise ValueError("The specified trigger must be a positive blood specimen")
    if _time(specimen["available_at"]) > review_time:
        raise ValueError("The specified trigger is not available at review time")
    records = case["records"]
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("Synthetic record IDs must be unique")
    visible = sorted(
        (r for r in records if _time(r["available_at"]) <= review_time),
        key=lambda r: (_time(r["available_at"]), r["id"]),
    )
    snapshot = {
        "synthetic": True,
        "case_id": case_id,
        "trigger": specimen,
        "review_time": review_time.isoformat(),
        "records": visible,
    }
    # Both representations are rendered from this one snapshot, never separate queries.
    context = [
        "# Synthetic Patient Context",
        "",
        f"Case: {case_id}",
        f"Trigger specimen: {specimen_id}",
        f"Review time: {review_time.isoformat()}",
        "",
        "This fixture is invented for software testing. Missing domains are unavailable.",
    ]
    for domain in sorted({r["domain"] for r in visible}):
        context.extend(["", f"## {domain}"])
        context.extend(
            f"- [{r['id']}] {r['text']} (available {r['available_at']})"
            for r in visible
            if r["domain"] == domain
        )
    output.mkdir(parents=True, exist_ok=False)
    workspace = output / "workspace"
    (workspace / "data").mkdir(parents=True)
    (output / "context.md").write_text("\n".join(context) + "\n", encoding="utf-8")
    (workspace / "data/case.json").write_text(canonical_json(snapshot) + "\n", encoding="utf-8")
    (workspace / "DATA_DICTIONARY.md").write_text(
        "# Synthetic source dictionary\n\n"
        "data/case.json contains one invented case at its review_time.\n"
        "case_id locates the case; trigger.id locates its positive blood specimen.\n"
        "records contains id (unique within the case), domain, text, and available_at.\n"
        "available_at is the timestamp when that entire record became available.\n"
        "Only records with available_at <= review_time are included.\n"
        "These simple time semantics apply only to this synthetic adapter.\n"
        "Missing domains and absent facts are unavailable, not normal/negative findings.\n"
        "This fixture is not a complete EHR and supplies no Clinical Knowledge.\n",
        encoding="utf-8",
    )
    return seal_prepared_run(
        output,
        adapter=AdapterIdentity("synthetic", "1.0.0"),
        locator={"case_id": case_id, "specimen_id": specimen_id},
        review_time=review_time,
        context=CompiledPatientContext("context.md"),
        workspace=CaseWorkspace("workspace", "DATA_DICTIONARY.md"),
    )
