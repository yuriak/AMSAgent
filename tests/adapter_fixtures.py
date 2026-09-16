# ruff: noqa: DTZ001 -- source-local clocks are deliberately supported
"""Invented source-shaped clinical records; no extracted patient data."""

import re
from datetime import datetime
from decimal import Decimal

import pandas as pd

REVIEW = datetime(2026, 1, 3, 12)


def mimic_source(*, sparse=False):
    micro = {
        "subject_id": 101,
        "hadm_id": 201,
        "micro_specimen_id": 301,
        "charttime": "2026-01-02 12:00",
        "chartdate": "2026-01-02",
        "storetime": "2026-01-03 12:00",
        "spec_type_desc": "BLOOD CULTURE",
        "spec_itemid": 700,
        "test_seq": 1,
        "test_name": "BLOOD CULTURE",
        "test_itemid": 701,
        "org_name": "Escherichia coli",
        "org_itemid": 800,
        "ab_name": "CEFTRIAXONE",
        "ab_itemid": 801,
        "interpretation": "S",
        "dilution_text": "<=1",
        "dilution_value": 1,
        "dilution_comparison": "<=",
        "comments": "Growth in aerobic bottle",
        "isolate_num": 1,
    }
    tables = {
        "microbiologyevents": pd.DataFrame(
            [
                micro,
                {**micro, "org_name": "Klebsiella pneumoniae", "org_itemid": 802, "isolate_num": 2},
                {
                    **micro,
                    "micro_specimen_id": 302,
                    "charttime": "2026-01-01 12:00",
                    "chartdate": "2026-01-01",
                    "storetime": "2026-01-02 08:00",
                },
                {
                    **micro,
                    "micro_specimen_id": 303,
                    "spec_type_desc": "URINE",
                    "charttime": "2026-01-01 13:00",
                    "chartdate": "2026-01-01",
                    "storetime": "2026-01-02 09:00",
                },
            ]
        ),
        "patients": pd.DataFrame(
            [{"subject_id": 101, "gender": "F", "anchor_age": 50, "anchor_year": 2026}]
        ),
        "admissions": pd.DataFrame(
            [
                {
                    "subject_id": 101,
                    "hadm_id": 201,
                    "admittime": "2026-01-01",
                    "dischtime": "2026-01-10",
                    "admission_type": "URGENT",
                    "admission_location": "EMERGENCY ROOM",
                }
            ]
        ),
        "transfers": pd.DataFrame(
            [
                {
                    "transfer_id": 401,
                    "intime": "2026-01-01",
                    "outtime": "2026-01-10",
                    "careunit": "Medical ICU",
                }
            ]
        ),
        "prescriptions": pd.DataFrame(
            [
                {
                    "drug": "Ceftriaxone",
                    "drug_type": "MAIN",
                    "route": "IV",
                    "starttime": "2026-01-02",
                    "stoptime": "2026-01-05",
                    "dose_val_rx": "2",
                    "dose_unit_rx": "g",
                    "doses_per_24_hrs": 1,
                },
                {
                    "drug": "Vancomycin",
                    "drug_type": "MAIN",
                    "route": "IV",
                    "starttime": "2026-01-01",
                    "stoptime": "2026-01-02",
                    "dose_val_rx": "1",
                    "dose_unit_rx": "g",
                    "doses_per_24_hrs": 2,
                },
            ]
        ),
        "discharge": pd.DataFrame(
            [
                {
                    "note_id": "note-501",
                    "charttime": "2026-01-10",
                    "storetime": "2026-01-10",
                    "text": "Allergies:\nPenicillin: rash\nHistory:\nRecorded illness.",
                }
            ]
        ),
        "icustays": pd.DataFrame(
            [{"stay_id": 601, "intime": "2026-01-01", "outtime": "2026-01-05"}]
        ),
        "vitalsign": pd.DataFrame(
            [
                {
                    "stay_id": 601,
                    "charttime": "2026-01-03 10:00",
                    "heart_rate": 110,
                    "sbp": 95,
                    "dbp": 60,
                    "mbp": 64,
                    "resp_rate": 24,
                    "temperature": Decimal("38.500000000"),
                    "spo2": 91,
                }
            ]
        ),
        "labevents": pd.DataFrame(
            [
                {
                    "itemid": 901,
                    "charttime": "2026-01-03 10:00",
                    "storetime": "2026-01-03 11:00",
                    "value": "14",
                    "valuenum": 14,
                    "valueuom": "K/uL",
                    "flag": "abnormal",
                },
                {
                    "itemid": 902,
                    "charttime": "2026-01-03 10:00",
                    "storetime": "2026-01-03 11:00",
                    "value": "2.1",
                    "valuenum": 2.1,
                    "valueuom": "mg/dL",
                    "flag": "abnormal",
                },
            ]
        ),
        "d_labitems": pd.DataFrame(
            [
                {
                    "itemid": 901,
                    "label": "White Blood Cells",
                    "fluid": "Blood",
                    "category": "Hematology",
                },
                {"itemid": 902, "label": "Creatinine", "fluid": "Blood", "category": "Chemistry"},
            ]
        ),
        "radiology": pd.DataFrame(
            [
                {
                    "note_id": "note-701",
                    "charttime": "2026-01-03 09:00",
                    "storetime": "2026-01-03 11:00",
                    "text": "Chest radiograph: left basal opacity.",
                }
            ]
        ),
        "radiology_detail": pd.DataFrame(
            [{"note_id": "note-701", "field_name": "exam_name", "field_value": "CHEST"}]
        ),
    }
    if sparse:
        tables = {
            name: frame.iloc[:0].copy()
            if name not in {"microbiologyevents", "patients", "admissions"}
            else frame
            for name, frame in tables.items()
        }
    calls = []

    def query(sql):
        table = re.search(r"FROM `[^`]+\.([^`.]+)`", sql).group(1)
        calls.append(table)
        return tables[table].copy()

    query.tables = tables
    query.calls = calls
    return query


def alf_workbook(path):
    from amsagent.adapters.alf.source import TABLE_SPECS

    common = {
        "patient_id": "patient-A",
        "health_service_journey_id": "journey-A",
        "episode_id": "episode-A",
        "anchor_cult": "2026-01-02 12:00",
        "anchor_rast": "2026-01-03 12:00",
    }
    tables = {
        "anchor_bsi_epi": [
            dict(
                **common,
                health_service_start_datetime="2026-01-01",
                health_service_end_datetime="2026-01-10",
                episode_type="Inpatient",
                episode_start_datetime="2026-01-01",
                episode_end_datetime="2026-01-10",
                episode_admit_datetime="2026-01-01",
                positive_org="Escherichia coli",
                accession_number="culture-A",
                collect_unit="Medicine",
                collect_ward="Ward A",
            )
        ],
        "anchor_reports": [
            dict(
                **common,
                anchor_accession_number="culture-B",
                type="Rapid susceptibility",
                status="Auth (Verified)",
                document_date="2026-01-03 12:00",
                blob_text="Escherichia coli\nCeftriaxone (S)",
                anchor_rast_flag=True,
                gram_stain_flag=False,
                contamination_flag=False,
            )
        ],
        "micro_all": [
            dict(
                **common,
                cult_accession_number="history-A",
                cult_collect_datetime="2026-01-01 12:00",
                cult_verified_datetime="2026-01-02 09:00",
                cult_organism="Escherichia coli",
                cult_type="Blood Culture",
                cult_specimen="Blood",
            )
        ],
        "susceptibilities": [
            dict(
                **common,
                accession_number="history-A",
                collect_datetime="2026-01-01 12:00",
                organism="Escherichia coli",
                abx="Ceftriaxone",
                sus_outcome="S",
                VALID_FROM_DT_TM="2026-01-02",
                VALID_UNTIL_DT_TM="2026-02-01",
                UPDT_CNT=1,
            )
        ],
        "abx": [
            dict(
                **common,
                abx_name="Ceftriaxone",
                abx_admin_dt="2026-01-03 08:00",
                abx_ordered_dt="2026-01-02",
                abx_dose=2,
                abx_doseunit="g",
                abx_route="IV",
                FREQUENCY="Daily",
                active_at_rast=True,
                COMPLETE_DATETIME=None,
            )
        ],
        "allergies": [
            dict(
                **common,
                allergy_name="Penicillin",
                allergy_noted_date="2025-01-01",
                allergy_severity="Mild",
                allergy_reaction_notes="Rash",
            )
        ],
        "vital-results": [
            dict(
                **common,
                results_datetime="2026-01-03 10:00",
                type="WBC",
                result="14",
                upperlimit=11,
                lowerlimit=4,
                normalcy="High",
            ),
            dict(
                **common,
                results_datetime="2026-01-03 10:00",
                type="Heart Rate Monitored",
                result="110",
                upperlimit=100,
                lowerlimit=60,
                normalcy="High",
            ),
        ],
        "radiology": [
            dict(
                **common,
                radiology_datetime="2026-01-03 09:00",
                radiology_verified_datetime="2026-01-04",
                TYPE="Chest radiograph",
                radiology_substring="Later report text.",
            )
        ],
        "met_call": [
            dict(
                **common,
                met_call_doc_datetime="2026-01-03 10:00",
                met_call_doc_verified_datetime="2026-01-03 11:00",
                doc_title="MET Call",
                STATUS="Verified",
                met_call_sepsis_flag=True,
            )
        ],
    }
    frames = {
        spec.source_sheet: pd.DataFrame(tables[spec.source_sheet]).reindex(
            columns=list(spec.columns)
        )
        for spec in TABLE_SPECS.values()
    }
    with pd.ExcelWriter(path) as writer:
        for name, frame in frames.items():
            frame.to_excel(writer, sheet_name=name, index=False)
    return frames
