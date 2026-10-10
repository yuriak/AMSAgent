# Read-only evidence exports

```bash
amsagent app --deployment amsagent.toml export annotations --format jsonl --output annotations.jsonl
amsagent app --deployment amsagent.toml export annotations --format csv --output annotations.csv
amsagent app --deployment amsagent.toml export annotations --submitted-only --output submitted.jsonl
amsagent app --deployment amsagent.toml export analyses --format jsonl --output analyses.jsonl
amsagent app --deployment amsagent.toml export analyses --format csv --output analyses.csv
```

Outputs must be new files outside the Application root; omitting `--output` writes
to stdout. Direct `--root` is supported too. Exports open SQLite read-only and do
not create/migrate registries, normalize paths, change annotation lifecycles or
reconcile Job states. For a consistent finalized study snapshot, stop Workers
before exporting. Live exports describe the artifacts observed during the command,
not an atomic snapshot of concurrently changing files and database rows.

## Annotations

One row per persisted current annotation, including drafts and explicit submitted
status. Untouched tasks without a saved record do not generate invented rows.
Provenance includes Case/source, Analysis/engine/model, PreparedRun/task digest,
task/annotator, schema ID/version/digest, frozen schema, status, timestamps and
structured response. Legacy lifecycle/status fields remain exactly as stored;
`complete` from an older schema is **not** treated as explicit submission.

JSONL retains the structured schema/response. CSV adds `response.<field-id>`
columns and preserves nested values as JSON. Every CSV row also has `record_json`
with the entire row, including custom responses and explicit nulls. Keep exports
private: annotator identifiers and free text may contain sensitive information.

## Analysis evidence

One row per Analysis, with current Application/Job status, frozen model/build
identity, structural report validity and task coverage, attempt count, failure
category, attempt timing/usage, Agent tools, searches and knowledge passage IDs.
`status` is the current Job/Application projection; `registry_status` preserves the
cached Analysis status and `artifact_status` describes the latest observed Attempt
(or `not_started`). Exports do not reconcile discrepancies.
Per-attempt records retain their evidence/integrity status. Sealed metadata is
verified through the same Review/Diagnostics readers. Diagnostic trace files are
unsealed observational evidence; the export does not elevate them to sealed truth.
Unavailable/corrupt run evidence is marked in `evidence_errors`; missing metrics
remain null (blank CSV, preserved in `record_json`), rather than becoming zero.
A corrupt Analysis configuration fails export explicitly.

- `elapsed_seconds`, `model_calls`, `input_tokens`, `output_tokens`: sums across
  attempts only when every component was recorded. Zero attempts sums to zero.
  A failed attempt without persisted aggregate usage yields null, even if traces
  show partial calls. `attempts` retains those diagnostics separately.
- `search_calls`: executed query records, not proposed LLM queries or relevance
  filter model calls. Incomplete traces yield null; `observed_search_calls` per
  attempt retains the partial observed count; `search_outcomes` counts recorded statuses.
- `tool_calls` and `tool_outcomes`: Agent trajectory count and observed return-code
  outcomes. LLM tool metrics are not applicable. Outcomes need not sum to calls
  when an interrupted action lacks an observation.
- `used_passage_ids`: passages supplied to final LLM reasoning after filtering,
  or returned by the Agent search tool. It means *supplied*, not proven reliance.
- `cited_passage_ids`: CK identifiers appearing in the verified completed report;
  this is a textual reference inventory, not citation correctness assessment.

The exporter performs no clinical evaluation, factuality judging, appropriateness
scoring or cohort selection. Downstream consumers define those policies.

Python callers use `ApplicationService(root, read_only=True)` and
`export_annotations()` / `export_analyses()`; `write_export` serializes the resulting
rows. Read-only services reject administrative writes.

## Completed single-Analysis annotation download

The Analyses list groups rows by Case; each repeated run, engine and endpoint keeps
its own Analysis ID and actions. Choose the current Annotator ID to view saved and
submitted counts. The Review page shows the same counts and updates after submission.

When every task in that Analysis's Task Package is explicitly submitted by that
annotator, Export annotations offers CSV (default) or JSONL. The server independently
checks the exact Analysis + Annotator pair, native report validity and all required
task records. Drafts, missing tasks and legacy inferred-complete records cannot pass
this gate. Downloads preserve schema/response and provenance, in Task Package order,
without altering saved annotations. The HTTP route is
`/analyses/{analysis_id}/annotation-export?annotator_id=ID&format=csv`.

The existing read-only `app export annotations|analyses` CLI and `--submitted-only`
remain the full-cohort export path, including its historical/draft semantics.
