# Operator configuration

AMSAgent is a Linux, single-host application. Model serving is separately managed
by the user; neither installation nor startup starts a model server.

## Files and authoritative stores

| Editable file | Purpose | Apply operation / authoritative store |
| --- | --- | --- |
| `amsagent.toml` (from `amsagent.example.toml`) | Deployment paths, Knowledge default, annotation file, external resources | Read at application startup; relative paths resolve against this TOML |
| `configs/endpoints.json` | One complete OpenAI-compatible Endpoint | `endpoint-put --config`; SQLite Endpoint Registry |
| `configs/reasoning.json` | Capacity and per-engine defaults | `settings-apply --config`; existing Application Settings |
| `configs/annotation.json` | Complete clinician annotation form | Referenced by `[annotation].file`; frozen when each annotation is created |

The installer seeds these files **only if absent**, preserving edits on reinstall.
Templates are shipped; editable counterparts are gitignored. Files are not watched
or automatically imported at startup. Never edit `application.json` or SQLite by
hand. Local endpoint files and frozen Analysis records may contain API keys: keep
application storage private. Ordinary CLI responses redact `api_key`.

## First use (from the repository root)

Stop an existing AMSAgent server before mutating standalone CLI commands. Browser
Settings is the live route for its exposed endpoint/capacity controls; advanced
reasoning defaults use the explicit CLI import below while stopped.

```bash
bash scripts/install.sh
# Edit configs/endpoints.json: set profile.model to the server's advertised model ID,
# base_url to its /v1 API, and api_key if required. Edit configs/reasoning.json as needed.
.venv/bin/amsagent app --deployment amsagent.toml init
.venv/bin/amsagent app --deployment amsagent.toml endpoint-put --config configs/endpoints.json
.venv/bin/amsagent app --deployment amsagent.toml settings-apply --config configs/reasoning.json
.venv/bin/amsagent app --deployment amsagent.toml import examples/cases/packages/*.zip
bash scripts/start.sh
```

Open `http://127.0.0.1:8000`, select imported Cases, choose the Endpoint and reasoning
mode, and run. The fictional examples require a real user-provided model endpoint
for generation. In Analyses, open a completed report for Review, Source Data,
Annotations and Diagnostics. No Node installation is needed for this workflow.

`endpoint-put` prints the Endpoint ID. Optionally run `endpoint-check ENDPOINT_ID`
before starting the UI; this performs model discovery and a one-token API call.
Use `list endpoints` / `show analyses ANALYSIS_ID` to inspect effective settings;
the latter shows the frozen `configuration.engine_options` and Endpoint Profile.
Read-only inspection and exports can run while the server is active.

## Endpoint Profile and sampling

`endpoints.example.json` is **one endpoint**, not a list. Reimporting the same name
updates that preset; `--id ENDPOINT_ID` explicitly targets an existing preset and
can rename it. Use a distinct name to create a new preset. Other presets and old
Analysis configurations are not rewritten. Scheduler capacity/enabled checks use
current Endpoint records, so capacity changes can affect already queued work.

| Fields | Meaning / template default |
| --- | --- |
| `name`, `enabled` | Registry name and availability (`true`) |
| `base_url`, `api_key` | `http://127.0.0.1:8001/v1`, empty key for a local server |
| `max_active_runs` | Concurrent Analyses for this Endpoint (`1`) |
| `profile.model`, `provider`, `endpoint_label` | Advertised model ID, `openai`, non-sensitive label `local` |
| `timeout`, `max_tokens` | Request timeout (`600` seconds), generation token budget (`16384`) |
| `temperature`, `top_p`, `seed` | `null`: not explicitly supplied; select values appropriate to your model |
| `structured_output_mode` | `prompt_only`; also `json_schema`, `json_object`, `auto` |
| `extra_kwargs_json` | A **JSON-encoded string** of model-specific generation options (`"{}"`) |

For example, a model that supports these options can use:

```json
"extra_kwargs_json": "{\"top_k\":20,\"chat_template_kwargs\":{\"enable_thinking\":false}}"
```

This is a fragment inside `profile`, not a standalone JSON file. It is not a
universal sampling recommendation. Transport fields, credentials, tools and
reserved top-level generation options must not be hidden in this string. See
[Runtime](runtime.md) for structured-output support and validation rules. `auto`
resolves using local provider metadata, not a compatibility probe of your server.

## Reasoning defaults and capacity

`reasoning.example.json` contains the ordinary patient-only defaults. The optional
`reasoning.knowledge.example.json` is a complete alternative after building your
own approved Knowledge snapshot (see [Knowledge](knowledge.md)); edit its resource
path first, then import it with the same `settings-apply` command. It exposes all
supported LLM Knowledge policy fields without forcing retrieval on ordinary installs.

| Setting | Existing default / meaning |
| --- | --- |
| `max_active_runs` | `2`, total concurrently scheduled Analyses across Endpoints |
| `cancel_grace_seconds` | `10`, cancellation grace, in `(0, 300]` seconds |
| `analysis_defaults.engine_options.llm.concurrency` | `4`, concurrent task pipelines within each LLM Analysis |
| `task_attempts` | `1`, maximum attempts per task |
| `agentic.step_limit`, `tool_limit` | `40` steps, `120` tool calls |
| `agentic.wall_time_seconds` | `7200`, existing public Agent execution time budget |
| `max_consecutive_format_errors` | `5` |
| `context_soft_limit_tokens` | `0` disables the soft context threshold |
| `context_finalization_steps` | `2` |
| `sandbox.timeout` | `180` seconds per tool command |
| `sandbox.max_command_chars`, `max_output_bytes` | `200000` characters, `100000` bytes |

Global capacity, Endpoint capacity, task concurrency and model-server scheduling
are independent. Increasing one does not increase the others. Sampling belongs in
Endpoint Profile, not engine options. The Agent has no per-task concurrency knob.

The optional LLM `knowledge_policy` supports `default` (`adaptive`/`never`),
`overrides` (pairs of task ID and policy), `max_queries` (1–3), `top_k_per_query`
(1–3), `max_total_passages` (1–8), and `preliminary_retries` (nonnegative).
With a collection and no explicit policy, defaults are adaptive with M1, M2, M4,
E1 and E2 set to never; query/passage/retry limits are 3/3/8/2. Without a collection
and no policy, the existing patient-only path uses `never` with no overrides.
An explicitly adaptive policy is honored even without a collection, so do not
copy it into the ordinary template accidentally. Agent retrieval uses its existing
search tool; there is no Agent `knowledge_policy` setting.

## Precedence, reimport and frozen records

- `settings-apply` validates and updates supplied **top-level keys**. Omitted keys
  remain unchanged. Supplying `analysis_defaults` replaces that whole nested
  object, not individual nested leaves; include both engines to retain both.
- Browser bulk-run uses Application Settings `analysis_defaults`. Explicit
  `analysis_defaults.knowledge` (including `null` to disable selection) takes
  precedence over deployment `[knowledge].default_build`. If absent, the TOML
  default is used. Applying settings can freeze the resolved Knowledge selection
  into Application Settings; thereafter change it explicitly, not only in TOML.
- Direct `analysis-create --config` and `batch-run` keep their existing explicit
  per-Analysis semantics: they do **not** inherit browser analysis defaults.
  Pass `engine`, `engine_options`, `knowledge` in their own configurations;
  omitted fields use runtime defaults. See [Application](application.md).
- New Analyses freeze resolved inputs, options, model profile, task and Knowledge
  identity. Reimporting settings/endpoints never rewrites old configurations,
  reports, attempts or saved annotations. Scheduling capacities remain operational
  settings, not frozen inference parameters.
- For a new annotation, configured `[annotation].file` wins over embedded
  historical annotation settings, which win over the packaged default. Existing
  annotations keep their saved rubric. Save valid JSON before using the UI;
  restart after changing deployment TOML. A missing/invalid explicitly configured
  form is an error, not a fallback to another form.
- CLI file changes need explicit reimport; restart alone does not apply JSON
  endpoint/reasoning files. Retrying a frozen Analysis does not adopt new defaults;
  create a new Analysis to use them.

## Errors and troubleshooting

Unknown fields, invalid JSON, invalid numeric limits or missing configured files
must be corrected before applying. A failed settings validation leaves persisted
settings unchanged. Keep all three operator JSON types separate: an endpoint file
is not a reasoning file or a per-Analysis file. A live-owner/lock error means stop
the server before CLI mutation; do not remove its lock to bypass ownership.

### Ports

Application UI/API: **8000**. Optional vLLM **or** SGLang example: **8001**.
These model servers are alternatives, not simultaneous services on the same port.
`HOST` / `PORT` overrides on serving scripts remain supported; match the Endpoint
`base_url` to your actual server. `scripts/start.sh --port 8080` changes only the UI.

### Bubblewrap troubleshooting

Install/start performs a bounded, unprivileged namespace probe. Missing or unusable
Bubblewrap produces a notice, but the UI and LLM Reasoning remain available.
Agentic execution requires Linux `bwrap` and usable user namespaces on the execution
host. Ask your host administrator to provide them under the site's policy; AMSAgent
does not install OS packages, request sudo, relax policy or fall back to unrestricted
commands. Run `.venv/bin/python -m amsagent.runtime.readiness` to repeat the probe.
A successful probe checks basic namespace creation, not every future case mount.
