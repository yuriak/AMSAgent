import ast
import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from importlib.resources import files
from pathlib import Path

import pytest

from amsagent.demo import run_demo
from amsagent.tasks import CANONICAL_IDS, load_instructions


def test_canonical_tasks_are_shared_and_resources_do_not_redefine_them(tasks):
    assert len(tasks.tasks) == 24
    assert tuple(t.id for t in tasks.tasks) == CANONICAL_IDS
    assert tasks.tasks[17].id == "F2"
    assert "clinical syndrome" in tasks.tasks[17].question
    assert tasks.tasks[18].id == "F3"
    assert tasks.tasks[21].question.startswith("Using your own clinical knowledge")
    assert "run_python" not in tasks.to_json()
    assert "scratch/" not in tasks.to_json()
    for name in ("llm", "agentic"):
        instructions = load_instructions(name)
        assert not re.search(r"\b(?:M[1-6]|E(?:10|[1-9])|F[1-8])\b", instructions)
        assert all(t.question not in instructions for t in tasks.tasks)
    assert tasks.digest == replace(tasks).digest
    # Approved normalized clinical text baseline; revise deliberately with its version.
    assert tasks.digest == "aa86d1fb6f3c1f212136d1f605ad856cb271f2d43a777b181b5e880d437ea242"
    with pytest.raises(ValueError):
        replace(tasks, tasks=tasks.tasks[:-1])


async def test_demo_prepares_once_and_produces_two_runs(tmp_path):
    output = tmp_path / "demo"
    result = await run_demo(output)
    assert len(result["runs"]) == 2
    assert all(r["status"] == "completed" and r["covered_tasks"] == 24 for r in result["runs"])
    manifests = [
        json.loads((output / "runs" / r["run_id"] / "run.json").read_text()) for r in result["runs"]
    ]
    assert {m["prepared_id"] for m in manifests} == {result["prepared_id"]}
    with pytest.raises(FileExistsError):
        await run_demo(output)


@pytest.mark.parametrize("engine", ["llm", "agentic", "both"])
def test_installed_cli_outside_repository_without_credentials(tmp_path, engine):
    env = {
        key: value
        for key, value in os.environ.items()
        if not any(
            marker in key.upper()
            for marker in (
                "API_KEY",
                "AZURE",
                "OPENAI",
                "GOOGLE",
                "PYTHONPATH",
                "PYTHONHOME",
            )
        )
    }
    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "amsagent",
            "demo",
            "--engine",
            engine,
            "--output",
            str(tmp_path / "result"),
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert all(r["status"] == "completed" for r in json.loads(completed.stdout)["runs"])


def test_core_does_not_import_adapters_engines_or_parent_modules():
    package_root = Path(str(files("amsagent")))
    for file in package_root.rglob("*.py"):
        tree = ast.parse(file.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imports = [node.module or ""]
            else:
                continue
            assert not any(name == "src" or name.startswith("src.") for name in imports)
            if file.name in {"preparation.py", "reports.py", "tasks.py"}:
                assert not any("adapters" in name or "engines" in name for name in imports)
        assert "sys.path" not in file.read_text()
        assert "/home/" not in file.read_text()
        assert "../data" not in file.read_text()
