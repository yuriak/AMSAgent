"""Read-only evidence projections. Unknown observations remain null, never zero."""

import csv
import json
import re
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

from ..tasks import load_task_package


def total(values):
    values = list(values)
    return sum(values) if all(type(v) in (int, float) for v in values) else None


def passage_ids(records):
    return {
        h["passage"]["passage_id"]
        for record in records
        for h in record.get("results", [])
        if isinstance(h, dict)
        and isinstance(h.get("passage"), dict)
        and isinstance(h["passage"].get("passage_id"), str)
    }


class Exports:
    def _export_provenance(self, analysis_id):
        analysis = self.verified_analysis(analysis_id)
        case = self.get("cases", analysis["case_id"])
        config = analysis["configuration"]
        return {
            "case_id": case["id"],
            "source": case["source"],
            "analysis_id": analysis_id,
            "engine": config["engine"],
            "model": config["endpoint"]["profile"]["model"],
            "analysis_created_at": analysis["created_at"],
            "configuration_sha256": analysis["configuration_sha256"],
            "prepared_id": config["prepared_id"],
            "task_package_digest": config["task_digest"],
            "knowledge_build_id": (config.get("knowledge") or {}).get("build_id"),
        }

    def export_annotations(self, *, submitted_only=False):
        # No annotation_get/statuses: those deliberately migrate legacy lifecycles.
        with self.db() as db:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotations'"
            ).fetchone()
            records = (
                [
                    json.loads(r[0])
                    for r in db.execute("SELECT data FROM annotations ORDER BY rowid")
                ]
                if exists
                else []
            )
        return [
            {**self._export_provenance(r["analysis_id"]), **r}
            for r in records
            if not submitted_only or r["status"] == "submitted"
        ]

    def _export_trace_summary(self, identifier, number, engine, has_knowledge):
        used, searches, outcomes = set(), [], {}
        if engine == "llm":
            traces = [
                self.diagnostics_trace(identifier, number, t.id) for t in load_task_package().tasks
            ]
            complete = all(t["available"] for t in traces)
            for item in traces:
                retrieval = item.get("trace", {}).get("retrieval", {})
                # Count executed queries, not proposed queries or filter model calls.
                searches.extend(retrieval.get("raw_per_query", retrieval.get("per_query", [])))
                used.update(passage_ids([retrieval]))
            return {
                "trace_complete": complete,
                "search_calls": len(searches) if complete else None,
                "observed_search_calls": len(searches),
                "search_outcomes": dict(Counter(r.get("status", "unknown") for r in searches)),
                "used_passage_ids": sorted(used),
                "tool_calls": None,
                "tool_outcomes": None,
            }
        trace = self.diagnostics_trace(identifier, number)
        trajectory = trace["trajectory"]
        info = trajectory.get("info", {})
        for message in trajectory.get("messages", []):
            extra = message.get("extra", {})
            if "returncode" in extra:
                outcome = (
                    "succeeded"
                    if extra["returncode"] == 0 and not extra.get("has_error")
                    else "failed"
                )
                outcomes[outcome] = outcomes.get(outcome, 0) + 1
        searches = trace["searches"]
        used.update(passage_ids(searches))
        # A missing search file is ambiguous if knowledge was configured; the
        # tool count/trajectory can still be exported independently.
        search_file = (
            self.root
            / "runs"
            / identifier
            / "attempts"
            / f"{number:04d}"
            / "knowledge_search.jsonl"
        )
        complete = "tool_calls" in info
        search_known = search_file.exists() or (complete and not has_knowledge)
        return {
            "trace_complete": complete,
            "search_calls": len(searches) if search_known else None,
            "observed_search_calls": len(searches),
            "search_outcomes": dict(Counter(r.get("status", "unknown") for r in searches)),
            "used_passage_ids": sorted(used),
            "tool_calls": info.get("tool_calls"),
            "tool_outcomes": outcomes if complete else None,
        }

    def export_analyses(self):
        rows = []
        for analysis in self.listing("analyses"):
            identifier = analysis["id"]
            row = self._export_provenance(identifier)
            management = self.analysis_management(identifier)
            row.update(
                status=management["status"],
                registry_status=analysis["status"],
                artifact_status=None,
                failure_category=management["failure_code"],
                valid_report=None,
                covered_tasks=None,
                covered_task_count=None,
                expected_task_count=len(load_task_package().tasks),
                attempt_count=None,
                elapsed_seconds=None,
                model_calls=None,
                input_tokens=None,
                output_tokens=None,
                tool_calls=None,
                search_calls=None,
                used_passage_ids=None,
                cited_passage_ids=None,
                attempts=[],
                evidence_errors=[],
            )
            try:
                index = self.diagnostics_index(identifier)
                row["attempt_count"] = len(index["attempts"])
                for meta in index["attempts"]:
                    record = dict(meta)
                    if meta["status"] != "unavailable":
                        try:
                            record.update(
                                self._export_trace_summary(
                                    identifier,
                                    meta["attempt"],
                                    row["engine"],
                                    bool(row["knowledge_build_id"]),
                                )
                            )
                        except (OSError, ValueError, KeyError, TypeError):
                            record["trace_error"] = "trace_unavailable"
                    row["attempts"].append(record)
                attempts = row["attempts"]
                row["artifact_status"] = attempts[-1]["status"] if attempts else "not_started"
                row["elapsed_seconds"] = total(a.get("elapsed_seconds") for a in attempts)
                row["model_calls"] = total(a.get("backend_calls") for a in attempts)
                for key in ("input_tokens", "output_tokens"):
                    row[key] = total((a.get("usage") or {}).get(key) for a in attempts)
                for key in ("tool_calls", "search_calls"):
                    row[key] = total(a.get(key) for a in attempts)
                row["observed_used_passage_ids"] = sorted(
                    {p for a in attempts for p in a.get("used_passage_ids", [])}
                )
                row["used_passage_ids"] = (
                    row["observed_used_passage_ids"]
                    if all(a.get("trace_complete") for a in attempts)
                    else None
                )
                if row["engine"] == "llm":
                    row["tool_calls"] = None
                if attempts and attempts[-1].get("failure_code"):
                    row["failure_category"] = attempts[-1]["failure_code"]
                # No report yet is distinct from a structurally invalid candidate.
                validation = attempts[-1].get("validation") if attempts else None
                if validation:
                    row.update(
                        valid_report=validation["valid"],
                        covered_tasks=validation["covered_tasks"],
                        covered_task_count=len(validation["covered_tasks"]),
                    )
                try:
                    report, validation, _ = self.review_report(identifier)
                    row.update(
                        valid_report=True,
                        covered_tasks=list(validation.covered_tasks),
                        covered_task_count=len(validation.covered_tasks),
                        cited_passage_ids=sorted(
                            set(re.findall(r"\bCK-[a-f0-9]{20}\b", report.markdown))
                        ),
                    )
                except (OSError, ValueError, KeyError, TypeError):
                    if attempts and attempts[-1]["status"] == "completed":
                        row["valid_report"] = None
                        row["evidence_errors"].append("completed_report_unavailable")
            except (OSError, ValueError, KeyError, TypeError):
                row["evidence_errors"].append("run_evidence_unavailable")
            rows.append(row)
        return rows


def write_export(rows, stream, format, *, kind):
    if format == "jsonl":
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        return
    if format != "csv":
        raise ValueError("Expected csv or jsonl")
    flattened = []
    for row in rows:
        flat = {
            k: json.dumps(v, ensure_ascii=False, sort_keys=True)
            if isinstance(v, (dict, list))
            else v
            for k, v in row.items()
        }
        if kind == "annotations":
            for key, value in row.get("response", {}).items():
                flat["response." + key] = (
                    json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (dict, list))
                    else value
                )
        # Entire record retained, including custom response/schema and nulls.
        flat["record_json"] = json.dumps(row, ensure_ascii=False, sort_keys=True)
        flattened.append(flat)
    fields = list(dict.fromkeys(k for row in flattened for k in row)) or [
        "case_id",
        "analysis_id",
        "status",
        "record_json",
    ]
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(flattened)


def export(service, kind, format, output=None, *, submitted_only=False):
    import sys

    if not service.read_only:
        raise ValueError("Exports require a read-only ApplicationService")
    if submitted_only and kind != "annotations":
        raise ValueError("--submitted-only applies to annotations")
    target = Path(output).resolve() if output else None
    if target and target.is_relative_to(service.root):
        raise ValueError("Export output must be outside the Application root")
    with redirect_stdout(sys.stderr):
        rows = (
            service.export_annotations(submitted_only=submitted_only)
            if kind == "annotations"
            else service.export_analyses()
        )
    if target:
        with target.open("x", encoding="utf-8", newline="") as stream:
            write_export(rows, stream, format, kind=kind)
    else:
        write_export(rows, sys.stdout, format, kind=kind)
