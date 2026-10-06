"""Read-only, Analysis-owned review and evidence projections."""

import csv
import io
import mimetypes
from dataclasses import asdict

from ..execution import InputIntegrityError, RunExecutor
from ..preparation import PreparedRun, artifact_path, digest_bytes, relative_path
from ..reports import validate_report
from ..tasks import load_task_package
from .paths import DeploymentPathError


class Review:
    def review_inputs(self, identifier):
        analysis = self.verified_analysis(identifier)
        prepared = PreparedRun.load(self.paths.managed(analysis["configuration"]["prepared_path"]))
        if prepared.id != analysis["configuration"]["prepared_id"]:
            raise ValueError("review_inputs_changed")
        return analysis, prepared

    def review_report(self, identifier):
        analysis, prepared = self.review_inputs(identifier)
        _, engine, tasks = self.components(analysis["configuration"], inspect_only=True)
        executor = RunExecutor(self.root / "runs")
        run = executor.load_run(identifier, prepared, engine, tasks)
        attempts = executor.attempts(run)
        if not attempts or attempts[-1].status != "completed":
            raise ValueError("report_not_available")
        report = attempts[-1].output.report
        validation = validate_report(report, tasks)
        if not validation.valid:
            raise ValueError("report_structurally_invalid")
        return report, validation, tasks

    def review_payload(self, identifier):
        analysis = self.get("analyses", identifier)
        metadata = self.analysis_management(identifier)
        metadata.pop("run_path", None)
        case = self.get("cases", analysis["case_id"])
        result = {
            "analysis": metadata,
            "case": {k: case[k] for k in ("id", "source", "locator", "review_time")},
            "context": "",
            "tasks": [{"id": t.id, "question": t.question} for t in load_task_package().tasks],
            "related": [
                {
                    "id": a["id"],
                    "engine": a["configuration"]["engine"],
                    "model": a["configuration"]["endpoint"]["profile"]["model"],
                    "status": a["status"],
                    "created_at": a["created_at"],
                }
                for a in self.listing("analyses")
                if a["case_id"] == case["id"]
            ],
            "reviewable": False,
            "report": None,
        }
        try:
            _, prepared = self.review_inputs(identifier)
            result["context"] = prepared.context.read(prepared.root)
            report, validation, _tasks = self.review_report(identifier)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if isinstance(exc, DeploymentPathError):
                code, message = (
                    "resource_unavailable",
                    "A required resource is unavailable. Check deployment configuration.",
                )
            elif isinstance(exc, FileNotFoundError):
                code, message = (
                    "report_unavailable",
                    "Required report or input files are unavailable.",
                )
            elif str(exc) == "report_not_available":
                code, message = "report_unavailable", "No completed report is available."
            elif str(exc) == "report_structurally_invalid" or (
                isinstance(exc, InputIntegrityError) and str(exc) == "Report validation changed"
            ):
                code, message = (
                    "invalid_report",
                    "The report does not satisfy the current report structure.",
                )
            else:
                code, message = (
                    "integrity_failure",
                    "Report or input identity could not be verified.",
                )
            result["review_status"] = {"code": code, "message": message}
            return result
        lines = report.markdown.splitlines(keepends=True)
        blocks, cursor = [], 0
        for section in validation.sections:
            start, end = section.start_line - 1, section.end_line - 1
            if start > cursor:
                blocks.append({"kind": "markdown", "markdown": "".join(lines[cursor:start])})
            blocks.append(
                {
                    "kind": "task",
                    "task_id": section.task_id,
                    "title": section.title,
                    "markdown": section.body,
                }
            )
            cursor = end
        if cursor < len(lines):
            blocks.append({"kind": "markdown", "markdown": "".join(lines[cursor:])})
        result.update(
            reviewable=True,
            review_status={"code": "ready", "message": "Report is ready for review."},
            report={
                "blocks": blocks,
                "valid": True,
                "issues": [asdict(i) for i in validation.issues],
            },
        )
        return result

    def workspace_inventory(self, identifier):
        _, prepared = self.review_inputs(identifier)
        prefix = prepared.workspace.path + "/"
        return [
            {
                "path": p[len(prefix) :],
                "size": artifact_path(prepared.root, p).stat().st_size,
                "digest": digest,
                "content_type": mimetypes.guess_type(p)[0] or "text/plain",
                "is_dictionary": p == prefix + prepared.workspace.data_dictionary,
            }
            for p, digest in prepared.artifacts
            if p.startswith(prefix)
        ]

    def workspace_bytes(self, identifier, path):
        _, prepared = self.review_inputs(identifier)
        relative_path(path)
        if "\\" in path or "\x00" in path:
            raise ValueError("invalid_workspace_path")
        name = prepared.workspace.path + "/" + path
        inventory = dict(prepared.artifacts)
        if name not in inventory:
            raise ValueError("unknown_workspace_file")
        data = artifact_path(prepared.root, name).read_bytes()
        if digest_bytes(data) != inventory[name]:
            raise ValueError("workspace_file_changed")
        return data

    def workspace_page(
        self, identifier, path, *, page=0, limit=50, query="", id_start=None, id_end=None
    ):
        if type(page) is not int or page < 0 or type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("invalid_page")
        if not isinstance(query, str) or len(query) > 500:
            raise ValueError("invalid_search")
        data = self.workspace_bytes(identifier, path)
        if not path.lower().endswith(".csv"):
            if len(data) > 2 * 1024 * 1024:
                raise ValueError("text_preview_too_large")
            return {"kind": "text", "path": path, "text": data.decode("utf-8-sig")}
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        columns = reader.fieldnames or []
        rows = list(reader)
        # Exact local IDs only. There is deliberately no positional-row fallback.
        targets = set()
        resolved = id_start is None
        if id_start is not None and "id" in columns:
            start, end = str(id_start), str(id_end if id_end is not None else id_start)
            ids = [r.get("id") for r in rows]
            if ids.count(start) == ids.count(end) == 1:
                if start == end:
                    targets, resolved = {start}, True
                elif start.isdecimal() and end.isdecimal() and int(start) <= int(end):
                    targets = {
                        v for v in ids if v and v.isdecimal() and int(start) <= int(v) <= int(end)
                    }
                    resolved = all(ids.count(v) == 1 for v in targets)
        matches = [
            r
            for r in rows
            if query.casefold() in " ".join(str(v or "") for v in r.values()).casefold()
        ]
        if resolved and targets:
            positions = [i for i, r in enumerate(matches) if r.get("id") in targets]
            if positions:
                page = positions[0] // limit
            else:
                resolved = False
        total = len(matches)
        page = min(page, max(0, (total - 1) // limit))
        selected = matches[page * limit : (page + 1) * limit]
        return {
            "kind": "csv",
            "path": path,
            "columns": columns,
            "rows": selected,
            "total": total,
            "page": page,
            "limit": limit,
            "resolved": resolved,
            "highlight_ids": sorted(targets) if resolved else [],
        }

    def knowledge_passage(self, identifier, passage_id):
        analysis, _ = self.review_inputs(identifier)
        config = analysis["configuration"].get("knowledge")
        if not config:
            raise ValueError("knowledge_not_available")
        from ..knowledge import KnowledgeSnapshot

        snapshot = KnowledgeSnapshot.load(self.paths.resource(config["path"]))
        if snapshot.identity != config["build_id"]:
            raise ValueError("knowledge_changed")
        passage = next((p for p in snapshot.passages if p.passage_id == passage_id), None)
        if passage is None:
            raise ValueError("unknown_passage")
        return {
            k: v for k, v in asdict(passage).items() if k not in {"search_text", "document_path"}
        }
