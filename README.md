# AMSAgent

AMSAgent is an end-to-end framework for blood-culture review and antimicrobial stewardship.

## Development setup

Use Python 3.12 and [uv](https://docs.astral.sh/uv/):

```bash
uv python install 3.12
uv sync --locked --managed-python
```

Optional source-adapter dependencies can be added when needed:

```bash
uv sync --locked --managed-python --extra bigquery --extra excel
```

See [environment setup](docs/environment.md) for dependency groups and cluster notes.

## Run the bundled example

```bash
uv run --locked python -m amsagent demo --engine both --output ./demo-output
```

Use a new output directory on each invocation. The command prepares one example case and executes two independent Analysis Runs from the same PreparedRun:

```text
source + caller-selected case/specimen/time
  → Site Adapter → PreparedRun
      ├─ Compiled Patient Context → LLM Reasoning Engine
      └─ Case Workspace          → Agentic Reasoning Engine
  → Clinical Review Report → shared parser / structural validator
```

Both paths produce all 24 clinical task sections (M1–M6, E1–E10, F1–F8).

Inspect `prepared/prepared.json`, `runs/llm/report.md`, `runs/agentic/report.md`, and each Run's `result.json` beneath the output directory.

## Develop and verify

```bash
python -m pytest -q
ruff check src tests
ruff format --check src tests
uv build
```

The project uses a normal `src/amsagent` package layout. Task, instruction and example resources are included in the wheel, and `python -m amsagent demo` works outside a source checkout after installation.

See [core contracts and Python usage](docs/core.md) and the [bundled example](examples/synthetic/README.md).

See [MIMIC and ALF reference adapters](docs/adapters.md) for source-specific Python APIs, workspace contents and reference-time behavior. See [Clinical Knowledge build, retrieval and engine integration](docs/knowledge.md). The persistent local Application Service is described below; the management Web UI is available. Unified clinical review, native annotation and execution diagnostics are available; deployment-specific model serving remains external.

See [real model runtime](docs/runtime.md) for LiteLLM, mini-SWE-agent, Bubblewrap and knowledge-enabled execution.

## Persistent local application

See [Application Service, CLI and HTTP](docs/application.md) for multi-package
import, immutable Analyses, concurrent local workers and restart recovery.
`amsagent app --root ./application batch-run --config batch.json cases/` operates
without an HTTP server; `amsagent app --root ./application serve` runs the local API.

The Application now includes a browser management UI for uploading Case Packages,
submitting analyses, monitoring execution and configuring model endpoints. Open an Analysis
to review its complete report, inspect source data, annotate tasks and view execution diagnostics. Run
`amsagent app --root ./application serve` and open `http://127.0.0.1:8000/`.
The installed wheel serves the UI without Node. See [Application guide](docs/application.md)
and [frontend development](frontend/README.md).
