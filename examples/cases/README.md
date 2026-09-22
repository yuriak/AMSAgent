# Fictional reference-adapter cases

These two Case Package v1 ZIPs were authored entirely from invented records in
[source_records.py](source_records.py). They are not de-identified patients,
extracted records, or clinical guidance. No private knowledge collection is included.
The short numeric IDs are invented MIMIC-shaped identifiers, not database lookups.

- [MIMIC-format package](packages/mimic.zip): two blood-culture isolates, prior
  blood/urine cultures, susceptibilities, prescriptions, an extracted allergy,
  vital signs, renal/WBC results and radiology. It exercises the MIMIC reference
  Adapter's source tables and its flat CSV workspace.
- [ALF-format package](packages/alf.zip): a blood-culture episode with a related
  rapid-report accession, microbiology/susceptibility history, antimicrobial
  administration, allergy, observations, radiology and MET-call documentation.
  It exercises all ten ALF source tables, including the source-specific reference time.

Both use the invented review clock `2026-01-03 12:00:00`. Preparation preserves
the reference Adapters' clinical filtering and summaries; the examples do not
change those rules. Fictional provenance is documented here, outside model inputs.

## Use

Start the [Application](../../docs/application.md), open **Cases**, upload either
ZIP (or both), select your configured compatible model endpoint, and create an
LLM or Agentic Analysis. After completion, open Review to inspect Patient Context,
Source Data, task annotations and Diagnostics. Agent execution requires Bubblewrap.
No model endpoint is bundled. CLI import:

```bash
amsagent app --deployment amsagent.toml import examples/cases/packages/*.zip
```

## Rebuild

From the repository root, with the `excel` dependency installed:

```bash
python examples/cases/generate.py --output ./rebuilt-cases
```

Use a new output directory. The generator writes invented source tables/workbook
in temporary storage, invokes the real source exporters, normalizes ZIP timestamps,
and prepares/verifies both resulting packages. No Google credentials, network calls,
LLM or database are needed. The same pinned environment yields byte-identical ZIPs.
