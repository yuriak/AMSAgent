# ruff: noqa: F811
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_application import api, app, no_network  # noqa: F401

from amsagent.application.cli import run
from amsagent.application.operator_config import validate_engine_defaults
from amsagent.runtime import readiness

ROOT = Path(__file__).resolve().parents[1]


def template(name):
    return json.loads((ROOT / f"configs/{name}.example.json").read_text())


def test_cli_apply_and_future_bulk_both_engines(app, tmp_path, capsys):
    s, case, endpoint = app
    old = s.create_analysis(case, endpoint["id"])
    old_bytes = (s.root / "analyses" / old["id"] / "configuration.json").read_bytes()
    config = template("reasoning")
    config["analysis_defaults"]["engine_options"]["llm"]["concurrency"] = 8
    config["analysis_defaults"]["engine_options"]["agentic"]["tool_limit"] = 55
    path = tmp_path / "reasoning.json"
    path.write_text(json.dumps(config))
    assert (
        run(
            SimpleNamespace(app_command="settings-apply", root=s.root, deployment=None, config=path)
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["max_active_runs"] == 2
    for engine, field, expected in [("llm", "concurrency", 8), ("agentic", "tool_limit", 55)]:
        result = s.bulk_analysis([case], engine, endpoint["id"])
        assert result["submitted"] == 1
        a = s.verified_analysis(result["outcomes"][0]["analysis_id"])
        assert a["configuration"]["engine_options"][field] == expected
        s.cancel_analysis(a["id"])
    assert (s.root / "analyses" / old["id"] / "configuration.json").read_bytes() == old_bytes
    s.verified_analysis(old["id"])
    # Direct callers still use their explicit options, not browser defaults.
    direct = s.create_analysis(case, endpoint["id"], engine_options={"concurrency": 2})
    assert direct["configuration"]["engine_options"]["concurrency"] == 2


def test_endpoint_template_cli_import_redacts_and_preserves_other_presets(app, tmp_path, capsys):
    s, _, old = app
    config = template("endpoints")
    config.update(base_url=old["base_url"], api_key="test-secret")
    config["profile"]["model"] = "test-model"
    config["profile"]["extra_kwargs_json"] = '{"top_k":20}'
    path = tmp_path / "endpoint.json"
    path.write_text(json.dumps(config))
    args = SimpleNamespace(
        app_command="endpoint-put", root=s.root, deployment=None, config=path, id=None
    )
    run(args)
    result = capsys.readouterr().out
    assert "test-secret" not in result
    new = json.loads(result)
    assert s.check_endpoint(new["id"])["available"]
    run(args)
    capsys.readouterr()
    assert len(s.listing("endpoints")) == 2
    assert s.get("endpoints", old["id"]) == old
    assert s.get("endpoints", new["id"])["profile"]["extra_kwargs_json"] == '{"top_k":20}'


@pytest.mark.parametrize(
    "options",
    [
        {"llm": {"concurrency": 0}},
        {"llm": {"concurrency": True}},
        {"llm": {"unknown": 1}},
        {"llm": {"knowledge_policy": None}},
        {"llm": {"knowledge_policy": {"top_k_per_query": 4}}},
        {"agentic": {"sandbox": {"timeout": float("nan")}}},
        {"agentic": {"tool_limit": 1.5}},
        {"agentic": {"wall_time_seconds": -1}},
        {"agentic": {"knowledge_policy": {}}},
    ],
)
def test_bad_defaults_do_not_write(app, options):
    s, _, _ = app
    s.configure()
    before = (s.root / "application.json").read_bytes()
    with pytest.raises(ValueError, match="defaults"):
        s.update_settings({"analysis_defaults": {"engine_options": options}})
    assert (s.root / "application.json").read_bytes() == before


def test_complete_knowledge_template_and_partial_settings(app):
    s, _, _ = app
    validate_engine_defaults(template("reasoning.knowledge")["analysis_defaults"]["engine_options"])
    s.update_settings(template("reasoning"))
    previous = s.settings["analysis_defaults"]
    s.update_settings({"max_active_runs": 5})
    assert s.settings["analysis_defaults"] == previous
    s.update_settings({"analysis_defaults": {"knowledge": None}})
    assert s.settings["analysis_defaults"] == {"knowledge": None}


def test_seed_preserves_all_operator_files(tmp_path):
    spec = importlib.util.spec_from_file_location("installer", ROOT / "scripts/install_local.py")
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    installer.ROOT = tmp_path
    (tmp_path / "configs").mkdir()
    for name in ("annotation", "endpoints", "reasoning"):
        (tmp_path / f"configs/{name}.example.json").write_bytes(
            (ROOT / f"configs/{name}.example.json").read_bytes()
        )
    (tmp_path / "amsagent.example.toml").write_bytes((ROOT / "amsagent.example.toml").read_bytes())
    installer.seed()
    targets = [tmp_path / "amsagent.toml"] + [
        tmp_path / f"configs/{n}.json" for n in ("annotation", "endpoints", "reasoning")
    ]
    for p in targets:
        p.write_text("operator-edit")
    installer.seed()
    assert all(p.read_text() == "operator-edit" for p in targets)


@pytest.mark.parametrize("state", ["ready", "missing", "unusable", "timeout"])
def test_bubblewrap_notice(monkeypatch, capsys, state):
    monkeypatch.setattr(
        readiness.shutil, "which", lambda _: None if state == "missing" else "/bwrap"
    )

    def probe(args, **kwargs):
        assert kwargs["timeout"] == 5 and "--unshare-all" in args
        if state == "timeout":
            raise subprocess.TimeoutExpired(args, 5)
        return SimpleNamespace(returncode=0 if state == "ready" else 1)

    monkeypatch.setattr(readiness.subprocess, "run", probe)
    assert readiness.main() == 0
    output = capsys.readouterr().err
    assert bool(output) == (state != "ready")
    if output:
        assert "LLM Reasoning remain available" in output


def test_missing_file_cli_has_actionable_error(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "amsagent",
            "app",
            "--root",
            str(tmp_path / "app"),
            "settings-apply",
            "--config",
            str(tmp_path / "missing.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2 and "check its path" in result.stderr


@pytest.mark.parametrize(
    "command,content,expected",
    [
        ("settings-apply", "{", "Invalid --config JSON"),
        (
            "settings-apply",
            '{"analysis_defaults":{"engine_options":{"llm":{"typo":2}}}}',
            "Invalid application settings",
        ),
        ("endpoint-put", "[]", "one JSON object"),
        (
            "endpoint-put",
            '{"api_key":"do-not-print","profile":{}}',
            "Invalid endpoint configuration",
        ),
    ],
)
def test_import_errors_are_safe_and_actionable(tmp_path, capsys, command, content, expected):
    from amsagent.application.operator_config import OperatorConfigError

    path = tmp_path / "bad.json"
    path.write_text(content)
    args = SimpleNamespace(
        app_command=command, root=tmp_path / "app", deployment=None, config=path, id=None
    )
    with pytest.raises(OperatorConfigError, match=expected) as error:
        run(args)
    assert "do-not-print" not in str(error.value)
    assert "do-not-print" not in capsys.readouterr().out
