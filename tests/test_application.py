import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_case_packages import make_package

from amsagent.application import ApplicationService, Scheduler
from amsagent.application.http import server_for
from amsagent.application.operations import batch_run, operate, public
from amsagent.application.storage import atomic, process_identity, read
from amsagent.engines.base import BackendUnavailable
from amsagent.engines.llm import LLMReasoningEngine
from amsagent.execution import RunExecutor
from amsagent.runtime import ModelProfile, ModelTransport
from amsagent.testing.backends import DeterministicTaskBackend


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    original = socket.socket.connect

    def loopback(sock, address):
        if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1", "localhost"}:
            raise AssertionError("Application tests only allow loopback")
        return original(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback)
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")


@pytest.fixture
def api():
    state = {"delay": 0.025, "available": True, "calls": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, payload, code=200):
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            self.send({"data": [{"id": "test-model"}]}, 200 if state["available"] else 503)

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["calls"] += 1
            time.sleep(state["delay"])
            if not state["available"]:
                return self.send({"error": {"message": "offline"}}, 503)
            schema = data.get("response_format", {}).get("json_schema", {}).get("name")
            text = (
                json.dumps(
                    {
                        "preliminary_assessment": "Recorded facts.",
                        "need_retrieval": False,
                        "queries": [],
                    }
                )
                if schema == "clinical_assessment"
                else "Recorded evidence is reviewed."
            )
            self.send(
                {
                    "id": "test",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 2, "total_tokens": 4},
                }
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["config"] = {
        "name": "test",
        "base_url": f"http://127.0.0.1:{server.server_port}/v1",
        "api_key": "public-test-placeholder",
        "profile": asdict(
            ModelProfile("test-model", structured_output_mode="json_schema", timeout=5)
        ),
        "max_active_runs": 1,
    }
    yield state
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def app(tmp_path, api):
    package, _ = make_package("mimic", tmp_path)
    service = ApplicationService(tmp_path / "app")
    imported = service.import_packages([package])
    assert imported["successful"] == 1, imported
    case = imported["outcomes"][0]["case_id"]
    endpoint = service.endpoint(api["config"])
    return service, case, endpoint


def analysis(app, endpoint=None, **kwargs):
    service, case, default = app
    return service.create_analysis(
        case, (endpoint or default)["id"], engine_options={"concurrency": 2}, **kwargs
    )


def wait_for(scheduler, predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        scheduler.tick()
        if predicate():
            return
        time.sleep(0.05)
    jobs = scheduler.service.listing("jobs")
    logs = [
        scheduler.service.paths.managed(j["log_path"]).read_text()[-2000:]
        for j in jobs
        if scheduler.service.paths.managed(j["log_path"]).exists()
    ]
    pytest.fail(str(jobs) + "\n" + "\n".join(logs))


def test_import_partial_duplicate_sources(tmp_path):
    sources = []
    for name in ["mimic", "alf"]:
        path = tmp_path / name
        path.mkdir()
        sources.append(make_package(name, path)[0])
    invalid = tmp_path / "invalid.zip"
    invalid.write_text("invalid")
    s = ApplicationService(tmp_path / "app")
    batch = s.import_packages([*sources, invalid, sources[0]])
    assert batch["status"] == "completed_with_errors"
    assert batch["successful"] == 3 and batch["failed"] == 1
    assert [x["status"] for x in batch["outcomes"]] == ["imported", "imported", "failed", "reused"]
    assert len(ApplicationService(s.root).listing("cases")) == 2
    with s.db() as db:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert names == s.TABLES
    assert all("context" not in c and "report" not in c for c in s.listing("cases"))


def test_snapshot_credentials_and_duplicate_jobs(app, api):
    s, _, ep = app
    a = analysis(app)
    original = a["configuration"]["endpoint"]
    s.endpoint(dict(api["config"], api_key="updated-test-placeholder", max_active_runs=3), ep["id"])
    assert (
        ApplicationService(s.root).verified_analysis(a["id"])["configuration"]["endpoint"]
        == original
    )
    assert original["api_key"] == api["config"]["api_key"]
    assert api["config"]["api_key"] not in json.dumps(public(a))
    assert ModelTransport(api_key="test").kwargs()["api_key"] == "test"
    with pytest.raises(ValueError):
        ModelTransport(api_key="test", api_key_env="TEST").kwargs()
    job = s.enqueue([a["id"]])[0]
    with pytest.raises(sqlite3.IntegrityError):
        s.enqueue([a["id"]])
    assert len(s.listing("jobs")) == 1
    s.cancel(job["id"])
    assert s.get("jobs", job["id"])["state"] == "cancelled"
    assert s.get("analyses", a["id"])["status"] == "cancelled"


def test_preflight_offline_no_queue(app, api):
    s, _, _ = app
    a = analysis(app)
    api["available"] = False
    with pytest.raises(ValueError, match="model_endpoint_unavailable"):
        s.enqueue([a["id"]])
    assert not s.listing("jobs")


def test_concurrency_two_endpoints_and_recovery(app, api):
    s, _, _ = app
    ep2 = s.endpoint(dict(api["config"], name="second"))
    ids = [analysis(app, endpoint=ep)["id"] for ep in [None, None, ep2]]
    s.enqueue(ids)
    with Scheduler(s) as first:
        first.tick()
        jobs = s.listing("jobs")
        assert [j["state"] for j in jobs] == ["running", "queued", "running"]
        assert len({j["pid"] for j in jobs if j["pid"]}) == 2
        # Worker sessions differ from the scheduler session.
        assert all(os.getsid(j["pid"]) == j["pid"] for j in jobs if j["pid"])
    reloaded = ApplicationService(s.root)
    with Scheduler(reloaded, "server") as second:
        assert len([j for j in reloaded.listing("jobs") if j["state"] == "running"]) == 2
        wait_for(
            second,
            lambda: all(j["state"] not in {"running", "queued"} for j in reloaded.listing("jobs")),
        )
    assert [j["state"] for j in reloaded.listing("jobs")] == ["completed"] * 3
    assert all(a["status"] == "completed" for a in reloaded.listing("analyses"))
    with pytest.raises(ValueError, match="terminal"):
        reloaded.enqueue([ids[0]])
    assert "Recorded evidence" in reloaded.report(ids[0])


@pytest.mark.parametrize("mode", ["server", "cli"])
def test_scheduler_exclusion_and_stale_file(app, mode):
    s, _, _ = app
    (s.root / "scheduler.lock").write_text('{"pid":999999}')
    with Scheduler(s, mode):
        other = ApplicationService(s.root)
        assert other.listing("cases")
        with (
            pytest.raises(ValueError, match="live scheduler"),
            Scheduler(other, "cli" if mode == "server" else "server"),
        ):
            pass
        with pytest.raises(ValueError, match="live scheduler"):
            other.configure()
    with Scheduler(ApplicationService(s.root)):
        pass


def test_worker_start_offline(app, api):
    s, _, _ = app
    a = analysis(app)
    s.enqueue([a["id"]])
    api["available"] = False
    with Scheduler(s) as scheduler:
        wait_for(scheduler, lambda: s.listing("jobs")[0]["state"] == "failed")
    assert s.listing("jobs")[0]["failure_code"] == "model_endpoint_unavailable"
    assert not list((s.root / "runs" / a["id"] / "attempts").glob("*"))


def test_running_cancel(app, api):
    s, _, _ = app
    api["delay"] = 0.2
    a = analysis(app)
    job = s.enqueue([a["id"]])[0]
    with Scheduler(s) as scheduler:
        wait_for(
            scheduler,
            lambda: (
                s.paths.managed(job["status_path"]).exists()
                and read(s.paths.managed(job["status_path"]))["phase"] == "running"
            ),
        )
        s.cancel(job["id"])
        wait_for(scheduler, lambda: s.get("jobs", job["id"])["state"] == "cancelled")
    assert s.get("analyses", a["id"])["status"] == "cancelled"
    metadata = read(next((s.root / "runs" / a["id"] / "attempts").glob("*/attempt.json")))
    assert metadata["failure_code"] == "cancelled" and metadata["retryable"]


def test_lost_no_automatic_retry(app):
    s, _, _ = app
    a = analysis(app)
    job = s.enqueue([a["id"]])[0]
    job.update(state="running", pid=999999, process_identity="not-a-worker")
    with s.db() as db:
        s.put("jobs", job, db)
    with Scheduler(s) as scheduler:
        scheduler.tick()
    assert s.get("jobs", job["id"])["state"] == "lost"
    assert len(s.listing("jobs")) == 1
    assert s.get("analyses", a["id"])["status"] == "failed"


def test_http_cli_shared_operations(app):
    s, _, _ = app
    server = server_for(s, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/cases") as r:
            assert json.load(r) == public(operate(s, "list", {"entity": "cases"}))
        result = subprocess.run(
            [sys.executable, "-m", "amsagent", "app", "--root", str(s.root), "list", "cases"],
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == s.listing("cases")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def test_core_reload_retry_and_tamper(prepared, tasks, tmp_path):
    class Failing(DeterministicTaskBackend):
        async def complete(self, request):
            raise BackendUnavailable("temporary")

    engine = LLMReasoningEngine(Failing(), task_attempts=1)
    root = tmp_path / "runs"
    ex = RunExecutor(root)
    run = ex.create_run(prepared, engine, tasks)
    failed = await ex.execute(run, prepared, engine, tasks)
    assert failed.retryable
    recovered = RunExecutor(root)
    loaded = recovered.load_run(run.id, prepared, engine, tasks)
    assert recovered.attempts(loaded)[0].number == 1
    ok = LLMReasoningEngine(DeterministicTaskBackend(), task_attempts=1)
    # Both test backends intentionally share identity; only infrastructure availability changes.
    result = await recovered.execute(loaded, prepared, ok, tasks)
    assert result.number == 2 and result.status == "completed"
    fresh = RunExecutor(root)
    again = fresh.load_run(run.id, prepared, ok, tasks)
    with pytest.raises(ValueError):
        await fresh.execute(again, prepared, ok, tasks)
    (root / run.id / "report.md").write_text("tampered")
    with pytest.raises(ValueError):
        RunExecutor(root).load_run(run.id, prepared, ok, tasks)


def test_batch_cli_without_http_server_partial_import(tmp_path, api):
    package, _ = make_package("mimic", tmp_path)
    bad = tmp_path / "bad.zip"
    bad.write_text("not a zip")
    config = tmp_path / "batch.json"
    config.write_text(
        json.dumps(
            {
                "endpoints": {"local": api["config"]},
                "analyses": [
                    {"endpoint": "local", "engine": "llm", "engine_options": {"concurrency": 3}}
                ],
            }
        )
    )
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "amsagent",
            "app",
            "--root",
            str(tmp_path / "app"),
            "batch-run",
            "--config",
            str(config),
            str(package),
            str(bad),
        ],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert process.returncode == 1, process.stderr
    summary = json.loads(process.stdout)
    assert summary["import_batch"]["failed"] == 1
    assert summary["analyses"][0]["status"] == "completed"
    assert api["config"]["api_key"] not in process.stdout + process.stderr


def test_batch_cli_refuses_live_server_before_import(app, tmp_path, api):
    s, _, _ = app
    config = {"endpoints": {"local": api["config"]}, "analyses": [{"endpoint": "local"}]}
    count = len(s.listing("import_batches"))
    with Scheduler(s, "server"):
        other = ApplicationService(s.root)
        with pytest.raises(ValueError, match="live scheduler"):
            batch_run(other, config, [tmp_path / "missing.zip"])
    assert len(s.listing("import_batches")) == count


def test_scheduler_crash_worker_survives(app, api):
    s, _, _ = app
    api["delay"] = 0.15
    a = analysis(app)
    job = s.enqueue([a["id"]])[0]
    code = """import os,sys,time
from pathlib import Path
from amsagent.application import ApplicationService, Scheduler
s=ApplicationService(Path(sys.argv[1]))
with Scheduler(s) as scheduler:
    scheduler.tick()
    print(s.listing("jobs")[0]["pid"], flush=True)
    os._exit(7)
"""
    process = subprocess.run(
        [sys.executable, "-c", code, str(s.root)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert process.returncode == 7, process.stderr
    pid = int(process.stdout.strip())
    assert process_identity(pid)
    with Scheduler(ApplicationService(s.root), "server") as scheduler:
        wait_for(scheduler, lambda: s.get("jobs", job["id"])["state"] == "completed")
    assert s.get("jobs", job["id"])["pid"] == pid


def test_completed_core_artifact_reconciles_stale_registry(app):
    s, _, _ = app
    a = analysis(app)
    job = s.enqueue([a["id"]])[0]
    with Scheduler(s) as scheduler:
        wait_for(scheduler, lambda: s.get("jobs", job["id"])["state"] == "completed")
    completed = s.get("jobs", job["id"])
    completed.update(state="running", finished_at=None)
    with s.db() as db:
        s.put("jobs", completed, db)
        stale = s.get("analyses", a["id"], db)
        stale["status"] = "running"
        s.put("analyses", stale, db)
    s.paths.managed(job["status_path"]).unlink()
    with Scheduler(ApplicationService(s.root)):
        pass
    assert s.get("jobs", job["id"])["state"] == "completed"


def test_endpoint_failure_during_core_preserves_retry(app, api):
    s, _, _ = app
    api["delay"] = 0.08
    a = analysis(app)
    job = s.enqueue([a["id"]])[0]
    with Scheduler(s) as scheduler:
        wait_for(
            scheduler,
            lambda: (
                s.paths.managed(job["status_path"]).exists()
                and read(s.paths.managed(job["status_path"]))["phase"] == "running"
            ),
        )
        api["available"] = False
        wait_for(scheduler, lambda: s.get("jobs", job["id"])["state"] == "failed")
    assert s.get("jobs", job["id"])["failure_code"] == "backend_unavailable"
    # New Job, same Run, next Attempt; no scheduler-level automatic retry.
    assert len(s.listing("jobs")) == 1
    api["available"] = True
    new = s.enqueue([a["id"]])[0]
    assert new["id"] != job["id"]
    with Scheduler(s) as scheduler:
        wait_for(scheduler, lambda: s.get("jobs", new["id"])["state"] == "completed")
    assert len(list((s.root / "runs" / a["id"] / "attempts").glob("*/attempt.json"))) == 2


def test_global_cap_and_current_endpoint_capacity(app, api):
    s, _, ep = app
    s.configure(max_active_runs=1)
    ids = [analysis(app)["id"] for _ in range(2)]
    s.enqueue(ids)
    with Scheduler(s) as scheduler:
        scheduler.tick()
        assert [j["state"] for j in s.listing("jobs")] == ["running", "queued"]
        s.endpoint(dict(api["config"], max_active_runs=2), ep["id"])
        scheduler.tick()
        assert [j["state"] for j in s.listing("jobs")] == ["running", "queued"]
        s.configure(max_active_runs=2)
        scheduler.tick()
        assert [j["state"] for j in s.listing("jobs")] == ["running", "running"]
        wait_for(scheduler, lambda: all(j["state"] == "completed" for j in s.listing("jobs")))


async def test_core_reload_in_fresh_interpreter(prepared, tasks, tmp_path):
    engine = LLMReasoningEngine(DeterministicTaskBackend())
    ex = RunExecutor(tmp_path / "runs")
    run = ex.create_run(prepared, engine, tasks)
    await ex.execute(run, prepared, engine, tasks)
    code = """import sys
from pathlib import Path
from amsagent.execution import RunExecutor
from amsagent.preparation import PreparedRun
from amsagent.tasks import load_task_package
from amsagent.engines.llm import LLMReasoningEngine
from amsagent.testing.backends import DeterministicTaskBackend
ex=RunExecutor(Path(sys.argv[1]))
r=ex.load_run(sys.argv[2], PreparedRun.load(Path(sys.argv[3])), LLMReasoningEngine(DeterministicTaskBackend()), load_task_package())
assert ex.attempts(r)[0].status == "completed"
"""
    result = subprocess.run(  # noqa: ASYNC221 -- fresh interpreter verification
        [sys.executable, "-c", code, str(tmp_path / "runs"), run.id, str(prepared.root)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "target",
    ["run.json", "attempts/0001/attempt.json", "attempts/0001/candidate.md", "result.json"],
)
async def test_core_reload_detects_modified_artifacts(prepared, tasks, tmp_path, target):
    engine = LLMReasoningEngine(DeterministicTaskBackend())
    ex = RunExecutor(tmp_path / "runs")
    run = ex.create_run(prepared, engine, tasks)
    await ex.execute(run, prepared, engine, tasks)
    path = tmp_path / "runs" / run.id / target
    path.write_text(path.read_text() + " ")
    if target == "result.json":
        content = read(path)
        content["attempt"] = 3
        atomic(path, content)
    with pytest.raises(ValueError):
        RunExecutor(tmp_path / "runs").load_run(run.id, prepared, engine, tasks)


async def test_core_reload_nonretryable_and_unfinished(prepared, tasks, tmp_path):
    from amsagent.engines.base import BackendRequestError

    class Invalid(DeterministicTaskBackend):
        async def complete(self, request):
            raise BackendRequestError("invalid_request")

    engine = LLMReasoningEngine(Invalid())
    ex = RunExecutor(tmp_path / "runs")
    run = ex.create_run(prepared, engine, tasks)
    await ex.execute(run, prepared, engine, tasks)
    fresh = RunExecutor(tmp_path / "runs")
    loaded = fresh.load_run(run.id, prepared, engine, tasks)
    with pytest.raises(ValueError):
        await fresh.execute(loaded, prepared, engine, tasks)
    second = ex.create_run(prepared, engine, tasks)
    (tmp_path / "runs" / second.id / "attempts" / "0001").mkdir(parents=True)
    with pytest.raises(ValueError, match="Unfinished"):
        fresh.load_run(second.id, prepared, engine, tasks)


def test_http_write_operations_and_upload(app, api, tmp_path):
    import base64

    s, case, endpoint = app
    server = server_for(s, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def post(operation, payload):
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/operations/{operation}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    try:
        package = s.paths.managed(s.get("cases", case)["package_path"])
        imported = post(
            "import",
            {
                "packages": [
                    {"base64": base64.b64encode(package.read_bytes()).decode()},
                    {"base64": base64.b64encode(b"bad zip").decode()},
                ]
            },
        )
        assert imported["status"] == "completed_with_errors"
        assert imported["outcomes"][0]["status"] == "reused"
        a = post("analysis_create", {"case_id": case, "endpoint_id": endpoint["id"]})
        job = post("submit", {"ids": [a["id"]]})[0]
        assert post("cancel", {"id": job["id"]})["state"] == "cancelled"
        with Scheduler(s) as scheduler:
            scheduler.tick()
        assert s.get("jobs", job["id"])["state"] == "cancelled"
        assert not s.paths.managed(job["status_path"]).exists()
        assert post("endpoint_check", {"id": endpoint["id"]})["available"]
        api["available"] = False
        with pytest.raises(urllib.error.HTTPError) as error:
            post("submit", {"ids": [a["id"]]})
        assert json.load(error.value)["error"] == "model_endpoint_unavailable"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_frozen_config_tamper_and_agent_roundtrip(app):
    s, case, endpoint = app
    a = s.create_analysis(
        case,
        endpoint["id"],
        engine="agentic",
        engine_options={"step_limit": 3, "sandbox": {"timeout": 2}},
    )

    prepared, engine, tasks = s.components(a["configuration"])
    RunExecutor(s.root / "runs").load_run(a["id"], prepared, engine, tasks)
    config = s.root / "analyses" / a["id"] / "configuration.json"
    value = read(config)
    value["endpoint"]["api_key"] = "different"
    atomic(config, value)
    with pytest.raises(ValueError, match="configuration changed"):
        s.enqueue([a["id"]])


def test_invalid_schema_and_incomplete_initialization(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    (root / "app.sqlite").touch()
    s = ApplicationService(root)
    assert s.listing("cases") == []
    with s.db() as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(ValueError, match="registry version"):
        ApplicationService(root)


def test_standalone_cancel_reattaches_running_worker(app, api):
    s, _, _ = app
    api["delay"] = 1.5
    a = s.create_analysis(app[1], app[2]["id"], engine_options={"concurrency": 1})
    job = s.enqueue([a["id"]])[0]
    with Scheduler(s) as scheduler:
        wait_for(
            scheduler,
            lambda: (
                s.paths.managed(job["status_path"]).exists()
                and read(s.paths.managed(job["status_path"]))["phase"] == "running"
            ),
        )
    result = subprocess.run(
        [sys.executable, "-m", "amsagent", "app", "--root", str(s.root), "cancel", job["id"]],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["state"] == "cancelled"
    assert s.get("analyses", a["id"])["status"] == "cancelled"


def test_empty_credential_local_endpoint(app, api):
    s, case, endpoint = app
    s.endpoint(dict(api["config"], api_key=""), endpoint["id"])
    a = s.create_analysis(case, endpoint["id"], engine_options={"concurrency": 4})
    job = s.enqueue([a["id"]])[0]
    with Scheduler(s) as scheduler:
        wait_for(scheduler, lambda: s.get("jobs", job["id"])["state"] not in {"queued", "running"})
    assert s.get("jobs", job["id"])["state"] == "completed", s.get("jobs", job["id"])


@pytest.mark.parametrize(
    "scenario,terminal,expected_code",
    [
        ("poll_race", "completed", 0),
        ("reattach", "completed", 0),
        ("second_poll", "completed", 3),
        ("os_code", "completed", 7),
        ("wrong_token", "completed", None),
        ("wrong_pid", "completed", None),
        ("wrong_identity", "completed", None),
        ("invalid_code", "completed", None),
        ("missing_status", "completed", None),
        ("poll_race", "failed", 1),
        ("poll_race", "cancelled", 130),
        ("reattach", "unverified", 0),
    ],
)
async def test_terminal_exit_metadata_reconciliation(
    app, monkeypatch, scenario, terminal, expected_code
):
    import asyncio

    from amsagent.engines.base import EngineOutput
    from amsagent.reports import ClinicalReviewReport

    service, _, _ = app
    a = analysis(app)
    job = service.enqueue([a["id"]])[0]
    prepared, engine, tasks = service.components(a["configuration"])

    async def outcome(*args):
        if terminal == "failed":
            raise BackendUnavailable("temporary")
        if terminal == "cancelled":
            raise asyncio.CancelledError
        return EngineOutput(
            ClinicalReviewReport(
                "\n\n".join(f"## {t.id}. {t.question}\n\nRecorded evidence." for t in tasks.tasks)
            )
        )

    monkeypatch.setattr(engine, "execute", outcome)
    executor = RunExecutor(service.root / "runs")
    run = executor.load_run(a["id"], prepared, engine, tasks)
    if terminal != "unverified":
        try:
            await executor.execute(run, prepared, engine, tasks)
        except asyncio.CancelledError:
            assert terminal == "cancelled"
    job.update(state="running", pid=987654, process_identity="test-start", prior_attempts=0)
    with service.db() as db:
        service.put("jobs", job, db)
    status = {
        "job_id": job["id"],
        "worker_token": job["worker_token"],
        "pid": job["pid"],
        "process_identity": job["process_identity"],
        "phase": "completed" if terminal == "unverified" else terminal,
        "exit_code": {"completed": 0, "failed": 1, "cancelled": 130, "unverified": 0}[terminal],
    }
    if scenario == "wrong_token":
        status["worker_token"] = "other-worker"
    if scenario == "wrong_pid":
        status["pid"] += 1
    if scenario == "wrong_identity":
        status["process_identity"] = "other-start"
    if scenario == "invalid_code":
        status["exit_code"] = False
    if scenario != "missing_status":
        atomic(service.paths.managed(job["status_path"]), status)
    scheduler = Scheduler(service)
    if scenario != "reattach":
        from unittest.mock import Mock

        child = Mock()
        child.poll.side_effect = (
            [7, 7]
            if scenario == "os_code"
            else [None, 3]
            if scenario == "second_poll"
            else [None, None]
        )
        scheduler.children[job["id"]] = child
    monkeypatch.setattr(scheduler, "_worker", lambda job: None)
    with scheduler:
        pass
    reconciled = service.get("jobs", job["id"])
    assert reconciled["exit_code"] == expected_code
    assert reconciled["state"] == ("lost" if terminal == "unverified" else terminal)
    assert service.get("analyses", a["id"])["status"] == (
        "failed" if terminal == "unverified" else terminal
    )


def test_llm_components_do_not_import_agent_runtime(app):
    service, _, _ = app
    a = analysis(app)
    config = service.root / "analyses" / a["id"] / "configuration.json"
    code = """import importlib.abc,json,sys
class NoAgentImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "amsagent.runtime.mini" or fullname.startswith("minisweagent"):
            raise AssertionError("LLM construction must not initialize Agent runtime")
sys.meta_path.insert(0, NoAgentImports())
from amsagent.application.service import ApplicationService
from pathlib import Path
service = ApplicationService(Path(sys.argv[1]).parents[2])
with open(sys.argv[1]) as f:
    prepared, engine, tasks = service.components(json.load(f))
assert engine.identity.name == "llm"
assert not any(n.startswith("minisweagent") or n == "amsagent.runtime.mini" for n in sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(config)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "mini-swe-agent" not in result.stdout + result.stderr
