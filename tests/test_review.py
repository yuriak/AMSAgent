# ruff: noqa: F811
from pathlib import Path

import pytest
from test_application import api, app, no_network  # noqa: F401
from test_case_packages import make_package

from amsagent.application.configuration import components
from amsagent.execution import RunExecutor


async def complete(s, case, endpoint, **kwargs):
    a = s.create_analysis(case, endpoint["id"], **kwargs)
    prepared, engine, tasks = components(a["configuration"])
    ex = RunExecutor(s.root / "runs")
    run = ex.load_run(a["id"], prepared, engine, tasks)
    result = await ex.execute(run, prepared, engine, tasks)
    assert result.status == "completed"
    return a


async def test_shared_review_complete_and_pending(app):
    s, case, ep = app
    pending = s.create_analysis(case, ep["id"])
    assert not s.review_payload(pending["id"])["reviewable"]
    a = await complete(s, case, ep)
    payload = s.review_payload(a["id"])
    assert payload["reviewable"]
    assert len([b for b in payload["report"]["blocks"] if b["kind"] == "task"]) == 24
    assert len(payload["related"]) == 2
    assert "run_path" not in payload["analysis"]
    assert payload["context"]


@pytest.mark.parametrize("source", ["mimic", "alf"])
def test_workspace_pages_exact_bytes_and_bounds(app, tmp_path, source):
    s, _, ep = app
    folder = tmp_path / source
    folder.mkdir()
    package, _ = make_package(source, folder)
    case = s.import_packages([package])["outcomes"][0]["case_id"]
    a = s.create_analysis(case, ep["id"])
    files = s.workspace_inventory(a["id"])
    assert any(f["is_dictionary"] for f in files)
    csv_file = next(f["path"] for f in files if f["path"].endswith(".csv") and f["size"] > 100)
    page = s.workspace_page(a["id"], csv_file, limit=1)
    assert len(page["rows"]) <= 1
    assert (
        s.workspace_bytes(a["id"], csv_file)
        == (Path(a["configuration"]["prepared_path"]) / "workspace" / csv_file).read_bytes()
    )
    assert not s.workspace_page(a["id"], csv_file, id_start="missing")["resolved"]
    assert s.workspace_page(a["id"], csv_file, query="nonexistent-needle")["total"] == 0
    for path in [
        "../context.md",
        "/etc/passwd",
        "data/../context.md",
        "scratch/report.md",
        "data\\secret",
    ]:
        with pytest.raises(ValueError):
            s.workspace_bytes(a["id"], path)
    with pytest.raises(ValueError):
        s.workspace_page(a["id"], csv_file, limit=201)
    original = Path(a["configuration"]["prepared_path"]) / "workspace" / csv_file
    original.unlink()
    original.symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError):
        s.workspace_bytes(a["id"], csv_file)


def test_csv_ids_never_fall_back_to_positions(app, monkeypatch):
    s, _, _ = app
    monkeypatch.setattr(s, "workspace_bytes", lambda *a: b"id,value\n2,alpha\n7,beta\n9,gamma\n")
    page = s.workspace_page("unused", "table.csv", limit=1, id_start="7", id_end="9")
    assert page["page"] == 1 and page["highlight_ids"] == ["7", "9"]
    assert not s.workspace_page("unused", "table.csv", id_start="1")["resolved"]


async def test_both_engine_reports_preserve_non_task_content(app, monkeypatch):
    from amsagent.engines.agentic import AgentResponse
    from amsagent.runtime import MiniSweAgentRunner
    from amsagent.tasks import load_task_package

    async def run(self, request):
        report = (
            "# Opening note\n\nRetained preamble.\n\n"
            + "\n\n".join(
                f"## {t.id} — {t.question}\n\nAnswer for {t.id}." for t in load_task_package().tasks
            )
            + "\n\n# Additional note\n\nRetained final note.\n"
        )
        (request.workspace / "ANALYSIS.md").write_text(report)
        return AgentResponse()

    monkeypatch.setattr(MiniSweAgentRunner, "run", run)
    s, case, ep = app
    a = await complete(s, case, ep, engine="agentic")
    blocks = s.review_payload(a["id"])["report"]["blocks"]
    assert len([b for b in blocks if b["kind"] == "task"]) == 24
    assert "Retained preamble" in blocks[0]["markdown"]
    assert "Retained final note" in blocks[-1]["markdown"]
    assert "Additional note" not in next(b["markdown"] for b in blocks if b.get("task_id") == "F8")


def test_frozen_knowledge_reference(app, tmp_path, monkeypatch):
    from knowledge_fixtures import TinyEmbedding, knowledge

    s, case, ep = app
    _, retriever = knowledge(tmp_path)
    monkeypatch.setattr(
        "amsagent.knowledge.embeddings.FastEmbedBackend", lambda **kw: TinyEmbedding()
    )
    a = s.create_analysis(case, ep["id"], knowledge={"path": str(retriever.snapshot.root)})
    passage = retriever.snapshot.passages[0]
    value = s.knowledge_passage(a["id"], passage.passage_id)
    assert value["text"] == passage.text
    assert "document_path" not in value and "search_text" not in value
    with pytest.raises(ValueError, match="unknown_passage"):
        s.knowledge_passage(a["id"], "CK-00000000000000000000")
    (retriever.snapshot.root / "passages.jsonl").write_text("changed")
    with pytest.raises(ValueError):
        s.knowledge_passage(a["id"], passage.passage_id)


def test_http_workspace_download_is_exact_and_not_arbitrary(app):
    import threading
    import urllib.error
    import urllib.parse
    import urllib.request

    from amsagent.application.http import server_for

    s, case, ep = app
    a = s.create_analysis(case, ep["id"])
    path = next(f["path"] for f in s.workspace_inventory(a["id"]) if f["path"].endswith(".csv"))
    server = server_for(s, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/analyses/{a['id']}/source-download?path="
        with urllib.request.urlopen(url + urllib.parse.quote(path)) as response:
            assert response.read() == s.workspace_bytes(a["id"], path)
            assert response.headers["Cache-Control"] == "no-store"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(url + urllib.parse.quote("../../configuration.json"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
