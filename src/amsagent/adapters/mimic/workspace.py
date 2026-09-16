"""Explicit clinical projections; internal state is never serialized wholesale."""

import json
from importlib.resources import files
from pathlib import Path

import pandas as pd
from jinja2 import Environment, StrictUndefined

SCHEMA = json.loads(files(__package__).joinpath("resources/workspace_schema.json").read_text())


def _record(obj, columns):
    return {name: getattr(obj, name, None) for name in columns if hasattr(obj, name)}


def _project(frame, columns):
    return (pd.DataFrame() if frame is None else frame).reindex(columns=columns).copy()


def clinical_tables(snapshot):
    s = snapshot
    tables = {}
    tables["patient"] = pd.DataFrame(
        [
            {
                "subject_id": s.subject_id,
                "hadm_id": s.hadm_id,
                **_record(s.patient, SCHEMA["patient"]["columns"]),
            }
        ]
    )
    tables["culture"] = pd.DataFrame(
        [{"micro_specimen_id": s.micro_specimen_id, **_record(s.bcx, SCHEMA["culture"]["columns"])}]
    )
    details = []
    for kind, values in [
        ("organism", s.bcx.organism_list),
        ("test", s.bcx.test_name_list),
        ("comment", s.bcx.comments_list),
    ]:
        details.extend(
            {"micro_specimen_id": s.micro_specimen_id, "kind": kind, "value": v}
            for v in values or []
        )
    tables["culture_details"] = pd.DataFrame(details)
    tables["culture_results"] = _project(s.bcx.result_rows, SCHEMA["culture_results"]["columns"])
    tables["history_summary"] = pd.DataFrame(
        [_record(s.history, SCHEMA["history_summary"]["columns"])]
    )
    tables["specimens_24h"] = pd.DataFrame(
        {"micro_specimen_id": s.history.set_specimen_ids_24h or []}
    )
    summaries = []
    history_details = []
    prior = s._raw.get("micro_prev_bcx_7d")
    if prior is not None and not prior.empty:
        for sid, group in prior.groupby("micro_specimen_id"):
            status, reason = s._derive_specimen_status(group)
            row = {
                "window": "blood_7d",
                "micro_specimen_id": sid,
                "collection_time": group["_sampletime"].min(),
                "spec_type_desc": s._first_nonnull(group["spec_type_desc"])
                if "spec_type_desc" in group
                else None,
                "status": status,
                "status_reason": reason,
                "num_species": len(s._safe_unique_str_list(group["org_name"]))
                if "org_name" in group
                else 0,
                "has_susceptibility": bool("ab_name" in group and group["ab_name"].notna().any()),
            }
            summaries.append(row)
            for kind, column in [
                ("organism", "org_name"),
                ("test", "test_name"),
                ("comment", "comments"),
            ]:
                history_details.extend(
                    {"window": "blood_7d", "micro_specimen_id": sid, "kind": kind, "value": v}
                    for v in (s._safe_unique_str_list(group[column]) if column in group else [])
                )
    for window, records in [
        ("other_7d", s.history.prev_pos_diff_source_list_7days),
        ("positive_183d", s.history.prev_pos_6months_list),
    ]:
        for record in records or []:
            summaries.append(
                {"window": window, **{k: v for k, v in record.items() if k != "species"}}
            )
            history_details.extend(
                {
                    "window": window,
                    "micro_specimen_id": record["micro_specimen_id"],
                    "kind": "organism",
                    "value": v,
                }
                for v in record.get("species", [])
            )
    tables["history_cultures"] = pd.DataFrame(summaries)
    tables["history_details"] = pd.DataFrame(history_details)
    ast = []
    for window, frame in [
        ("blood_7d", s.history.prev_pos_7days_ast_rows),
        ("positive_183d", s.history.prev_pos_6months_ast_rows),
    ]:
        selected = _project(frame, [c for c in SCHEMA["history_ast"]["columns"] if c != "window"])
        selected.insert(0, "window", window)
        ast.append(selected)
    tables["history_ast"] = pd.concat(ast, ignore_index=True)
    tables["current_antibiotics"] = s.antibiotics.current
    tables["prior_antibiotic_courses"] = s.antibiotics.prior_courses
    tables["allergy"] = pd.DataFrame(
        [{"note_id": s.allergy.note_id, "allergies_text": s.allergy.allergies_text}]
    )
    tables["vitals"] = s.vitals.window_48h
    tables["labs"] = s.labs.wcc_renal_window_48h
    radiology = s.radiology.window
    radiology = pd.DataFrame() if radiology is None else radiology.copy()
    text = next((col for col in ["text", "report", "note_text"] if col in radiology), None)
    if text and text != "text":
        radiology["text"] = radiology[text]
    tables["radiology"] = radiology
    signals = []
    for name, value in s._compute_unwellness_signals()["summary_items"]:
        values = value if isinstance(value, (list, tuple)) else [value]
        signals.extend(
            {"signal": name, "position": i, "value": s._fmt_scalar(v)}
            for i, v in enumerate(values, 1)
        )
    tables["severity"] = pd.DataFrame(signals)
    tables["severity_measurements"] = pd.DataFrame(
        [
            {"measurement": name, "time": v.get("time"), "value": v.get("value")}
            for name, v in s._latest_clinical_measurements().items()
        ]
    )
    return {name: _project(tables[name], spec["columns"]) for name, spec in SCHEMA.items()}


def write_workspace(snapshot, context: str, workspace: Path):
    (workspace / "data").mkdir(parents=True)
    for name, frame in clinical_tables(snapshot).items():
        frame.to_csv(workspace / "data" / f"{name}.csv", index=False)
    template = files(__package__).joinpath("resources/data_dictionary.md.j2").read_text()
    dictionary = (
        Environment(undefined=StrictUndefined, autoescape=False)
        .from_string(template)
        .render(tables=SCHEMA)
    )
    (workspace / "DATA_DICTIONARY.md").write_text(dictionary, encoding="utf-8")
    (workspace / "clinical_summary.md").write_text(context, encoding="utf-8")
