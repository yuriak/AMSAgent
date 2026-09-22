# Core contracts

## Scope

The current core establishes preparation, both reasoning paths, complete report production and shared structural validation with a public-safe example. Real Site Adapters and model backends attach to these contracts without changing the core task/report abstractions.

## Package responsibilities

| Module | Responsibility |
|---|---|
| `preparation` | Immutable metadata, fixed input inventory and PreparedRun integrity |
| `adapters.synthetic` | Public-safe example preparation and availability filtering |
| `tasks` | Single clinical task resource and engine-specific instruction loading |
| `reports` | Document-first report parsing and engine-independent structural validation |
| `engines.llm` | Case-level orchestration with task-level execution |
| `engines.agentic` | Per-attempt workspace materialization and case-level runner invocation |
| `execution` | Analysis Run identity, Execution Attempt lifecycle and result artifacts |
| `knowledge` | Manual frozen knowledge snapshots and shared BM25/dense/RRF retrieval |
| `testing.backends` | Deterministic local test backends |
| `demo` / `__main__` | Thin executable example |

Core preparation/task/report modules do not import a specific Site Adapter or reasoning engine.

## Clinical task resource

`resources/tasks/blood_culture.json` is the single normalized clinical task resource. Version `1.2.0` contains M1–M6, E1–E10 and F1–F8. The clinical questions state what must be assessed; they do not specify whether a model should rely on parameter knowledge, retrieval, another reasoning stage, or another task answer.

LLM and Agent instructions are separate resources. The Agent's `TASKS.md` is generated from the same task resource used by the LLM path. A task-resource digest is bound to each Analysis Run so deliberate clinical wording changes are traceable.

## Preparation and workspace ownership

Site Adapters may use different invocation signatures. They converge only after producing both reasoning-facing representations and calling `seal_prepared_run`.

The example caller supplies source, case ID, specimen ID and review time. The example Adapter validates those locators, applies its own availability rule once, and renders both the Compiled Patient Context and Case Workspace from the same snapshot.

PreparedRun uses content-derived identity, relative artifact paths and file hashes. `verify()` detects changed, added, deleted or symlinked input files. Every Agent Execution Attempt receives a fresh workspace copy, and generated output is kept outside the fixed PreparedRun.

## Model-facing information boundary

System orchestration and evaluation metadata are not model inputs. Compiled Patient Context, Agent workspace documentation, task text, engine instructions and report templates should contain only information needed to perform the blood-culture review.

Do not expose implementation terms such as PreparedRun, Analysis Run, Execution Attempt, engine topology, backend identity, benchmark/demo state, retry policy, task-isolation policy, or whether Clinical Knowledge/RAG is enabled. Run IDs, configuration hashes and similar metadata stay in sidecars/artifacts that are not supplied to the model.

Patient-specific missingness may be represented when it is part of the available record. Development notes about dataset defects, adapter coverage or implementation limitations do not belong in model-facing artifacts.

## Engine boundaries

Both reasoning engines expose a case-level asynchronous `execute` interface and an `EngineIdentity` used only by orchestration/metadata.

The LLM engine receives a `TaskBackend`; each request contains the current clinical task, the same Compiled Patient Context and LLM instructions. Requests do not contain previously generated task answers.

The Agentic engine receives an `AgentRunner`; each attempt gets a Case Workspace plus the task list and Agent instructions and writes one complete `ANALYSIS.md`.

These internal architecture facts are intentionally not described to the tested model in its prompt or workspace.

## Reports and structural validation

The producer format is Markdown with one section per task. `validate_report` checks task presence, uniqueness, ordering, non-empty bodies and parseability. It does not judge clinical correctness.

System/run metadata remains separate from clinical prose.

## Analysis Runs and Execution Attempts

`RunExecutor` binds one PreparedRun, engine identity and task digest into an Analysis Run. Infrastructure retries can create multiple Execution Attempts under the same unfinished Run. A completed Run is immutable; deliberate re-execution or meaningful configuration changes require a new Run.

The executor supports explicit cross-process loading of verified existing Runs through
`load_run`. Retryable histories retain Attempt numbering; completed/non-retryable
Runs remain terminal. It is not itself a scheduler. See [Application Service](application.md).

## Deferred work

Reference MIMIC/ALF adapters, Case Packages and shared Clinical Knowledge retrieval are implemented. See [knowledge integration](knowledge.md) for staged task calls, Agent read-only documents, search tools and separate provenance. The persistent local [Application Service](application.md) provides registry, workers
and CLI/HTTP interfaces. Management, clinical Review, Annotation and Diagnostics are implemented; cluster
orchestration remains external. Portable deployment and read-only exports are
described in [deployment](deployment.md) and [exports](exports.md).

## Real model runtime

See [runtime configuration and execution](runtime.md) for the real LiteLLM task backend and mini-SWE-agent runner. Agent runtime traces are stored outside the Case Workspace.
