# AMSAgent

AMSAgent is an end-to-end framework for blood-culture review and antimicrobial stewardship.

## Development setup

Use Python 3.12 and [uv](https://docs.astral.sh/uv/):

```bash
uv python install 3.12
uv sync --locked --managed-python --extra bigquery --extra excel
```

See [environment setup](docs/environment.md) for dependency groups, Google
authentication, and cluster use. BigQuery and Excel extras are not needed for
the synthetic core demonstration.

## Run the synthetic core

```bash
uv run --locked --extra bigquery --extra excel python -m amsagent demo \
  --engine both --output ./demo-output
```

Use a new output directory on each invocation. The command prepares one invented
case and executes two independent Analysis Runs from the same PreparedRun:

```text
Synthetic source + caller's case/specimen/time
  → Synthetic Site Adapter → PreparedRun
      ├─ Compiled Patient Context → LLM Reasoning Engine
      └─ Case Workspace          → Agentic Reasoning Engine
  → Clinical Review Report → shared parser / structural validator
```

Both engines must produce all 24 canonical tasks (M1–M6, E1–E10, F1–F8).
Inspect `prepared/prepared.json`, `runs/llm/report.md`, `runs/agentic/report.md`,
and each Run's `result.json` beneath the output directory. Agent inspection
artifacts are under `runs/agentic/attempts/0001/workspace/scratch/`.

**This milestone uses deterministic test backends.** They consume real synthetic
input artifacts and exercise different execution paths, but perform no clinical
reasoning and make no model calls. Reports are software-contract demonstrations,
not clinical assessments. No credentials, network, GPU, database, parent
repository, or Slurm installation is needed to run the example.

## Develop and verify

After activating `.venv`:

```bash
python -m pytest -q
ruff check src tests
ruff format --check src tests
uv build
```

The project is a normal `src/amsagent` package. Task, instruction and example
resources are included in the wheel; `python -m amsagent demo` also works outside
the source checkout after installation.

See [core contracts and Python usage](docs/core.md) and the
[synthetic example](examples/synthetic/README.md). Real Site Adapters, model/API
backends, untrusted agent execution, Clinical Knowledge/RAG, application services,
clinician UI and clinical evaluation are deferred.
