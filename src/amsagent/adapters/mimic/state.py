from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


@dataclass
class AnchorTimes:
    collect: Any = None
    prelim: Any = None
    final: Any = None


@dataclass
class BCxCoreContext:
    accession_number: Any = None
    spec_type_desc: Any = None
    spec_itemid: Any = None

    test_name_list: list[str] | None = None
    comments_list: list[str] | None = None

    growth: Any = None
    growth_detail: Any = None
    stain_detail: Any = None

    organism_list: list[str] | None = None
    num_species: int | None = None
    is_polymicrobial: bool | None = None
    commensal_flag: Any = None
    blood_drawn: Any = None

    collection_time: Any = None
    storetime: Any = None
    charttime: Any = None
    prelim_time: Any = None
    final_time: Any = None
    coll_to_flag_hours: float | None = None

    has_prelim_result: bool | None = None
    has_final_result: bool | None = None
    has_susceptibility: bool | None = None

    result_rows: pd.DataFrame | None = None
    organism_rows: pd.DataFrame | None = None
    susceptibility_rows: pd.DataFrame | None = None


@dataclass
class BCxHistoryContext:
    sets_within_24h: int | None = None
    set_specimen_ids_24h: list[Any] | None = None

    prev_pos_7days: bool | None = None
    prev_pos_7days_count: int | None = None
    prev_pos_7days_species: list[str] | None = None
    prev_pos_7days_same_species: bool | None = None

    prev_pos_diff_source_7days: bool | None = None
    prev_pos_diff_source_count_7days: int | None = None
    prev_pos_diff_source_list_7days: list[dict[str, Any]] | None = None

    prev_pos_6months: bool | None = None
    prev_pos_6months_count: int | None = None
    prev_pos_6months_list: list[dict[str, Any]] | None = None

    prev_pos_7days_ast_rows: pd.DataFrame | None = None
    prev_pos_6months_ast_rows: pd.DataFrame | None = None


@dataclass
class PatientAdmissionContext:
    name: Any = None
    age: Any = None
    dob: Any = None
    dob_year_estimated: Any = None
    gender: Any = None
    mrn: Any = None

    is_admitted: bool | None = None
    admittime: Any = None
    dischtime: Any = None
    deathtime: Any = None
    admission_type: Any = None
    admission_location: Any = None
    discharge_location: Any = None

    current_unit: Any = None
    current_ward: Any = None
    current_careunit: Any = None
    current_transfer_id: Any = None
    location_reference_time: Any = None


@dataclass
class AntibioticContext:
    reference_time: Any = None

    current: pd.DataFrame | None = None
    current_count: int | None = None
    current_list: list[dict[str, Any]] | None = None

    prior_raw: pd.DataFrame | None = None
    prior_count: int | None = None
    prior_list: list[dict[str, Any]] | None = None

    prior_courses: pd.DataFrame | None = None
    prior_courses_count: int | None = None
    prior_courses_list: list[dict[str, Any]] | None = None

    prior_courses_negative_duration_count: int | None = None
    prior_courses_negative_duration_indices: list[Any] | None = None


@dataclass
class AllergyContext:
    has_data: bool = False
    allergies_present: bool | None = None
    allergies_text: Any = None
    note_id: Any = None
    note_time: Any = None


@dataclass
class VitalSignsContext:
    reference_time: Any = None
    lookback_hours: float | None = None
    has_icu_stay: bool | None = None
    has_data: bool | None = None
    window_48h: pd.DataFrame | None = None


@dataclass
class LabsContext:
    reference_time: Any = None
    lookback_hours: float | None = None
    has_data: bool | None = None
    window_48h: pd.DataFrame | None = None
    window_48h_with_labels: pd.DataFrame | None = None
    wcc_renal_window_48h: pd.DataFrame | None = None


@dataclass
class RadiologyContext:
    reference_time: Any = None
    lookback_days: float | None = None
    has_data: bool | None = None
    window: pd.DataFrame | None = None
    detail_window: pd.DataFrame | None = None
