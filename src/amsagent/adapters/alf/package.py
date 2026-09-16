"""ALF source-specific canonical tables, before per-case clinical filtering."""

from datetime import datetime
from pathlib import Path

import pandas as pd

from ...case_package import CasePackage, write_case_package
from .._csv_transfer import decode_tables, encode_tables
from .preparation import prepare_case
from .selection import _case_rows
from .source import CASE_KEY_COLUMNS, TABLE_SPECS, WorkbookAlfSource

CATALOG = "alf_columns"


def _validate(frames, accession):
    for name, spec in TABLE_SPECS.items():
        required = set(spec.columns.values()) | {"_source_sheet", "_source_row_number"}
        if not required.issubset(frames[name].columns):
            raise ValueError("Missing ALF source columns")
    cohort = frames["cohort"]
    if len(cohort) != 1 or str(cohort.iloc[0]["cohort_accession"]) != accession:
        raise ValueError("Package must contain exactly the selected case")
    row = cohort.iloc[0]
    for frame in frames.values():
        if len(_case_rows(frame, row)) != len(frame):
            raise ValueError("Unrelated ALF case records")
        if frame["_source_row_number"].duplicated().any():
            raise ValueError("Duplicate source row identity")


class CsvPackageAlfSource:
    def __init__(self, package: CasePackage):
        if package.source != "alf" or set(package.locator) != {
            "cohort_accession",
            *CASE_KEY_COLUMNS,
        }:
            raise ValueError("Invalid ALF locator")
        self.accession = package.locator["cohort_accession"]
        self.frames = decode_tables(package.files, table_names=TABLE_SPECS, catalog_name=CATALOG)
        _validate(self.frames, self.accession)
        row = self.frames["cohort"].iloc[0]
        if any(str(row[key]) != package.locator[key] for key in CASE_KEY_COLUMNS):
            raise ValueError("ALF manifest case mismatch")

    def load(self):
        return {name: frame.copy(deep=True) for name, frame in self.frames.items()}, {
            "source_sheet_names": [spec.source_sheet for spec in TABLE_SPECS.values()]
        }


def export_alf_case_package(source, *, cohort_accession: str, review_time: datetime, output: Path):
    backend = source if hasattr(source, "load") else WorkbookAlfSource(source)
    frames, _ = backend.load()
    bundle = prepare_case(frames, cohort_accession)
    if pd.Timestamp(review_time.replace(tzinfo=None)) != pd.Timestamp(bundle["reference_time"]):
        raise ValueError("Review time must match the selected rapid-report reference")
    cohort = frames["cohort"][
        frames["cohort"]["cohort_accession"].eq(bundle["cohort_accession"])
    ].iloc[0]
    selected = {name: _case_rows(frame, cohort).copy() for name, frame in frames.items()}
    _validate(selected, bundle["cohort_accession"])
    locator = {key: str(cohort[key]) for key in ["cohort_accession", *CASE_KEY_COLUMNS]}
    return write_case_package(
        output,
        source="alf",
        locator=locator,
        review_time=review_time,
        files=encode_tables(selected, catalog_name=CATALOG),
    )
