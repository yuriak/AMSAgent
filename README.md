# AMSAgent

AMSAgent is an end-to-end framework for blood-culture review and antimicrobial
stewardship. It prepares clinical records, runs either task-level LLM reasoning
or a case-level tool-using Agent, and provides one browser interface for reviewing
reports, source evidence and clinician annotations.

```text
Case Package / source records → Site Adapter → PreparedRun
  ├─ Compiled Patient Context → LLM Reasoning
  └─ Case Workspace          → Agentic Reasoning
           ↓
Clinical Review Report → shared structural validation → Review / Annotation
```

Both engines answer the same 24 tasks (M1–M6, E1–E10, F1–F8). Optional Clinical
Knowledge uses a frozen, separately built collection. Model serving is external:
provide an available OpenAI-compatible endpoint. No GPU, Torch, local vLLM
inference or model-server management is required by this package.

## Install and start

On Linux with Bash, Git, a bootstrap Python (`python3`) and network access:

```bash
git clone https://github.com/yuriak/AMSAgent.git
cd AMSAgent
bash scripts/install.sh
bash scripts/start.sh
```

The installer puts uv/managed Python in `.tools/`, the locked base environment in
`.venv/`, and download/runtime caches in `.cache/`. It seeds `amsagent.toml` and the
editable `configs/annotation.json` only when missing. Re-running preserves site edits.
**You must provide your own OpenAI-compatible LLM endpoint** and configure it in
Settings. No model weights or model server are installed, downloaded or started.

Optional capabilities remain opt-in: pass `--extra knowledge`, `--extra excel`,
`--extra bigquery` or `--extra bigquery-storage` to `install.sh` as needed. Keep the
same desired extra flags when repeating installation. Developers may still use
normal `uv sync --locked` and `python -m amsagent` workflows.

Open `http://127.0.0.1:8000/`. The wheel includes the production frontend;
Node is only needed to develop/rebuild it.
Use `bash scripts/start.sh --deployment /path/site.toml --port 8001` for a custom
configuration/port; it always binds loopback. Linux local processes/POSIX locks are
required; Agent tool execution additionally requires working **Bubblewrap**.
LLM reasoning does not initialize the Agent runtime.

1. In **Settings**, add your compatible model endpoint and served model name.
2. In **Cases**, upload the fictional
   [MIMIC and ALF example ZIPs](examples/cases/README.md).
3. Select cases and run an LLM or Agentic Analysis.
4. Open the completed Analysis to read Patient Context and Report, inspect Source
   Data and knowledge citations, and annotate tasks. **Save and Leave** preserves
   drafts; **Submit** records explicit submission. Diagnostics exposes execution
   evidence and saves/leaves annotation editing before switching modes.

The incoming Case Package is copied into managed storage. Every Analysis freezes
its inputs and model settings; changing presets affects new Analyses. The server
schedules queued work with global and endpoint-specific capacity limits.

## CLI and exports

The same service supports direct commands and blocking batch execution:

```bash
.venv/bin/amsagent app --deployment amsagent.toml import examples/cases/packages/*.zip
.venv/bin/amsagent app --deployment amsagent.toml list cases
.venv/bin/amsagent app --deployment amsagent.toml export annotations --format csv --output annotations.csv
.venv/bin/amsagent app --deployment amsagent.toml export analyses --format jsonl --output analyses.jsonl
```

Mutating standalone CLI commands require the server to be stopped; use browser/API
operations while it owns the root. Exports are read-only. See the [Application
CLI/API guide](docs/application.md) for endpoint configuration, Analysis creation,
submission and batch execution.

## Guides

| Topic | Guide |
| --- | --- |
| Dependencies, BigQuery authentication | [Environment](docs/environment.md) |
| Portable paths, configuration, existing-root migration | [Deployment](docs/deployment.md) |
| Contracts, Python API, model-facing boundaries | [Core](docs/core.md) |
| MIMIC/ALF preparation and Case Package contracts | [Adapters](docs/adapters.md) |
| CPU FastEmbed knowledge builds and retrieval | [Clinical Knowledge](docs/knowledge.md) |
| LLM/Agent runtime and compatible API settings | [Runtime](docs/runtime.md) |
| Management, Review, Source, Annotation, Diagnostics | [Application](docs/application.md) |
| CSV/JSONL evidence semantics | [Exports](docs/exports.md) |
| Fictional packages and reproducible generation | [Examples](examples/cases/README.md) |
| Frontend development | [Frontend](frontend/README.md) |

## Scope and limitations

This is a research/demo system, not an autonomous clinical decision-maker.
Structural validation establishes report consumability, not clinical correctness.
Generation, retrieval and citation errors remain possible. Clinicians must review
outputs against the underlying records. Reference Adapters preserve source-specific
clinical semantics; they do not define a universal hospital schema.

The local Application has no authentication/RBAC, distributed scheduler, study
assignment manager, comparison UI or offline Review package. Keep clinical storage,
exports, credentials and licensed knowledge material private. Serve through an
appropriately controlled deployment. Model-server lifecycle, network tunnels and
institution-specific integration remain external. Move deployments only when stopped.

## Development

```bash
python -m pytest -q
ruff check src tests examples/cases
ruff format --check src tests examples/cases
uv build
```

Public tests use fictional data and controlled model substitutes. A separate
[deterministic core example](examples/synthetic/README.md) is available through
`amsagent demo`; it does not call a real endpoint and is not the clinical workflow
shown above. No mock OpenAI server is distributed as a user deployment component.

## License

AMSAgent is released under the [Apache License, Version 2.0](LICENSE).
