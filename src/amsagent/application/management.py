"""Management projections and workflows shared by browser, CLI and Python callers."""

from dataclasses import asdict

from ..execution import RunExecutor
from ..preparation import PreparedRun
from .configuration import probe
from .storage import atomic, read


class Management:
    def update_settings(self, changes):
        allowed = {
            "max_active_runs",
            "cancel_grace_seconds",
            "analysis_defaults",
            "annotation_configuration",
        }
        if not isinstance(changes, dict) or set(changes) - allowed:
            raise ValueError("Invalid application settings")
        with self.guard():
            current = {**self.settings, **changes}
            if "annotation_configuration" in changes:
                from .annotation_schema import configuration

                configuration(changes["annotation_configuration"])
            defaults = current.get("analysis_defaults", {})
            if not isinstance(defaults, dict) or set(defaults) - {"knowledge", "engine_options"}:
                raise ValueError("Invalid analysis defaults")
            options = defaults.get("engine_options", {})
            if not isinstance(options, dict) or set(options) - {"llm", "agentic"}:
                raise ValueError("Invalid engine defaults")
            if not all(isinstance(v, dict) for v in options.values()):
                raise ValueError("Invalid engine options")
            if "analysis_defaults" in changes:
                from .operator_config import validate_engine_defaults

                validate_engine_defaults(options)
            if defaults.get("knowledge"):
                defaults["knowledge"] = self.paths.knowledge(defaults["knowledge"], freeze=True)
            self._validate_capacity(current["max_active_runs"], current["cancel_grace_seconds"])
            atomic(self.root / "application.json", current)
        return current

    def patch_endpoint(self, identifier, changes):
        allowed = {"name", "enabled", "base_url", "api_key", "profile", "max_active_runs"}
        if not isinstance(changes, dict) or set(changes) - allowed:
            raise ValueError("Invalid endpoint update")
        with self.guard():
            old = self.get("endpoints", identifier)
            merged = {k: old[k] for k in allowed}
            merged.update(changes)
            if "profile" in changes:
                merged["profile"] = {**old["profile"], **changes["profile"]}
            return self.endpoint(merged, identifier)

    def case_management(self, identifier):
        case = self.get("cases", identifier)
        prepared = PreparedRun.load(self.paths.managed(case["prepared_path"]))
        if prepared.id != case["prepared_id"]:
            raise ValueError("PreparedRun identity changed")
        return {
            **case,
            "adapter": asdict(prepared.adapter),
            "analyses": [a["id"] for a in self.listing("analyses") if a["case_id"] == identifier],
        }

    def analysis_management(self, identifier, *, jobs=None):
        a = self.get("analyses", identifier)
        history = sorted(
            (
                j
                for j in (self.listing("jobs") if jobs is None else jobs)
                if j["analysis_id"] == identifier
            ),
            key=lambda j: j["created_at"],
        )
        active = next((j for j in history if j["state"] in {"queued", "running"}), None)
        latest = history[-1] if history else None
        can_retry = False
        failure = latest["failure_code"] if latest else None
        if not active and a["status"] != "completed":
            try:
                a = self.verified_analysis(identifier)
                prepared, engine, tasks = self.components(a["configuration"], inspect_only=True)
                executor = RunExecutor(self.root / "runs")
                run = executor.load_run(identifier, prepared, engine, tasks)
                attempts = executor.attempts(run)
                can_retry = not attempts or attempts[-1].retryable
            except Exception:  # noqa: BLE001 -- corrupt artifacts cannot grant retry
                failure = "analysis_artifacts_unavailable"
        config = a["configuration"]
        endpoint = config["endpoint"]
        # Only operational fields; do not send runtime credentials/options to the UI.
        try:
            task = read(self.paths.managed(a["run_path"]) / "run.json")
            if not isinstance(task, dict):
                task = {}
        except (OSError, ValueError):
            task = {}
        return {
            "id": identifier,
            "case_id": a["case_id"],
            "endpoint_id": a["endpoint_id"],
            "engine": config["engine"],
            "endpoint_name": self.get("endpoints", a["endpoint_id"])["name"],
            "model": endpoint["profile"]["model"],
            "created_at": a["created_at"],
            "status": active["state"] if active else (latest["state"] if latest else a["status"]),
            "active_job": active["id"] if active else None,
            "can_retry": can_retry,
            "failure_code": failure,
            "run_path": a["run_path"],
            "task_package": {k: task.get(k) for k in ("task_package_id", "task_package_version")},
            "knowledge_build": (config.get("knowledge") or {}).get("build_id"),
            "jobs": [
                {
                    k: j.get(k)
                    for k in (
                        "id",
                        "state",
                        "created_at",
                        "started_at",
                        "finished_at",
                        "failure_code",
                        "cancel_requested_at",
                    )
                }
                for j in history
            ],
        }

    def management_snapshot(self):
        jobs = self.listing("jobs")
        return {
            "cases": [
                {k: c[k] for k in ("id", "source", "locator", "review_time", "created_at")}
                for c in self.listing("cases")
            ],
            "analyses": [
                self.analysis_management(a["id"], jobs=jobs) for a in self.listing("analyses")
            ],
            "endpoints": [
                {
                    **{
                        k: e[k]
                        for k in ("id", "name", "base_url", "profile", "enabled", "max_active_runs")
                    },
                    "has_api_key": bool(e["api_key"]),
                }
                for e in self.listing("endpoints")
            ],
            "settings": {"max_active_runs": self.settings["max_active_runs"]},
        }

    def bulk_analysis(self, case_ids, engine, endpoint_id):
        ids = list(dict.fromkeys(case_ids))
        if not ids or engine not in {"llm", "agentic"}:
            raise ValueError("Select cases and an engine")
        with self.guard():
            endpoint = self.get("endpoints", endpoint_id)
            probe(endpoint)
            defaults = self.settings.get("analysis_defaults", {})
            knowledge = defaults.get("knowledge")
            if knowledge:
                from ..knowledge import KnowledgeSnapshot

                try:
                    KnowledgeSnapshot.load(self.paths.resource(knowledge["path"]))
                except Exception:  # noqa: BLE001 -- stable deployment error
                    raise ValueError("invalid_default_knowledge") from None
            options = defaults.get("engine_options", {}).get(engine, {})
            outcomes = []
            for case_id in ids:
                outcome = {"case_id": case_id}
                try:
                    a = self.create_analysis(
                        case_id,
                        endpoint_id,
                        engine=engine,
                        engine_options=options,
                        knowledge=knowledge,
                    )
                    outcome["analysis_id"] = a["id"]
                    job = self._enqueue([a["id"]], checked_endpoint=endpoint)[0]
                    outcome.update(status="submitted", job_id=job["id"])
                except Exception:  # noqa: BLE001 -- preserve successful independent cases
                    outcome.update(status="failed", failure_code="analysis_submission_failed")
                outcomes.append(outcome)
            return {
                "outcomes": outcomes,
                "submitted": sum(o["status"] == "submitted" for o in outcomes),
                "failed": sum(o["status"] == "failed" for o in outcomes),
            }

    def cancel_analysis(self, identifier):
        with self.guard():
            jobs = [
                j
                for j in self.listing("jobs")
                if j["analysis_id"] == identifier and j["state"] in {"queued", "running"}
            ]
            self.get("analyses", identifier)
            if jobs:
                self.cancel(jobs[0]["id"])
        return self.analysis_management(identifier)

    def retry_analysis(self, identifier):
        with self.guard():
            if not self.analysis_management(identifier)["can_retry"]:
                raise ValueError("analysis_not_retryable")
            return self.enqueue([identifier])
