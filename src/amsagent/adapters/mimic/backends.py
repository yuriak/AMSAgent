"""Semantic retrieval of MIMIC source tables, independent of transport."""

from collections.abc import Callable, Sequence
from typing import Protocol

import pandas as pd

TABLES = {
    **{
        name: "mimiciv_3_1_hosp"
        for name in [
            "microbiologyevents",
            "patients",
            "admissions",
            "transfers",
            "prescriptions",
            "labevents",
            "d_labitems",
        ]
    },
    "icustays": "mimiciv_3_1_icu",
    "vitalsign": "mimiciv_3_1_derived",
    **{name: "mimiciv_note" for name in ["discharge", "radiology", "radiology_detail"]},
}


class MimicSource(Protocol):
    def read_table(
        self, table: str, *, subject_id: int, hadm_id: int, ids: Sequence | None = None
    ) -> pd.DataFrame: ...


class SqlMimicSource:
    """Original SQL-callable support is an explicit backend, not a package parser."""

    def __init__(self, run_sql: Callable[[str], pd.DataFrame]):
        self.run_sql = run_sql

    def read_table(self, table, *, subject_id, hadm_id, ids=None):
        if table not in TABLES:
            raise ValueError("Unsupported MIMIC table")
        if table in {"vitalsign", "d_labitems", "radiology_detail"}:
            if not ids:
                return pd.DataFrame()
            column = {
                "vitalsign": "stay_id",
                "d_labitems": "itemid",
                "radiology_detail": "note_id",
            }[table]
            values = ",".join(
                "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"
                if column == "note_id"
                else str(int(v))
                for v in ids
            )
            where = f"{column} IN ({values})"
        else:
            where = f"subject_id = {int(subject_id)}"
            if table != "patients":
                where += f" AND hadm_id = {int(hadm_id)}"
        return self.run_sql(
            f"SELECT * FROM `physionet-data.{TABLES[table]}.{table}` WHERE {where}"
        ).copy()


def as_source(source):
    return source if hasattr(source, "read_table") else SqlMimicSource(source)


class RecordingMimicSource:
    """Capture exactly the requested source inputs before clinical transformation."""

    def __init__(self, source):
        self.source = as_source(source)
        self.frames = {name: pd.DataFrame() for name in TABLES}

    def read_table(self, table, **request):
        frame = self.source.read_table(table, **request)
        self.frames[table] = frame.copy(deep=True)
        return frame.copy(deep=True)
