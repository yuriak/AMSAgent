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
    assert (
        tasks.tasks[21].question
        == "Suggest a potential oral antibiotic follow-on option for this patient"
    )
    assert tasks.tasks[22].question == "Suggest a total duration of therapy"
    assert "using your own clinical knowledge" not in tasks.to_json().lower()
    assert "run_python" not in tasks.to_json()
    assert "scratch/" not in tasks.to_json()
    for name in ("llm", "agentic"):
        instructions = load_instructions(name)
        assert not re.search(r"\b(?:M[1-6]|E(?:10|[1-9])|F[1-8])\b", instructions)
        assert all(t.question not in instructions for t in tasks.tasks)
    assert tasks.digest == replace(tasks).digest
    assert tasks.version == "1.2.0"
    assert tasks.digest == "67daeb1d1ad27e90a42a24b2494ba99af2051fddf30e5b2edaf1a675ad4bcfaa"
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


async def test_model_facing_artifacts_do_not_expose_system_or_experiment_state(tmp_path):
    output = tmp_path / "demo"
    await run_demo(output)
    texts = [
        (output / "prepared/context.md").read_text(),
        (output / "prepared/workspace/DATA_DICTIONARY.md").read_text(),
        (output / "runs/agentic/attempts/0001/workspace/TASKS.md").read_text(),
        (output / "runs/agentic/attempts/0001/workspace/INSTRUCTIONS.md").read_text(),
        (output / "runs/llm/report.md").read_text(),
        (output / "runs/agentic/report.md").read_text(),
        load_instructions("llm"),
        load_instructions("agentic"),
    ]
    forbidden = (
        "preparedrun",
        "analysis run",
        "execution attempt",
        "llm reasoning engine",
        "agentic reasoning engine",
        "two engines",
        "canonical task package",
        "previous generated",
        "software-contract",
        "demonstration",
        "synthetic patient context",
        "clinical knowledge is not provided",
        "run id",
        "attempt id",
        "benchmark",
        "ablation",
    )
    for text in texts:
        lowered = text.lower()
        assert not any(term in lowered for term in forbidden)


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


def test_only_four_approved_considerations_moved(tasks):
    """Undo exactly the approved movements and recover the accepted prior digest."""
    restored = {task.id: task for task in tasks.tasks}
    for old, new, needle in [
        ("M6", "F3", "A positive culture"),
        ("M6", "F3", "Other positive microbiology"),
        ("E3", "F4", "**CRITICAL QUESTION:**"),
        ("E5", "F8", "Could a historical"),
    ]:
        lines = restored[new].considerations.splitlines()
        moved = [line for line in lines if needle in line]
        assert len(moved) == 1
        assert needle not in restored[old].considerations
        restored[new] = replace(
            restored[new], considerations="\n".join(line for line in lines if line not in moved)
        )
        restored[old] = replace(
            restored[old],
            considerations="\n".join(filter(None, [restored[old].considerations, moved[0]])),
        )
    baseline = replace(tasks, version="1.1.0", tasks=tuple(restored[t.id] for t in tasks.tasks))
    assert baseline.digest == "ee20ea43db968c9283e041a79c45eb7449452e36d7175f322dc8b1a5e56b14c5"
