# Real model runtime

See the [operator configuration guide](configuration.md) for editable templates,
apply commands, precedence and startup troubleshooting.

The real LLM task backend uses LiteLLM. The Agent runner uses mini-SWE-agent
2.4.6's `DefaultAgent.run` loop and LiteLLM model integration, with narrow clinical
tool, sandbox and runtime hooks. No local reasoning model/server or reasoning
prompt tokenizer is required. Clinical Knowledge embedding remains a separate
optional dependency; both paths reuse the existing `HybridRetriever`.

## Environment

```bash
uv sync --locked --extra knowledge
```

Agent tool execution requires Linux and a working `bwrap` system executable with
namespace support. Its absence is an error; there is no unrestricted subprocess
fallback. The Python installation/venv used to launch AMSAgent is mounted read-only
at neutral sandbox paths. Python, pandas and installed dependencies are available;
the host checkout, host home, credentials and knowledge index are not mounted.
Only the report and scratch directory are writable in the case workspace. Private
per-attempt temporary/home storage is available as `/tmp` and `/agent-home`.

mini-SWE-agent initializes its own configuration directory when first imported.
Use an empty deployment-owned configuration directory when global `.env` loading
is undesirable, or when the default user configuration directory is not writable:

```bash
export MSWEA_GLOBAL_CONFIG_DIR=/path/to/deployment/mini-config
export MSWEA_SILENT_STARTUP=1
```

The LLM backend can be imported without initializing mini-SWE-agent. Public tests
isolate upstream configuration automatically. No deployment/model endpoint is
bundled. Model server startup and tunneling are managed outside AMSAgent.

## Shared model profile

```python
import os
from amsagent.runtime import ModelProfile, ModelTransport

profile = ModelProfile(
    model="your-served-model", provider="openai", endpoint_label="research-local",
    timeout=600, max_tokens=16384,
    structured_output_mode="json_schema",
    # Optional model-specific generation fields, serialized as immutable JSON:
    extra_kwargs_json='{"extra_body":{"chat_template_kwargs":{"enable_thinking":true}}}',
)
transport = ModelTransport(
    api_base=os.environ["AMS_MODEL_BASE_URL"], api_key_env="AMS_MODEL_API_KEY",
)
```

`provider` is the explicit LiteLLM provider identifier. Configure the served model
name for that provider; do not put the transport URL in the model name. An API key
is resolved from the named environment variable for each call. Omitting the key
source leaves credential resolution to LiteLLM/provider configuration.

Both adapters consume the same generation semantics. Optional `temperature`,
`top_p` and `seed` are omitted unless supplied. Model/provider, endpoint label,
timeout, generation fields, effective structured mode and relevant runtime
configuration contribute to engine identity. Transport URL and credentials do not.
Use a distinct non-sensitive endpoint label when changing a deployment whose
responses should belong to a different run configuration.

Extra kwargs are for generation semantics only. Reserved request/transport fields,
credential/header keys and URL-valued strings are rejected. Do not put secrets in
arbitrary generation values. The profile's safe configuration is retained in
private execution telemetry; transport configuration is never serialized there.

## Structured output and errors

The preliminary call supports:

- `json_schema`: provider response format uses the engine's strict assessment schema;
- `json_object`: request JSON, with schema validation still performed by the engine;
- `prompt_only`: no provider response-format parameter;
- `auto`: resolve once from LiteLLM's local capability metadata before creating a Run.

The resolved profile is fixed. A server rejecting schema mode does not cause a
silent mode switch; configure a new profile/Analysis Run. Capability metadata is
not a live server probe. Explicit `json_schema` is recommended for deployments
known to support it. Final task calls and Agent tool calls do not receive the
preliminary response-format parameter.

Generated LLM answers are nested below their question headings during report
composition. If an answer contains h1/h2 headings, the engine adjusts heading
levels so they remain inside the question's section. Prose, lists, tables and
fenced code are preserved; the raw final answer and adjustment flag remain in
its task trace. Task-like duplicate headings still fail the shared validator.
The model is also instructed to use bold subdivision labels. Agent instructions
specify question headings and nested answer subheadings explicitly.

The task backend assembles ordinary chat messages, preserving the entire context.
Final user-message order is context, optional references, question, considerations,
optional working assessment, final-synthesis instruction. No chat history is
shared between preliminary and final calls or across tasks.

Authentication, request/configuration and context-window errors are non-retryable
`BackendRequestError` failures. Transient connection/timeout/rate-limit and selected
5xx errors become `BackendUnavailable`. Provider error payloads are not retained.
A permanent preliminary request fault terminates the attempt; malformed preliminary
output and exhausted transient preliminary calls retain the established fallback.
Final retries reuse the existing assessment/passages. Inputs are never truncated
to work around context overflow. Each backend invocation makes one transport
attempt (`num_retries=0`); Agent transport errors leave whole-attempt retry to the
executor rather than introducing hidden upstream retries.

## Run an existing PreparedRun with knowledge

This is an executable Python path once a model endpoint, PreparedRun and completed
knowledge snapshot are available. The caller selects these inputs explicitly.

```python
import asyncio
import os
from pathlib import Path

from amsagent.engines.agentic import AgenticReasoningEngine
from amsagent.engines.llm import LLMReasoningEngine
from amsagent.execution import RunExecutor
from amsagent.knowledge import HybridRetriever, KnowledgeSnapshot
from amsagent.knowledge.embeddings import FastEmbedBackend
from amsagent.preparation import PreparedRun
from amsagent.runtime import (
    AgentRuntimeConfig, LiteLLMTaskBackend, MiniSweAgentRunner,
    ModelProfile, ModelTransport,
)
from amsagent.tasks import load_task_package

async def main():
    prepared = PreparedRun.load(Path(os.environ["AMS_PREPARED_DIR"]))
    snapshot = KnowledgeSnapshot.load(Path(os.environ["AMS_KNOWLEDGE_DIR"]))
    retriever = HybridRetriever(snapshot, FastEmbedBackend(
        cache_dir=os.environ["AMS_EMBEDDING_CACHE"], local_files_only=True,
    ))
    profile = ModelProfile(
        model=os.environ["AMS_MODEL_NAME"], provider="openai",
        endpoint_label="research-local", structured_output_mode="json_schema",
    )
    transport = ModelTransport(os.environ["AMS_MODEL_BASE_URL"], "AMS_MODEL_API_KEY")
    llm = LLMReasoningEngine(
        LiteLLMTaskBackend(profile, transport), knowledge=retriever,
        concurrency=1, task_attempts=2,
    )
    agent = AgenticReasoningEngine(
        MiniSweAgentRunner(profile, transport, config=AgentRuntimeConfig()),
        knowledge=retriever,
    )
    executor = RunExecutor(Path(os.environ["AMS_OUTPUT_DIR"]))
    tasks = load_task_package()
    for engine in (llm, agent):
        run = executor.create_run(prepared, engine, tasks)
        result = await executor.execute(run, prepared, engine, tasks)
        print(engine.identity.name, run.id, result.status, result.failure_code)

asyncio.run(main())
```

Case Packages/source adapters prepare the input before this path. The runner does
not recompile patient data. Clinical Knowledge is selected by the engine and stays
outside PreparedRun. Its three-passages-per-query cap is unchanged.

## Agent tools, limits and artifacts

The Agent receives `run_python`, `run_bash`, `search_clinical_knowledge` and `submit`.
Python source travels through stdin. Tools run in order; a failed action stops the
remaining actions in that batch, with matching skipped tool results. Search runs
host-side through the supplied shared retriever; source documents remain available
read-only inside `knowledge/`. Direct reading does not require search.

`submit` must be the only action in a response and requires a nonempty `ANALYSIS.md`.
The existing engine-independent validator subsequently checks the report structure;
conversation text never substitutes for that file.

`AgentRuntimeConfig` defaults: 40 model steps, 120 tool calls, 7200 seconds wall time,
5 consecutive format errors, and 2 finalization calls after the configured context
soft limit. Context guarding is disabled until a threshold is configured for the
actual server; it uses provider prompt-token counts, not local tokenization.
`SandboxConfig` defaults: 180 seconds per command, 200,000 input characters and a
100,000-byte captured output budget (a short truncation marker is additional).
Oversized outputs retain beginning/end fragments using bounded memory.

Wall-time checks occur before model/tool calls, with remaining time applied to API
and command timeouts. In-flight synchronous API calls rely on the provider client's
timeout; they cannot be forcefully interrupted by cancelling an asyncio task. On
cancellation the runner stops further work, kills a running sandbox process group,
and waits for the bounded API worker to return before checking input integrity.
No conversation compression is performed. A context-limit event requests report
finalization and then stops after the configured allowance.

Artifacts under each Execution Attempt:

- `runtime/trajectory.json`: sanitized conversation, model usage/latency, tool count,
  runtime configuration, context events and terminal status;
- `runtime/tools.jsonl`: executed actions and bounded results;
- `knowledge_search.jsonl`: shared retrieval provenance, outside the workspace;
- `task_traces/<task>.json`: LLM assessment/retrieval status and successful-call usage
  and latency telemetry, plus raw final answers and heading-adjustment flags;
- `workspace/ANALYSIS.md`: Agent report candidate.

Trajectories may contain patient records, model reasoning and generated clinical
content. Keep them under the same private access rules as execution outputs. Raw
provider transport metadata/configuration/exception strings are excluded. Reasoning
content is retained where supplied in standard response fields; it is not report
content or patient evidence. Runtime limits/errors remain system-side metadata.

## Validation boundary

Deterministic tests exercise LiteLLM request assembly and the actual upstream Agent
loop with mocked model responses, including shared retrieval and real Bubblewrap
execution where supported. These do not establish compatibility or answer quality
for a particular served model. Real synthetic and MIMIC/ALF end-to-end acceptance
must be recorded separately against the chosen deployment.

### Incomplete model responses

The task backend rejects empty/absent assistant content and responses whose
`finish_reason` is `length`. Partial text and reasoning are never promoted to a
final answer. These responses retain private task-trace telemetry (finish reason,
usage, latency, reasoning and partial content) and use the engine's existing
bounded attempt count; the default final-answer limit is two calls. Both calls
use the same explicit model profile and fresh request. There is no automatic
budget increase, model fallback or continuation transcript. Exhaustion produces
`backend_output:missing_assistant_content` or `backend_output:output_truncated`.
Preliminary incomplete output uses the existing preliminary retry/fallback policy.

Choose the output budget and request timeout explicitly for the served model.
Reasoning tokens may consume its output budget before visible text is produced.
The Agent runtime also rejects a length-stopped response before executing any
of its tools; it does not add a hidden provider retry loop. Its trajectory retains
the failure reason and usage. Report structural validation remains unchanged.

Agent instructions require exact supplied passage identifiers beside supported
claims, or document title/section for directly read references. Search hits alone
do not require citation: only sources actually supporting a conclusion should be
cited. Citation adequacy still requires review and is not clinical validation.


### Provider transport scope and relevance calls

`ModelTransport` supplies base URL and either a direct API key or environment-key authentication for
OpenAI-compatible services such as vLLM. LiteLLM's wider provider catalog does not
imply universal transport support here. Azure API versions or other provider-specific
authentication need an explicit future transport extension; do not place secrets or
transport fields in generation kwargs.

The LLM backend supports fresh relevance requests as well as preliminary/final
requests. Relevance uses the same model and generation settings and the selected
structured-output capability. Agent requests do not use preliminary/relevance
structured-output mode: changing that field alone does not change Agent identity
or trigger capability resolution. Actual model/provider/generation/runtime changes
remain part of Agent identity. See knowledge.md for failure and filtering behavior.

The Application Service persists complete endpoint snapshots internally and passes
direct credentials through ModelTransport. They remain outside engine identity,
model-facing prompts and clinical reports. See [application usage](application.md).

## Optional model-serving examples

Provide and manage your own server environment. These scripts are alternatives;
AMSAgent installation/startup neither installs their backends nor starts them.
Both default to loopback port **8001**, leaving **8000** for the application:

```bash
bash scripts/serve_vllm.sh YOUR_MODEL_PATH_OR_ID
# Alternatively, in an environment with SGLang installed:
bash scripts/serve_sglang.sh YOUR_MODEL_PATH_OR_ID
```

Use `HOST=... PORT=... TP=...` to override bind address, port and tensor parallelism;
SGLang also accepts `PYTHON=...`. Additional arguments pass to the chosen server.
`DRY_RUN=1` prints the command without launching. Set the Endpoint base URL to
`http://127.0.0.1:8001/v1` for these defaults and use the actually advertised model ID.
