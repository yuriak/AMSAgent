"""Lossless scalar CSV mechanics; table contracts are owned by each source adapter.

A source-local column catalog lives in the CSV payload, never the ZIP envelope.
No pandas CSV type inference or executable dtype deserialization is used.
"""

import csv
import io
import math
from datetime import date, datetime
from decimal import Decimal
from threading import Lock

import numpy as np
import pandas as pd

KINDS = {"str", "int", "float", "decimal", "bool", "datetime", "date"}
DTYPES = (
    {"object", "string", "bool", "boolean", "float32", "float64", "Float32", "Float64", "dbdate"}
    | {f"{prefix}{bits}" for prefix in ["int", "uint", "Int", "UInt"] for bits in [8, 16, 32, 64]}
    | {f"datetime64[{unit}]" for unit in ["s", "ms", "us", "ns"]}
)
_CSV_LIMIT_LOCK = Lock()


def _kind(value):
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, Decimal):
        return "decimal"
    if isinstance(value, (datetime, pd.Timestamp)):
        return "datetime"
    if isinstance(value, date):
        return "date"
    if isinstance(value, str):
        return "str"
    raise ValueError(f"Unsupported CSV scalar type: {type(value).__name__}")


def _null(value):
    if value is None:
        return r"\N"
    if value is pd.NA:
        return r"\A"
    if value is pd.NaT:
        return r"\T"
    if isinstance(value, (float, np.floating)) and math.isnan(value):
        return r"\F"
    return None


def _encode(value, kind):
    null = _null(value)
    if null is not None:
        return null
    own = _kind(value)
    if own in {"datetime", "date"}:
        text = value.isoformat()
    elif own == "bool":
        text = "true" if value else "false"
    else:
        text = str(value)
    if kind == "mixed":
        return own + ":" + text
    return "\\" + text if text.startswith("\\") else text


def _decode(text, kind):
    nulls = {r"\N": None, r"\A": pd.NA, r"\T": pd.NaT, r"\F": float("nan")}
    if text in nulls:
        return nulls[text]
    if kind == "mixed":
        kind, separator, text = text.partition(":")
        if not separator or kind not in KINDS:
            raise ValueError("Invalid mixed scalar encoding")
    elif text.startswith("\\\\"):
        text = text[1:]
    if kind == "str":
        return text
    if kind == "int":
        return int(text)
    if kind == "float":
        return float(text)
    if kind == "decimal":
        return Decimal(text)
    if kind == "bool":
        if text not in {"true", "false"}:
            raise ValueError("Invalid CSV boolean")
        return text == "true"
    if kind == "datetime":
        return pd.Timestamp(text)
    if kind == "date":
        return date.fromisoformat(text)
    raise ValueError("Invalid CSV scalar type")


def _csv(rows):
    stream = io.StringIO(newline="")
    csv.writer(stream, lineterminator="\n").writerows(rows)
    return stream.getvalue().encode("utf-8")


def encode_tables(frames, *, catalog_name):
    files = {}
    catalog = [["table", "column", "dtype", "kind"]]
    for table, frame in frames.items():
        if not frame.columns.is_unique or not all(isinstance(c, str) and c for c in frame.columns):
            raise ValueError("Invalid source column names")
        kinds = []
        for column in frame.columns:
            dtype = str(frame[column].dtype)
            if dtype not in DTYPES:
                raise ValueError(f"Unsupported source CSV dtype: {dtype}")
            observed = {_kind(v) for v in frame[column].tolist() if _null(v) is None}
            kind = next(iter(observed)) if len(observed) == 1 else "mixed" if observed else "str"
            kinds.append(kind)
            catalog.append([table, column, dtype, kind])
        rows = [list(frame.columns)]
        rows.extend(
            [_encode(v, k) for v, k in zip(row, kinds, strict=True)]
            for row in frame.itertuples(index=False, name=None)
        )
        files[f"data/{table}.csv"] = _csv(rows)
    files[f"data/{catalog_name}.csv"] = _csv(catalog)
    return files


def decode_tables(files, *, table_names, catalog_name):
    expected = {f"data/{name}.csv" for name in [*table_names, catalog_name]}
    if set(files) != expected:
        raise ValueError("Source package has missing or unexpected tables")

    def rows(name):
        raw = files[f"data/{name}.csv"]
        # Clinical notes can exceed csv's 128 KiB default. The ZIP layer already
        # bounds payload bytes. Restore the process-wide parser setting afterward.
        with _CSV_LIMIT_LOCK:
            previous = csv.field_size_limit()
            try:
                csv.field_size_limit(max(previous, len(raw)))
                return list(csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True))
            except (csv.Error, UnicodeError) as exc:
                raise ValueError("Invalid source CSV") from exc
            finally:
                csv.field_size_limit(previous)

    catalog = rows(catalog_name)
    if not catalog or catalog[0] != ["table", "column", "dtype", "kind"]:
        raise ValueError("Invalid source column catalog")
    specs = {table: [] for table in table_names}
    for row in catalog[1:]:
        if len(row) != 4:
            raise ValueError("Invalid source column description")
        table, column, dtype, kind = row
        if table not in specs or dtype not in DTYPES or kind not in KINDS | {"mixed"}:
            raise ValueError("Invalid source CSV parsing specification")
        if column in [s[0] for s in specs[table]]:
            raise ValueError("Duplicate source column")
        specs[table].append((column, dtype, kind))
    frames = {}
    for table, spec in specs.items():
        raw = rows(table)
        columns = [s[0] for s in spec]
        if not raw or raw[0] != columns or any(len(row) != len(columns) for row in raw[1:]):
            raise ValueError("Source CSV columns/row width mismatch")
        series = {}
        for i, (column, dtype, kind) in enumerate(spec):
            values = [_decode(row[i], kind) for row in raw[1:]]
            if dtype.startswith("datetime64"):
                series[column] = pd.Series(pd.to_datetime(values), dtype=dtype)
            else:
                series[column] = pd.Series(values, dtype="object" if dtype == "dbdate" else dtype)
        frames[table] = pd.DataFrame(series)
    return frames
