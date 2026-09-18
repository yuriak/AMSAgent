import json
from dataclasses import replace

import pytest
from knowledge_fixtures import TinyEmbedding, knowledge, useful_judgments

from amsagent.engines.base import Usage
from amsagent.engines.llm import TaskRequest, TaskResponse
from amsagent.engines.relevance import classify, make_request, select_hits, validate_judgments
from amsagent.knowledge import HybridRetriever, build_knowledge
from amsagent.knowledge.eligibility import EligibilityConfig
from amsagent.knowledge.formatting import format_knowledge
from amsagent.runtime import MiniSweAgentRunner, ModelProfile
from amsagent.runtime.litellm_backend import messages_for


def test_heading_eligibility_and_complete_snapshot(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    raw = "# Document\n\n"
    for heading in [
        "References",
        " Bibliography ",
        "REFERENCE   LIST",
        "Notes",
        "Remarks",
        "Further Reading",
        "Rule 6",
    ]:
        raw += f"## {heading}\n\nalpha evidence. **References:** inline citation.\n\n"
        if heading == "References":
            raw += "### Child\n\nalpha nested bibliography.\n\n"
    (source / "doc.md").write_text(raw)
    backend = TinyEmbedding()
    snap = build_knowledge(source, tmp_path / "build", backend)
    assert (snap.root / "documents/doc.md").read_text() == raw
    assert len(snap.passages) == 8
    assert snap.manifest["indexed_passage_count"] == 4
    r = HybridRetriever(snap, backend)
    assert len(r.lexical["counts"]) == 4 and r.vectors.shape[0] == 4
    assert len(r.search("alpha", 6)) == 3
    assert len(r.candidates("alpha")) == 4
    assert all(EligibilityConfig().allows(h.passage) for h in r.candidates("alpha"))
    assert build_knowledge(source, tmp_path / "repeat", backend).identity == snap.identity
    full = build_knowledge(
        source, tmp_path / "full", backend, eligibility=EligibilityConfig(excluded_headings=())
    )
    assert full.identity != snap.identity
    assert [p.passage_id for p in full.passages] == [p.passage_id for p in snap.passages]
    assert len(HybridRetriever(full, backend).candidates("alpha")) == 6


def test_all_bibliography_valid_empty_index(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "doc.md").write_text("# References\n\nalpha citation.\n")
    backend = TinyEmbedding()
    snap = build_knowledge(source, tmp_path / "build", backend)
    assert snap.passages and snap.manifest["indexed_passage_count"] == 0
    assert HybridRetriever(snap, backend).search("alpha") == ()


@pytest.fixture
def candidates(tmp_path):
    _, r = knowledge(tmp_path)
    return [(q, r.candidates(q)) for q in ["alpha", "renal"]]


def test_filter_payload_dedup_and_isolation(candidates):
    request = make_request("Question", candidates)
    payload = json.loads(request.payload_json)
    assert payload["task_question"] == "Question"
    assert len(payload["queries"]) == 2
    assert len(payload["passages"]) < sum(len(hits) for _, hits in candidates)
    messages = messages_for(request)
    assert len(messages) == 2 and messages[1]["content"] == request.payload_json
    assert not any(
        word in request.payload_json
        for word in ["score", "rank", "context_markdown", "preliminary_assessment", "BM25"]
    )
    assert not hasattr(request, "context_markdown") and not hasattr(request, "task")


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate",
        "missing",
        "query",
        "passage",
        "wrong_pair",
        "string_bool",
        "integer_bool",
        "extra",
        "top_extra",
        "malformed",
    ],
)
def test_strict_pair_validation(candidates, mutation):
    exclusive = candidates[1][1][0].passage.passage_id
    # Make one passage exclusive to q1, so a known ID can still be invalid for q2.
    candidates = [(candidates[0][0], candidates[0][1]), (candidates[1][0], candidates[1][1][1:])]
    request = make_request("Question", candidates)
    data = useful_judgments(json.loads(request.payload_json))
    validate_judgments(request, json.dumps(data))
    items = data["judgments"]
    if mutation == "duplicate":
        items.append(items[0])
    elif mutation == "missing":
        items.pop()
    elif mutation == "query":
        items[0]["query_id"] = "q999"
    elif mutation == "passage":
        items[0]["passage_id"] = "CK-unknown"
    elif mutation == "wrong_pair":
        items.append({"query_id": "q2", "passage_id": exclusive, "useful": True})
    elif mutation == "string_bool":
        items[0]["useful"] = "true"
    elif mutation == "integer_bool":
        items[0]["useful"] = 1
    elif mutation == "extra":
        items[0]["rationale"] = "not allowed"
    elif mutation == "top_extra":
        data["score"] = 1
    with pytest.raises(ValueError):
        validate_judgments(request, "bad JSON" if mutation == "malformed" else json.dumps(data))


@pytest.mark.parametrize("recover", [True, False])
async def test_filter_frozen_retry(candidates, recover):
    request = make_request("Question", candidates)
    seen = []

    class Backend:
        async def complete(self, value):
            seen.append(value)
            text = (
                json.dumps(useful_judgments(json.loads(value.payload_json)))
                if recover and len(seen) == 2
                else "{}"
            )
            return TaskResponse(text, Usage(1, 2))

    trace, usage, calls = {}, [], []
    result = await classify(Backend(), request, trace, usage, calls)
    assert seen == [request, request] and seen[0] is seen[1]
    assert bool(result) == recover
    assert trace["status"] == ("completed" if recover else "filter_failed")
    assert len(usage) == 2


async def test_filter_all_rejected_is_success(candidates):
    request = make_request("Question", candidates)

    class Backend:
        async def complete(self, value):
            return TaskResponse(json.dumps(useful_judgments(json.loads(value.payload_json), False)))

    trace = {}
    result = await classify(Backend(), request, trace, [], [])
    assert trace["status"] == "no_relevant_passages" and len(trace["attempts"]) == 1
    assert select_hits(candidates, result)[0] == ()


def test_selection_preserves_raw_ranks_and_associations(candidates):
    request = make_request("Question", candidates)
    data = useful_judgments(json.loads(request.payload_json))
    rejected = candidates[0][1][0].passage.passage_id
    for j in data["judgments"]:
        if j["query_id"] == "q1" and j["passage_id"] == rejected:
            j["useful"] = False
    result = validate_judgments(request, json.dumps(data))
    hits, records = select_hits(candidates, result)
    assert len(hits) <= 8
    assert [h["rank"] for h in records[0]["results"]] == [2, 3, 4]
    assert all(len(r["results"]) <= 3 for r in records)
    for h in hits:
        if h.passage.passage_id == rejected:
            assert h.matched_queries == ("renal",) and h.query == "renal"


def test_single_final_heading(candidates, tasks):
    text = format_knowledge(candidates[0][1])
    body = messages_for(
        TaskRequest(tasks.tasks[0], "context", "instructions", retrieved_knowledge=text)
    )[1]["content"]
    assert body.count("Retrieved Clinical Knowledge") == 1
    assert all(h.passage.text in body for h in candidates[0][1])


def test_agent_identity_ignores_llm_structure(monkeypatch):
    import litellm

    monkeypatch.setattr(
        litellm,
        "supports_response_schema",
        lambda **kw: pytest.fail("Agent should not resolve LLM schema"),
    )
    p = ModelProfile("test", structured_output_mode="json_schema")
    original = MiniSweAgentRunner(p).identity
    for mode in ["prompt_only", "json_object", "auto"]:
        assert MiniSweAgentRunner(replace(p, structured_output_mode=mode)).identity == original
    assert MiniSweAgentRunner(replace(p, temperature=1)).identity != original


@pytest.mark.parametrize(
    "mode", ["invalid", "transient", "empty", "truncated", "reject", "recover", "permanent"]
)
async def test_end_to_end_filter_failure_boundaries(tmp_path, prepared, tasks, monkeypatch, mode):
    from amsagent.engines.base import BackendOutputError, BackendRequestError, BackendUnavailable
    from amsagent.engines.knowledge_policy import KnowledgePolicy
    from amsagent.engines.llm import LLMReasoningEngine, PreliminaryRequest
    from amsagent.engines.relevance import RelevanceRequest
    from amsagent.execution import RunExecutor

    _, retriever = knowledge(tmp_path)
    retrieval_calls = []
    original = retriever.candidates

    def search(query, candidate_k=6):
        retrieval_calls.append(query)
        return original(query, candidate_k)

    monkeypatch.setattr(retriever, "candidates", search)
    requests = []
    filters = []

    class Backend:
        identity = "filter-contract"

        async def complete(self, request):
            requests.append(request)
            if isinstance(request, PreliminaryRequest):
                return TaskResponse(
                    json.dumps(
                        {
                            "preliminary_assessment": "PATIENT_PRIVATE_SENTINEL",
                            "need_retrieval": True,
                            "queries": ["alpha"],
                        }
                    )
                )
            if isinstance(request, RelevanceRequest):
                filters.append(request)
                assert "PATIENT_PRIVATE_SENTINEL" not in request.payload_json
                if mode == "permanent":
                    raise BackendRequestError("authentication")
                if mode == "transient":
                    raise BackendUnavailable("private details")
                if mode == "truncated":
                    raise BackendOutputError(
                        "output_truncated",
                        {
                            "usage": {"input_tokens": 3, "output_tokens": 4},
                            "finish_reason": "length",
                        },
                    )
                if mode == "reject" or (mode == "recover" and len(filters) == 2):
                    return TaskResponse(
                        json.dumps(
                            useful_judgments(json.loads(request.payload_json), mode != "reject")
                        )
                    )
                return TaskResponse("" if mode == "empty" else "{}")
            assert request.retrieved_knowledge is None or mode == "recover"
            return TaskResponse("Final assessment.")

    engine = LLMReasoningEngine(
        Backend(),
        knowledge=retriever,
        knowledge_policy=KnowledgePolicy(default="never", overrides=(("F4", "adaptive"),)),
    )
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert len(retrieval_calls) == 1
    assert sum(isinstance(r, PreliminaryRequest) for r in requests) == 1
    trace = json.loads(
        (tmp_path / "runs" / run.id / "attempts/0001/task_traces/F4.json").read_text()
    )
    if mode == "permanent":
        assert result.failure_code == "backend_request:authentication" and len(filters) == 1
        return
    assert result.status == "completed"
    assert len(filters) == (1 if mode == "reject" else 2)
    assert filters[0] is filters[-1]
    f = trace["retrieval"]["filter"]
    assert f["status"] == (
        "no_relevant_passages"
        if mode == "reject"
        else "completed"
        if mode == "recover"
        else "filter_failed"
    )
    if mode != "recover":
        assert not trace["retrieval"]["results"]


async def test_runtime_filter_schema_and_incomplete_output(monkeypatch, candidates):
    import litellm

    from amsagent.engines.base import BackendOutputError
    from amsagent.runtime import LiteLLMTaskBackend

    request = make_request("Question", candidates)
    observed = []

    async def complete(**kwargs):
        observed.append(kwargs)
        return litellm.ModelResponse(
            choices=[
                {"message": {"role": "assistant", "content": None}, "finish_reason": "length"}
            ],
            usage={"prompt_tokens": 10, "completion_tokens": 20},
        )

    monkeypatch.setattr(litellm, "acompletion", complete)
    profile = ModelProfile(
        "test",
        temperature=1,
        top_p=0.95,
        max_tokens=32768,
        structured_output_mode="json_schema",
        extra_kwargs_json='{"extra_body":{"top_k":20,"min_p":0}}',
    )
    with pytest.raises(BackendOutputError):
        await LiteLLMTaskBackend(profile).complete(request)
    kw = observed[0]
    assert kw["response_format"]["json_schema"]["name"] == "relevance"
    assert kw["messages"] == messages_for(request)
    assert kw["temperature"] == 1 and kw["max_tokens"] == 32768
    assert kw["extra_body"] == {"top_k": 20, "min_p": 0}


def test_merge_total_eight_and_query_specific_rejection(candidates):
    base = candidates[0][1][0]
    groups = [
        (
            f"query {q}",
            tuple(
                replace(
                    base,
                    passage=replace(base.passage, passage_id=f"CK-{q}-{i}"),
                    query=f"query {q}",
                    rank=i + 1,
                )
                for i in range(6)
            ),
        )
        for q in range(3)
    ]
    request = make_request("Question", groups)
    result = validate_judgments(
        request, json.dumps(useful_judgments(json.loads(request.payload_json)))
    )
    hits, per_query = select_hits(groups, result)
    assert len(hits) == 8 and all(len(r["results"]) == 3 for r in per_query)
    assert all(int(h.passage.passage_id.rsplit("-", 1)[1]) < 3 for h in hits)
    assert select_hits(groups, result) == (hits, per_query)


def test_agent_search_hygiene_keeps_document_access(tmp_path):
    from amsagent.knowledge.agent_access import ClinicalKnowledgeSearch

    source = tmp_path / "source"
    source.mkdir()
    raw = "# Guide\n\n## Rule\n\nalpha evidence.\n\n## References\n\nalpha bibliography sentinel.\n"
    (source / "doc.md").write_text(raw)
    backend = TinyEmbedding()
    snapshot = build_knowledge(source, tmp_path / "build", backend)
    tool = ClinicalKnowledgeSearch(HybridRetriever(snapshot, backend), tmp_path / "search.jsonl")
    text = tool("alpha", 6)
    assert "bibliography sentinel" not in text
    assert (snapshot.root / "documents/doc.md").read_text() == raw
    assert len(json.loads((tmp_path / "search.jsonl").read_text())["results"]) <= 3
