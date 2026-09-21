# Local Application Service

The application wraps the accepted core with SQLite, filesystem artifacts and
local Linux worker processes. CLI and HTTP call the same Python service. No
cluster scheduler, SSH tunnel or model-server provisioning is included.

## Application root and records

One root contains `app.sqlite`, `application.json`, `scheduler.lock`, `imports/`,
`cases/`, `prepared/`, `analyses/`, `jobs/` and `runs/`.

SQLite has exactly five entity tables:

| Table | Purpose |
| --- | --- |
| import_batches | Counts and per-input outcomes, including reused and failed inputs |
| cases | Package digest, source locator, reference time and sealed PreparedRun path |
| endpoints | Complete mutable model API presets, including internal credentials |
| analyses | Immutable configuration snapshot, core Run ID/path and cached status |
| jobs | Worker invocation, ownership metadata, lifecycle and diagnostic paths |

Clinical tables, context, reports and model traces stay in ordinary files. A unique
package digest reuses an existing Case; a partial unique index prevents two queued
or running Jobs for one Analysis. Metadata updates use SQLite transactions.

Analyses freeze endpoint URL/credential/profile, engine settings, task digest and
selected knowledge identity. Changing a preset affects future Analyses. Endpoint
names identify stable presets: `endpoint-put` with an existing name updates that
preset; an explicit ID may also update/rename it. Concurrency uses the **current**
preset's capacity grouped by its stable ID, independent of frozen model settings.
Different presets pointing at the same physical server have separate capacities;
configure them accordingly.

## CLI

All commands use the same root. CLI does not require an HTTP server.

```bash
amsagent app --root ./application init --max-active-runs 2
amsagent app --root ./application endpoint-put --config endpoint.json
amsagent app --root ./application endpoint-check ENDPOINT_ID
amsagent app --root ./application import case-a.zip case-b.zip
amsagent app --root ./application list cases
amsagent app --root ./application analysis-create --case CASE_ID --endpoint ENDPOINT_ID
amsagent app --root ./application submit ANALYSIS_ID
amsagent app --root ./application list jobs
amsagent app --root ./application cancel JOB_ID
amsagent app --root ./application report ANALYSIS_ID
amsagent app --root ./application serve
```

`list`/`show` accept `import_batches`, `cases`, `endpoints`, `analyses`, `jobs`.
`import` also accepts directories of ZIPs and shell-expanded paths. Inputs remain
independent single-case Case Package v1 archives. A failed input does not undo
successful imports. Duplicate content is reported as reused.

`analysis-create --config analysis.json` can specify `engine` (`llm` or `agentic`),
`engine_options`, and `knowledge`. LLM options are `concurrency`, `task_attempts`,
and `knowledge_policy`; Agent options are the existing AgentRuntimeConfig fields.
Knowledge configuration supplies a built snapshot `path` and optional FastEmbed
`embedding` options (`cache_dir`, `local_files_only`, `model`). The selected build
identity is resolved and checked. No retrieval or generation defaults are retuned
by the application.

`submit` performs preflight and queues work; `serve` or `batch-run` owns execution.
Read-only CLI inspection works while a server owns the root. Mutating standalone
commands refuse a live other owner; use HTTP operations in server mode.

### Blocking batch execution

Create a local configuration, for example:

```json
{
  "application": {"max_active_runs": 2, "cancel_grace_seconds": 10},
  "endpoints": {
    "local": {
      "name": "local-model",
      "base_url": "http://127.0.0.1:8000/v1",
      "api_key": "",
      "max_active_runs": 2,
      "profile": {
        "model": "your-model",
        "provider": "openai",
        "structured_output_mode": "json_schema"
      }
    }
  },
  "analyses": [
    {"endpoint": "local", "engine": "llm", "engine_options": {"concurrency": 4}}
  ]
}
```

Specify the intended generation parameters in `profile`; omitted values use the
existing ModelProfile defaults. The example does not prescribe model sampling.
Each analysis plan runs once per successfully imported unique Case. Multiple
plans can bind different endpoint aliases and engines. A single plan is the
ordinary one-Analysis-per-Case workflow.

```bash
amsagent app --root ./application batch-run --config batch.json case-a.zip case-b.zip
```

The command acquires ownership **before** importing/enqueueing, probes endpoints,
imports inputs, creates Analyses/Jobs and waits for its Jobs. Existing queued Jobs
in this root are also eligible for scheduling; the summary covers this invocation.
It prints JSON and saves `imports/<batch-id>-summary.json`. Exit codes: 0 all
requested work completed; 1 partial import/submission/execution failures; 2 invalid
invocation/preflight or no usable input; 130 interrupted scheduler. Reports remain
in `runs/<analysis-id>/report.md`; there is no result-export package.

## HTTP

`serve` defaults to `127.0.0.1:8000`. `--host` and `--port` are explicit overrides.
The standard-library HTTP transport adds no new runtime dependencies. This is a
controlled local service without authentication/RBAC or a browser UI.

Read routes:

- `GET /health`
- `GET /{entity}` and `GET /{entity}/{id}`
- `GET /cases/{id}/context`
- `GET /analyses/{id}/report`

JSON operations use `POST /operations/{operation}`:

| Operation | JSON body |
| --- | --- |
| initialize | `{"max_active_runs": 2}` |
| endpoint_put | `{"config": {...}, "id": "optional-existing-id"}` |
| endpoint_check | `{"id": "endpoint-id"}` |
| import | `{"packages": [{"base64": "ZIP_BYTES_AS_BASE64"}]}` |
| analysis_create | `{"case_id": "...", "endpoint_id": "...", "engine": "llm"}` |
| submit | `{"ids": ["analysis-id", "another-id"]}` |
| cancel | `{"id": "job-id"}` |

HTTP imports accept uploaded bytes, not arbitrary server-side package paths.
The current JSON upload request limit is 128 MiB including base64 overhead; larger
packages can use direct CLI import while no other owner is active. Multipart and
streaming uploads are deferred transport improvements. Ordinary inspection redacts
API keys; complete credentials remain in local SQLite/frozen config files. An empty
key uses the non-secret transport placeholder `not-required` for an unauthenticated
OpenAI-compatible local service, preventing fallback to ambient API credentials. Reports
and model prompts never receive those application settings.

## Scheduling and recovery

Exactly one server or standalone CLI scheduler can own a root. A POSIX `flock`
provides ownership; the retained lock file records PID, boot/process identity,
mode, token and start time. Stale file existence never blocks a new owner. Workers
do not inherit the lock descriptor and run in separate sessions with their own
logs and async clients. They update atomic status files, not SQLite.

Each worker receives immutable `jobs/<id>/worker.json`, verified against its
registered digest. A launch handshake covers a scheduler crash between spawn and
PID registration. PID/start-time/token/config checks prevent adopting unrelated
processes. Restarted owners count surviving workers against capacity and monitor
them without restarting or killing them.

Job states are queued/running/completed/failed/cancelled/lost. `queued` means
capacity waiting. Endpoint preflight verifies authenticated model discovery and a
bounded one-token non-clinical chat response. It does not prove every optional
model feature or clinical generation will succeed. Worker startup repeats this
probe; failure is `model_endpoint_unavailable`. Mid-run failures use the existing
core backend semantics with no automatic application retry.

Queued cancellation is immediate. Running cancellation sends one graceful SIGTERM,
then SIGKILL to the worker process group after the configured grace interval. A
verified completed core artifact takes precedence if completion races cancellation.
Forced cancellation can leave an incomplete Attempt; this remains cancelled at the
Job layer but is not silently made retryable in the core.

On startup, trusted terminal core artifacts take precedence over cached registry
status. Exit codes prefer the process return code, then terminal worker metadata
with matching Job/token and recorded process identity; unknown codes stay unknown.
A worker status file alone cannot establish core completion. Live workers are reattached. Unreconcilable active Jobs become lost/failed
with `worker_lost`; they are not automatically rerun. Explicit `submit` may create
a new Job only if core history is retryable, or no attempt was started. Incomplete
crash artifacts require a new Analysis. Interrupted imports retain committed Cases
and are reconciled as partial/failed, preserving abandoned artifacts for inspection.

## Core loading and limitations

`RunExecutor.load_run(run_id, prepared, engine, tasks)` reconstructs existing Run
and Attempt state, checking identity, contiguous numbering, report hashes,
validation and terminal consistency. New Run/Attempt metadata has SHA-256 sidecars;
older artifacts are checked through cross-artifact consistency. Checks detect
accidental inconsistency, not malicious rewriting of all metadata by a privileged
local user. Completed/non-retryable Runs remain terminal. A per-Run kernel lock
prevents concurrent execution even outside the application scheduler.

Linux `/proc`, local processes and working POSIX file locks are required. The root
has one-host ownership semantics, not a distributed multi-host scheduler. SQLite
and file locks must work on its filesystem. Moving a root with absolute artifact
paths or moving active workers between hosts is unsupported. Deployment/tunnelling,
Web UI, annotation and export contracts remain separate later work.

## Browser management

`amsagent app --root ./application serve` now serves a production management UI at
`http://127.0.0.1:8000/` alongside the existing API. The wheel includes all frontend
assets; production use does not require Node/npm. Frontend development instructions
are in `frontend/README.md`.

- **Overview:** current counts, recent Analysis activity and configured endpoints.
- **Cases:** upload multiple individual ZIP packages, inspect per-input import/reuse/
  failure results, filter and select cases, then Run Analysis.
- **Analyses:** polling status, operational metadata, Job history, Cancel Analysis,
  Retry when eligible, or Run Again to create a new Analysis.
- **Settings:** endpoint add/edit/disable/check and global concurrent Analysis limit.

The Run Analysis dialog exposes only Engine and Endpoint. Case and Analysis
metadata opens in dialogs; there are no clinical-detail routes. Reports, Patient
Context, source data, citations, annotation and traces are outside this UI.
The source label is separate from Adapter provenance; the latter is read from the
verified PreparedRun in Case metadata.

### Deployment defaults

Set optional defaults through Python (or `POST /operations/settings_update`) before
starting the server; direct CLI/Python writers cannot modify a server-owned root:

```python
from amsagent.application import ApplicationService

service = ApplicationService("./application")
service.update_settings({
    "analysis_defaults": {
        "engine_options": {
            "llm": {"concurrency": 8, "task_attempts": 2},
            "agentic": {},
        },
        # Optional: a separately built and verified knowledge snapshot.
        # "knowledge": {"path": "/path/to/knowledge", "embedding": {
        #     "cache_dir": "/path/to/model-cache", "local_files_only": True}},
    }
})
```

Defaults are not Web controls. An absent knowledge default keeps the accepted
patient-only behavior. A configured but invalid knowledge snapshot fails the bulk
operation with `invalid_default_knowledge`. Each created Analysis freezes resolved
engine options, knowledge identity and endpoint configuration. Changing defaults
or a preset affects future Analyses; Retry retains the original Analysis snapshot.
Run Again uses current defaults and an explicitly confirmed endpoint selection.

### Management service/API

All operations are transport-independent methods on ApplicationService:

| Operation | HTTP surface | Behavior |
|---|---|---|
| Management snapshot | `GET /management` | Cases, projected Analyses/Jobs, redacted endpoints, visible capacity |
| Case metadata | `GET /cases/ID/management` | Verified Adapter provenance and Analysis history |
| Analysis metadata | `GET /analyses/ID/management` | Operational state and derived retry capability |
| Bulk create/submit | `POST /operations/bulk_analysis` | `case_ids`, `engine`, `endpoint_id`; deduplicates and returns per-case outcomes |
| Cancel Analysis | `POST /operations/cancel_analysis` | `id`; resolves active Job internally |
| Retry Analysis | `POST /operations/retry_analysis` | `id`; checks capability and enqueues a new Job |
| Partial settings | `POST /operations/settings_update` | Only supplied settings change |
| Partial endpoint | `POST /operations/endpoint_patch` | `id`, `changes`; profile fields merge, omitted key preserved |

Existing import, endpoint creation/check, CLI and advanced API operations remain.
Bulk submission preflights the endpoint once before creating any Analysis, then
processes each unique Case independently. Failure of one Case does not roll back
successful work. The response includes Analysis ID even if subsequent enqueue
fails, so callers can inspect that retained Analysis. Worker startup still checks
endpoint availability. A failure does not create an unbounded endpoint-wait queue.

`can_retry` is an advisory read of verified core history with no model probe or
embedding-weight initialization. Actual retry revalidates runtime components and
endpoint availability. An active Job or terminal/unverifiable core history prevents
Retry. A Job that failed before its first core Attempt may still be retried.
Polling does not call endpoint probes. Connection checks are explicit and the UI
shows the latest check in the current browser session.

The UI polls every 1.5 seconds while visible and every 10 seconds while hidden.
The upload transport remains JSON/base64 with a 128 MiB HTTP body bound; the UI
limits raw uploads to 90 MiB per operation. For larger imports use the existing CLI.
Settings and endpoint edits preserve hidden settings and advanced profile fields.
Clearing a stored API key requires explicitly selecting replacement with an empty
value. Disabling an endpoint does not rewrite historical snapshots or cancel work.

### Serving examples

`scripts/serve_vllm.sh` and `scripts/serve_sglang.sh` are optional reference examples.
Any compatible existing model API can be used. Install the serving framework in a
separate environment; neither framework is an AMSAgent dependency.

```bash
HOST=127.0.0.1 PORT=8000 TP=1 scripts/serve_vllm.sh example/model --dtype auto
HOST=127.0.0.1 PORT=8000 TP=1 scripts/serve_sglang.sh example/model --dtype auto
DRY_RUN=1 scripts/serve_vllm.sh example/model
```

Both support `--help`, configurable host/port/tensor parallelism and additional
framework CLI arguments. SGLang accepts `PYTHON` to select its serving interpreter.
Examples follow [vLLM serving](https://docs.vllm.ai/en/latest/serving/data_parallel_deployment/)
and [SGLang server options](https://docs.sglang.ai/backend/pd_disaggregation.html).
These scripts have no Application registry integration or cluster lifecycle logic.
