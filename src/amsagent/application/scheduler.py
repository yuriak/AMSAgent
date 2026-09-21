"""Single owner, detached local processes, bounded capacity and artifact recovery."""

import os
import signal
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..execution import RunExecutor
from ..preparation import digest_bytes
from .configuration import components
from .storage import atomic, now, process_identity, read


class Scheduler:
    def __init__(self, service, mode="cli"):
        self.service = service
        self.mode = mode
        self.children = {}

    def __enter__(self):
        self.service.ownership.acquire(self.mode)
        try:
            self.tick(launch=False)
        except BaseException:
            self.service.ownership.release()
            raise
        return self

    def __exit__(self, *args):
        # Do not signal workers or pass this kernel lock into child processes.
        self.service.ownership.release()

    def _matches(self, job, pid, identity):
        if not pid or not identity or process_identity(pid) != identity:
            return False
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            return (
                str(self.service.root / "jobs" / job["id"] / "worker.json").encode() in argv
                and job["config_sha256"].encode() in argv
            )
        except OSError:
            return False

    def _worker(self, job):
        if self._matches(job, job["pid"], job["process_identity"]):
            return job["pid"], job["process_identity"]
        # Covers scheduler crash after spawn but before PID transaction/status write.
        for path in Path("/proc").glob("[0-9]*"):
            pid = int(path.name)
            identity = process_identity(pid)
            if self._matches(job, pid, identity):
                return pid, identity
        return None

    def _finish(self, job, state, failure=None, exit_code=None):
        service = self.service
        job.update(state=state, failure_code=failure, finished_at=now(), exit_code=exit_code)
        with service.db() as db:
            service.put("jobs", job, db)
            a = service.get("analyses", job["analysis_id"], db)
            a["status"] = "failed" if state == "lost" else state
            service.put("analyses", a, db)

    def _reconcile(self, job):
        service = self.service
        directory = service.root / "jobs" / job["id"]
        child = self.children.get(job["id"])
        code = child.poll() if child else None
        live = self._worker(job)
        if live:
            job["pid"], job["process_identity"] = live
            atomic(directory / "launch.json", {"worker_token": job["worker_token"]})
            if job["cancel_requested_at"]:
                elapsed = (
                    datetime.fromisoformat(now())
                    - datetime.fromisoformat(job["cancel_requested_at"])
                ).total_seconds()
                sig = (
                    signal.SIGKILL
                    if elapsed >= service.settings["cancel_grace_seconds"]
                    else signal.SIGTERM
                )
                try:
                    if sig == signal.SIGKILL or not job.get("termination_sent"):
                        os.killpg(job["pid"], sig)
                        job["termination_sent"] = True
                except ProcessLookupError:
                    pass
            with service.db() as db:
                service.put("jobs", job, db)
            return
        # poll() can precede process exit while the liveness check observes it dead.
        # Prefer the real OS return code; on reattachment use verified worker metadata.
        if code is None and child is not None:
            code = child.poll()
        status = None
        try:
            candidate = read(directory / "status.json")
            if (
                isinstance(candidate, dict)
                and candidate.get("worker_token") == job["worker_token"]
                and candidate.get("job_id") == job["id"]
                and candidate.get("phase") in {"completed", "failed", "cancelled"}
                and (job["pid"] is None or candidate.get("pid") == job["pid"])
                and (
                    job["process_identity"] is None
                    or candidate.get("process_identity") == job["process_identity"]
                )
            ):
                status = candidate
        except (OSError, ValueError):
            pass  # Missing/malformed status cannot override core evidence.
        if code is None and status is not None and type(status.get("exit_code")) is int:
            code = status["exit_code"]
        # Verified core terminal output has precedence over stale cached status.
        try:
            analysis = service.verified_analysis(job["analysis_id"])
            prepared, engine, tasks = components(analysis["configuration"])
            executor = RunExecutor(service.root / "runs")
            run = executor.load_run(analysis["id"], prepared, engine, tasks)
            attempts = executor.attempts(run)
            # Only an attempt created by this Job may determine its failed status.
            if attempts and (
                attempts[-1].status == "completed" or len(attempts) > job.get("prior_attempts", 0)
            ):
                result = attempts[-1]
                state = "cancelled" if result.failure_code == "cancelled" else result.status
                self._finish(job, state, result.failure_code, code)
                return
        except Exception as exc:  # noqa: BLE001 -- malformed artifacts must reconcile to lost
            job["reconciliation_error"] = type(exc).__name__
        if status is not None and status["phase"] in {"failed", "cancelled"}:
            self._finish(job, status["phase"], status.get("failure_code"), code)
        elif job["cancel_requested_at"]:
            self._finish(job, "cancelled", "cancelled", code)
        else:
            self._finish(job, "lost", "worker_lost", code)

    def _launch(self, job):
        service = self.service
        directory = service.root / "jobs" / job["id"]
        try:
            analysis = service.verified_analysis(job["analysis_id"])
            config_path = directory / "worker.json"
            if digest_bytes(config_path.read_bytes()) != job["config_sha256"]:
                raise ValueError("Worker configuration changed")
            config = read(config_path)
            if (
                config["configuration"] != analysis["configuration"]
                or config["worker_token"] != job["worker_token"]
            ):
                raise ValueError("Worker configuration mismatch")
            prepared, engine, tasks = components(analysis["configuration"])
            executor = RunExecutor(service.root / "runs")
            run = executor.load_run(analysis["id"], prepared, engine, tasks)
            job["prior_attempts"] = len(executor.attempts(run))
            job.update(state="running", started_at=now())
            analysis["status"] = "running"
            with service.db() as db:
                service.put("jobs", job, db)
                service.put("analyses", analysis, db)
            with (directory / "worker.log").open("ab") as log:
                child = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "amsagent.application.worker",
                        str(config_path),
                        job["config_sha256"],
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                    close_fds=True,
                )
            self.children[job["id"]] = child
            job.update(pid=child.pid, process_identity=process_identity(child.pid))
            with service.db() as db:
                service.put("jobs", job, db)
            atomic(directory / "launch.json", {"worker_token": job["worker_token"]})
        except Exception as exc:
            # A launched worker must remain monitored even if subsequent persistence failed.
            if job["id"] in self.children:
                raise
            self._finish(job, "failed", "worker_start_" + type(exc).__name__)

    def tick(self, *, launch=True):
        service = self.service
        if service.ownership.handle is None:
            raise ValueError("Scheduler ownership required")
        with service.mutex:
            # Complete interrupted imports without pretending missing items succeeded.
            for batch in service.listing("import_batches"):
                if batch["status"] == "importing":
                    batch["failed"] = batch["total"] - batch["successful"]
                    batch.update(
                        status="completed_with_errors" if batch["successful"] else "failed",
                        finished_at=now(),
                    )
                    with service.db() as db:
                        service.put("import_batches", batch, db)
            for job in service.listing("jobs"):
                if job["state"] == "running":
                    self._reconcile(job)
            if not launch:
                return
            jobs = service.listing("jobs")
            analyses = {a["id"]: a for a in service.listing("analyses")}
            active = [j for j in jobs if j["state"] == "running"]
            counts = Counter(analyses[j["analysis_id"]]["endpoint_id"] for j in active)
            total = len(active)
            for job in jobs:
                if job["state"] != "queued":
                    continue
                endpoint_id = analyses[job["analysis_id"]]["endpoint_id"]
                endpoint = service.get("endpoints", endpoint_id)
                if not endpoint["enabled"]:
                    self._finish(job, "failed", "model_endpoint_unavailable")
                    continue
                if (
                    total >= service.settings["max_active_runs"]
                    or counts[endpoint_id] >= endpoint["max_active_runs"]
                ):
                    continue
                self._launch(job)
                if service.get("jobs", job["id"])["state"] == "running":
                    total += 1
                    counts[endpoint_id] += 1
