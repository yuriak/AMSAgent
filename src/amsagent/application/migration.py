"""Stopped-root path normalization without rewriting sealed execution evidence."""

import shutil
import sqlite3
from pathlib import Path

from ..execution import RunExecutor
from ..preparation import PreparedRun, digest_bytes
from .storage import atomic, now, read, uid


class PathMigration:
    def _verify_migration_run(self, analysis, prepared, engine, tasks):
        identifier = analysis["id"]
        root = self.root / "runs" / identifier
        folders = sorted((root / "attempts").glob("*"))
        if not folders or (folders[-1] / "attempt.json").is_file():
            RunExecutor(self.root / "runs").load_run(identifier, prepared, engine, tasks)
            return
        # Interrupted final attempts are retained, not resumed or resealed. Verify
        # the sealed prefix and run identity using the same diagnostic readers.
        from dataclasses import asdict

        from ..reports import ClinicalReviewReport, validate_report

        _, verified_root, run, _ = self._diagnostic_inputs(identifier)
        if (root / "report.md").exists() or (root / "result.json").exists():
            raise ValueError("Interrupted history has terminal artifacts")
        for number, directory in enumerate(folders, 1):
            if directory.name != f"{number:04d}":
                raise ValueError("Noncontiguous attempt history")
            _, meta = self._diagnostic_attempt(verified_root, run, number)
            if number == len(folders):
                if meta["status"] != "incomplete":
                    raise ValueError("Expected an interrupted final attempt")
                continue
            if meta["status"] != "failed" or meta.get("retryable") is not True:
                raise ValueError("Attempt after terminal result")
            raw = read(directory / "attempt.json")
            if raw.get("report_sha256") is not None:
                markdown = (directory / "candidate.md").read_text()
                validation = validate_report(ClinicalReviewReport(markdown), tasks)
                if digest_bytes(markdown.encode()) != raw["report_sha256"] or raw["validation"] != {
                    "valid": validation.valid,
                    "covered_tasks": list(validation.covered_tasks),
                    "issues": [asdict(i) for i in validation.issues],
                }:
                    raise ValueError("Legacy candidate report changed")

    def migrate_paths(self, old_root=None):
        old = Path(old_root).expanduser() if old_root else self.root
        if not old.is_absolute():
            raise ValueError("Old Application root must be absolute")
        old = Path(str(old).rstrip("/"))
        if old == Path("/"):
            raise ValueError("Filesystem root cannot be an Application mapping")
        if self.ownership.handle is not None:
            raise ValueError("Stop the scheduler before migration")
        with self.guard():
            from .scheduler import Scheduler

            jobs = self.listing("jobs")
            scheduler = Scheduler(self)
            if any(j["state"] == "running" or scheduler._worker(j) for j in jobs):
                raise ValueError("Stop and reconcile running Jobs before migration")
            previous_roots = list(self.paths.legacy_roots)
            self.paths.legacy_roots = list(dict.fromkeys([*previous_roots, old]))
            published = False
            try:
                cases = self.listing("cases")
                analyses = self.listing("analyses")
                for case in cases:
                    expected = self.root / "prepared" / case["id"]
                    prepared_path = self.paths.managed(case["prepared_path"])
                    package_path = self.paths.managed(case["package_path"])
                    if prepared_path != expected or package_path != self.root / "imports" / (
                        case["id"] + ".zip"
                    ):
                        raise ValueError("Legacy Case layout does not match its identity")
                    prepared = PreparedRun.load(prepared_path)
                    prepared.verify()
                    if (
                        prepared.id != case["prepared_id"]
                        or digest_bytes(package_path.read_bytes()) != case["package_sha256"]
                    ):
                        raise ValueError("Legacy Case integrity mismatch")
                for analysis in analyses:
                    a = self.verified_analysis(analysis["id"])
                    prepared, engine, tasks = self.components(a["configuration"], inspect_only=True)
                    if prepared.id != a["configuration"]["prepared_id"]:
                        raise ValueError("Legacy PreparedRun identity mismatch")
                    self._verify_migration_run(a, prepared, engine, tasks)
                    if self.paths.managed(a["run_path"]) != self.root / "runs" / a["id"]:
                        raise ValueError("Legacy Run layout mismatch")
                by_id = {a["id"]: a for a in analyses}
                for job in jobs:
                    directory = self.root / "jobs" / job["id"]
                    worker = directory / "worker.json"
                    if digest_bytes(worker.read_bytes()) != job["config_sha256"]:
                        raise ValueError("Legacy Worker integrity mismatch")
                    config = read(worker)
                    if (
                        config["configuration"] != by_id[job["analysis_id"]]["configuration"]
                        or config["worker_token"] != job["worker_token"]
                    ):
                        raise ValueError("Legacy Worker configuration mismatch")
                    if self.paths.managed(config["app_root"]) != self.root:
                        raise ValueError("Legacy Worker root mismatch")
                    for key, filename in [
                        ("log_path", "worker.log"),
                        ("status_path", "status.json"),
                    ]:
                        if self.paths.managed(job[key]) != directory / filename:
                            raise ValueError("Legacy Job layout mismatch")
                # Back up before any normalization. The old sealed configuration files
                # remain byte-for-byte unchanged; the mapping is operational metadata.
                backup = self.root / "backups" / ("paths-" + uid())
                backup.mkdir(parents=True, mode=0o700)
                with (
                    sqlite3.connect(self.root / "app.sqlite") as src,
                    sqlite3.connect(backup / "app.sqlite") as dst,
                ):
                    src.backup(dst)
                for filename in ["application.json", "path-migration.json", "deployment.json"]:
                    if (self.root / filename).exists():
                        shutil.copy2(self.root / filename, backup / filename)
                state = {
                    "version": 1,
                    "legacy_roots": [str(p) for p in self.paths.legacy_roots],
                    "migrated_at": now(),
                }
                # Writing the compatibility map first leaves old and normalized rows
                # readable even if the process is interrupted before the DB commit.
                atomic(self.root / "path-migration.json", state)
                published = True
                with self.db() as db:
                    for case in cases:
                        for key in ["package_path", "prepared_path"]:
                            case[key] = self.paths.reference(case[key])
                        self.put("cases", case, db)
                        atomic(self.root / "cases" / (case["id"] + ".json"), case)
                    for a in analyses:
                        a["run_path"] = self.paths.reference(a["run_path"])
                        self.put("analyses", a, db)
                    for job in jobs:
                        for key in ["log_path", "status_path"]:
                            job[key] = self.paths.reference(job[key])
                        self.put("jobs", job, db)
                settings = self.settings
                knowledge = settings.get("analysis_defaults", {}).get("knowledge")
                if knowledge:
                    settings["analysis_defaults"]["knowledge"] = self.paths.knowledge(
                        knowledge, freeze=True
                    )
                    atomic(self.root / "application.json", settings)
                return {
                    "cases": len(cases),
                    "analyses": len(analyses),
                    "jobs": len(jobs),
                    "backup": backup.relative_to(self.root).as_posix(),
                    "sealed_configurations_rewritten": False,
                }
            except BaseException:
                if not published:
                    self.paths.legacy_roots = previous_roots
                raise
