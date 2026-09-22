# ruff: noqa: F811
import json
import sqlite3

import pytest
from test_application import api, app, no_network  # noqa: F401
from test_review import complete

from amsagent.application import ApplicationService
from amsagent.application.annotation_schema import clean_response, configuration, resolve
from amsagent.application.diagnostics import sanitize


def test_migration_preserves_five_tables(app):
    s, _, _ = app
    before = {t: s.listing(t) for t in s.TABLES if t != "annotations"}
    with sqlite3.connect(s.root / "app.sqlite") as db:
        db.execute("DROP TABLE annotations")
        db.execute("PRAGMA user_version=1")
    new = ApplicationService(s.root)
    assert {t: new.listing(t) for t in before} == before
    assert new.listing("annotations") == []
    with new.db() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    assert ApplicationService(s.root).listing("cases") == before["cases"]


def test_schema_validation_mapping_and_hidden_response():
    config = configuration()
    schema, digest = resolve(config, "F8")
    assert len(schema["fields"][2]["options"]) == 11
    assert all(resolve(config, t)[1] == digest for t in ("M1", "E1", "F8"))
    assert clean_response(schema, {}) == ({}, "untouched")
    assert clean_response(schema, {"quality": "2"})[1] == "partial"
    response = {"sufficiency": "full", "quality": "2", "problems": ["omission"], "harm": "minor"}
    assert clean_response(schema, response)[1] == "complete"
    response["quality"] = "5"
    clean, status = clean_response(schema, response)
    assert status == "complete" and "problems" not in clean and "harm" not in clean
    for invalid in (
        {"quality": "6"},
        {"sufficiency": 1},
        {"unknown": "x"},
        {"comment": "x" * 12001},
        {"quality": "2", "problems": ["bad"]},
    ):
        with pytest.raises(ValueError):
            clean_response(schema, invalid)
    config["schemas"].append({**schema, "id": "other"})
    config["mapping"]["groups"]["E"] = "other"
    config["mapping"]["tasks"]["E1"] = schema["id"]
    assert resolve(config, "E2")[0]["id"] == "other"
    assert resolve(config, "E1")[0]["id"] == schema["id"]
    config["schemas"][1]["fields"] = [
        {"id": "bad", "label": "Bad", "type": "text", "visible_when": {"expression": "eval(x)"}}
    ]
    with pytest.raises(ValueError):
        configuration(config)


async def test_annotations_frozen_unique_partial_conflict_and_isolation(app):
    s, case, ep = app
    a = await complete(s, case, ep)
    identifier = a["id"]
    report = s.review_report(identifier)[0].markdown
    inventory = s.review_inputs(identifier)[1].artifacts
    record = s.annotation_get(identifier, "M1", "reviewer")
    first = s.annotation_save(
        identifier, "M1", "reviewer", {"quality": "2"}, record["schema_digest"]
    )
    assert first["status"] == "draft"
    with pytest.raises(ValueError, match="changed_elsewhere"):
        s.annotation_save(identifier, "M1", "reviewer", {}, first["schema_digest"])
    second = s.annotation_save(
        identifier,
        "M1",
        "reviewer",
        {"sufficiency": "full", "quality": "5"},
        first["schema_digest"],
        first["updated_at"],
    )
    assert second["id"] == first["id"] and second["status"] == "draft"
    assert len(s.listing("annotations")) == 1
    changed = configuration()
    changed["schemas"][0]["title"] = "New rubric"
    s.update_settings({"annotation_configuration": changed})
    assert s.annotation_get(identifier, "M1", "reviewer")["schema_digest"] == first["schema_digest"]
    assert s.annotation_get(identifier, "M2", "reviewer")["schema_digest"] != first["schema_digest"]
    assert s.annotation_get(identifier, "M1", "another")["status"] == "untouched"
    assert s.annotation_statuses(identifier, "reviewer")["M1"] == "draft"
    pending = s.create_analysis(case, ep["id"])
    with pytest.raises(ValueError):
        s.annotation_get(pending["id"], "M1", "r")
    for task, reviewer in [("M7", "r"), ("M1", " "), ("M1", "r\nsecret")]:
        with pytest.raises(ValueError):
            s.annotation_get(identifier, task, reviewer)
    assert s.review_report(identifier)[0].markdown == report
    assert s.review_inputs(identifier)[1].artifacts == inventory
    assert ApplicationService(s.root).annotation_get(identifier, "M1", "reviewer") == second


async def test_llm_selected_trace_secrets_and_integrity(app):
    s, case, ep = app
    a = await complete(s, case, ep)
    assert s.diagnostics_index(a["id"])["attempts"][0]["status"] == "completed"
    assert s.diagnostics_trace(a["id"], 1, "M1")["trace"]["task_id"] == "M1"
    path = s.paths.managed(a["run_path"]) / "attempts/0001/task_traces/M1.json"
    value = json.loads(path.read_text())
    value["model_calls"] = [
        {
            "reasoning_content": "retained reasoning",
            "api_key": "must-hide",
            "usage": {"output_tokens": 25},
            "finish_reason": "length",
        }
    ]
    value["transport"] = {"api_key": "also-hide"}
    path.write_text(json.dumps(value))
    text = json.dumps(s.diagnostics_trace(a["id"], 1, "M1"))
    assert "retained reasoning" in text and "must-hide" not in text and "also-hide" not in text
    assert "output_tokens" in text and "length" in text
    for task in ["../../secrets", "M7"]:
        with pytest.raises(ValueError):
            s.diagnostics_trace(a["id"], 1, task)
    path.unlink()
    assert not s.diagnostics_trace(a["id"], 1, "M1")["available"]
    path.symlink_to(s.paths.managed(a["run_path"]) / "run.json")
    with pytest.raises(ValueError):
        s.diagnostics_trace(a["id"], 1, "M1")
    (s.paths.managed(a["run_path"]) / "attempts/0001/attempt.json").write_text("{}")
    assert s.diagnostics_index(a["id"])["attempts"][0]["status"] == "unavailable"
    with pytest.raises(ValueError):
        s.diagnostics_trace(a["id"], 1, "M2")


def test_agent_partial_case_level_trace(app):
    s, case, ep = app
    a = s.create_analysis(case, ep["id"], engine="agentic")
    attempt = s.paths.managed(a["run_path"]) / "attempts/0001"
    runtime = attempt / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "trajectory.json").write_text(
        json.dumps(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "content": "read data/table.csv id 7",
                        "reasoning_content": "provider reasoning",
                        "extra": {"exception_info": "private-error"},
                        "api_key": "secret",
                    }
                ],
                "info": {"model_calls": [], "environment": "hidden"},
                "config": "hidden",
            }
        )
    )
    (attempt / "knowledge_search.jsonl").write_text(
        '{"query":"blood culture","hits":[]}\n{"broken":'
    )
    result = s.diagnostics_trace(a["id"], 1)
    assert result["metadata"]["status"] == "incomplete"
    assert result["trajectory"]["messages"][0]["reasoning_content"] == "provider reasoning"
    assert len(result["searches"]) == 2 and "task_id" not in result
    assert "secret" not in json.dumps(result) and "private-error" not in json.dumps(result)
    assert not s.review_payload(a["id"])["reviewable"]


def test_sanitize_secrets_and_paths():
    value = sanitize(
        {
            "api_key": "x",
            "text": "Bearer abc /home/private/config API_KEY=secret https://internal/v1",
            "usage": {"output_tokens": 10},
        },
        ("https://internal/v1",),
    )
    assert all(s not in value["text"] for s in ("abc", "secret", "/home", "internal"))
    assert value["usage"]["output_tokens"] == 10


def test_custom_field_types_and_type_rejection():
    from amsagent.application.annotation_schema import validate_schema

    schema = {
        "id": "custom",
        "version": "1",
        "title": "Custom",
        "fields": [
            {
                "id": "kind",
                "type": "select",
                "label": "Kind",
                "options": [{"value": "yes", "label": "Yes"}],
            },
            {
                "id": "note",
                "type": "text",
                "label": "Note",
                "required": True,
                "visible_when": {"field": "kind", "equals": "yes"},
            },
            {"id": "details", "type": "textarea", "label": "Details"},
        ],
    }
    validate_schema(schema)
    assert clean_response(schema, {"kind": "yes"})[1] == "partial"
    assert clean_response(schema, {"kind": "yes", "note": "Present"})[1] == "complete"
    assert clean_response(schema, {"note": "hidden"}) == ({}, "untouched")
    for value in ([], True, {}, 2):
        with pytest.raises(ValueError):
            clean_response(schema, {"kind": value})
    schema["fields"][0]["help"] = {}
    with pytest.raises(ValueError):
        validate_schema(schema)


async def test_explicit_submission_and_editing_requires_resubmission(app):
    s, case, ep = app
    a = await complete(s, case, ep)
    r = s.annotation_get(a["id"], "M1", "reviewer")

    def save(response, submit=False):
        nonlocal r
        r = s.annotation_save(
            a["id"], "M1", "reviewer", response, r["schema_digest"], r["updated_at"], submit=submit
        )
        return r

    with pytest.raises(ValueError, match="required_fields"):
        save({"quality": "2"}, True)
    assert s.listing("annotations") == []
    answers = {"sufficiency": "full", "quality": "5"}
    assert save(answers)["status"] == "draft"
    assert r["submitted_at"] is None
    assert save(answers, True)["status"] == "submitted"
    submitted_at = r["submitted_at"]
    assert save(answers)["submitted_at"] == submitted_at
    assert r["status"] == "submitted"
    assert save({**answers, "comment": "Updated"})["status"] == "draft"
    assert r["submitted_at"] is None
    assert save(r["response"], True)["status"] == "submitted"
    stale = r["updated_at"]
    save({**answers, "quality": "2"})
    with pytest.raises(ValueError, match="required_fields"):
        save(r["response"], True)
    with pytest.raises(ValueError, match="changed_elsewhere"):
        s.annotation_save(
            a["id"], "M1", "reviewer", answers, r["schema_digest"], stale, submit=True
        )
    assert s.annotation_statuses(a["id"], "reviewer")["M1"] == "draft"


async def test_legacy_annotation_migration_is_lossless_and_idempotent(app):
    s, case, ep = app
    a = await complete(s, case, ep)
    r = s.annotation_get(a["id"], "M1", "reviewer")
    r = s.annotation_save(
        a["id"], "M1", "reviewer", {"quality": "5", "sufficiency": "full"}, r["schema_digest"]
    )
    r.pop("lifecycle_version")
    r.pop("submitted_at")
    r["status"] = "complete"
    with s.db() as db:
        s.put("annotations", r, db)
    assert s.annotation_statuses(a["id"], "reviewer")["M1"] == "draft"
    migrated = s.annotation_get(a["id"], "M1", "reviewer")
    assert migrated["legacy_status"] == "complete"
    assert migrated["submitted_at"] is None
    for key in r.keys() - {"status"}:
        assert migrated[key] == r[key]
    assert ApplicationService(s.root).annotation_get(a["id"], "M1", "reviewer") == migrated


async def test_submission_with_no_visible_required_fields(app):
    s, case, ep = app
    a = await complete(s, case, ep)
    config = configuration()
    config["schemas"][0]["fields"] = [{"id": "comment", "label": "Comment", "type": "textarea"}]
    s.update_settings({"annotation_configuration": config})
    record = s.annotation_get(a["id"], "M1", "reviewer")
    saved = s.annotation_save(a["id"], "M1", "reviewer", {}, record["schema_digest"], submit=True)
    assert saved["status"] == "submitted" and saved["submitted_at"]
    assert saved["response"] == {}
