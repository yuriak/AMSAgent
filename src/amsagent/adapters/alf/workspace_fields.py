"""Clinical columns and identifier relationships in the ALF workspace."""

from dataclasses import asdict, dataclass

from .fields import LAB_RESULT_TYPES


@dataclass(frozen=True)
class AgentTableSpec:
    source_table: str
    filename: str
    columns: tuple[str, ...]
    sort_columns: tuple[str, ...]
    description: str
    column_descriptions: dict[str, str]
    subset: str | None = None

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


COMMON_RESULT_COLUMNS = (
    "observed_at",
    "result_type",
    "result_value",
    "upper_limit",
    "lower_limit",
    "normalcy",
)
COMMON_RESULT_DESCRIPTIONS = {
    "observed_at": "Recorded observation/result time.",
    "result_type": "Source result type.",
    "result_value": "Recorded result value.",
    "upper_limit": "Recorded upper reference limit, when available.",
    "lower_limit": "Recorded lower reference limit, when available.",
    "normalcy": "Recorded normalcy label, when available.",
}
AGENT_TABLE_SPECS = (
    AgentTableSpec(
        source_table="cohort",
        filename="cohort.csv",
        columns=(
            "patient_id",
            "health_service_journey_id",
            "episode_id",
            "episode_type",
            "health_service_start_datetime",
            "episode_start_datetime",
            "episode_admit_datetime",
            "cohort_accession",
            "anchor_cult",
            "collection_unit",
            "collection_ward",
        ),
        sort_columns=("cohort_accession",),
        description="Case and encounter identifiers plus the anchor-culture collection context.",
        column_descriptions={
            "patient_id": "Recorded patient identifier; not a patient name, date of birth, or MRN label.",
            "health_service_journey_id": "Recorded health-service journey identifier.",
            "episode_id": "Recorded episode identifier.",
            "episode_type": "Recorded episode type.",
            "health_service_start_datetime": "Recorded start of the health-service journey.",
            "episode_start_datetime": "Recorded start of the episode.",
            "episode_admit_datetime": "Recorded admission time.",
            "cohort_accession": "Stable case accession for the current anchor culture.",
            "anchor_cult": "Anchor-culture collection time.",
            "collection_unit": "Recorded collection unit, when available.",
            "collection_ward": "Recorded collection ward, when available.",
        },
    ),
    AgentTableSpec(
        source_table="anchor_reports",
        filename="anchor_reports.csv",
        columns=(
            "report_accession",
            "report_type",
            "report_status",
            "document_datetime",
            "report_text",
        ),
        sort_columns=(
            "document_datetime",
            "report_accession",
            "report_status",
            "_source_row_number",
        ),
        description="Issued report sequence for the current anchor culture up to the current review.",
        column_descriptions={
            "report_accession": "Accession carried by the report; it may be adjacent to the stable cohort accession.",
            "report_type": "Recorded report type.",
            "report_status": "Recorded report status.",
            "document_datetime": "Report issuance/document time, not instrument positivity time.",
            "report_text": "Issued report text, including current culture and rapid-AST evidence when present.",
        },
    ),
    AgentTableSpec(
        source_table="microbiology",
        filename="microbiology.csv",
        columns=(
            "culture_accession",
            "collected_at",
            "verified_at",
            "organism",
            "culture_type",
            "specimen",
        ),
        sort_columns=("collected_at", "verified_at", "culture_accession", "_source_row_number"),
        description="Other or historical positive microbiology available at the current review.",
        column_descriptions={
            "culture_accession": "Accession of the historical/other culture.",
            "collected_at": "Culture collection time.",
            "verified_at": "Time the positive microbiology result became verified/available.",
            "organism": "Organism reported for this historical/other culture.",
            "culture_type": "Recorded culture type.",
            "specimen": "Recorded specimen for this historical/other culture.",
        },
    ),
    AgentTableSpec(
        source_table="susceptibilities",
        filename="susceptibilities.csv",
        columns=(
            "susceptibility_accession",
            "collected_at",
            "organism",
            "antibiotic",
            "outcome",
            "valid_from",
        ),
        sort_columns=(
            "collected_at",
            "valid_from",
            "susceptibility_accession",
            "organism",
            "antibiotic",
            "_source_row_number",
        ),
        description="Historical susceptibility results linked to the historical microbiology records.",
        column_descriptions={
            "susceptibility_accession": "Historical culture accession to which this result belongs.",
            "collected_at": "Collection time of the historical culture.",
            "organism": "Historical isolate organism.",
            "antibiotic": "Antibiotic tested for that historical isolate.",
            "outcome": "Reported susceptibility outcome.",
            "valid_from": "Time from which the historical result was available.",
        },
    ),
    AgentTableSpec(
        source_table="antibiotics",
        filename="antibiotics.csv",
        columns=(
            "antibiotic_name",
            "administered_at",
            "ordered_at",
            "dose",
            "dose_unit",
            "route",
            "frequency",
            "active_at_rast",
            "completed_at",
        ),
        sort_columns=("administered_at", "ordered_at", "antibiotic_name", "_source_row_number"),
        description="Recorded antibiotic administrations and medication state at the current review.",
        column_descriptions={
            "antibiotic_name": "Recorded antibiotic name.",
            "administered_at": "Recorded administration time.",
            "ordered_at": "Recorded order time, when available.",
            "dose": "Recorded administered dose.",
            "dose_unit": "Recorded dose unit.",
            "route": "Recorded administration route.",
            "frequency": "Source-recorded frequency.",
            "active_at_rast": "Recorded MAR-derived active-at-review flag.",
            "completed_at": "Recorded completion time, when available.",
        },
    ),
    AgentTableSpec(
        source_table="allergies",
        filename="allergies.csv",
        columns=("allergy_name", "noted_at", "severity", "reaction_notes"),
        sort_columns=("noted_at", "allergy_name", "_source_row_number"),
        description="Active drug-allergy records available at the current review.",
        column_descriptions={
            "allergy_name": "Recorded allergen/drug name.",
            "noted_at": "Time the allergy was recorded.",
            "severity": "Recorded severity, when available.",
            "reaction_notes": "Recorded reaction details, when available.",
        },
    ),
    AgentTableSpec(
        source_table="results",
        filename="vitals.csv",
        columns=COMMON_RESULT_COLUMNS,
        sort_columns=("observed_at", "result_type", "_source_row_number"),
        description="Available vital-sign observations not classified as laboratory-result types.",
        column_descriptions=COMMON_RESULT_DESCRIPTIONS,
        subset="vitals",
    ),
    AgentTableSpec(
        source_table="results",
        filename="laboratory_results.csv",
        columns=COMMON_RESULT_COLUMNS,
        sort_columns=("observed_at", "result_type", "_source_row_number"),
        description="Available laboratory results, including WBC, creatinine, eGFR, and related tests.",
        column_descriptions=COMMON_RESULT_DESCRIPTIONS,
        subset="laboratory_results",
    ),
    AgentTableSpec(
        source_table="radiology",
        filename="radiology.csv",
        columns=("performed_at", "verified_at", "report_type", "report_text"),
        sort_columns=("performed_at", "verified_at", "report_type", "_source_row_number"),
        description="Radiology examinations and reports available at the current review.",
        column_descriptions={
            "performed_at": "Recorded examination/performance time.",
            "verified_at": "Recorded report verification time, when available.",
            "report_type": "Recorded examination/report type.",
            "report_text": "Report text when available.",
        },
    ),
    AgentTableSpec(
        source_table="met_calls",
        filename="met_calls.csv",
        columns=(
            "documented_at",
            "verified_at",
            "document_title",
            "document_status",
            "is_sepsis_likely",
        ),
        sort_columns=("documented_at", "verified_at", "document_title", "_source_row_number"),
        description="MET Call and Code Blue document metadata available at the current review.",
        column_descriptions={
            "documented_at": "Recorded document time.",
            "verified_at": "Recorded verification time.",
            "document_title": "Recorded document title.",
            "document_status": "Recorded document status.",
            "is_sepsis_likely": "Recorded sepsis-likely flag.",
        },
    ),
)
AGENT_TABLE_BY_FILENAME = {spec.filename: spec for spec in AGENT_TABLE_SPECS}
LAB_RESULT_TYPE_SET = frozenset(LAB_RESULT_TYPES)
