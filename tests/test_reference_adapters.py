import json
from datetime import timedelta

import pandas as pd
import pytest
from adapter_fixtures import REVIEW, alf_workbook, mimic_source

from amsagent.adapters.alf import prepare_alf
from amsagent.adapters.mimic import prepare_mimic
from amsagent.preparation import PreparedRun


def prepare_source(source_name, tmp_path):
    if source_name == "mimic":
        return prepare_mimic(
            mimic_source(),
            subject_id=101,
            hadm_id=201,
            micro_specimen_id=301,
            review_time=REVIEW,
            output=tmp_path / "prepared",
        )
    source = tmp_path / "source.xlsx"
    alf_workbook(source)
    return prepare_alf(
        source, cohort_accession="culture-A", review_time=REVIEW, output=tmp_path / "prepared"
    )


def test_mimic_preserves_clinical_domains(tmp_path):
    source = mimic_source()
    result = prepare_mimic(
        source,
        subject_id=101,
        hadm_id=201,
        micro_specimen_id=301,
        review_time=REVIEW,
        output=tmp_path / "prepared",
    )
    context = result.context.read(result.root)
    for fact in [
        "Escherichia coli",
        "Klebsiella pneumoniae",
        "Ceftriaxone",
        "Vancomycin",
        "Penicillin: rash",
        "left basal opacity",
        "Medical ICU",
        "SIRS",
        "qSOFA",
    ]:
        assert fact in context
    assert "prescriptions" in source.calls and "vitalsign" in source.calls
    assert "chartevents" not in source.calls and "emar" not in source.calls
    culture = json.loads((result.root / "workspace/data/bcx.json").read_text())
    assert culture["num_species"] == 2
    assert culture["has_susceptibility"] is True
    assert (
        json.loads((result.root / "workspace/data/allergy.json").read_text())["allergies_text"]
        == "Penicillin: rash"
    )
    assert PreparedRun.load(result.root) == result


def test_alf_adjacent_report_and_workspace_partition(tmp_path):
    result = prepare_source("alf", tmp_path)
    context = result.context.read(result.root)
    assert "related accession culture-B" in context
    assert "Ceftriaxone (S)" in context
    assert "Penicillin" in context
    assert "Clinical Severity" not in context
    tables = result.root / "workspace/data"
    assert len(list(tables.glob("*.csv"))) == 10
    assert len(pd.read_csv(tables / "vitals.csv")) == 1
    assert len(pd.read_csv(tables / "laboratory_results.csv")) == 1
    rad = pd.read_csv(tables / "radiology.csv")
    assert len(rad) == 1 and rad.report_text.isna().all()
    assert "Later report text" not in context
    assert (result.root / "source_audit.json").is_file()
    assert not (result.root / "workspace/source_audit.json").exists()
    assert PreparedRun.load(result.root) == result


@pytest.mark.parametrize("source_name", ["mimic", "alf"])
def test_reference_mismatch_fails_without_changing_source_time(tmp_path, source_name):
    with pytest.raises(ValueError, match="Review time must match"):
        if source_name == "mimic":
            prepare_mimic(
                mimic_source(),
                subject_id=101,
                hadm_id=201,
                micro_specimen_id=301,
                review_time=REVIEW + timedelta(hours=1),
                output=tmp_path / "out",
            )
        else:
            source = tmp_path / "source.xlsx"
            alf_workbook(source)
            prepare_alf(
                source,
                cohort_accession="culture-A",
                review_time=REVIEW + timedelta(hours=1),
                output=tmp_path / "out",
            )
    assert not (tmp_path / "out").exists()


def test_mimic_missing_domains_remain_missing(tmp_path):
    result = prepare_mimic(
        mimic_source(sparse=True),
        subject_id=101,
        hadm_id=201,
        micro_specimen_id=301,
        review_time=REVIEW,
        output=tmp_path / "out",
    )
    context = result.context.read(result.root)
    assert "Unknown" in context
    assert "Penicillin" not in context
    assert "## 10. Radiology" in context


@pytest.mark.parametrize("source_name", ["mimic", "alf"])
async def test_both_reasoning_engines_and_visible_inputs(tmp_path, source_name):
    from amsagent.engines.agentic import AgenticReasoningEngine
    from amsagent.engines.llm import LLMReasoningEngine
    from amsagent.execution import RunExecutor
    from amsagent.tasks import load_task_package
    from amsagent.testing.backends import DeterministicAgentRunner, DeterministicTaskBackend

    result = prepare_source(source_name, tmp_path)
    visible = (
        result.context.read(result.root)
        + "\n"
        + "\n".join(p.read_text() for p in (result.root / "workspace").rglob("*") if p.is_file())
    )
    for forbidden in [
        "Relevant questions",
        "PreparedRun",
        "Analysis Run",
        "Execution Attempt",
        "_source_row_number",
        "dataset_version",
        "adapter_version",
        "benchmark",
        "implementation limitation",
        "negative duration clamped",
    ]:
        assert forbidden.lower() not in visible.lower()
    tasks = load_task_package()
    executor = RunExecutor(tmp_path / "runs")
    for engine in [
        LLMReasoningEngine(DeterministicTaskBackend()),
        AgenticReasoningEngine(DeterministicAgentRunner()),
    ]:
        run = executor.create_run(result, engine, tasks)
        attempt = await executor.execute(run, result, engine, tasks)
        assert attempt.status == "completed"
        assert len(attempt.validation.covered_tasks) == 24


@pytest.mark.parametrize("source_name", ["mimic", "alf"])
def test_attached_timezone_does_not_change_source_clock_selection(tmp_path, source_name):
    from datetime import timezone

    clock = REVIEW.replace(tzinfo=timezone(timedelta(hours=10)))
    if source_name == "mimic":
        result = prepare_mimic(
            mimic_source(),
            subject_id=101,
            hadm_id=201,
            micro_specimen_id=301,
            review_time=clock,
            output=tmp_path / "out",
        )
    else:
        source = tmp_path / "source.xlsx"
        alf_workbook(source)
        result = prepare_alf(
            source, cohort_accession="culture-A", review_time=clock, output=tmp_path / "out"
        )
    assert PreparedRun.load(result.root).review_time.isoformat() == clock.isoformat()


def test_mimic_selected_specimen_and_test_sequence(tmp_path):
    source = mimic_source()
    frame = source.tables["microbiologyevents"]
    extra = frame.iloc[0].copy()
    extra["test_seq"] = 2
    extra["org_name"] = "Additional sequence organism"
    source.tables["microbiologyevents"] = pd.concat(
        [frame, pd.DataFrame([extra])], ignore_index=True
    )
    result = prepare_mimic(
        source,
        subject_id=101,
        hadm_id=201,
        micro_specimen_id=301,
        review_time=REVIEW,
        output=tmp_path / "out",
    )
    culture = json.loads((result.root / "workspace/data/bcx.json").read_text())
    assert culture["organism_list"] == ["Escherichia coli", "Klebsiella pneumoniae"]
    assert len(culture["result_rows"]["records"]) == 3
    assert all(row["micro_specimen_id"] == 301 for row in culture["result_rows"]["records"])
    with pytest.raises(ValueError):
        prepare_mimic(
            source,
            subject_id=101,
            hadm_id=201,
            micro_specimen_id=999,
            review_time=REVIEW,
            output=tmp_path / "missing",
        )
    assert not (tmp_path / "missing").exists()


def test_alf_report_versions_ast_validity_and_missingness(tmp_path):
    from amsagent.adapters.alf.preparation import IneligibleCaseError, prepare_case
    from amsagent.adapters.alf.source import load_canonical_workbook

    source = tmp_path / "source.xlsx"
    alf_workbook(source)
    frames, _ = load_canonical_workbook(source)
    duplicate = frames["anchor_reports"].iloc[0].copy()
    duplicate["report_status"] = "Modified"
    duplicate["_source_row_number"] = 99
    frames["anchor_reports"] = pd.concat(
        [frames["anchor_reports"], pd.DataFrame([duplicate])], ignore_index=True
    )
    expired = frames["susceptibilities"].iloc[0].copy()
    expired["valid_until"] = pd.Timestamp("2026-01-03 11:59:59")
    expired["outcome"] = "R"
    expired["_source_row_number"] = 99
    frames["susceptibilities"] = pd.concat(
        [frames["susceptibilities"], pd.DataFrame([expired])], ignore_index=True
    )
    frames["allergies"] = frames["allergies"].iloc[:0]
    snapshot = prepare_case(frames, "culture-A")
    assert len(snapshot["safe_tables"]["anchor_reports"]) == 1
    assert snapshot["safe_tables"]["anchor_reports"][0]["report_status"] == "Auth (Verified)"
    assert [r["outcome"] for r in snapshot["safe_tables"]["susceptibilities"]] == ["S"]
    from amsagent.adapters.alf.render import AlfContext

    assert "No known allergies" in AlfContext(snapshot).to_report()
    frames["anchor_reports"].loc[1, "report_text"] = "Different report"
    with pytest.raises(IneligibleCaseError):
        prepare_case(frames, "culture-A")
    with pytest.raises(KeyError):
        prepare_case(frames, "absent")
