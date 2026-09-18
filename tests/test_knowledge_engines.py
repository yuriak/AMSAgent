import json
import stat
from dataclasses import replace

import pytest
from knowledge_fixtures import knowledge, useful_judgments

from amsagent.engines.agentic import AgenticReasoningEngine
from amsagent.engines.base import BackendUnavailable, Usage
from amsagent.engines.knowledge_policy import KnowledgePolicy
from amsagent.engines.llm import LLMReasoningEngine, PreliminaryRequest, TaskResponse
from amsagent.engines.relevance import RelevanceRequest
from amsagent.execution import RunExecutor
from amsagent.preparation import file_inventory
from amsagent.testing.backends import DeterministicAgentRunner


class Backend:
    identity = "recorded-model-fixture"

    def __init__(self, output=None, fail_final=False):
        self.requests = []
        self.fail_final = fail_final
        self.failed = set()
        self.output = (
            output
            if output is not None
            else {
                "preliminary_assessment": "Patient evidence requires interpretation.",
                "need_retrieval": True,
                "queries": ["alpha", "ampicillin", "renal", "ignored fourth query"],
            }
        )

    async def complete(self, request):
        self.requests.append(request)
        if isinstance(request, RelevanceRequest):
            return TaskResponse(
                json.dumps(useful_judgments(json.loads(request.payload_json))), Usage(1, 1)
            )
        if isinstance(request, PreliminaryRequest):
            return TaskResponse(
                self.output if isinstance(self.output, str) else json.dumps(self.output),
                Usage(2, 3),
            )
        if self.fail_final and request.task.id not in self.failed:
            self.failed.add(request.task.id)
            raise BackendUnavailable("private backend error detail")
        return TaskResponse("The available patient record supports this assessment.", Usage(4, 5))


async def run_engine(tmp_path, prepared, tasks, backend, retriever, policy=None, task_attempts=1):
    engine = LLMReasoningEngine(
        backend, knowledge=retriever, knowledge_policy=policy, task_attempts=task_attempts
    )
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed" and result.validation.valid
    traces = tmp_path / "runs" / run.id / "attempts/0001/task_traces"
    return result, {path.stem: json.loads(path.read_text()) for path in traces.glob("*.json")}


async def test_staged_llm_routing_full_context_independent_final(prepared, tasks, tmp_path):
    _, retriever = knowledge(tmp_path)
    before = file_inventory(prepared.root)
    backend = Backend()
    result, traces = await run_engine(tmp_path, prepared, tasks, backend, retriever)
    prelim = [r for r in backend.requests if isinstance(r, PreliminaryRequest)]
    final = [
        r for r in backend.requests if not isinstance(r, (PreliminaryRequest, RelevanceRequest))
    ]
    assert len(prelim) == 19 and len(final) == 24
    assert {r.task.id for r in prelim}.isdisjoint({"M1", "M2", "M4", "E1", "E2"})
    assert all(
        r.context_markdown == prepared.context.read(prepared.root)
        for r in backend.requests
        if not isinstance(r, RelevanceRequest)
    )
    assert result.output.backend_calls == 62 and result.output.internal_retries == 0
    assert result.output.usage.input_tokens == 19 * 2 + 24 * 4 + 19
    assert result.output.usage.output_tokens == 19 * 3 + 24 * 5 + 19
    for request in final:
        if request.task.id == "M1":
            assert request.preliminary_assessment is None and request.retrieved_knowledge is None
        else:
            if traces[request.task.id]["policy"] == "adaptive":
                assert request.preliminary_assessment == backend.output["preliminary_assessment"]
                assert "CK-" in request.retrieved_knowledge
                record = traces[request.task.id]["retrieval"]
                assert len(record["queries"]) == 3
                assert all(len(q["results"]) <= 3 for q in record["per_query"])
                assert len(record["results"]) <= 8
                assert "ignored fourth query" not in request.retrieved_knowledge
        assert not hasattr(request, "messages")
        visible = request.instructions + (request.retrieved_knowledge or "")
        for term in [
            "BM25",
            "RRF",
            "fastembed",
            "build_id",
            "retry",
            "PreparedRun",
            retriever.identity,
        ]:
            assert term not in visible
    assert file_inventory(prepared.root) == before


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("false", "not_requested"),
        ("empty", "no_queries"),
        ("invalid", "preliminary_failed"),
        ("zero", "zero_hits"),
        ("failure", "failure"),
        ("extra_field", "preliminary_failed"),
    ],
)
async def test_preliminary_and_search_fallbacks(prepared, tasks, tmp_path, mode, expected):
    _, retriever = knowledge(tmp_path)
    payload = {
        "preliminary_assessment": "Working clinical assessment.",
        "need_retrieval": True,
        "queries": ["alpha"],
    }
    if mode == "false":
        payload["need_retrieval"] = False
    if mode == "empty":
        payload["queries"] = ["", "  "]
    if mode == "invalid":
        payload = "not structured output"
    if mode == "extra_field":
        payload["unapproved_field"] = "no"
    if mode == "zero":
        payload["queries"] = ["unrelated"]
    calls = []
    original = retriever.candidates

    def search(query, candidate_k=6):
        calls.append(query)
        if mode == "failure":
            raise RuntimeError("DO_NOT_EXPOSE_ENGINEERING_ERROR")
        return original(query, candidate_k)

    retriever.candidates = search
    backend = Backend(payload)
    policy = KnowledgePolicy(default="never", overrides=(("F4", "adaptive"),))
    _, traces = await run_engine(tmp_path, prepared, tasks, backend, retriever, policy)
    record = traces["F4"]
    assert record["retrieval"]["status"] == expected
    final = next(
        r
        for r in backend.requests
        if not isinstance(r, (PreliminaryRequest, RelevanceRequest)) and r.task.id == "F4"
    )
    assert final.retrieved_knowledge is None
    assert "DO_NOT_EXPOSE" not in str(final)
    if mode in {"invalid", "extra_field"}:
        assert final.preliminary_assessment is None
        assert len(record["preliminary_attempts"]) == 3
    else:
        assert final.preliminary_assessment == "Working clinical assessment."
    if mode in {"false", "empty", "invalid", "extra_field"}:
        assert not calls


async def test_retry_final_reuses_frozen_inputs_and_no_search_repeat(prepared, tasks, tmp_path):
    _, retriever = knowledge(tmp_path)
    backend = Backend(fail_final=True)
    policy = KnowledgePolicy(default="never", overrides=(("F4", "adaptive"),), max_queries=1)
    calls = []
    original = retriever.candidates

    def search(query, candidate_k=6):
        calls.append(query)
        return original(query, candidate_k)

    retriever.candidates = search
    result, traces = await run_engine(
        tmp_path, prepared, tasks, backend, retriever, policy, task_attempts=2
    )
    assert len(calls) == 1
    final = [
        r
        for r in backend.requests
        if not isinstance(r, (PreliminaryRequest, RelevanceRequest)) and r.task.id == "F4"
    ]
    assert len(final) == 2 and final[0] is final[1]
    assert traces["F4"]["final_attempts"] == 2
    assert result.output.backend_calls == 50 and result.output.internal_retries == 24


async def test_preliminary_recovers_on_second_attempt(prepared, tasks, tmp_path):
    _, retriever = knowledge(tmp_path)

    class Recovering(Backend):
        async def complete(self, request):
            if isinstance(request, PreliminaryRequest) and not self.requests:
                self.requests.append(request)
                return TaskResponse("bad JSON")
            return await super().complete(request)

    backend = Recovering()
    policy = KnowledgePolicy(default="never", overrides=(("M1", "adaptive"),))
    _, traces = await run_engine(tmp_path, prepared, tasks, backend, retriever, policy)
    assert [p["status"] for p in traces["M1"]["preliminary_attempts"]] == [
        "invalid_output",
        "valid",
    ]


@pytest.mark.parametrize("use_search", [False, True])
async def test_agent_reads_complete_frozen_docs_and_optional_shared_search(
    prepared, tasks, tmp_path, use_search
):
    source, retriever = knowledge(tmp_path)
    frozen = {p.name: p.read_bytes() for p in (retriever.snapshot.root / "documents").glob("*.md")}
    (source / "alpha.md").write_text("LIVE_SOURCE_CHANGED")
    before = file_inventory(prepared.root)

    class Inspect(DeterministicAgentRunner):
        async def run(self, request):
            folder = request.workspace / "knowledge"
            assert {p.name: p.read_bytes() for p in folder.glob("*.md")} == frozen
            assert all(
                not p.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
                for p in folder.rglob("*")
            )
            assert not (folder / "manifest.json").exists() and not (folder / "index").exists()
            instructions = (request.workspace / "INSTRUCTIONS.md").read_text()
            assert "cite" in instructions and "patient-specific facts" in instructions
            if use_search:
                assert request.search_clinical_knowledge("alpha", 999) == format_expected(retriever)
            return await super().run(request)

    engine = AgenticReasoningEngine(Inspect(), knowledge=retriever)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed" and len(result.validation.covered_tasks) == 24
    log = tmp_path / "runs" / run.id / "attempts/0001/knowledge_search.jsonl"
    if use_search:
        record = json.loads(log.read_text())
        assert record["status"] == "hits" and len(record["results"]) == 3
    else:
        assert not log.exists()
    assert file_inventory(prepared.root) == before


def format_expected(retriever):
    from amsagent.knowledge.formatting import format_knowledge

    return format_knowledge(retriever.search("alpha"))


async def test_agent_knowledge_tampering_is_detected(prepared, tasks, tmp_path):
    _, retriever = knowledge(tmp_path)

    class Tamper(DeterministicAgentRunner):
        async def run(self, request):
            path = request.workspace / "knowledge/alpha.md"
            path.chmod(0o644)
            path.write_text("changed")
            return await super().run(request)

    engine = AgenticReasoningEngine(Tamper(), knowledge=retriever)
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.failure_code == "input_integrity"


def test_knowledge_policy_changes_identity_not_patient_input(tmp_path):
    _, retriever = knowledge(tmp_path)
    a = LLMReasoningEngine(Backend(), knowledge=retriever)
    b = LLMReasoningEngine(
        Backend(), knowledge=retriever, knowledge_policy=replace(KnowledgePolicy(), max_queries=1)
    )
    assert a.identity != b.identity
    with pytest.raises(ValueError):
        KnowledgePolicy(top_k_per_query=4)


async def test_preliminary_backend_failure_falls_back_and_final_failure_still_fails(
    prepared, tasks, tmp_path
):
    _, retriever = knowledge(tmp_path)

    class Unavailable(Backend):
        async def complete(self, request):
            if isinstance(request, PreliminaryRequest):
                self.requests.append(request)
                raise BackendUnavailable("internal transport detail")
            return await super().complete(request)

    policy = KnowledgePolicy(
        default="never", overrides=(("F4", "adaptive"),), preliminary_retries=1
    )
    backend = Unavailable()
    _, traces = await run_engine(tmp_path, prepared, tasks, backend, retriever, policy)
    assert traces["F4"]["retrieval"]["status"] == "preliminary_failed"
    assert len(traces["F4"]["preliminary_attempts"]) == 2
    assert all(a["status"] == "backend_failure" for a in traces["F4"]["preliminary_attempts"])
    final = next(
        r
        for r in backend.requests
        if not isinstance(r, (PreliminaryRequest, RelevanceRequest)) and r.task.id == "F4"
    )
    assert final.preliminary_assessment is None and final.retrieved_knowledge is None

    class FinalFailure(Backend):
        async def complete(self, request):
            if not isinstance(request, PreliminaryRequest):
                raise BackendUnavailable("internal transport detail")
            return await super().complete(request)

    engine = LLMReasoningEngine(FinalFailure(), knowledge=retriever, knowledge_policy=policy)
    executor = RunExecutor(tmp_path / "failed-runs")
    run = executor.create_run(prepared, engine, tasks)
    attempt = await executor.execute(run, prepared, engine, tasks)
    assert attempt.failure_code == "backend_unavailable" and attempt.retryable


def test_agent_tool_failure_is_neutral_and_logged(tmp_path):
    from amsagent.knowledge.agent_access import ClinicalKnowledgeSearch

    _, retriever = knowledge(tmp_path)

    def fail(*args, **kwargs):
        raise RuntimeError("internal transport detail")

    retriever.search = fail
    tool = ClinicalKnowledgeSearch(retriever, tmp_path / "search.jsonl")
    response = tool("alpha", 3)
    assert "internal" not in response and "failure" not in response
    assert json.loads((tmp_path / "search.jsonl").read_text())["status"] == "failure"
