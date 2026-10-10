"""Frozen application configuration adapted to accepted reasoning components."""

import json
import urllib.request
from dataclasses import asdict
from pathlib import Path

from ..preparation import PreparedRun
from ..runtime import ModelProfile, ModelTransport
from ..tasks import load_task_package


def endpoint_config(value):
    from ..runtime.litellm_backend import resolve_profile

    allowed = {"name", "enabled", "base_url", "api_key", "profile", "max_active_runs"}
    if set(value) - allowed:
        raise ValueError("Unknown endpoint fields")
    profile = ModelProfile(**value["profile"])
    if profile.provider != "openai":
        raise ValueError("Application currently supports OpenAI-compatible endpoints")
    from urllib.parse import urlsplit

    url = urlsplit(value["base_url"])
    if (
        url.scheme not in {"http", "https"}
        or not url.netloc
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("Invalid endpoint base URL")
    limit = value.get("max_active_runs", 1)
    if type(limit) is not int or limit < 1:
        raise ValueError("Endpoint capacity must be a positive integer")
    if not isinstance(value.get("api_key", ""), str):
        raise TypeError("API credential must be text")
    if type(value.get("enabled", True)) is not bool:
        raise ValueError("Enabled must be boolean")
    return {
        "name": value.get("name", profile.endpoint_label),
        "enabled": value.get("enabled", True),
        "base_url": value["base_url"].rstrip("/"),
        "api_key": value.get("api_key", ""),
        "profile": asdict(resolve_profile(profile)),
        "max_active_runs": limit,
    }


def probe(endpoint):
    """Bounded discovery and one-token non-clinical chat compatibility probe."""
    if not endpoint["enabled"]:
        raise ValueError("model_endpoint_unavailable")
    headers = {"Authorization": "Bearer " + (endpoint["api_key"] or "not-required")}
    try:
        request = urllib.request.Request(endpoint["base_url"] + "/models", headers=headers)
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.load(response)
        if endpoint["profile"]["model"] not in {r["id"] for r in payload["data"]}:
            raise ValueError("Model not advertised")
        body = json.dumps(
            {
                "model": endpoint["profile"]["model"],
                "messages": [{"role": "user", "content": "Reply OK."}],
                "max_tokens": 1,
            }
        ).encode()
        request = urllib.request.Request(
            endpoint["base_url"] + "/chat/completions",
            data=body,
            headers={**headers, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            reply = json.load(response)
        if not isinstance(reply["choices"][0]["message"], dict):
            raise TypeError("Incompatible chat response")
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        raise ValueError("model_endpoint_unavailable") from None
    return {"available": True, "model": endpoint["profile"]["model"]}


def components(config, *, inspect_only=False):
    """Build execution components, or identity-only objects for management reads.

    Inspection verifies the frozen knowledge snapshot but never loads an embedding
    model. Enqueue/worker execution always constructs and validates the real backend.
    """
    from ..engines.knowledge_policy import KnowledgePolicy
    from ..engines.llm import LLMReasoningEngine

    prepared = PreparedRun.load(Path(config["prepared_path"]))
    tasks = load_task_package()
    if config.get("task_digest", tasks.digest) != tasks.digest:
        raise ValueError("Task package changed")
    endpoint = config["endpoint"]
    profile = ModelProfile(**endpoint["profile"])
    transport = ModelTransport(
        api_base=endpoint["base_url"], api_key=endpoint["api_key"] or "not-required"
    )
    knowledge = None
    if config.get("knowledge"):
        from ..knowledge import HybridRetriever, KnowledgeSnapshot
        from ..knowledge.embeddings import FastEmbedBackend

        k = config["knowledge"]
        if not Path(k["path"]).is_dir():
            from .paths import DeploymentPathError

            raise DeploymentPathError(
                "Knowledge resource is unavailable; configure its location or an explicit legacy_resources mapping"
            )
        snapshot = KnowledgeSnapshot.load(Path(k["path"]))
        if snapshot.identity != k["build_id"]:
            raise ValueError("Knowledge snapshot changed")
        if inspect_only:
            from types import SimpleNamespace

            embedding = SimpleNamespace(identity=snapshot.manifest["embedding"])
        else:
            embedding = FastEmbedBackend(**k.get("embedding", {}))
        knowledge = HybridRetriever(snapshot, embedding)
    options = config.get("engine_options", {})
    if config["engine"] == "llm":
        options = dict(options)
        if "knowledge_policy" in options:
            policy = dict(options["knowledge_policy"])
            if "overrides" in policy:
                policy["overrides"] = tuple(tuple(pair) for pair in policy["overrides"])
            options["knowledge_policy"] = KnowledgePolicy(**policy)
        if inspect_only:
            from ..runtime.inspection import TaskIdentity

            backend = TaskIdentity(profile)
        else:
            from ..runtime import LiteLLMTaskBackend

            backend = LiteLLMTaskBackend(profile, transport)
        engine = LLMReasoningEngine(backend, knowledge=knowledge, **options)
    elif config["engine"] == "agentic":
        from ..engines.agentic import AgenticReasoningEngine
        from ..runtime.agent_contract import AgentRuntimeConfig

        if inspect_only:
            from ..runtime.inspection import AgentIdentity as Runner
        else:
            from ..runtime import MiniSweAgentRunner as Runner

        options = dict(options)
        if "sandbox" in options:
            from ..runtime.sandbox import SandboxConfig

            options["sandbox"] = SandboxConfig(**options["sandbox"])
        engine = AgenticReasoningEngine(
            Runner(profile, transport, config=AgentRuntimeConfig(**options)),
            knowledge=knowledge,
        )
    else:
        raise ValueError("Unknown reasoning engine")
    return prepared, engine, tasks
