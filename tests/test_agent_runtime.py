import asyncio
import json
import shutil
from dataclasses import replace

import litellm
import pytest
from minisweagent.agents.default import DefaultAgent

from amsagent.engines.agentic import AgenticReasoningEngine, AgentRequest
from amsagent.execution import RunExecutor
from amsagent.runtime import AgentRuntimeConfig, MiniSweAgentRunner, ModelProfile, ModelTransport
from amsagent.runtime.mini import ClinicalAgent
from amsagent.runtime.sandbox import BubblewrapEnvironment, SandboxConfig


@pytest.fixture
def request_workspace(tmp_path, tasks):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    for name in ("INSTRUCTIONS.md", "TASKS.md", "DATA_DICTIONARY.md", "patient.csv"):
        (workspace / name).write_text("fixed input")
    (workspace / "scratch").mkdir()
    (workspace / "knowledge").mkdir()
    (workspace / "knowledge/reference.md").write_text("External reference")
    return AgentRequest(
        workspace,
        "DATA_DICTIONARY.md",
        ("patient.csv",),
        tasks,
        lambda query, top_k: "[CK-example] external reference",
        tmp_path / "runtime",
    )


@pytest.fixture
def sandbox(request_workspace):
    if not shutil.which("bwrap"):
        pytest.skip("Bubblewrap system executable required for integration check")
    return BubblewrapEnvironment(
        request_workspace, config=SandboxConfig(timeout=3, max_output_bytes=1000)
    )


def test_real_bwrap_python_isolation_and_write_boundaries(sandbox, monkeypatch):
    monkeypatch.setenv("TEST_HOST_SECRET", "hidden")
    code = """
import os, pathlib, socket
assert 'TEST_HOST_SECRET' not in os.environ
assert pathlib.Path.cwd() == pathlib.Path('/workspace')
for name in ['patient.csv', 'TASKS.md', 'knowledge/reference.md']:
    try: pathlib.Path(name).write_text('changed')
    except OSError: pass
    else: raise AssertionError('input writable')
pathlib.Path('scratch/result.txt').write_text('scratch')
pathlib.Path('ANALYSIS.md').write_text('report')
s=socket.socket(); s.settimeout(.2)
try: s.connect(('1.1.1.1', 80))
except OSError: pass
else: raise AssertionError('network available')
import pandas
print('sandbox-success')
"""
    result = sandbox.execute({"tool_name": "run_python", "code": code})
    assert result["returncode"] == 0, result
    assert "sandbox-success" in result["output"]
    assert (sandbox.workspace / "ANALYSIS.md").read_text() == "report"
    assert (sandbox.workspace / "patient.csv").read_text() == "fixed input"
    assert not (sandbox.workspace / "trajectory.json").exists()


def test_bwrap_bash_limits_output_timeout(sandbox):
    result = sandbox.execute({"tool_name": "run_bash", "command": "pwd; printf shell-ok"})
    assert result["returncode"] == 0 and "/workspace" in result["output"]
    large = sandbox.execute({"tool_name": "run_python", "code": "print('A'*1000000)"})
    assert large["extra"]["output_truncated"] and len(large["output"]) < 1200
    sandbox.config = SandboxConfig(timeout=0.1)
    timeout = sandbox.execute({"tool_name": "run_bash", "command": "sleep 10"})
    assert timeout["exception_info"] == "timeout"


def test_no_implicit_unsandboxed_fallback(monkeypatch, request_workspace):
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="Bubblewrap"):
        BubblewrapEnvironment(request_workspace)


def test_search_shared_callable_and_caps(request_workspace):
    seen = []
    request = replace(
        request_workspace, search_clinical_knowledge=lambda q, k: seen.append((q, k)) or "reference"
    )
    env = BubblewrapEnvironment(request)
    assert (
        env.execute({"tool_name": "search_clinical_knowledge", "query": "clinical", "top_k": 3})[
            "output"
        ]
        == "reference"
    )
    assert (
        env.execute({"tool_name": "search_clinical_knowledge", "query": "clinical", "top_k": 4})[
            "returncode"
        ]
        != 0
    )
    assert seen == [("clinical", 3)]


def model_response(actions, *, tokens=100):
    return litellm.ModelResponse(
        choices=[
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"call{i}",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                        for i, (name, args) in enumerate(actions)
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        usage={"prompt_tokens": tokens, "completion_tokens": 12},
    )


def fake_completion(monkeypatch, replies):
    seen = []

    def complete(**kwargs):
        seen.append(kwargs)
        return next(replies)

    monkeypatch.setattr(litellm, "completion", complete)
    monkeypatch.setattr(litellm.cost_calculator, "completion_cost", lambda *a, **kw: 0)
    return seen


async def test_real_upstream_loop_and_sandbox_complete_report(
    monkeypatch, prepared, tasks, tmp_path
):
    assert ClinicalAgent.run is DefaultAgent.run and ClinicalAgent.step is DefaultAgent.step
    report = "# Clinical Review Report\n\n" + "\n\n".join(
        f"## {t.id}. {t.question}\n\nAvailable patient evidence reviewed." for t in tasks.tasks
    )
    seen = fake_completion(
        monkeypatch,
        iter(
            [
                model_response(
                    [
                        ("run_bash", {"command": "cat INSTRUCTIONS.md >/dev/null; ls"}),
                        ("search_clinical_knowledge", {"query": "ampicillin", "top_k": 3}),
                    ]
                ),
                model_response(
                    [
                        (
                            "run_python",
                            {
                                "code": f"from pathlib import Path; Path('ANALYSIS.md').write_text({report!r})"
                            },
                        )
                    ]
                ),
                model_response([("submit", {})]),
            ]
        ),
    )
    runner = MiniSweAgentRunner(
        ModelProfile("test"), config=AgentRuntimeConfig(wall_time_seconds=20)
    )
    executor = RunExecutor(tmp_path / "runs")
    engine = AgenticReasoningEngine(runner)
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed", result
    assert result.output.backend_calls == 3 and result.output.usage.input_tokens == 300
    trajectory = json.loads(
        (tmp_path / "runs" / run.id / "attempts/0001/runtime/trajectory.json").read_text()
    )
    assert trajectory["info"]["exit_status"] == "Submitted"
    assert trajectory["info"]["tool_calls"] == 4
    assert len(seen[0]["tools"]) == 4
    assert "TASKS.md" in seen[0]["messages"][0]["content"]
    assert tasks.tasks[0].question not in seen[0]["messages"][0]["content"]


async def test_ordered_batch_stops_then_recovers(monkeypatch, request_workspace):
    seen = fake_completion(
        monkeypatch,
        iter(
            [
                model_response(
                    [
                        ("run_bash", {"command": "exit 2"}),
                        ("run_bash", {"command": "touch scratch/MUST_NOT_EXIST"}),
                    ]
                ),
                model_response(
                    [("run_python", {"code": "open('ANALYSIS.md','w').write('report')"})]
                ),
                model_response([("submit", {})]),
            ]
        ),
    )
    runner = MiniSweAgentRunner(ModelProfile("test"))
    result = await runner.run(request_workspace)
    assert result.backend_calls == 3
    assert not (request_workspace.workspace / "scratch/MUST_NOT_EXIST").exists()
    tools = [m for m in seen[1]["messages"] if m["role"] == "tool"]
    assert len(tools) == 2 and "not executed" in tools[1]["content"]


@pytest.mark.parametrize(
    "config,actions,code",
    [
        (AgentRuntimeConfig(step_limit=1), [("run_bash", {"command": "true"})], "agent_step_limit"),
        (
            AgentRuntimeConfig(tool_limit=1),
            [("run_bash", {"command": "true"}), ("run_bash", {"command": "true"})],
            "agent_tool_limit",
        ),
        (AgentRuntimeConfig(max_consecutive_format_errors=2), [], "agent_format_limit"),
        (
            AgentRuntimeConfig(context_soft_limit_tokens=50, context_finalization_steps=1),
            [("run_bash", {"command": "true"})],
            "agent_context_limit",
        ),
    ],
)
async def test_runtime_terminal_limits(monkeypatch, request_workspace, config, actions, code):
    from amsagent.engines.base import BackendRequestError

    fake_completion(monkeypatch, iter([model_response(actions) for _ in range(5)]))
    with pytest.raises(BackendRequestError, match=code):
        await MiniSweAgentRunner(ModelProfile("test"), config=config).run(request_workspace)
    assert (request_workspace.runtime_dir / "trajectory.json").exists()


async def test_credentials_not_serialized_on_provider_failure(monkeypatch, request_workspace):
    from amsagent.engines.base import BackendRequestError

    monkeypatch.setenv("TEST_MODEL_KEY", "SECRET_SENTINEL")

    def fail(**kwargs):
        raise litellm.AuthenticationError(
            message="SECRET_SENTINEL http://private.invalid", model="test", llm_provider="openai"
        )

    monkeypatch.setattr(litellm, "completion", fail)
    runner = MiniSweAgentRunner(
        ModelProfile("test"), ModelTransport("http://private.invalid", "TEST_MODEL_KEY")
    )
    with pytest.raises(BackendRequestError, match="authentication"):
        await runner.run(request_workspace)
    trace = (request_workspace.runtime_dir / "trajectory.json").read_text()
    assert "SECRET_SENTINEL" not in trace and "private.invalid" not in trace


async def test_cancellation_stops_inflight_tool(monkeypatch, request_workspace):
    fake_completion(
        monkeypatch,
        iter([model_response([("run_bash", {"command": "sleep 10; touch scratch/LATE"})])]),
    )
    job = asyncio.create_task(MiniSweAgentRunner(ModelProfile("test")).run(request_workspace))
    await asyncio.sleep(0.3)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert not (request_workspace.workspace / "scratch/LATE").exists()
    assert (request_workspace.runtime_dir / "trajectory.json").exists()


async def test_real_runner_shared_knowledge_and_readonly_snapshot(
    monkeypatch, prepared, tasks, tmp_path
):
    from knowledge_fixtures import knowledge

    from amsagent.preparation import file_inventory

    _, retriever = knowledge(tmp_path)
    before = file_inventory(retriever.snapshot.root)
    report = "\n\n".join(
        f"## {t.id}. {t.question}\n\nClinical evidence reviewed." for t in tasks.tasks
    )
    seen = fake_completion(
        monkeypatch,
        iter(
            [
                model_response(
                    [
                        ("run_bash", {"command": "find knowledge -type f -print"}),
                        ("search_clinical_knowledge", {"query": "ampicillin", "top_k": 3}),
                    ]
                ),
                model_response(
                    [("run_python", {"code": f"open('ANALYSIS.md','w').write({report!r})"})]
                ),
                model_response([("submit", {})]),
            ]
        ),
    )
    executor = RunExecutor(tmp_path / "runs")
    engine = AgenticReasoningEngine(MiniSweAgentRunner(ModelProfile("test")), knowledge=retriever)
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed", result
    assert before == file_inventory(retriever.snapshot.root)
    root = tmp_path / "runs" / run.id / "attempts/0001"
    record = json.loads((root / "knowledge_search.jsonl").read_text())
    assert record["status"] == "hits" and len(record["results"]) <= 3
    assert not (root / "workspace/knowledge/manifest.json").exists()
    observed = "\n".join(m.get("content") or "" for m in seen[1]["messages"] if m["role"] == "tool")
    assert "CK-" in observed and "fused_score" not in observed


async def test_format_recovery_and_billed_usage(monkeypatch, request_workspace):
    fake_completion(
        monkeypatch,
        iter(
            [
                model_response([]),
                model_response(
                    [("run_python", {"code": "open('ANALYSIS.md','w').write('report')"})]
                ),
                model_response([("submit", {})]),
            ]
        ),
    )
    result = await MiniSweAgentRunner(ModelProfile("test")).run(request_workspace)
    assert result.backend_calls == 3 and result.usage.input_tokens == 300
    trace = json.loads((request_workspace.runtime_dir / "trajectory.json").read_text())
    assert (
        sum(m.get("extra", {}).get("interrupt_type") == "FormatError" for m in trace["messages"])
        == 1
    )


async def test_wall_deadline_after_model_call(monkeypatch, request_workspace):
    import time

    from amsagent.engines.base import BackendRequestError

    def slow(**kwargs):
        assert kwargs["timeout"] <= 0.05
        time.sleep(0.06)
        return model_response([("run_bash", {"command": "touch scratch/LATE"})])

    monkeypatch.setattr(litellm, "completion", slow)
    monkeypatch.setattr(litellm.cost_calculator, "completion_cost", lambda *a, **kw: 0)
    with pytest.raises(BackendRequestError, match="agent_time_limit"):
        await MiniSweAgentRunner(
            ModelProfile("test"), config=AgentRuntimeConfig(wall_time_seconds=0.05)
        ).run(request_workspace)
    assert not (request_workspace.workspace / "scratch/LATE").exists()


def test_trajectory_retains_reasoning_without_raw_transport_fields():
    from amsagent.runtime.mini import safe_messages

    messages = [
        {
            "role": "assistant",
            "content": "answer",
            "reasoning_content": "working analysis",
            "private_endpoint": "http://private.invalid",
            "extra": {
                "response": {
                    "api_key": "SECRET_SENTINEL",
                    "usage": {"prompt_tokens": 2, "api_base": "http://private.invalid"},
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "answer",
                                "reasoning_content": "working analysis",
                                "credentials": "SECRET_SENTINEL",
                            }
                        }
                    ],
                }
            },
        }
    ]
    safe = json.dumps(safe_messages(messages))
    assert "SECRET_SENTINEL" not in safe and "private.invalid" not in safe
    assert "working analysis" in safe and '"prompt_tokens": 2' in safe


async def test_truncated_tool_response_does_not_execute(monkeypatch, request_workspace):
    response = model_response([("run_bash", {"command": "touch scratch/should-not-exist"})])
    response.choices[0].finish_reason = "length"
    seen = fake_completion(monkeypatch, iter([response]))
    from amsagent.engines.base import BackendOutputError

    with pytest.raises(BackendOutputError):
        await MiniSweAgentRunner(ModelProfile("test")).run(request_workspace)
    assert len(seen) == 1
    assert not (request_workspace.workspace / "scratch/should-not-exist").exists()
    trajectory = json.loads((request_workspace.runtime_dir / "trajectory.json").read_text())
    call = trajectory["info"]["model_calls"][0]
    assert call["error_code"] == "output_truncated"
    assert call["finish_reason"] == "length"
    assert call["output_tokens"] == 12
