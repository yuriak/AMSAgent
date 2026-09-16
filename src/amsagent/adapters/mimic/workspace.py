"""Clinical domain records and summaries from a single MIMIC snapshot."""

from dataclasses import fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from ...preparation import canonical_json

DOMAINS = (
    "anchor",
    "bcx",
    "history",
    "patient",
    "antibiotics",
    "allergy",
    "vitals",
    "labs",
    "radiology",
)
INTERNAL_FIELDS = {
    "prior_courses_negative_duration_count",
    "prior_courses_negative_duration_indices",
}


def clinical_value(value):
    if is_dataclass(value):
        return {
            f.name: clinical_value(getattr(value, f.name))
            for f in fields(value)
            if f.name not in INTERNAL_FIELDS
        }
    if isinstance(value, pd.DataFrame):
        return {
            "columns": list(value.columns),
            "records": [clinical_value(row) for row in value.to_dict(orient="records")],
        }
    if isinstance(value, dict):
        return {str(k): clinical_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clinical_value(v) for v in value]
    if value is None or value is pd.NaT or value is pd.NA:
        return None
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, np.generic):
        return clinical_value(value.item())
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


def write_workspace(snapshot, context: str, workspace: Path):
    (workspace / "data").mkdir(parents=True)
    dictionary = [
        "# Data Dictionary",
        "",
        "`clinical_summary.md` presents the culture, patient, medication, observation and imaging findings.",
        "The JSON files contain clinical domain facts and record tables. A table has `columns` and `records`.",
        "Null denotes an unavailable value; empty record lists denote no records in the selected domain window.",
        "Identifiers link records: subject_id identifies the patient, hadm_id the admission, micro_specimen_id the culture, stay_id the ICU stay, and note_id the note.",
        "`charttime` (or `chartdate`) is the recorded collection/observation time; `storetime` is the recorded result update time.",
        "`_sampletime` is charttime with chartdate fallback; `_storetime` is the parsed result update time.",
        "Microbiology `ab_name` and `interpretation` are the tested antibiotic and susceptibility interpretation; dilution fields preserve reported quantitative results.",
        "Prescription dose_val_rx, dose_unit_rx, route and doses_per_24_hrs describe dose, unit, route and frequency; starttime/stoptime describe the prescription interval.",
        "Lab itemid links labels and units; value/valuenum preserve recorded text/numeric results. Vital units: heart_rate in beats/min, resp_rate in breaths/min, sbp/dbp/mbp in mmHg, temperature in degrees Celsius and spo2 in percent.",
        "`intime`/`outtime` delimit a stay or transfer; reference_time is the domain review anchor. Lookback values specify the selected window.",
        "`_time` is the observation time used for lab selection; lab_group labels the reported WBC/renal grouping.",
        "Current medications and merged prior courses are separate; course start/end, duration and rows_merged describe the recorded prescription intervals.",
        "Microbiology test_seq identifies the test sequence; org_name and isolate_num identify the organism and isolate. Comments retain report text.",
        "Radiology text is in window.records; detail_window records link to the same note_id and provide field_name/field_value details.",
        "Decimal-valued results may be JSON strings to preserve all recorded digits.",
        "",
    ]
    descriptions = {
        "anchor": "Collection, preliminary and final culture times.",
        "bcx": "Current culture specimen facts, organisms, comments, result rows and susceptibility rows.",
        "history": "Culture-set counts, prior positive cultures, other-source cultures and historical AST.",
        "patient": "Patient identity, admission status and selected hospital location.",
        "antibiotics": "Current prescriptions, prior prescriptions and merged courses with their timing.",
        "allergy": "Extracted allergy text and the originating note identifier and time.",
        "vitals": "Vital observations in the selected reference window.",
        "labs": "Laboratory records, labelled records, and WBC/renal records in the selected reference window.",
        "radiology": "Radiology notes and associated detail records in the selected reference window.",
    }
    for domain in DOMAINS:
        payload = clinical_value(getattr(snapshot, domain))
        (workspace / "data" / (domain + ".json")).write_text(
            canonical_json(payload) + "\n", encoding="utf-8"
        )
        dictionary.extend([f"## data/{domain}.json", "", descriptions[domain], ""])
    (workspace / "clinical_summary.md").write_text(context, encoding="utf-8")
    (workspace / "DATA_DICTIONARY.md").write_text("\n".join(dictionary), encoding="utf-8")
