# Local Application Service

See the [operator configuration guide](configuration.md) for editable templates,
apply commands, precedence and startup troubleshooting.

The application wraps the accepted core with SQLite, filesystem artifacts and
local Linux worker processes. CLI and HTTP call the same Python service. No
cluster scheduler, SSH tunnel or model-server provisioning is included.

See [deployment configuration and migration](deployment.md) for portable roots and
[read-only CSV/JSONL exports](exports.md) for audit/evaluation evidence.

## Application root and records

One root contains `app.sqlite`, `application.json`, `scheduler.lock`, `imports/`,
`cases/`, `prepared/`, `analyses/`, `jobs/` and `runs/`.

SQLite has six entity tables (registry schema version 2):

| Table | Purpose |
| --- | --- |
| import_batches | Counts and per-input outcomes, including reused and failed inputs |
| cases | Package digest, source locator, reference time and sealed PreparedRun path |
| endpoints | Complete mutable model API presets, including internal credentials |
| analyses | Immutable configuration snapshot, core Run ID/path and cached status |
| jobs | Worker invocation, ownership metadata, lifecycle and diagnostic paths |
| annotations | Current response per Analysis/task/annotator, including a frozen rubric snapshot |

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

`list`/`show` accept `import_batches`, `cases`, `endpoints`, `analyses`, `jobs`, `annotations`.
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
      "base_url": "http://127.0.0.1:8001/v1",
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
controlled local service with a bundled browser UI and no authentication/RBAC.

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
and file locks must work on its filesystem. Stopped deployments can be moved using the [portable path/migration procedure](deployment.md).
Moving active workers between hosts is unsupported. Deployment/tunnelling and offline
Review packaging remain separate work; CSV/JSONL evidence exports are available.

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
metadata opens in dialogs. **Open analysis** opens the shared clinical-detail route
for Review with inline annotation and Diagnostics, described below.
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
HOST=127.0.0.1 PORT=8001 TP=1 scripts/serve_vllm.sh example/model --dtype auto
HOST=127.0.0.1 PORT=8001 TP=1 scripts/serve_sglang.sh example/model --dtype auto
DRY_RUN=1 scripts/serve_vllm.sh example/model
```

Both support `--help`, configurable host/port/tensor parallelism and additional
framework CLI arguments. SGLang accepts `PYTHON` to select its serving interpreter.
Examples follow [vLLM serving](https://docs.vllm.ai/en/latest/serving/data_parallel_deployment/)
and [SGLang server options](https://docs.sglang.ai/backend/pd_disaggregation.html).
These scripts have no Application registry integration or cluster lifecycle logic.

## Clinical review

Open **Analyses → Open analysis**. Both engines share the route
`#/analyses/<analysis-id>` and one complete Clinical Review Report beside the
Compiled Patient Context. The canonical task navigator selects M1–M6, E1–E10 or
F1–F8 and scrolls to that section. Section clicks/focus and the Report footer's
Previous/Next controls update the reading highlight without opening annotation.
Scrolling alone never changes the highlighted task. Drag the vertical divider,
or focus it and use left/right arrows, to resize Patient Context and Report.
Preamble and non-task report content remain in document order. Same-case Analysis
switching opens another independent report.

**Source Data** opens a left-side evidence drawer with directly clickable file tabs.
It overlays Patient Context while leaving the Report visible. It lists only the sealed PreparedRun workspace inventory, including
the Data Dictionary. CSVs support bounded pages, cell search, exact local `id`
lookup and numeric ID ranges; Markdown, text and JSON have a bounded text preview.
Downloads return the exact verified bytes. An absent/ambiguous ID is unresolved,
never interpreted as a row position. Agent scratch files and execution outputs
are outside this API. File paths cannot escape the inventory through traversal,
absolute paths or symlinks.

Recognized workspace filenames link to the drawer; explicit numeric IDs/ranges
add row highlighting. Unrecognized references remain text. Exact `CK-…` passage
identifiers resolve against that Analysis's frozen knowledge build. Ordinary
Review shows passage text and document provenance, without retrieval scores.
Ambiguous title-only references are not guessed. Snapshot files must remain
available and unchanged. Knowledge uses the same left drawer with independently
scrollable passage text. Closing either evidence view preserves the Report position.

## Native annotation

Each task's **Annotate** button opens its inline form immediately after the answer.
All 24 answers remain freely scrollable. Reading highlight and active annotation
are independent: another task can be read while one form remains open. Only one
form may be active; explicitly leave it before activating another.

Enter a nonempty **Annotator ID** and choose **Use annotator ID**. This is a
declarative, unauthenticated identity saved in browser localStorage, not an account.
Responses are stored in Application SQLite. Changing the identity flushes pending
edits and closes the form before loading that person's progress.

The built-in `clinical_review_v1` rubric records source-data sufficiency, overall
quality (5–1 or unable to assess), conditional problem categories/potential harm,
and an optional comment. Hidden conditional fields are removed. Auto-save runs
after 700 ms without edits and persists a **draft**, even when every required
answer is filled. Requests are serialized; failed saves preserve the local draft.

- **Save and Leave:** flushes pending edits, then closes the form. Drafts remain
  unsubmitted. Leaving an unchanged empty form does not create a record.
  Opening and leaving an unchanged submitted response preserves it.
- **Submit Annotation:** requires all currently visible required fields, stores
  explicit submission and its timestamp, then closes the form.

Editing a submitted response makes it a draft when saved; submit again to complete
it. Failed saves block leaving the form or Analysis but never block reading other
tasks. Browser close/reload warns while writes are pending; keep the page open
until **Draft saved** appears. Network/process disappearance cannot guarantee a save.
Concurrent stale-tab saves/submissions are rejected instead of replacing newer data.

Task navigator states are independent and may overlap: green underline = reading;
red border/pencil = active annotation; ◐ = draft; ✓ = submitted; dot = untouched.

SQLite registry version 2 retains its six tables. Annotation records have
`lifecycle_version: 2`, `status` (`untouched`, `draft`, `submitted`) and
`submitted_at`. Legacy records migrate transactionally on annotation reads/writes:
answers, frozen rubric, identity and timestamps are preserved; inferred old
`complete`/`partial` responses become drafts with `legacy_status` retained. No
submission time is invented. Empty legacy responses remain untouched. Migration
is idempotent and does not alter Cases, Analyses or report artifacts.

Each record remains unique on `(analysis_id, task_id, annotator_id)` and keeps its
frozen schema after deployment changes. There is no deletion or revision-history API.

### Deployment rubric configuration

Use the Python service or `settings_update` operation to set
`annotation_configuration` in the Application settings. The bundled
`resources/annotation/configuration.json` is a complete example. A configuration
contains `schemas` and `mapping`:

```json
{
  "schemas": [{
    "id": "local_review", "version": "1", "title": "Local review",
    "fields": [{"id": "comment", "type": "textarea", "label": "Comment"}]
  }],
  "mapping": {"default": "local_review", "groups": {}, "tasks": {}}
}
```

Supported fields: radio, checkbox, select, text, textarea; fields have stable IDs,
labels, optional help/required flags and options where applicable. A
`visible_when` condition references an earlier scalar field using `equals` or
`in`, for example `{"field":"quality","in":["1","2","3"]}`. No code or
expression evaluation is supported. Mapping precedence is task, then M/E/F group,
then default. New annotations resolve the current mapping; saved ones keep their
snapshot.

## Execution diagnostics

Entering **Diagnostics** first saves and leaves any active annotation. A failed save
keeps the form open and prevents the switch. Diagnostics hides per-task Annotate
buttons; returning to Review restores them and hides the trace panel. The task
navigator retains its existing highlight/progress styling.

**Diagnostics** places the complete report above a read-only trace panel. Drag
the horizontal divider (or focus it and press up/down) to resize independently
scrolling panes. Select a retained attempt from the dropdown.

LLM diagnostics load only the selected task: preliminary attempts/assessment,
retrieval queries/results/filter decisions, final attempts/answer, model calls,
usage, latency and finish reasons when retained. Agent diagnostics retain the
case-level chronology, with All/Model/Tool/Search/Error/Prompt filters, text search
and readable event cards. Nonzero tool return codes appear in both Tool and Error
filters. Metadata, command/input, output and assistant content are shown directly;
only long content defaults to collapsed. LLM uses named staged sections; raw JSON
is an optional fallback. Source links reuse the drawer. **Provider-returned
reasoning** is diagnostic material, available only in this mode.

Attempt identity and sealed metadata are checked; runtime traces are explicitly
labeled unsealed. Failed/unfinished attempts can expose available owned artifacts,
with incomplete/unavailable labels. These files are retained observations, not
clinical evidence or a substitute for report validation. APIs allow only known
artifact names and sanitize credentials, transport configuration and local paths.

### Review operation endpoints

All operations use JSON POST `/operations/<name>` and `identifier` (Analysis ID):

| Operation | Additional inputs |
| --- | --- |
| `review_payload` | None |
| `workspace_inventory` | None |
| `workspace_page` | `path`, optional `page`, `limit` (1–200), `query`, `id_start`, `id_end` |
| `knowledge_passage` | `passage_id` |
| `annotation_get` | `task_id`, `annotator_id` |
| `annotation_statuses` | `annotator_id` |
| `annotation_save` | `task_id`, `annotator_id`, `schema_digest`, `response`, `expected_updated_at`, optional `submit` (default false) |
| `diagnostics_index` | None |
| `diagnostics_trace` | `attempt`, and `task_id` for LLM |

For the first annotation save, `expected_updated_at` is null; subsequent saves
send the latest returned timestamp. Exact source downloads use GET
`/analyses/<id>/source-download?path=<inventory-relative-path>`.

The Analyses view groups matching rows under expandable Cases while preserving each
Analysis ID, endpoint, engine, Job state and Cancel/Retry/Run Again controls. Annotator
progress and completed CSV/JSONL download are scoped to the selected Analysis and
Annotator, never to the whole Case. See [exports](exports.md) and
[editable annotation configuration](deployment.md#editable-annotation-forms).
