# MIMIC Workspace visible columns

This is the explicit clinical export contract. Files live under `workspace/data/`.
Rows stay within the prepared clinical windows and are uncapped. Internal source
fields are not exported automatically when a source or dataclass adds columns.

## patient.csv

Patient identity and admission/location at the review anchor.

`subject_id`, `hadm_id`, `name`, `age`, `dob_year_estimated`, `gender`, `mrn`, `is_admitted`, `admittime`, `admission_type`, `admission_location`, `current_careunit`, `current_ward`, `current_transfer_id`, `location_reference_time`.

## culture.csv

Current specimen summary.

`micro_specimen_id`, `accession_number`, `spec_type_desc`, `spec_itemid`, `growth`, `growth_detail`, `stain_detail`, `num_species`, `is_polymicrobial`, `commensal_flag`, `blood_drawn`, `collection_time`, `prelim_time`, `final_time`, `coll_to_flag_hours`, `has_prelim_result`, `has_final_result`, `has_susceptibility`.

## culture_details.csv

One organism, test name or comment per row for the current specimen.

`micro_specimen_id`, `kind`, `value`.

## culture_results.csv

Current specimen test results and susceptibility evidence.

`test_seq`, `test_name`, `_sampletime`, `_storetime`, `isolate_num`, `org_name`, `ab_name`, `interpretation`, `dilution_text`, `dilution_value`, `comments`.

## history_summary.csv

Culture history counts and overlap with the current specimen.

`sets_within_24h`, `prev_pos_7days`, `prev_pos_7days_count`, `prev_pos_7days_same_species`, `prev_pos_diff_source_7days`, `prev_pos_diff_source_count_7days`, `prev_pos_6months`, `prev_pos_6months_count`.

## specimens_24h.csv

Blood-culture specimens in the collection-anchored prior 24 hours, including the current set.

`micro_specimen_id`.

## history_cultures.csv

Prior blood cultures, other-source positive cultures and older positive cultures.

`window`, `micro_specimen_id`, `collection_time`, `spec_type_desc`, `status`, `status_reason`, `num_species`, `has_susceptibility`.

## history_details.csv

One organism, test name or comment per historical culture and window.

`window`, `micro_specimen_id`, `kind`, `value`.

## history_ast.csv

Susceptibility results associated with positive historical cultures.

`window`, `micro_specimen_id`, `_sampletime`, `test_seq`, `org_name`, `ab_name`, `interpretation`.

## current_antibiotics.csv

Active antimicrobial regimens at reference time.

`drug`, `dose_val_rx`, `dose_unit_rx`, `route`, `doses_per_24_hrs`, `starttime`, `hours_from_start_to_reference`, `regimen_summary`.

## prior_antibiotic_courses.csv

Prior antimicrobial courses.

`drug`, `route`, `dose_val_rx`, `dose_unit_rx`, `doses_per_24_hrs`, `course_starttime`, `course_stoptime`, `course_duration_days`, `n_rows_merged`, `is_active_at_reference_time`.

## allergy.csv

Recorded allergy extraction and associated note identifier.

`note_id`, `allergies_text`.

## vitals.csv

Observations of the displayed vital variables in the prepared 48-hour window.

`charttime`, `heart_rate`, `sbp`, `dbp`, `mbp`, `resp_rate`, `temperature`, `spo2`.

## labs.csv

WBC and renal results in the prepared 48-hour window.

`_time`, `label`, `lab_group`, `value`, `valuenum`, `flag`, `ref_range_lower`, `ref_range_upper`.

## radiology.csv

Imaging metadata and complete report text in the selected seven-day window.

`charttime`, `storetime`, `note_id`, `note_type`, `description`, `exam_name`, `text`.

## severity.csv

Calculated clinical signals; multi-part values occupy separate ordered rows.

`signal`, `position`, `value`.

## severity_measurements.csv

Latest measurements used for severity calculations.

`measurement`, `time`, `value`.
