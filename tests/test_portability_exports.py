# ruff: noqa: F811
import io
import json
import shutil
from pathlib import Path

import pytest
from knowledge_fixtures import TinyEmbedding, collection
from test_application import api, app, no_network, wait_for  # noqa: F401
from test_review import complete

from amsagent.application import ApplicationService
from amsagent.application.exports import export, write_export
from amsagent.application.paths import ApplicationPaths, Deployment
from amsagent.application.scheduler import Scheduler
from amsagent.application.storage import atomic
from amsagent.knowledge import build_knowledge
from amsagent.preparation import digest_bytes


def hashes(root):
    return {
        p.relative_to(root).as_posix(): digest_bytes(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }


async def test_relocate_complete_root_and_worker(app, tmp_path):
    s, case, ep = app
    a = await complete(s, case, ep)
    r = s.annotation_get(a["id"], "M1", "reviewer")
    s.annotation_save(
        a["id"],
        "M1",
        "reviewer",
        {"quality": "5", "sufficiency": "full"},
        r["schema_digest"],
        submit=True,
    )
    before = s.review_payload(a["id"])
    inventory = s.workspace_inventory(a["id"])
    old = s.root
    moved = tmp_path / "relocated"
    shutil.move(old, moved)
    assert not old.exists()
    s = ApplicationService(moved)
    assert s.review_payload(a["id"]) == before
    assert s.workspace_inventory(a["id"]) == inventory
    for item in inventory:
        assert s.workspace_bytes(a["id"], item["path"])
    assert s.annotation_get(a["id"], "M1", "reviewer")["status"] == "submitted"
    assert s.diagnostics_trace(a["id"], 1, "M1")["available"]
    new = s.create_analysis(case, ep["id"])
    job = s.enqueue([new["id"]])[0]
    with Scheduler(s) as scheduler:
        wait_for(scheduler, lambda: s.get("jobs", job["id"])["state"] == "completed")
    assert s.review_payload(new["id"])["reviewable"]
    assert not Path(s.get("cases", case)["prepared_path"]).is_absolute()
    assert not Path(job["log_path"]).is_absolute()


async def test_legacy_migration_preserves_seals_and_annotations(app, tmp_path):
    s, case, ep = app
    a = await complete(s, case, ep)
    # Reconstruct the exact pre-portability storage contract, before moving.
    c = s.get("cases", case)
    for key in ("package_path", "prepared_path"):
        c[key] = str(s.paths.managed(c[key]))
    a["run_path"] = str(s.paths.managed(a["run_path"]))
    a["configuration"]["prepared_path"] = c["prepared_path"]
    config = s.root / "analyses" / a["id"] / "configuration.json"
    atomic(config, a["configuration"])
    a["configuration_sha256"] = digest_bytes(config.read_bytes())
    with s.db() as db:
        s.put("cases", c, db)
        s.put("analyses", a, db)
    old = s.root
    config_bytes = config.read_bytes()
    report = s.review_report(a["id"])[0].markdown
    new = tmp_path / "moved-legacy"
    shutil.move(old, new)
    s = ApplicationService(new)
    with pytest.raises(ValueError, match="Unmapped"):
        s.review_payload(a["id"])
    result = s.migrate_paths(old)
    assert result["sealed_configurations_rewritten"] is False
    assert (new / result["backup"] / "app.sqlite").exists()
    assert (new / config.relative_to(old)).read_bytes() == config_bytes
    assert s.review_report(a["id"])[0].markdown == report
    s.migrate_paths(old)
    assert ApplicationService(new).review_payload(a["id"])["reviewable"]
    # Mapping does not make tampering valid.
    (new / config.relative_to(old)).write_text("{}")
    with pytest.raises(ValueError, match="configuration changed"):
        s.review_payload(a["id"])


def test_deployment_resources_relocate_and_verify(app, tmp_path, monkeypatch):
    from amsagent.knowledge import embeddings

    s, case, ep = app
    root = tmp_path / "deployment-A"
    root.mkdir()
    build = build_knowledge(
        collection(root / "documents"), root / "data/clinical_knowledge/references", TinyEmbedding()
    )
    config = root / "amsagent.toml"
    config.write_text(
        '[paths]\napplication="data/application"\n[knowledge]\ndefault_build="references"\n'
    )
    shutil.move(s.root, root / "data/application")
    s = ApplicationService(deployment=config)
    with Scheduler(s):
        assert ApplicationService(deployment=config).listing("cases") == s.listing("cases")
    monkeypatch.setattr(embeddings, "FastEmbedBackend", lambda **kwargs: TinyEmbedding())
    a = s.create_analysis(case, ep["id"], knowledge=s.settings["analysis_defaults"]["knowledge"])
    assert a["configuration"]["knowledge"]["path"] == "resource://clinical_knowledge/references"
    passage = build.passages[0].passage_id
    expected = s.knowledge_passage(a["id"], passage)
    target = tmp_path / "deployment-B"
    shutil.move(root, target)
    assert not root.exists()
    s = ApplicationService(target / "data/application")
    assert s.knowledge_passage(a["id"], passage) == expected
    s.components(a["configuration"], inspect_only=True)
    other = build_knowledge(
        collection(target / "different-docs"), target / "other-build", TinyEmbedding()
    )
    # A correctly sealed config pointing at a different identity is still rejected.
    changed = dict(a["configuration"])
    changed["knowledge"] = {**changed["knowledge"], "build_id": "wrong-build"}
    with pytest.raises(ValueError, match="snapshot changed"):
        s.components(changed, inspect_only=True)
    assert other.identity


def test_path_traversal_and_external_mapping(tmp_path):
    config = tmp_path / "amsagent.toml"
    config.write_text(
        '[external]\nreferences="mounted"\n[legacy_resources]\n"/old/references"="resource://references"\n'
    )
    deployment = Deployment(config)
    p = ApplicationPaths(tmp_path / "application", deployment)
    assert p.resource("/old/references/build") == tmp_path / "mounted/build"
    assert p.freeze_resource(tmp_path / "mounted/build") == "resource://references/build"
    for invalid in ("../escape", "a/../../escape", "/unmapped/path"):
        with pytest.raises(ValueError):
            p.managed(invalid)
    for invalid in ("resource://references/../escape", "application://../escape"):
        with pytest.raises(ValueError):
            p.resource(invalid)
    assert p.resource("/deliberate/external") == Path("/deliberate/external")


async def test_exports_are_readonly_and_keep_custom_legacy_annotations(app, tmp_path):
    s, case, ep = app
    a = await complete(s, case, ep)
    r = s.annotation_get(a["id"], "M1", "reviewer")
    saved = s.annotation_save(
        a["id"],
        "M1",
        "reviewer",
        {"quality": "5", "sufficiency": "full"},
        r["schema_digest"],
        submit=True,
    )
    r = s.annotation_get(a["id"], "M2", "reviewer")
    draft = s.annotation_save(
        a["id"], "M2", "reviewer", {"comment": "free text"}, r["schema_digest"]
    )
    draft.pop("lifecycle_version")
    draft["status"] = "partial"
    with s.db() as db:
        s.put("annotations", draft, db)
    before = hashes(s.root)
    readonly = ApplicationService(s.root, read_only=True)
    records = readonly.export_annotations()
    assert [r["status"] for r in records] == ["submitted", "partial"]
    assert records[0]["schema"] == saved["schema"]
    assert len(readonly.export_annotations(submitted_only=True)) == 1
    for kind in ("annotations", "analyses"):
        for format in ("csv", "jsonl"):
            export(readonly, kind, format, tmp_path / f"{kind}.{format}")
    rows = readonly.export_analyses()
    assert rows[0]["valid_report"] is True and rows[0]["covered_task_count"] == 24
    assert rows[0]["attempt_count"] == 1
    assert rows[0]["search_calls"] == 0
    assert "api_key" not in json.dumps(rows)
    assert hashes(s.root) == before
    with pytest.raises(ValueError, match="outside"):
        export(readonly, "analyses", "csv", s.root / "export.csv")
    text = io.StringIO()
    write_export(records, text, "csv", kind="annotations")
    assert "response.quality" in text.getvalue() and "record_json" in text.getvalue()


def test_pending_and_partial_exports_preserve_unknowns(app):
    s, case, ep = app
    a = s.create_analysis(case, ep["id"], engine="agentic")
    folder = s.paths.managed(a["run_path"]) / "attempts/0001"
    folder.mkdir(parents=True)
    row = ApplicationService(s.root, read_only=True).export_analyses()[0]
    assert row["attempt_count"] == 1
    assert row["elapsed_seconds"] is None
    assert row["model_calls"] is None
    assert row["tool_calls"] is None
    assert row["search_calls"] is None
    assert row["valid_report"] is None
    assert row["used_passage_ids"] is None
    s.migrate_paths()
    assert not (folder / "attempt.json").exists()


async def test_agent_export_counts_supplied_and_cited_separately(app, monkeypatch):
    from amsagent.engines.agentic import AgentResponse
    from amsagent.runtime import MiniSweAgentRunner
    from amsagent.tasks import load_task_package

    cited = "CK-" + "1" * 20
    supplied = "CK-" + "2" * 20

    async def run(self, request):
        (request.workspace / "ANALYSIS.md").write_text(
            "\n\n".join(
                f"## {t.id}. {t.question}\n\nDocumented findings [{cited}]."
                for t in load_task_package().tasks
            )
        )
        request.runtime_dir.mkdir(parents=True, exist_ok=True)
        (request.runtime_dir / "trajectory.json").write_text(
            json.dumps(
                {
                    "info": {"tool_calls": 2},
                    "messages": [
                        {"role": "tool", "extra": {"returncode": 0}},
                        {"role": "tool", "extra": {"returncode": 1}},
                    ],
                }
            )
        )
        (request.runtime_dir.parent / "knowledge_search.jsonl").write_text(
            json.dumps({"status": "hits", "results": [{"passage": {"passage_id": supplied}}]})
            + "\n"
        )
        return AgentResponse()

    monkeypatch.setattr(MiniSweAgentRunner, "run", run)
    s, case, ep = app
    a = await complete(s, case, ep, engine="agentic")
    row = ApplicationService(s.root, read_only=True).export_analyses()[0]
    assert row["analysis_id"] == a["id"]
    assert row["valid_report"] is True
    assert row["tool_calls"] == 2
    assert row["search_calls"] == 1
    assert row["attempts"][0]["tool_outcomes"] == {"succeeded": 1, "failed": 1}
    assert row["used_passage_ids"] == [supplied]
    assert row["cited_passage_ids"] == [cited]
