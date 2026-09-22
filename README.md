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

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From a standalone checkout:

```bash
uv python install 3.12
uv sync --locked --managed-python --extra excel --extra knowledge
source .venv/bin/activate
cp amsagent.example.toml amsagent.toml
amsagent app --deployment amsagent.toml init
amsagent app --deployment amsagent.toml serve
```

Open `http://127.0.0.1:8000/`. The wheel includes the production frontend;
Node is only needed to develop/rebuild it. Linux local processes/POSIX locks are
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
amsagent app --deployment amsagent.toml import examples/cases/packages/*.zip
amsagent app --deployment amsagent.toml list cases
amsagent app --deployment amsagent.toml export annotations --format csv --output annotations.csv
amsagent app --deployment amsagent.toml export analyses --format jsonl --output analyses.jsonl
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
