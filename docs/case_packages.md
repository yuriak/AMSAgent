# Case Packages

A Case Package is a single-case **source input** ZIP. A Site Adapter validates it
and builds a PreparedRun. Reasoning engines receive the PreparedRun's clinical
views, never the ZIP, manifest, parsing catalog or raw source records.

## Envelope version 1

```text
case.zip
  manifest.json
  data/<source table>.csv
  data/<source>_columns.csv
```

The manifest has `format: "amsagent-case-package"`, integer `version: 1`,
`source: "mimic" | "alf"`, a string-valued `locator`, an ISO `review_time`, and
`files` mapping each payload path to its lowercase SHA-256 digest. There is no
shared clinical schema or dtype schema in this envelope.

MIMIC locator: `subject_id`, `hadm_id`, `micro_specimen_id`.
ALF locator: `cohort_accession`, `patient_id`, `health_service_journey_id`,
`episode_id`. Each adapter validates source relationships against this locator.
The package time must match the established source-specific reference rule.

```python
from pathlib import Path
from amsagent.case_package import prepare_from_case_package

prepared = prepare_from_case_package(
    Path("case.zip"), output=Path("prepared-case"), max_table_rows=50,
)
```

Locator and reference time come exclusively from the manifest. This API and the
`prepare-package` CLI deliberately have no locator/reference override arguments.
`max_table_rows` only controls MIMIC Markdown presentation; CSVs remain uncapped.

## Original-source exporters

MIMIC uses `MimicSource.read_table(table, subject_id=..., hadm_id=..., ids=...)`.
`BigQueryMimicSource` uses ADC and the original source tables; a
`SqlMimicSource` also adapts existing SQL-callable integrations.
`CsvPackageMimicSource` retrieves semantic tables directly without SQL parsing.

```python
from datetime import datetime
from pathlib import Path
from amsagent.adapters.mimic.bigquery import BigQueryMimicSource
from amsagent.adapters.mimic.package import export_mimic_case_package

export_mimic_case_package(
    BigQueryMimicSource(project="your-billing-project"),
    subject_id=101, hadm_id=201, micro_specimen_id=301,
    review_time=datetime(2026, 1, 3, 12), output=Path("case.zip"),
)
```

Identifiers above are invented. Supply an authorized case and its accepted
reference. Export records are captured from the same source reads as clinical
preparation, before clinical transformations. Dependent stays, lab item IDs and
radiology note IDs are scoped to this case. Source tables are:

- `microbiologyevents`, `patients`, `admissions`, `transfers`, `prescriptions`;
- `discharge`, `icustays`, `vitalsign`, `labevents`, `d_labitems`;
- `radiology`, `radiology_detail`.

All twelve CSVs are present, including empty tables when a domain was not queried.
`mimic_columns.csv` describes source-local parsing. Raw discharge records may be
required for allergy extraction and stay exclusively in the source package.

ALF `WorkbookAlfSource.load()` and `CsvPackageAlfSource.load()` both feed the same
`prepare_case` pipeline. Nine case-scoped canonical source tables are exported
before availability filtering: `cohort`, `anchor_reports`, `microbiology`,
`susceptibilities`, `antibiotics`, `allergies`, `results`, `radiology`, `met_calls`.
Original row identities/order are retained for report/version selection.
`alf_columns.csv` describes their parsing.

```python
from amsagent.adapters.alf.package import export_alf_case_package

export_alf_case_package(
    Path("source.xlsx"), cohort_accession="culture-A",
    review_time=datetime(2026, 1, 3, 12), output=Path("case.zip"),
)
```

Outputs must not already exist. The original source is not modified.
Export requires the corresponding `bigquery` or `excel` extra. Importing an
exported package requires neither optional extra nor source authentication.

## CLI

```bash
python -m amsagent export-mimic --project your-billing-project \
  --subject-id 101 --hadm-id 201 --micro-specimen-id 301 \
  --review-time 2026-01-03T12:00:00 --output case.zip
python -m amsagent export-alf --workbook source.xlsx \
  --cohort-accession culture-A --review-time 2026-01-03T12:00:00 --output case.zip
python -m amsagent prepare-package case.zip --output prepared-case
```

## CSV representation

Payload CSVs are UTF-8 with a header, standard quoting, original row/column
order and multiline text. The source-local column catalog contains
`table,column,dtype,kind`; it is parsing metadata, not a clinical ontology.
Table membership and linkage validation belong to each adapter. The shared
CSV helper only encodes/decodes scalars using a closed list of permitted types.

Ordinary homogeneous columns retain ordinary textual values. Special null
representations are `\N` (None), `\A` (nullable NA), `\T` (NaT), `\F` (NaN).
Literal strings beginning with a backslash are escaped by another backslash.
Mixed object columns use a scalar prefix, e.g. `str:001`, `int:1`,
`decimal:1.2300`. Empty strings and literal `NA` remain strings.
Datetime precision, nullable booleans, large integers, Decimal precision and
quoted multiline text survive transport. The BigQuery `dbdate` source dtype
becomes an object column of Python dates, with values preserved. No arbitrary
pandas CSV inference, pickle or executable type loading is used.

## Validation and bounds

Before preparation, the loader verifies format, locator/time shape, inventory
and checksums, and the adapter validates its payload structure/case relationships.
ZIP contents are read in memory, never extracted over filesystem paths. Reject:
traversal, absolute/non-normalized/Windows paths, nonregular or symlink entries,
encryption, duplicate paths or JSON keys, missing manifest/payload,
undeclared files, invalid checksums, and unsupported source versions/types.

Default bounds: 64 entries including manifest, 128 MiB per file, 512 MiB total
uncompressed, and 1 MiB manifest. `load_case_package` accepts explicit
`PackageLimits` for callers needing tighter bounds. Checksums detect corruption;
they are not signatures or proof of source authenticity.

## Clinical workspace contract

MIMIC exports 17 flat clinical CSVs, a matching clinical summary and Data
Dictionary. See [the exact visible columns](mimic_workspace.md). ALF retains its
ten clinical CSVs and review anchors. Static descriptions/templates ship as
package resources. Both representations follow the same prepared clinical
windows; finer-grained CSV records never authorize broader source access.

Public tests use invented cases; direct and package views must match. Real data
and packages belong outside the public repository under the source's access and
redistribution rules.
