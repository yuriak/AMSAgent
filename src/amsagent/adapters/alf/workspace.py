"""Export the ALF clinical tables, keeping source audit outside the workspace."""

from importlib.resources import files
from pathlib import Path

import pandas as pd
from jinja2 import Environment, StrictUndefined

from .workspace_fields import AGENT_TABLE_SPECS, LAB_RESULT_TYPE_SET


def export_table(bundle, spec):
    if spec.source_table == "cohort":
        records = [dict(bundle["cohort"])]
        admit = records[0].get("episode_admit_datetime")
        if admit is not None and pd.Timestamp(admit) > pd.Timestamp(bundle["reference_time"]):
            records[0]["episode_admit_datetime"] = None
    else:
        records = [dict(row) for row in bundle["safe_tables"][spec.source_table]]
    if spec.subset:
        is_lab = spec.subset == "laboratory_results"
        records = [
            row for row in records if (row.get("result_type") in LAB_RESULT_TYPE_SET) == is_lab
        ]
    columns = list(
        dict.fromkeys(("_source_sheet", "_source_row_number", *spec.columns, *spec.sort_columns))
    )
    frame = pd.DataFrame.from_records(records).reindex(columns=columns)
    if not frame.empty:
        frame = frame.sort_values(list(spec.sort_columns), kind="mergesort", na_position="last")
    frame = frame.reset_index(drop=True)
    mapping = [
        {
            "id": i,
            "source_sheet": row.get("_source_sheet"),
            "source_row_number": row.get("_source_row_number"),
        }
        for i, row in enumerate(frame.to_dict(orient="records"), 1)
    ]
    visible = frame.reindex(columns=list(spec.columns)).copy()
    visible.insert(0, "id", range(1, len(visible) + 1))
    return visible, mapping


def write_workspace(bundle: dict, workspace: Path) -> dict:
    (workspace / "data").mkdir(parents=True)
    audit = {}
    for spec in AGENT_TABLE_SPECS:
        frame, mapping = export_table(bundle, spec)
        frame.to_csv(workspace / "data" / spec.filename, index=False)
        audit[spec.filename] = mapping
    template = files(__package__).joinpath("resources/data_dictionary.md.j2").read_text()
    dictionary = (
        Environment(undefined=StrictUndefined, autoescape=False)
        .from_string(template)
        .render(specs=AGENT_TABLE_SPECS)
    )
    (workspace / "DATA_DICTIONARY.md").write_text(dictionary, encoding="utf-8")
    return audit
