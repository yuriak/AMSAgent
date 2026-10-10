"""Read-only completion and formal export for one Analysis and one annotator."""

import io
import json

from ..preparation import canonical_json, digest_bytes
from .annotation_schema import clean_response, validate_schema, visible
from .exports import write_export


def rows_for(service, identifier, annotator_id):
    service._annotation_key(identifier, "M1", annotator_id)
    _, _, tasks = service.review_report(identifier)
    task_ids = [task.id for task in tasks.tasks]
    records = {}
    with service.db() as db:
        rows = db.execute(
            "SELECT analysis_id, task_id, annotator_id, data FROM annotations "
            "WHERE analysis_id=? AND annotator_id=?",
            (identifier, annotator_id),
        ).fetchall()
    for analysis, task, annotator, raw in rows:
        record = json.loads(raw)
        if (record.get("analysis_id"), record.get("task_id"), record.get("annotator_id")) != (
            analysis,
            task,
            annotator,
        ):
            raise ValueError("invalid_annotation_record")
        if task not in task_ids or task in records:
            raise ValueError("invalid_annotation_task")
        schema = validate_schema(record["schema"])
        if digest_bytes(canonical_json(schema).encode()) != record["schema_digest"]:
            raise ValueError("annotation_schema_changed")
        cleaned, _ = clean_response(schema, record["response"])
        if cleaned != record["response"]:
            raise ValueError("invalid_annotation_record")
        # Same legacy interpretation as _annotation_lifecycle, without writing during export.
        if record.get("lifecycle_version") != 2:
            record = {
                **record,
                "legacy_status": record["status"],
                "status": "draft" if record.get("response") else "untouched",
                "submitted_at": None,
                "lifecycle_version": 2,
            }
        if record["status"] not in {"draft", "submitted", "untouched"}:
            raise ValueError("invalid_annotation_record")
        if record["status"] == "submitted" and (
            not record.get("submitted_at")
            or any(
                f.get("required") and visible(f, cleaned) and f["id"] not in cleaned
                for f in schema["fields"]
            )
        ):
            raise ValueError("invalid_annotation_submission")
        records[task] = record
    return task_ids, [records[t] for t in task_ids if t in records]


def progress(service, identifier, annotator_id):
    tasks, rows = rows_for(service, identifier, annotator_id)
    submitted = sum(r["status"] == "submitted" for r in rows)
    return {
        "analysis_id": identifier,
        "annotator_id": annotator_id,
        "saved": len(rows),
        "submitted": submitted,
        "total": len(tasks),
        "complete": submitted == len(tasks),
    }


def download(service, identifier, annotator_id, format):
    if format not in {"csv", "jsonl"}:
        raise ValueError("invalid_export_format")
    tasks, rows = rows_for(service, identifier, annotator_id)
    if len(rows) != len(tasks) or any(r["status"] != "submitted" for r in rows):
        raise ValueError("annotation_incomplete")
    provenance = service._export_provenance(identifier)
    # Add endpoint provenance without changing the generic cohort exporter.
    analysis = service.get("analyses", identifier)
    provenance.update(
        endpoint_id=analysis["endpoint_id"],
        endpoint_name=analysis["configuration"]["endpoint"]["name"],
    )
    stream = io.StringIO(newline="")
    write_export([{**provenance, **r} for r in rows], stream, format, kind="annotations")
    return stream.getvalue().encode("utf-8")
