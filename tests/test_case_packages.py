import json
import stat
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pandas as pd
import pytest
from adapter_fixtures import REVIEW, alf_workbook, mimic_source

from amsagent.adapters._csv_transfer import decode_tables, encode_tables
from amsagent.adapters.alf import prepare_alf
from amsagent.adapters.alf.package import export_alf_case_package
from amsagent.adapters.mimic import prepare_mimic
from amsagent.adapters.mimic.package import export_mimic_case_package
from amsagent.case_package import PackageLimits, load_case_package, prepare_from_case_package


def make_package(source_name, tmp_path):
    package = tmp_path / "case.zip"
    if source_name == "mimic":
        source = mimic_source()
        source.tables["admissions"]["deathtime"] = "2026-01-11"
        source.tables["admissions"]["discharge_location"] = "FUTURE_DESTINATION"
        source.tables["discharge"].loc[0, "text"] += "\nRAW_DISCHARGE_ONLY_SENTINEL"
        args = {"subject_id": 101, "hadm_id": 201, "micro_specimen_id": 301, "review_time": REVIEW}
        export_mimic_case_package(source, **args, output=package)
        direct = prepare_mimic(source, **args, output=tmp_path / "direct")
    else:
        source = tmp_path / "source.xlsx"
        alf_workbook(source)
        args = {"cohort_accession": "culture-A", "review_time": REVIEW}
        export_alf_case_package(source, **args, output=package)
        direct = prepare_alf(source, **args, output=tmp_path / "direct")
    return package, direct


def visible(prepared):
    return {
        p.relative_to(prepared.root).as_posix(): p.read_bytes()
        for p in [prepared.root / "context.md", *sorted((prepared.root / "workspace").rglob("*"))]
        if p.is_file()
    }


@pytest.mark.parametrize("source_name", ["mimic", "alf"])
async def test_roundtrip_and_both_engines(source_name, tmp_path):
    from amsagent.engines.agentic import AgenticReasoningEngine
    from amsagent.engines.llm import LLMReasoningEngine
    from amsagent.execution import RunExecutor
    from amsagent.tasks import load_task_package
    from amsagent.testing.backends import DeterministicAgentRunner, DeterministicTaskBackend

    package, direct = make_package(source_name, tmp_path)
    imported = prepare_from_case_package(package, output=tmp_path / "imported")
    assert visible(direct) == visible(imported)
    assert imported.locator == direct.locator
    assert imported.review_time == REVIEW
    text = "\n".join(v.decode() for v in visible(imported).values())
    for term in [
        "FUTURE_DESTINATION",
        "RAW_DISCHARGE_ONLY_SENTINEL",
        "dischtime",
        "deathtime",
        "discharge_location",
        "outtime",
        "mimic",
        "manifest.json",
        "PreparedRun",
        "_source_row_number",
        "mimic_columns",
        "alf_columns",
    ]:
        assert term.lower() not in text.lower()
    if source_name == "mimic":
        assert not list((imported.root / "workspace/data").glob("*.json"))
        assert "Penicillin: rash" in (imported.root / "workspace/data/allergy.csv").read_text()
        assert (
            "RAW_DISCHARGE_ONLY_SENTINEL"
            in load_case_package(package).files["data/discharge.csv"].decode()
        )
        patient = pd.read_csv(imported.root / "workspace/data/patient.csv")
        assert patient.iloc[0].subject_id == 101
    tasks = load_task_package()
    for index, prepared in enumerate([direct, imported]):
        executor = RunExecutor(tmp_path / f"runs-{index}")
        for engine in [
            LLMReasoningEngine(DeterministicTaskBackend()),
            AgenticReasoningEngine(DeterministicAgentRunner()),
        ]:
            run = executor.create_run(prepared, engine, tasks)
            result = await executor.execute(run, prepared, engine, tasks)
            assert result.status == "completed"
            assert result.validation.valid and len(result.validation.covered_tasks) == 24
    with pytest.raises(TypeError):
        prepare_from_case_package(package, output=tmp_path / "override", review_time=REVIEW)
    with pytest.raises(TypeError):
        prepare_from_case_package(package, output=tmp_path / "override", subject_id=999)


def test_lossless_csv_scalars():
    frame = pd.DataFrame(
        {
            "id": pd.Series(["0001", "9007199254740993", "NA", "", None, r"\N"], dtype=object),
            "mixed": pd.Series(
                [1, 1.25, "1.2500", Decimal("1.234567890123456789"), None, 'line1\n"quoted",line2'],
                dtype=object,
            ),
            "flag": pd.Series([True, False, pd.NA, True, False, pd.NA], dtype="boolean"),
            "integer": pd.Series([9007199254740993, None, 1, 2, 3, 4], dtype="Int64"),
            "time": pd.to_datetime(["2026-01-01 10:00:00.123456", None, None, None, None, None]),
        }
    )
    encoded = encode_tables({"records": frame}, catalog_name="source_columns")
    result = decode_tables(encoded, table_names=["records"], catalog_name="source_columns")[
        "records"
    ]
    pd.testing.assert_frame_equal(frame, result)
    assert result.mixed[3] == Decimal("1.234567890123456789")
    assert isinstance(result.mixed[2], str)


def test_static_resources_are_installed():
    for source in ["mimic", "alf"]:
        root = files(f"amsagent.adapters.{source}").joinpath("resources")
        assert root.joinpath("workspace_schema.json").read_text()
        assert root.joinpath("data_dictionary.md.j2").read_text()
    assert files("amsagent.adapters.alf").joinpath("resources/ast_notation.md").read_text()


@pytest.mark.parametrize(
    "attack",
    [
        "traversal",
        "absolute",
        "windows",
        "symlink",
        "duplicate",
        "missing_manifest",
        "duplicate_manifest",
        "undeclared",
        "missing_data",
        "checksum",
        "manifest_keys",
        "limit_count",
        "limit_size",
    ],
)
def test_invalid_zip_rejected_before_preparation(tmp_path, attack):
    package, _ = make_package("mimic", tmp_path)
    with ZipFile(package) as z:
        members = [(i, z.read(i)) for i in z.infolist()]
    if attack == "missing_manifest":
        members = [v for v in members if v[0].filename != "manifest.json"]
    elif attack == "missing_data":
        members = members[:-1]
    elif attack == "checksum":
        i, raw = members[-1]
        members[-1] = (i, raw + b"changed")
    elif attack == "manifest_keys":
        i, raw = members[0]
        members[0] = (i, raw.replace(b"{", b'{"source":"mimic",', 1))
    elif attack in {"duplicate", "duplicate_manifest"}:
        members.append(members[0 if attack == "duplicate_manifest" else -1])
    elif attack not in {"limit_count", "limit_size"}:
        name = {
            "traversal": "../escape",
            "absolute": "/escape",
            "windows": "C:\\escape",
            "symlink": "data/link.csv",
            "undeclared": "data/extra.csv",
        }[attack]
        info = ZipInfo(name)
        if attack == "symlink":
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        members.append((info, b"target"))
    bad = tmp_path / "bad.zip"
    with ZipFile(bad, "w") as z:
        for info, raw in members:
            z.writestr(info, raw)
    limits = (
        PackageLimits(max_files=1)
        if attack == "limit_count"
        else PackageLimits(max_file_bytes=1)
        if attack == "limit_size"
        else PackageLimits()
    )
    with pytest.raises(ValueError):
        load_case_package(bad, limits=limits)
    assert not (tmp_path / "escape").exists()


def test_visible_mimic_columns_are_frozen(tmp_path):
    _, prepared = make_package("mimic", tmp_path)
    expected = json.loads(
        (Path(__file__).parent / "fixtures/mimic_workspace_columns.json").read_text()
    )
    tables = list((prepared.root / "workspace/data").glob("*.csv"))
    assert len(tables) == 17
    for table in tables:
        assert pd.read_csv(table).columns.tolist() == expected[table.stem]
    assert pd.read_csv(prepared.root / "workspace/data/patient.csv").columns.tolist() == [
        "subject_id",
        "hadm_id",
        "name",
        "age",
        "dob_year_estimated",
        "gender",
        "mrn",
        "is_admitted",
        "admittime",
        "admission_type",
        "admission_location",
        "current_careunit",
        "current_ward",
        "current_transfer_id",
        "location_reference_time",
    ]
    assert pd.read_csv(prepared.root / "workspace/data/allergy.csv").columns.tolist() == [
        "note_id",
        "allergies_text",
    ]
    assert pd.read_csv(prepared.root / "workspace/data/vitals.csv").columns.tolist() == [
        "charttime",
        "heart_rate",
        "sbp",
        "dbp",
        "mbp",
        "resp_rate",
        "temperature",
        "spo2",
    ]


def test_sparse_package_preserves_empty_tables(tmp_path):
    source = mimic_source(sparse=True)
    args = {"subject_id": 101, "hadm_id": 201, "micro_specimen_id": 301, "review_time": REVIEW}
    package = export_mimic_case_package(source, **args, output=tmp_path / "case.zip")
    direct = prepare_mimic(source, **args, output=tmp_path / "direct")
    imported = prepare_from_case_package(package, output=tmp_path / "imported")
    assert visible(direct) == visible(imported)


def test_mimic_visibility_uses_prepared_windows_and_domains(tmp_path):
    source = mimic_source()
    for table, clock, field, sentinel in [
        ("vitalsign", "charttime", "heart_rate", 99999),
        ("prescriptions", "starttime", "drug", "FUTURE_DRUG_ONLY"),
        ("radiology", "charttime", "text", "FUTURE_RADIOLOGY_ONLY"),
    ]:
        frame = source.tables[table]
        extra = frame.iloc[0].copy()
        extra[clock] = "2026-02-01"
        extra[field] = sentinel
        source.tables[table] = pd.concat([frame, pd.DataFrame([extra])], ignore_index=True)
    frame = source.tables["labevents"]
    extra = frame.iloc[0].copy()
    extra["itemid"] = 999
    extra["value"] = "UNRELATED_LAB_ONLY"
    source.tables["labevents"] = pd.concat([frame, pd.DataFrame([extra])], ignore_index=True)
    source.tables["d_labitems"] = pd.concat(
        [
            source.tables["d_labitems"],
            pd.DataFrame([{"itemid": 999, "label": "Unrelated analyte"}]),
        ],
        ignore_index=True,
    )
    args = {"subject_id": 101, "hadm_id": 201, "micro_specimen_id": 301, "review_time": REVIEW}
    package = export_mimic_case_package(source, **args, output=tmp_path / "case.zip")
    prepared = prepare_from_case_package(package, output=tmp_path / "prepared")
    text = "\n".join(v.decode() for v in visible(prepared).values())
    for term in ["99999", "FUTURE_DRUG_ONLY", "FUTURE_RADIOLOGY_ONLY", "UNRELATED_LAB_ONLY"]:
        assert term not in text
    assert len(pd.read_csv(prepared.root / "workspace/data/vitals.csv")) == 1
    assert len(pd.read_csv(prepared.root / "workspace/data/labs.csv")) == 2


def test_alf_package_excludes_unrelated_cases_and_preserves_versions(tmp_path):
    from amsagent.adapters.alf.package import CsvPackageAlfSource
    from amsagent.adapters.alf.source import CASE_KEY_COLUMNS, WorkbookAlfSource

    workbook = tmp_path / "source.xlsx"
    alf_workbook(workbook)
    frames, audit = WorkbookAlfSource(workbook).load()
    duplicate = frames["anchor_reports"].iloc[0].copy()
    duplicate["_source_row_number"] = 99
    duplicate["report_status"] = "Modified"
    frames["anchor_reports"] = pd.concat(
        [frames["anchor_reports"], pd.DataFrame([duplicate])], ignore_index=True
    )
    for name, frame in list(frames.items()):
        unrelated = frame.iloc[[0]].copy()
        for key in CASE_KEY_COLUMNS:
            unrelated[key] = "unrelated"
        if name == "cohort":
            unrelated["cohort_accession"] = "other-culture"
        unrelated["_source_row_number"] = 999
        frames[name] = pd.concat([frame, unrelated], ignore_index=True)

    class Source:
        def load(self):
            return frames, audit

    args = {"cohort_accession": "culture-A", "review_time": REVIEW}
    package = export_alf_case_package(Source(), **args, output=tmp_path / "case.zip")
    imported_source = CsvPackageAlfSource(load_case_package(package))
    assert len(imported_source.frames["anchor_reports"]) == 2
    assert imported_source.frames["anchor_reports"]["_source_row_number"].tolist() == [2, 99]
    direct = prepare_alf(Source(), **args, output=tmp_path / "direct")
    imported = prepare_from_case_package(package, output=tmp_path / "imported")
    assert visible(direct) == visible(imported)
    assert "unrelated" not in "\n".join(
        v.decode() for v in load_case_package(package).files.values()
    )


def test_mimic_export_rejects_unrelated_source_rows(tmp_path):
    source = mimic_source()
    source.tables["patients"].loc[0, "subject_id"] = 999
    with pytest.raises(ValueError, match="Unrelated patient"):
        export_mimic_case_package(
            source,
            subject_id=101,
            hadm_id=201,
            micro_specimen_id=301,
            review_time=REVIEW,
            output=tmp_path / "case.zip",
        )
    assert not (tmp_path / "case.zip").exists()


@pytest.mark.parametrize(
    "defect", ["missing_table", "wrong_header", "row_width", "duplicate_column", "invalid_dtype"]
)
def test_invalid_source_csv_rejected(defect):
    encoded = encode_tables(
        {"records": pd.DataFrame({"id": ["0001"]})}, catalog_name="source_columns"
    )
    if defect == "missing_table":
        del encoded["data/records.csv"]
    elif defect == "wrong_header":
        encoded["data/records.csv"] = b"other\n0001\n"
    elif defect == "row_width":
        encoded["data/records.csv"] = b"id\n0001,extra\n"
    elif defect == "duplicate_column":
        encoded["data/source_columns.csv"] += b"records,id,object,str\n"
    else:
        encoded["data/source_columns.csv"] = encoded["data/source_columns.csv"].replace(
            b"object", b"executable"
        )
    with pytest.raises(ValueError):
        decode_tables(encoded, table_names=["records"], catalog_name="source_columns")


def test_package_cli_has_no_reference_or_locator_override(tmp_path, monkeypatch):
    from amsagent.__main__ import main

    package, direct = make_package("mimic", tmp_path)
    monkeypatch.setattr(
        "sys.argv", ["amsagent", "prepare-package", str(package), "--output", str(tmp_path / "cli")]
    )
    assert main() == 0
    from amsagent.preparation import PreparedRun

    assert visible(PreparedRun.load(tmp_path / "cli")) == visible(direct)
    monkeypatch.setattr(
        "sys.argv",
        [
            "amsagent",
            "prepare-package",
            str(package),
            "--output",
            str(tmp_path / "override"),
            "--review-time",
            REVIEW.isoformat(),
        ],
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2


def test_large_multiline_note_roundtrips_without_changing_csv_limit():
    import csv

    limit = csv.field_size_limit()
    frame = pd.DataFrame({"text": ["A clinical note\n" * 20000]})
    encoded = encode_tables({"notes": frame}, catalog_name="source_columns")
    actual = decode_tables(encoded, table_names=["notes"], catalog_name="source_columns")["notes"]
    pd.testing.assert_frame_equal(frame, actual)
    assert csv.field_size_limit() == limit
