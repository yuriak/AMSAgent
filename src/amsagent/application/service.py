"""Shared application operations for CLI and HTTP transports."""

import json
import math
import shutil
from dataclasses import asdict
from pathlib import Path

from ..case_package import load_case_package, prepare_from_case_package
from ..execution import RunExecutor
from ..preparation import digest_bytes
from .annotations import Annotations
from .configuration import components as build_components
from .configuration import endpoint_config, probe
from .diagnostics import Diagnostics
from .exports import Exports
from .management import Management
from .migration import PathMigration
from .paths import (
    ApplicationPaths,
    Deployment,
    bind_deployment,
    deployment_for,
    deployment_is_bound,
)
from .review import Review
from .storage import Registry, atomic, now, read, uid


class ApplicationService(
    Exports, PathMigration, Diagnostics, Annotations, Review, Management, Registry
):
    def __init__(self, root=None, *, deployment=None, read_only=False):
        if root is None:
            deployment = (
                deployment
                if isinstance(deployment, Deployment)
                else Deployment(deployment or "amsagent.toml")
            )
            root = deployment.application
        self.deployment = deployment_for(root, deployment)
        super().__init__(root, read_only=read_only)
        self.paths = ApplicationPaths(self.root, self.deployment)
        if (
            deployment is not None
            and not read_only
            and not deployment_is_bound(self.root, self.deployment)
        ):
            with self.guard():
                bind_deployment(self.root, self.deployment)

    def annotation_progress(self, identifier, annotator_id):
        from .annotation_completion import progress

        reader = ApplicationService(self.root, deployment=self.deployment, read_only=True)
        return progress(reader, identifier, annotator_id)

    def annotation_download(self, identifier, annotator_id, format="csv"):
        from .annotation_completion import download

        reader = ApplicationService(self.root, deployment=self.deployment, read_only=True)
        return download(reader, identifier, annotator_id, format)

    def components(self, config, *, inspect_only=False):
        return build_components(self.paths.configuration(config), inspect_only=inspect_only)

    @staticmethod
    def _validate_capacity(max_active_runs, cancel_grace_seconds):
        if type(max_active_runs) is not int or max_active_runs < 1:
            raise ValueError("Global capacity must be a positive integer")
        if (
            type(cancel_grace_seconds) not in (int, float)
            or not math.isfinite(cancel_grace_seconds)
            or not 0 < cancel_grace_seconds <= 300
        ):
            raise ValueError("Cancellation grace must be in (0,300] seconds")

    def configure(self, *, max_active_runs=None, cancel_grace_seconds=None):
        changes = {}
        if max_active_runs is not None:
            changes["max_active_runs"] = max_active_runs
        if cancel_grace_seconds is not None:
            changes["cancel_grace_seconds"] = cancel_grace_seconds
        return self.update_settings(changes)

    @property
    def settings(self):
        path = self.root / "application.json"
        value = read(path) if path.exists() else {"max_active_runs": 2, "cancel_grace_seconds": 10}
        if self.deployment and self.deployment.knowledge_default():
            value.setdefault("analysis_defaults", {}).setdefault(
                "knowledge", self.deployment.knowledge_default()
            )
        return value

    def endpoint(self, value, identifier=None):
        config = endpoint_config(value)
        with self.guard(), self.db() as db:
            matches = [
                json.loads(row[0])
                for row in db.execute("SELECT data FROM endpoints")
                if json.loads(row[0])["name"] == config["name"]
            ]
            if matches:
                if identifier and identifier != matches[0]["id"]:
                    raise ValueError("Endpoint name already belongs to another preset")
                identifier = matches[0]["id"]
            old = self.get("endpoints", identifier, db) if identifier else None
            record = dict(
                config,
                id=identifier or uid(),
                created_at=old["created_at"] if old else now(),
                updated_at=now(),
            )
            self.put("endpoints", record, db, insert=old is None)
        return record

    def check_endpoint(self, identifier):
        return probe(self.get("endpoints", identifier))

    def import_packages(self, paths):
        paths = list(paths)
        if not paths:
            raise ValueError("No packages supplied")
        with self.guard():
            batch = {
                "id": uid(),
                "created_at": now(),
                "finished_at": None,
                "total": len(paths),
                "successful": 0,
                "failed": 0,
                "status": "importing",
                "outcomes": [],
            }
            with self.db() as db:
                self.put("import_batches", batch, db, insert=True)
            for index, path in enumerate(paths):
                # Input names and raw errors need not enter ordinary registry output.
                try:
                    digest = digest_bytes(Path(path).read_bytes())
                    with self.db() as db:
                        row = db.execute(
                            "SELECT data FROM cases WHERE digest=?", (digest,)
                        ).fetchone()
                    if row:
                        case = json.loads(row[0])
                        from ..preparation import PreparedRun

                        PreparedRun.load(self.paths.managed(case["prepared_path"])).verify()
                        outcome = {"index": index, "status": "reused", "case_id": case["id"]}
                    else:
                        identifier = uid()
                        package_path = self.root / "imports" / (identifier + ".zip")
                        shutil.copyfile(path, package_path)
                        if digest_bytes(package_path.read_bytes()) != digest:
                            raise ValueError("Package changed during import")
                        package = load_case_package(package_path)
                        prepared = prepare_from_case_package(
                            package_path, output=self.root / "prepared" / identifier
                        )
                        prepared.verify()
                        case = {
                            "id": identifier,
                            "batch_id": batch["id"],
                            "source": package.source,
                            "locator": package.locator,
                            "review_time": package.review_time.isoformat(),
                            "package_sha256": digest,
                            "package_path": self.paths.reference(package_path),
                            "prepared_id": prepared.id,
                            "prepared_path": self.paths.reference(prepared.root),
                            "created_at": now(),
                        }
                        atomic(self.root / "cases" / (identifier + ".json"), case)
                        with self.db() as db:
                            self.put("cases", case, db, insert=True)
                        outcome = {"index": index, "status": "imported", "case_id": identifier}
                    batch["successful"] += 1
                except Exception as exc:  # noqa: BLE001 -- independent package boundary
                    batch["failed"] += 1
                    outcome = {
                        "index": index,
                        "status": "failed",
                        "failure_code": "import_" + type(exc).__name__,
                    }
                batch["outcomes"].append(outcome)
                with self.db() as db:
                    self.put("import_batches", batch, db)
            batch.update(
                finished_at=now(),
                status=(
                    "completed"
                    if not batch["failed"]
                    else "completed_with_errors"
                    if batch["successful"]
                    else "failed"
                ),
            )
            with self.db() as db:
                self.put("import_batches", batch, db)
            return batch

    def create_analysis(
        self, case_id, endpoint_id, *, engine="llm", engine_options=None, knowledge=None
    ):
        with self.guard():
            case = self.get("cases", case_id)
            endpoint = self.get("endpoints", endpoint_id)
            config = {
                "prepared_path": self.paths.reference(case["prepared_path"]),
                "endpoint": endpoint,
                "engine": engine,
                "engine_options": engine_options or {},
                "knowledge": knowledge,
            }
            if knowledge:
                from ..knowledge import KnowledgeSnapshot

                knowledge = self.paths.knowledge(knowledge, freeze=True)
                knowledge["build_id"] = KnowledgeSnapshot.load(
                    self.paths.resource(knowledge["path"])
                ).identity
                config["knowledge"] = knowledge
            prepared, backend, tasks = self.components(config)
            if engine == "llm":
                config["engine_options"] = {
                    "concurrency": backend.concurrency,
                    "task_attempts": backend.task_attempts,
                    "knowledge_policy": asdict(backend.knowledge_policy),
                }
            else:
                config["engine_options"] = asdict(backend.runner.config)
            # Normalize JSON containers before comparison with persisted snapshots.
            config = json.loads(json.dumps(config))
            run = RunExecutor(self.root / "runs").create_run(prepared, backend, tasks)
            config.update(task_digest=tasks.digest, prepared_id=prepared.id)
            path = self.root / "analyses" / run.id
            path.mkdir()
            atomic(path / "configuration.json", config)
            record = {
                "id": run.id,
                "case_id": case_id,
                "endpoint_id": endpoint_id,
                "created_at": now(),
                "status": "pending",
                "configuration": config,
                "configuration_sha256": digest_bytes((path / "configuration.json").read_bytes()),
                "run_path": "runs/" + run.id,
            }
            with self.db() as db:
                self.put("analyses", record, db, insert=True)
            return record

    def verified_analysis(self, identifier):
        analysis = self.get("analyses", identifier)
        path = self.root / "analyses" / identifier / "configuration.json"
        if (
            digest_bytes(path.read_bytes()) != analysis["configuration_sha256"]
            or read(path) != analysis["configuration"]
        ):
            raise ValueError("Analysis configuration changed")
        return analysis

    def enqueue(self, identifiers):
        return self._enqueue(identifiers)

    def _enqueue(self, identifiers, *, checked_endpoint=None):
        identifiers = list(dict.fromkeys(identifiers))
        if not identifiers:
            raise ValueError("No analyses selected")
        with self.guard():
            analyses = [self.verified_analysis(i) for i in identifiers]
            checked = set()
            for a in analyses:
                endpoint = a["configuration"]["endpoint"]
                key = json.dumps(endpoint, sort_keys=True)
                if key not in checked:
                    # A disabled current preset also refuses new submissions.
                    if not self.get("endpoints", a["endpoint_id"])["enabled"]:
                        raise ValueError("model_endpoint_unavailable")
                    if endpoint != checked_endpoint:
                        probe(endpoint)
                    checked.add(key)
                prepared, engine, tasks = self.components(a["configuration"])
                ex = RunExecutor(self.root / "runs")
                run = ex.load_run(a["id"], prepared, engine, tasks)
                if ex.attempts(run) and not ex.attempts(run)[-1].retryable:
                    raise ValueError("Run is terminal; create a new Analysis")
            jobs = []
            with self.db() as db:
                for a in analyses:
                    job = {
                        "id": uid(),
                        "analysis_id": a["id"],
                        "state": "queued",
                        "worker_token": uid(),
                        "pid": None,
                        "process_identity": None,
                        "created_at": now(),
                        "queued_at": now(),
                        "started_at": None,
                        "finished_at": None,
                        "exit_code": None,
                        "failure_code": None,
                        "cancel_requested_at": None,
                    }
                    path = self.root / "jobs" / job["id"]
                    path.mkdir()
                    config = {
                        "job_id": job["id"],
                        "analysis_id": a["id"],
                        "worker_token": job["worker_token"],
                        "app_root": ".",
                        "configuration": a["configuration"],
                    }
                    atomic(path / "worker.json", config)
                    job.update(
                        config_sha256=digest_bytes((path / "worker.json").read_bytes()),
                        log_path=self.paths.reference(path / "worker.log"),
                        status_path=self.paths.reference(path / "status.json"),
                    )
                    self.put("jobs", job, db, insert=True)
                    a["status"] = "pending"
                    self.put("analyses", a, db)
                    jobs.append(job)
            return jobs

    def cancel(self, identifier):
        with self.guard(), self.db() as db:
            job = self.get("jobs", identifier, db)
            if job["state"] == "queued":
                job.update(state="cancelled", finished_at=now(), failure_code="cancelled")
                a = self.get("analyses", job["analysis_id"], db)
                a["status"] = "cancelled"
                self.put("analyses", a, db)
            elif job["state"] == "running" and not job["cancel_requested_at"]:
                job["cancel_requested_at"] = now()
            self.put("jobs", job, db)
            return job

    def report(self, identifier):
        a = self.verified_analysis(identifier)
        prepared, engine, tasks = self.components(a["configuration"])
        executor = RunExecutor(self.root / "runs")
        run = executor.load_run(identifier, prepared, engine, tasks)
        attempts = executor.attempts(run)
        if not attempts or attempts[-1].status != "completed":
            raise ValueError("No completed report")
        return attempts[-1].output.report.markdown
