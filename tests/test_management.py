# ruff: noqa: F811
import json
from pathlib import Path

import pytest
from knowledge_fixtures import TinyEmbedding, collection
from test_application import api, app, no_network  # noqa: F401 -- shared loopback fixtures

from amsagent.application.configuration import components
from amsagent.application.storage import atomic
from amsagent.engines.base import BackendUnavailable
from amsagent.execution import RunExecutor
from amsagent.knowledge import build_knowledge


def test_partial_settings_endpoint_and_frozen_analysis(app):
    s, case, e = app
    s.update_settings(
        {
            "cancel_grace_seconds": 27,
            "analysis_defaults": {"engine_options": {"llm": {"concurrency": 3}}},
        }
    )
    s.update_settings({"max_active_runs": 4})
    assert s.settings["cancel_grace_seconds"] == 27
    assert s.settings["analysis_defaults"]["engine_options"]["llm"]["concurrency"] == 3
    s.patch_endpoint(
        e["id"], {"profile": {"temperature": 0.7, "extra_kwargs_json": '{"top_k":20}'}}
    )
    a = s.create_analysis(case, e["id"])
    s.patch_endpoint(e["id"], {"name": "Renamed", "profile": {"model": "different"}})
    new = s.get("endpoints", e["id"])
    assert new["api_key"] == e["api_key"]
    assert new["profile"]["temperature"] == 0.7
    assert new["profile"]["extra_kwargs_json"] == '{"top_k":20}'
    assert (
        s.verified_analysis(a["id"])["configuration"]["endpoint"]["profile"]["model"]
        == "test-model"
    )
    s.patch_endpoint(e["id"], {"api_key": ""})
    assert not s.get("endpoints", e["id"])["api_key"]


def test_bulk_preflight_partial_defaults_and_no_poll_probes(app, api):
    s, case, e = app
    api["available"] = False
    with pytest.raises(ValueError, match="model_endpoint_unavailable"):
        s.bulk_analysis([case], "llm", e["id"])
    assert not s.listing("analyses") and not s.listing("jobs")
    api["available"] = True
    s.update_settings(
        {"analysis_defaults": {"engine_options": {"llm": {"concurrency": 3, "task_attempts": 1}}}}
    )
    before = api["calls"]
    result = s.bulk_analysis([case, "missing", case], "llm", e["id"])
    assert result["submitted"] == result["failed"] == 1
    assert api["calls"] == before + 1  # one shared preflight
    a = s.listing("analyses")[0]
    assert a["configuration"]["engine_options"]["concurrency"] == 3
    assert a["configuration"]["knowledge"] is None
    for _ in range(2):
        snapshot = s.management_snapshot()
        assert snapshot["analyses"][0]["status"] == "queued"
        assert not snapshot["analyses"][0]["can_retry"]
        assert e["api_key"] not in json.dumps(snapshot)
        assert "worker_token" not in json.dumps(snapshot)
    assert api["calls"] == before + 1
    assert s.cancel_analysis(a["id"])["status"] == "cancelled"
    assert s.analysis_management(a["id"])["can_retry"]
    new = s.retry_analysis(a["id"])[0]
    assert new["id"] != result["outcomes"][0]["job_id"]
    assert len(s.listing("analyses")) == 1


def test_case_provenance(app):
    s, case, _ = app
    result = s.case_management(case)
    assert result["adapter"] == {"name": "mimic", "version": "1.0.0"}
    assert "adapter" not in s.get("cases", case)
    Path(s.get("cases", case)["prepared_path"], "context.md").write_text("tampered")
    with pytest.raises(ValueError):
        s.case_management(case)


def test_default_knowledge_frozen_and_invalid_rejected(app, tmp_path, monkeypatch):
    s, case, e = app
    snapshot = build_knowledge(
        collection(tmp_path / "collection"), tmp_path / "knowledge", TinyEmbedding()
    )
    monkeypatch.setattr(
        "amsagent.knowledge.embeddings.FastEmbedBackend", lambda **kw: TinyEmbedding()
    )
    s.update_settings({"analysis_defaults": {"knowledge": {"path": str(snapshot.root)}}})
    result = s.bulk_analysis([case], "llm", e["id"])
    assert result["submitted"] == 1
    config = s.listing("analyses")[0]["configuration"]
    assert config["knowledge"]["build_id"] == snapshot.identity
    s.update_settings({"analysis_defaults": {"knowledge": {"path": str(tmp_path / "missing")}}})
    with pytest.raises(ValueError, match="invalid_default_knowledge"):
        s.bulk_analysis([case], "llm", e["id"])
    assert len(s.listing("analyses")) == 1


@pytest.mark.parametrize("retryable", [True, False])
async def test_derived_retry_from_verified_core(app, retryable, monkeypatch):
    s, case, e = app
    a = s.create_analysis(case, e["id"])
    prepared, engine, tasks = components(a["configuration"])

    async def failure(*args, **kwargs):
        raise (BackendUnavailable("offline") if retryable else ValueError("terminal"))

    monkeypatch.setattr(engine.backend, "complete", failure)
    executor = RunExecutor(s.root / "runs")
    run = executor.load_run(a["id"], prepared, engine, tasks)
    await executor.execute(run, prepared, engine, tasks)
    assert s.analysis_management(a["id"])["can_retry"] is retryable
    metadata = Path(a["run_path"], "run.json")
    atomic(metadata, {"corrupt": True})
    assert not s.analysis_management(a["id"])["can_retry"]


def test_knowledge_management_never_loads_embedding_model(app, tmp_path, monkeypatch):
    s, case, e = app
    snapshot = build_knowledge(
        collection(tmp_path / "collection"), tmp_path / "knowledge", TinyEmbedding()
    )
    monkeypatch.setattr(
        "amsagent.knowledge.embeddings.FastEmbedBackend", lambda **kw: TinyEmbedding()
    )
    a = s.create_analysis(case, e["id"], knowledge={"path": str(snapshot.root)})

    def forbidden(**kwargs):
        raise AssertionError("Management must not load embedding weights")

    monkeypatch.setattr("amsagent.knowledge.embeddings.FastEmbedBackend", forbidden)
    assert s.analysis_management(a["id"])["can_retry"]


def test_http_management_assets_and_secret_redaction(app):
    import threading
    import urllib.error
    import urllib.request

    from amsagent.application.http import server_for

    s, case, e = app
    server = server_for(s, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(url + "/") as response:
            html = response.read().decode()
            assert response.headers["Content-Type"] == "text/html"
            assert 'id="root"' in html
        import re

        assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
        assert len(assets) >= 2
        for asset in assets:
            with urllib.request.urlopen(url + asset) as response:
                assert response.read()
        with urllib.request.urlopen(url + "/management") as response:
            value = response.read().decode()
            assert e["api_key"] not in value
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url + "/assets/%2e%2e/application.json")
        assert error.value.code == 404
        with urllib.request.urlopen(url + f"/cases/{case}/management") as response:
            assert json.load(response)["adapter"]["name"] == "mimic"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
