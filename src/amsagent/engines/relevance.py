"""Fresh query-passage classification, owned by LLM orchestration."""

import asyncio
import json
import time
from dataclasses import asdict, dataclass
from importlib.resources import files

from pydantic import BaseModel, ConfigDict

from ..knowledge.retrieval import merge_hits, retrieve_candidates
from ..preparation import canonical_json
from .base import BackendOutputError, BackendRequestError, BackendUnavailable, Usage


class Judgment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query_id: str
    passage_id: str
    useful: bool


class RelevanceOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    judgments: list[Judgment]


@dataclass(frozen=True)
class RelevanceRequest:
    payload_json: str
    instructions: str


def relevance_instructions():
    return files("amsagent").joinpath("resources/llm/relevance.md").read_text()


def make_request(question, groups):
    passages = {}
    queries = []
    for index, (query, hits) in enumerate(groups, 1):
        queries.append(
            {
                "query_id": f"q{index}",
                "query": query,
                "candidate_passage_ids": [h.passage.passage_id for h in hits],
            }
        )
        for hit in hits:
            p = hit.passage
            passages[p.passage_id] = {
                "passage_id": p.passage_id,
                "document_title": p.document_title,
                "section": list(p.section_path),
                "text": p.text,
            }
    return RelevanceRequest(
        canonical_json(
            {"task_question": question, "queries": queries, "passages": list(passages.values())}
        ),
        relevance_instructions(),
    )


def validate_judgments(request, text):
    result = RelevanceOutput.model_validate_json(text)
    payload = json.loads(request.payload_json)
    expected = {(q["query_id"], p) for q in payload["queries"] for p in q["candidate_passage_ids"]}
    pairs = [(j.query_id, j.passage_id) for j in result.judgments]
    if len(pairs) != len(set(pairs)) or set(pairs) != expected:
        raise ValueError("Judgments must cover exactly the supplied pairs")
    return result


async def classify(backend, request, trace, usages, model_calls):
    """Two fresh calls with identical input; permanent configuration faults propagate."""
    trace.update(status="filter_failed", attempts=[])
    for _ in range(2):
        start = time.monotonic()
        event = {}
        trace["attempts"].append(event)
        try:
            response = await backend.complete(request)
            usages.append(response.usage)
            model_calls.append(response.telemetry)
            event["telemetry"] = response.telemetry
            event["usage"] = asdict(response.usage)
            event["raw_output"] = response.markdown
            result = validate_judgments(request, response.markdown)
            trace["judgments"] = [j.model_dump() for j in result.judgments]
            event["status"] = "valid"
            trace["status"] = (
                "completed" if any(j.useful for j in result.judgments) else "no_relevant_passages"
            )
            return result
        except BackendRequestError:
            event["status"] = "request_failure"
            raise
        except BackendOutputError as exc:
            usages.append(Usage(**exc.telemetry["usage"]))
            model_calls.append(exc.telemetry)
            event.update(
                status="incomplete_output",
                error_code=str(exc),
                telemetry=exc.telemetry,
                usage=exc.telemetry["usage"],
            )
        except BackendUnavailable:
            usages.append(Usage())
            event["status"] = "backend_failure"
        except ValueError:
            event["status"] = "invalid_output"
        finally:
            event["elapsed_seconds"] = time.monotonic() - start
    return None


def select_hits(groups, judgments, *, rrf_k=60, per_query=3, total=8):
    accepted = {(j.query_id, j.passage_id) for j in judgments.judgments if j.useful}
    filtered = []
    records = []
    for index, (query, hits) in enumerate(groups, 1):
        selected = tuple(h for h in hits if (f"q{index}", h.passage.passage_id) in accepted)[
            :per_query
        ]
        filtered.append((query, selected))
        records.append(
            {
                "query": query,
                "status": "hits" if selected else "zero_hits",
                "results": [asdict(h) for h in selected],
            }
        )
    return merge_hits(filtered, rrf_k=rrf_k, limit=total), records


async def retrieve_filtered(
    backend, retriever, question, queries, policy, trace, usages, model_calls
):
    groups, raw = await asyncio.to_thread(retrieve_candidates, retriever, queries)
    trace["raw_per_query"] = raw
    filtering = trace.setdefault("filter", {})
    request = make_request(question, groups)
    filtering["input"] = json.loads(request.payload_json)
    if not any(hits for _, hits in groups):
        filtering.update(
            status="no_candidates",
            attempts=[],
            accepted_count=0,
            rejected_count=0,
            final_passage_ids=[],
        )
        return (), []
    result = await classify(backend, request, filtering, usages, model_calls)
    filtering["accepted_count"] = sum(j.useful for j in result.judgments) if result else 0
    filtering["rejected_count"] = sum(not j.useful for j in result.judgments) if result else None
    if result is None:
        filtering["final_passage_ids"] = []
        return (), []
    hits, records = select_hits(
        groups,
        result,
        rrf_k=retriever.config.rrf_k,
        per_query=policy.top_k_per_query,
        total=policy.max_total_passages,
    )
    filtering["final_passage_ids"] = [h.passage.passage_id for h in hits]
    return hits, records
