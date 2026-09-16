# Reference Site Adapters

Both adapters return a `PreparedRun` with a Markdown context and a case workspace.
They have source-specific inputs and clinical rules. The reasoning engines consume
these outputs through the same core interface.

Install optional dependencies with `uv sync --extra bigquery --extra excel`.
No local inference framework is required.

## MIMIC-IV

```python
from datetime import datetime
from pathlib import Path
from amsagent.adapters.mimic import prepare_mimic
from amsagent.adapters.mimic.bigquery import BigQueryMimicSource

source = BigQueryMimicSource(project="your-billing-project")
prepared = prepare_mimic(
    source,
    subject_id=101,
    hadm_id=201,
    micro_specimen_id=301,
    review_time=datetime(2026, 1, 3, 12),
    output=Path("prepared-case"),
    max_table_rows=50,
)
```

The identifiers and timestamp above are illustrative. Supply your authorized
case locator and its reference time. Authentication uses Google Application
Default Credentials; credentials are never stored in the prepared case.
The project needs access to the configured PhysioNet BigQuery datasets.
`BigQueryMimicSource` accepts a `maximum_bytes_billed` query budget.

For offline operation, use a semantic `MimicSource` or a Case Package. Existing
callables taking SQL and returning a pandas DataFrame remain supported through
the explicit `SqlMimicSource` backend. Retrieval uses MIMIC-IV 3.1 hospital/ICU/derived tables and MIMIC notes.
Medication context comes from prescriptions; vital signs come from derived
vitalsign records. The adapter retains source-specific history, allergy,
observation, imaging and severity calculations.

The caller reference must match the specimen's final time, falling back to
preliminary then collection time. A mismatch raises `ValueError`; the adapter
does not silently select another specimen or change its reference rules.
The default Markdown row cap is 50, with the current specimen table retaining
its established minimum cap of 50. Set `max_table_rows` explicitly when a larger
presentation is required. Prepared domain records in the workspace are uncapped.

Workspace: 17 explicitly projected clinical CSVs, a clinical summary matching
compiled context, and a Data Dictionary. Organism/test/comment lists use separate
rows. See [exact columns](mimic_workspace.md) and [Case Package I/O](case_packages.md).
Discharge/death/destination fields, raw discharge notes, and unrelated internal
source fields are excluded; the accepted extracted allergy text is retained.

## ALF workbook

```python
from datetime import datetime
from pathlib import Path
from amsagent.adapters.alf import prepare_alf

prepared = prepare_alf(
    Path("source.xlsx"),
    cohort_accession="culture-A",
    review_time=datetime(2026, 1, 3, 12),
    output=Path("prepared-case"),
)
```

The workbook contains the source sheets `anchor_bsi_epi`, `anchor_reports`,
`micro_all`, `susceptibilities`, `abx`, `allergies`, `vital-results`, `radiology`
and `met_call`. Source column definitions are explicit in `alf/source.py`.
Case linkage uses patient, health-service journey and episode identifiers.
The selected accession must resolve uniquely. The case must have one distinct
canonical flagged rapid report; its document time must equal the report anchor.
The caller review time must match that reference. A related report accession
may differ from the case accession.

Workspace: cohort, anchor reports, microbiology, susceptibilities, antibiotics,
allergies, vitals, laboratory results, radiology and MET calls in ten CSV files,
plus clinical review anchors in JSON and a Data Dictionary. Source-row audit and
preparation diagnostics stay outside the workspace in `source_audit.json`.

## Time and output handling

Timezone information is optional. Selection compares the supplied wall-clock
fields without timezone conversion; PreparedRun retains the supplied timestamp
representation. Use each source's clinical clock. Existing source-specific
lookbacks and anchors are retained.

Output must be a new directory. Both views are derived from one loaded snapshot.
The public tests use invented source-shaped data and deterministic reasoning
backends. Restricted extracts and patient outputs should be kept outside the
source checkout and are not distributed with the package.
