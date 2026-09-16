# Core contracts — Milestone 1

## Scope

This core demonstrates preparation, both reasoning modes, complete report
production and shared structural validation using synthetic data. Real clinical
inference is not implemented. The bundled deterministic backends are explicitly
test implementations, not models or evidence of clinical quality.

## Package responsibilities

| Module | Responsibility |
|---|---|
| `preparation` | Immutable metadata, fixed input inventory and PreparedRun integrity |
| `adapters.synthetic` | Caller-selected synthetic case preparation and availability filtering |
| `tasks` | Single canonical task resource, clinical considerations and resource loading |
| `reports` | Document-first report, parsed sections and engine-independent structural validation |
| `engines.llm` | Case-level orchestration, bounded task concurrency, task retries and report assembly |
| `engines.agentic` | Per-attempt workspace materialization and case-level runner invocation |
| `execution` | Run identity, attempt lifecycle, report validation and result artifacts |
| `testing.backends` | Deterministic test backends, with no external services |
| `demo` / `__main__` | Thin executable synthetic example |

Core preparation/task/report modules do not import a specific Adapter or engine.
The demo is a caller that explicitly selects its Adapter and two engines.

## Canonical clinical tasks

`resources/tasks/blood_culture.json` is the single normalized clinical task
resource. Version 1.0.0 preserves the approved M1–M6, E1–E10 and F1–F8 question
text and clinical considerations. It includes both the syndrome and source
questions and does not require a Clinical Knowledge collection.

Engine execution instructions are separate Markdown resources. The Agent's
`TASKS.md` is generated from the same TaskPackage used by the LLM engine; it is
not a second maintained task definition. A task-package content digest is bound
to each Analysis Run. Changes to the approved clinical text should be reviewed
and versioned deliberately. The package does not define a clinical ontology,
dependency graph or mandatory reasoning workflow.

## Preparation and workspace ownership

Adapters can use different invocation signatures. `prepare_synthetic` is one
source-specific function, not a required universal Adapter API. A future Adapter
can render its own files and call `seal_prepared_run` with the common output
roles and preparation provenance.

The synthetic caller supplies source, case ID, specimen ID and timezone-aware
review time. The Adapter validates those locators; it does not discover a cohort
or choose a trigger. It applies its own simple `available_at <= review_time`
rule once and renders both views from the result. This is not a universal EHR
timestamp rule. Missing domains remain unavailable.

PreparedRun has content-derived identity, Adapter identity/version, opaque
source locator provenance, review time, a CompiledPatientContext path, a
CaseWorkspace descriptor and file hashes. Paths in stored metadata are relative,
so an intact prepared directory can be relocated and loaded with
`PreparedRun.load(path)`. `verify()` detects changed, added, deleted or symlinked
input files. This detects accidental input changes; it is not cryptographic
authentication of an untrusted producer.

The prepared workspace supplies source files and a non-empty Data Dictionary.
Source formats and filenames are Adapter-specific. This milestone reserves
`TASKS.md`, `INSTRUCTIONS.md`, `scratch/` and `ANALYSIS.md` for engine execution;
the prepared input should not occupy these paths.

Every Agent Execution Attempt copies the prepared workspace into its own
directory and adds task/instruction files and empty scratch space. A later Run
or retry never reuses previous scratch or generated reports. Fixed copied input
files are checked after execution, and PreparedRun is checked before and after
either engine. Outputs cannot be placed inside the prepared directory.

These checks are **not a sandbox**. Only trusted deterministic Python runners
are used here. Python/Bash tools for untrusted model-generated code, process
isolation and Bubblewrap integration are deferred.

## Engine boundaries

Both engines expose a case-level asynchronous `execute` interface and an
EngineIdentity. Execute them through RunExecutor to bind identity, verify inputs,
record attempts and validate their final report.

The LLM engine receives a `TaskBackend` whose `complete(TaskRequest)` returns a
TaskResponse. Requests contain the same compiled context, the current canonical
task and LLM instructions. They never contain previously generated answers.
Concurrency is bounded, transient task failures can be retried, and results are
assembled in canonical order regardless of completion order. Failed/cancelled
case execution cancels and awaits outstanding task jobs.

The Agentic engine receives an `AgentRunner` whose `run(AgentRequest)` operates
on a workspace and writes the complete `ANALYSIS.md`. It is invoked once per
case-level attempt, not as 24 trajectories. Its report is not assembled from
LLM-engine output. The deterministic runner reads the dictionary, tasks,
instructions and source files, writes `scratch/inspection.json`, and produces
a complete report whose fingerprint depends on the inspected inputs.

Real model integration can implement these two backend boundaries without
changing the TaskPackage or report contract. Backends must expose a stable
identity covering their model/configuration; meaningful configuration changes
require a new Analysis Run. Credentials must not be embedded in identity or
report metadata. Clinical Knowledge remains a future optional capability, with
no required retrieval calls, tools, schemas or citations in this milestone.

## Reports and structural validation

The producer format is Markdown with `## M1. <canonical question>` task headings
and free-form bodies. A title/preamble is allowed. `validate_report` preserves
the original text and returns ordered sections, task coverage and typed issues.
Line spans are one-based, with an exclusive end line.

The parser uses CommonMark block structure rather than counting regex matches
through arbitrary Markdown. Supported task headers are top-level ATX headings
(levels 1–6), with optional `Question` prefix and common separator punctuation.
Headings inside code, lists, blockquotes or HTML comments are not task sections.
A non-task heading at the same or shallower depth ends a section; deeper
subheadings remain within its body. Setext task headings are rejected.

Missing, duplicate, empty, unknown or out-of-order tasks fail validation. An
answer cannot consist only of a title, whitespace, comments or separators.
Question-title drift is a warning while the task ID retains its canonical
association. The engines' standard output uses the full canonical titles.

No universal clinical subfields, citation syntax, clinical correctness checks or
LLM judge are imposed. Structural validity means the supported report format is
parseable; it is not a claim of clinical validity or browser HTML sanitization.

## Analysis Runs and Execution Attempts

RunExecutor reserves a unique Run directory and binds one PreparedRun, engine
identity and TaskPackage digest. It manages attempts only in the current
process; files are audit artifacts, not a database or persistent scheduler.

- `BackendUnavailable` is an explicit retryable backend/infrastructure failure.
- A cancelled attempt is recorded and cancellation is re-raised to the caller.
- An explicit retry uses the same Run ID and a fresh attempt directory.
- Engine-internal task retries are telemetry, not separate Execution Attempts.
- Input-integrity and report-validation failures are terminal in this milestone.
- Successful report validation completes the Run; re-execution is rejected.
- A deliberate rerun or changed configuration requires a new Run.
- Existing output directories are never overwritten, including across processes.

There is no automatic case retry loop, cross-process resume, job queue, Slurm
integration or crash-recovery protocol. The executor expects exclusive ownership
of its output directory. A process/storage failure during artifact publication
requires inspection and a new Run; crash-atomic persistence is deferred.

Artifacts:

```text
prepared/
  prepared.json
  context.md
  workspace/DATA_DICTIONARY.md
  workspace/data/case.json
runs/<run-id>/
  run.json
  attempts/0001/
    attempt.json
    candidate.md             # when an engine returned a complete candidate
    workspace/               # Agentic path only
  report.md                  # only after successful structural validation
  result.json                # completed Run metadata
```

Metadata includes IDs, hashes, engine/configuration identity, task-package
version/digest, timing, validation issues, usage when available, and activity.
Unknown token usage is `null`. On backend failure, counters not returned by the
engine are also unavailable; they are not fabricated. Exception payloads are
excluded from metadata to avoid leaking backend credentials or endpoints;
failure category and exception type identify the boundary that failed.

## Python usage

For the bundled example:

```python
import asyncio
from pathlib import Path
from amsagent.demo import run_demo

summary = asyncio.run(run_demo(Path("demo-output"), engine="both"))
assert all(run["status"] == "completed" for run in summary["runs"])
```

To execute another Run from an existing prepared snapshot:

```python
import asyncio
from pathlib import Path
from amsagent.preparation import PreparedRun
from amsagent.tasks import load_task_package
from amsagent.engines.llm import LLMReasoningEngine
from amsagent.testing.backends import DeterministicTaskBackend
from amsagent.execution import RunExecutor

prepared = PreparedRun.load(Path("demo-output/prepared"))
tasks = load_task_package()
engine = LLMReasoningEngine(DeterministicTaskBackend())
executor = RunExecutor(Path("additional-runs"))
run = executor.create_run(prepared, engine, tasks)
attempt = asyncio.run(executor.execute(run, prepared, engine, tasks))
assert attempt.status == "completed"
```

## Deferred work

Real MIMIC/ALF adapters, API model backends, untrusted execution runtimes, RAG,
clinical evaluation, final citation syntax, UI/annotation, REST, persistent state
and cluster orchestration remain outside this milestone. Neither test backend
depends on these services or the private parent workspace.
