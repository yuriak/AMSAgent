import json
from dataclasses import replace

import litellm
import pytest

from amsagent.engines.base import BackendRequestError, BackendUnavailable
from amsagent.engines.knowledge_policy import KnowledgePolicy
from amsagent.engines.llm import LLMReasoningEngine, PreliminaryRequest, TaskRequest
from amsagent.execution import RunExecutor
from amsagent.runtime import LiteLLMTaskBackend, MiniSweAgentRunner, ModelProfile, ModelTransport
from amsagent.runtime.litellm_backend import messages_for, normalize_error


def reply(text="answer"):
    return litellm.ModelResponse(
        choices=[{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        usage={"prompt_tokens": 41, "completion_tokens": 7},
    )


def test_profile_identity_and_transport(monkeypatch):
    p = ModelProfile(
        "test", extra_kwargs_json='{"extra_body":{"chat_template_kwargs":{"enable_thinking":true}}}'
    )
    assert p.identity != replace(p, temperature=0.1).identity
    assert p.identity != replace(p, endpoint_label="second").identity
    assert p.identity != replace(p, structured_output_mode="json_schema").identity
    monkeypatch.setenv("TEST_MODEL_KEY", "SECRET_SENTINEL")
    transport = ModelTransport("http://private.invalid/v1", "TEST_MODEL_KEY")
    assert transport.kwargs()["api_key"] == "SECRET_SENTINEL"
    for backend in [LiteLLMTaskBackend(p, transport), MiniSweAgentRunner(p, transport)]:
        assert "SECRET" not in backend.identity and "private.invalid" not in backend.identity
        assert backend.profile.safe_config() == p.safe_config()
    assert "SECRET" not in repr(transport) and "private.invalid" not in repr(transport)


@pytest.mark.parametrize(
    "extras",
    [
        {"api_key": "secret"},
        {"extra_body": {"api_base": "private"}},
        {"headers": {}},
        {"drop_params": True},
        {"model": "other"},
        {"extra_body": {"url": "http://private"}},
    ],
)
def test_no_hidden_transport_in_generation(extras):
    with pytest.raises(ValueError):
        ModelProfile("test", extra_kwargs_json=json.dumps(extras))


def test_message_order_full_context_and_isolation(tasks):
    task = tasks.tasks[0]
    context = "FULL_PATIENT_CONTEXT_SENTINEL" * 300
    initial = PreliminaryRequest(task, context, "ASSESS")
    final = TaskRequest(task, context, "SYNTHESIZE", "WORKING", "REFERENCE")
    first = messages_for(initial)
    last = messages_for(final)
    assert first[0] == {"role": "system", "content": "ASSESS"}
    assert first[1]["content"].count(context) == 1
    assert first[1]["content"].index(context) < first[1]["content"].index(task.question)
    parts = [
        "## Patient Context",
        "## Retrieved Clinical Knowledge",
        "## Current Clinical Question",
        "## Considerations",
        "## Preliminary Assessment",
        "## Final Synthesis",
    ]
    positions = [last[1]["content"].index(s) for s in parts]
    assert positions == sorted(positions)
    assert last[1]["content"].count(context) == 1
    plain = messages_for(TaskRequest(task, context, "FINAL"))[1]["content"]
    assert (
        "## Retrieved Clinical Knowledge" not in plain and "## Preliminary Assessment" not in plain
    )
    assert all(t.question not in plain for t in tasks.tasks[1:])


@pytest.mark.parametrize(
    "mode,expected",
    [("json_schema", "json_schema"), ("json_object", "json_object"), ("prompt_only", None)],
)
async def test_raw_preliminary_and_usage_mode(monkeypatch, tasks, mode, expected):
    seen = []

    async def complete(**kwargs):
        seen.append(kwargs)
        return reply("{invalid JSON intentionally}")

    monkeypatch.setattr(litellm, "acompletion", complete)
    backend = LiteLLMTaskBackend(ModelProfile("test", structured_output_mode=mode))
    result = await backend.complete(PreliminaryRequest(tasks.tasks[0], "record", "instructions"))
    assert result.markdown == "{invalid JSON intentionally}"
    assert result.usage.input_tokens == 41 and result.usage.output_tokens == 7
    assert seen[0].get("response_format", {}).get("type") == expected
    if mode == "json_schema":
        assert seen[0]["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    await backend.complete(TaskRequest(tasks.tasks[0], "record", "instructions"))
    assert "response_format" not in seen[1]
    assert seen[0]["num_retries"] == 0 and not seen[0]["drop_params"]


def test_auto_resolved_before_run(monkeypatch):
    monkeypatch.setattr(litellm, "supports_response_schema", lambda **kw: True)
    monkeypatch.setattr(litellm, "get_supported_openai_params", lambda **kw: ["response_format"])
    backend = LiteLLMTaskBackend(ModelProfile("test", structured_output_mode="auto"))
    assert backend.profile.structured_output_mode == "json_schema"
    identity = backend.identity
    monkeypatch.setattr(litellm, "supports_response_schema", lambda **kw: False)
    assert backend.identity == identity
    assert (
        LiteLLMTaskBackend(
            ModelProfile("test", structured_output_mode="auto")
        ).profile.structured_output_mode
        == "json_object"
    )
    monkeypatch.setattr(litellm, "get_supported_openai_params", lambda **kw: [])
    assert (
        LiteLLMTaskBackend(
            ModelProfile("test", structured_output_mode="auto")
        ).profile.structured_output_mode
        == "prompt_only"
    )


@pytest.mark.parametrize(
    "kind,expected",
    [
        (litellm.AuthenticationError, BackendRequestError),
        (litellm.ContextWindowExceededError, BackendRequestError),
        (litellm.BadRequestError, BackendRequestError),
        (litellm.NotFoundError, BackendRequestError),
        (litellm.UnsupportedParamsError, BackendRequestError),
        (litellm.Timeout, BackendUnavailable),
        (litellm.RateLimitError, BackendUnavailable),
        (litellm.APIConnectionError, BackendUnavailable),
    ],
)
def test_error_normalization(kind, expected):
    error = kind(
        message="SECRET_SENTINEL http://private.invalid", model="test", llm_provider="openai"
    )
    normalized = normalize_error(error)
    assert isinstance(normalized, expected)
    assert "SECRET" not in str(normalized) and "private.invalid" not in str(normalized)


async def test_permanent_preliminary_fault_no_retry_or_fallback(
    monkeypatch, tasks, prepared, tmp_path
):
    calls = []

    async def fail(**kwargs):
        calls.append(kwargs)
        raise litellm.ContextWindowExceededError(
            message="SECRET", model="test", llm_provider="openai"
        )

    monkeypatch.setattr(litellm, "acompletion", fail)
    engine = LLMReasoningEngine(
        LiteLLMTaskBackend(ModelProfile("test")),
        concurrency=1,
        knowledge_policy=KnowledgePolicy(default="adaptive", overrides=()),
    )
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert not result.retryable and result.failure_code == "backend_request:context_window"
    # A scheduling race may start other tasks, but no task is retried or synthesized.
    questions = [x["messages"][1]["content"] for x in calls]
    assert len(questions) == len(set(questions))
    assert all("## Final Synthesis" not in q for q in questions)
    assert "SECRET" not in (tmp_path / "runs" / run.id / "attempts/0001/attempt.json").read_text()


async def test_real_backend_staged_knowledge_wiring(monkeypatch, prepared, tasks, tmp_path):
    from knowledge_fixtures import knowledge, useful_judgments

    _, retriever = knowledge(tmp_path)
    calls = []

    async def complete(**kwargs):
        calls.append(kwargs)
        if kwargs["messages"][1]["content"].startswith('{"passages"'):
            return reply(json.dumps(useful_judgments(json.loads(kwargs["messages"][1]["content"]))))
        if "## Final Synthesis" not in kwargs["messages"][1]["content"]:
            return reply(
                json.dumps(
                    {
                        "preliminary_assessment": "Patient record reviewed.",
                        "need_retrieval": True,
                        "queries": ["ampicillin"],
                    }
                )
            )
        return reply("Patient findings reviewed with the supplied clinical references.")

    monkeypatch.setattr(litellm, "acompletion", complete)
    backend = LiteLLMTaskBackend(ModelProfile("test", structured_output_mode="json_schema"))
    engine = LLMReasoningEngine(backend, knowledge=retriever)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed" and result.validation.valid
    assert result.output.backend_calls == 62
    assert (
        sum("## Retrieved Clinical Knowledge" in c["messages"][1]["content"] for c in calls) == 19
    )
    traces = tmp_path / "runs" / run.id / "attempts/0001/task_traces"
    trace = json.loads((traces / "F3.json").read_text())
    assert trace["retrieval"]["status"] == "hits"
    assert len(trace["retrieval"]["results"]) <= 3
    assert trace["model_calls"][0]["elapsed_seconds"] >= 0


@pytest.mark.parametrize(
    "content,finish,code",
    [
        (None, "stop", "missing_assistant_content"),
        ("   ", "stop", "missing_assistant_content"),
        ("partial answer", "length", "output_truncated"),
        (None, "length", "output_truncated"),
    ],
)
async def test_incomplete_response_keeps_diagnostics_and_retries(
    monkeypatch, prepared, tasks, tmp_path, content, finish, code
):
    from collections import Counter

    counts = Counter()

    async def complete(**kwargs):
        key = kwargs["messages"][1]["content"]
        counts[key] += 1
        response = reply("complete answer" if counts[key] > 1 else content)
        if counts[key] == 1:
            response.choices[0].finish_reason = finish
            response.choices[0].message.reasoning_content = "private reasoning"
        return response

    monkeypatch.setattr(litellm, "acompletion", complete)
    engine = LLMReasoningEngine(LiteLLMTaskBackend(ModelProfile("test")), task_attempts=2)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed"
    assert set(counts.values()) == {2}
    assert result.output.backend_calls == 48
    assert result.output.usage.output_tokens == 48 * 7
    trace = json.loads(
        (tmp_path / "runs" / run.id / "attempts/0001/task_traces/F8.json").read_text()
    )
    assert trace["model_calls"][0]["error_code"] == code
    assert trace["model_calls"][0]["finish_reason"] == finish
    assert trace["model_calls"][0]["reasoning_content"] == "private reasoning"
    assert trace["final_answer"] == "complete answer"
    assert "private reasoning" not in result.output.report.markdown
    assert "partial answer" not in result.output.report.markdown


async def test_truncation_exhaustion_fails_without_report(monkeypatch, prepared, tasks, tmp_path):
    async def complete(**kwargs):
        response = reply("truncated")
        response.choices[0].finish_reason = "length"
        return response

    monkeypatch.setattr(litellm, "acompletion", complete)
    engine = LLMReasoningEngine(LiteLLMTaskBackend(ModelProfile("test")), task_attempts=2)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "failed" and result.retryable
    assert result.failure_code == "backend_output:output_truncated"
    assert not (tmp_path / "runs" / run.id / "report.md").exists()
    traces = list((tmp_path / "runs" / run.id / "attempts/0001/task_traces").glob("*.json"))
    assert any(len(json.loads(p.read_text())["model_calls"]) == 2 for p in traces)


async def test_incomplete_preliminary_retries_with_telemetry(
    monkeypatch, prepared, tasks, tmp_path
):
    from collections import Counter

    counts = Counter()

    async def complete(**kwargs):
        key = kwargs["messages"][1]["content"]
        counts[key] += 1
        if "## Final Synthesis" in key:
            return reply("Final answer")
        if counts[key] == 1:
            response = reply(None)
            response.choices[0].finish_reason = "length"
            return response
        return reply(
            json.dumps(
                {
                    "preliminary_assessment": "Record reviewed",
                    "need_retrieval": False,
                    "queries": [],
                }
            )
        )

    monkeypatch.setattr(litellm, "acompletion", complete)
    engine = LLMReasoningEngine(
        LiteLLMTaskBackend(ModelProfile("test")),
        knowledge_policy=KnowledgePolicy(default="adaptive", overrides=()),
    )
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed"
    trace = json.loads(
        (tmp_path / "runs" / run.id / "attempts/0001/task_traces/F8.json").read_text()
    )
    assert [x["status"] for x in trace["preliminary_attempts"]] == ["incomplete_output", "valid"]
    assert len(trace["model_calls"]) == 3
