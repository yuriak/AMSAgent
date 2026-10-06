"""Allowlisted read-only diagnostic projections, never model-facing material."""

import json
import re
from dataclasses import asdict

from ..preparation import artifact_path, canonical_json, digest_bytes
from ..tasks import load_task_package

META = {
    "attempt",
    "status",
    "started_at",
    "finished_at",
    "elapsed_seconds",
    "retryable",
    "failure_code",
    "backend_calls",
    "internal_retries",
    "usage",
    "activity",
    "validation",
}
LLM = {
    "task_id",
    "policy",
    "preliminary_attempts",
    "preliminary_assessment",
    "retrieval",
    "final_attempts",
    "final_answer",
    "answer_heading_adjusted",
    "model_calls",
    "error",
    "failure_code",
}
MESSAGE = {
    "role",
    "content",
    "tool_calls",
    "tool_call_id",
    "reasoning_content",
    "thinking_blocks",
    "extra",
}
EXTRA = {
    "actions",
    "cost",
    "timestamp",
    "exit_status",
    "submission",
    "interrupt_type",
    "returncode",
    "elapsed_seconds",
}
INFO = {"model_calls", "tool_calls", "format_errors", "context_warning_call", "exit_status"}


def sanitize(value, secrets=()):
    if isinstance(value, dict):
        return {
            k: sanitize(v, secrets)
            for k, v in value.items()
            if k == "section_path"
            or not re.search(
                r"api.?key|authorization|password|secret|token$|headers|transport|base_url|endpoint|(^|_)path$|environment|exception_info",
                k,
                re.IGNORECASE,
            )
        }
    if isinstance(value, list):
        return [sanitize(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[redacted]")
        value = re.sub(r"(?i)(bearer\s+)[^\s\"']+", r"\1[redacted]", value)
        value = re.sub(
            r"(?i)((?:api[_-]?key|password|secret|authorization)[\"' ]*\s*[=:]\s*[\"']?)[^\s,;\"']+",
            r"\1[redacted]",
            value,
        )
        # Host filesystem paths are not browser navigation targets.
        return re.sub(
            r"(?<!\w)/(?:home|data|tmp|var|etc|opt|mnt|workspace|scratch|fs[0-9]+)/[^\s\"'<>]*",
            "[local path]",
            value,
        )
    return value


def read_json(root, name):
    path = artifact_path(root, name)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("diagnostic_artifact_too_large")
    return json.loads(path.read_text())


class Diagnostics:
    def _diagnostic_inputs(self, identifier):
        analysis, prepared = self.review_inputs(identifier)
        _, engine, tasks = self.components(analysis["configuration"], inspect_only=True)
        root = artifact_path(self.root, f"runs/{identifier}")
        run = read_json(root, "run.json")
        seal = artifact_path(root, "run.sha256")
        if not seal.is_file() or seal.read_text() != digest_bytes(
            artifact_path(root, "run.json").read_bytes()
        ):
            raise ValueError("diagnostic_identity_changed")
        if (
            run.get("id") != identifier
            or run.get("prepared_id") != prepared.id
            or run.get("engine") != json.loads(canonical_json(asdict(engine.identity)))
            or run.get("task_package_digest") != tasks.digest
        ):
            raise ValueError("diagnostic_identity_changed")
        endpoint = analysis["configuration"]["endpoint"]
        secrets = (
            endpoint.get("api_key", ""),
            endpoint.get("base_url", ""),
            str(self.root),
            str(prepared.root),
        )
        return analysis, root, run, secrets

    def _diagnostic_attempt(self, root, run, number):
        if type(number) is not int or not 1 <= number <= 9999:
            raise ValueError("invalid_attempt")
        directory = artifact_path(root, f"attempts/{number:04d}")
        if not directory.is_dir():
            raise ValueError("unknown_attempt")
        path = artifact_path(directory, "attempt.json")
        if not path.exists():
            return directory, {
                "attempt": number,
                "status": "incomplete",
                "integrity": "Unfinished attempt; available trace files are unsealed.",
            }
        metadata = read_json(directory, "attempt.json")
        seal = artifact_path(directory, "attempt.sha256")
        if not seal.is_file() or seal.read_text() != digest_bytes(path.read_bytes()):
            raise ValueError("diagnostic_attempt_changed")
        if any(
            metadata.get(k) != v
            for k, v in {
                "run_id": run["id"],
                "prepared_id": run["prepared_id"],
                "engine": run["engine"],
                "task_package_digest": run["task_package_digest"],
                "attempt": number,
            }.items()
        ):
            raise ValueError("diagnostic_attempt_changed")
        return directory, {
            **{k: v for k, v in metadata.items() if k in META},
            "integrity": "Attempt metadata verified; runtime trace files are unsealed.",
        }

    def _execution_history(self, identifier):
        current = self.verified_analysis(identifier)
        history = current.get("previous_analysis_ids", [])
        if len(set(history)) != len(history) or identifier in history:
            raise ValueError("invalid_execution_history")
        for previous in history:
            record, _, _, _ = self._diagnostic_inputs(previous)
            if record["status"] not in {"failed", "cancelled", "lost"}:
                raise ValueError("invalid_execution_history")
            a, b = current["configuration"], record["configuration"]
            if (
                record["case_id"] != current["case_id"]
                or any(
                    a.get(k) != b.get(k)
                    for k in ("prepared_id", "engine", "engine_options", "task_digest", "knowledge")
                )
                or a["endpoint"]["profile"] != b["endpoint"]["profile"]
            ):
                raise ValueError("invalid_execution_history")
        return history

    def diagnostics_index(self, identifier):
        analysis, root, run, secrets = self._diagnostic_inputs(identifier)
        attempts = []
        folder = artifact_path(root, "attempts")
        for path in sorted(folder.iterdir()) if folder.exists() else []:
            if re.fullmatch(r"[0-9]{4}", path.name):
                try:
                    _, meta = self._diagnostic_attempt(root, run, int(path.name))
                except (OSError, ValueError, KeyError, TypeError):
                    meta = {
                        "attempt": int(path.name),
                        "status": "unavailable",
                        "integrity": "Attempt identity could not be verified.",
                    }
                attempts.append(sanitize(meta, secrets))
        return {
            "analysis_id": identifier,
            "engine": analysis["configuration"]["engine"],
            "attempts": attempts,
            "previous_analyses": [
                {"id": previous, "status": self.get("analyses", previous)["status"]}
                for previous in self._execution_history(identifier)
            ],
        }

    def diagnostics_trace(self, identifier, attempt, task_id=None):
        analysis, root, run, secrets = self._diagnostic_inputs(identifier)
        folder, metadata = self._diagnostic_attempt(root, run, attempt)
        result = {
            "analysis_id": identifier,
            "engine": analysis["configuration"]["engine"],
            "metadata": sanitize(metadata, secrets),
        }
        if result["engine"] == "llm":
            if task_id not in {t.id for t in load_task_package().tasks}:
                raise ValueError("invalid_diagnostic_task")
            try:
                trace = read_json(folder, f"task_traces/{task_id}.json")
            except FileNotFoundError:
                return {**result, "available": False, "task_id": task_id}
            if trace.get("task_id") != task_id:
                raise ValueError("diagnostic_task_changed")
            result.update(
                available=True,
                task_id=task_id,
                trace=sanitize({k: v for k, v in trace.items() if k in LLM}, secrets),
            )
        else:
            try:
                trajectory = read_json(folder, "runtime/trajectory.json")
            except FileNotFoundError:
                trajectory = {}
            messages = []
            for message in trajectory.get("messages", []):
                safe = {k: v for k, v in message.items() if k in MESSAGE}
                if "extra" in safe:
                    extra = safe["extra"]
                    safe["extra"] = {k: v for k, v in extra.items() if k in EXTRA}
                    if extra.get("exception_info"):
                        safe["extra"]["has_error"] = True
                messages.append(safe)
            searches = []
            path = artifact_path(folder, "knowledge_search.jsonl")
            if path.exists():
                if path.stat().st_size > 32 * 1024 * 1024:
                    raise ValueError("diagnostic_artifact_too_large")
                for line in path.read_text().splitlines():
                    try:
                        searches.append(json.loads(line))
                    except ValueError:
                        searches.append({"status": "incomplete_search_record"})
            result.update(
                available=bool(trajectory or searches),
                trajectory=sanitize(
                    {
                        "messages": messages,
                        "info": {k: v for k, v in trajectory.get("info", {}).items() if k in INFO},
                    },
                    secrets,
                ),
                searches=sanitize(searches, secrets),
            )
        return result
