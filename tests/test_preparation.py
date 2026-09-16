# ruff: noqa: DTZ001 -- source-local clocks are deliberately supported
import json
from datetime import datetime
from importlib.resources import files

import pytest

from amsagent.adapters.synthetic import prepare_synthetic
from amsagent.preparation import InputIntegrityError, PreparedRun


def source_fixture(tmp_path):
    payload = json.loads(files("amsagent").joinpath("resources/examples/case.json").read_text())
    path = tmp_path / "source.json"
    path.write_text(json.dumps(payload))
    return path, payload


def prepare(source, output, **overrides):
    args = {
        "case_id": "case-001",
        "specimen_id": "blood-001",
        "review_time": datetime.fromisoformat("2026-01-01T10:00:00+00:00"),
    }
    args.update(overrides)
    return prepare_synthetic(source, output=output, **args)


def test_both_views_share_one_filtered_snapshot(prepared):
    context = prepared.context.read(prepared.root)
    case = json.loads((prepared.root / "workspace/data/case.json").read_text())
    later_fact = "Later microbiology update: organism identified as Escherichia coli."
    assert later_fact not in context
    assert later_fact not in json.dumps(case)
    assert len(case["records"]) == 3
    for record in case["records"]:
        assert record["text"] in context and record["id"] in context
    assert case["review_time"] == prepared.review_time.isoformat()
    assert (prepared.root / "workspace/DATA_DICTIONARY.md").is_file()
    assert not (prepared.root / "workspace/scratch").exists()
    assert PreparedRun.load(prepared.root) == prepared


def test_review_time_is_supplied_and_source_specific(tmp_path):
    source, _ = source_fixture(tmp_path)
    early = prepare(source, tmp_path / "early")
    later = prepare(
        source, tmp_path / "later", review_time=datetime.fromisoformat("2026-01-02T09:00:00+00:00")
    )
    assert (
        "Later microbiology update: organism identified as Escherichia coli."
        in later.context.read(later.root)
    )
    assert early.id != later.id
    with pytest.raises(ValueError, match="not available"):
        prepare(
            source,
            tmp_path / "too_early",
            review_time=datetime.fromisoformat("2026-01-01T08:59:59+00:00"),
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"case_id": "absent"},
        {"specimen_id": "absent"},
    ],
)
def test_rejects_invalid_request_without_selecting_a_fallback(tmp_path, overrides):
    source, _ = source_fixture(tmp_path)
    with pytest.raises(ValueError):
        prepare(source, tmp_path / "out", **overrides)
    assert not (tmp_path / "out").exists()


def test_ambiguous_case_and_nonblood_trigger_rejected(tmp_path):
    source, payload = source_fixture(tmp_path)
    payload["cases"].append(payload["cases"][0])
    source.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="uniquely"):
        prepare(source, tmp_path / "duplicate")
    payload["cases"].pop()
    payload["cases"][0]["specimens"][0]["type"] = "urine"
    source.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="blood"):
        prepare(source, tmp_path / "nonblood")


@pytest.mark.parametrize(
    "change",
    [
        "context",
        "data",
        "metadata",
        "extra",
        "deleted",
        "symlink",
        "missing_metadata",
        "bad_metadata",
    ],
)
def test_tampering_is_detected(prepared, tmp_path, change):
    if change == "context":
        (prepared.root / "context.md").write_text("changed")
    elif change == "data":
        (prepared.root / "workspace/data/case.json").write_text("{}")
    elif change == "metadata":
        payload = json.loads((prepared.root / "prepared.json").read_text())
        payload["review_time"] = "2099-01-01T00:00:00+00:00"
        (prepared.root / "prepared.json").write_text(json.dumps(payload))
    elif change == "extra":
        (prepared.root / "workspace/injected.txt").write_text("extra")
    elif change == "deleted":
        (prepared.root / "context.md").unlink()
    elif change == "missing_metadata":
        (prepared.root / "prepared.json").unlink()
    elif change == "bad_metadata":
        (prepared.root / "prepared.json").write_text("not json")
    else:
        external = tmp_path / "outside.txt"
        external.write_text("outside")
        (prepared.root / "workspace/link.txt").symlink_to(external)
    with pytest.raises(InputIntegrityError):
        prepared.verify()


def test_identical_preparation_is_relocatable_and_not_overwritten(tmp_path):
    source, _ = source_fixture(tmp_path)
    first = prepare(source, tmp_path / "first")
    second = prepare(source, tmp_path / "second")
    assert first.id == second.id
    assert first.artifacts == second.artifacts
    with pytest.raises(FileExistsError):
        prepare(source, first.root)


def test_naive_source_clock_survives_preparation_and_reload(tmp_path):
    source, payload = source_fixture(tmp_path)
    for case in payload["cases"]:
        for item in case["specimens"] + case["records"]:
            item["available_at"] = (
                datetime.fromisoformat(item["available_at"]).replace(tzinfo=None).isoformat()
            )
    source.write_text(json.dumps(payload))
    result = prepare(source, tmp_path / "naive", review_time=datetime(2026, 1, 1, 10))
    assert PreparedRun.load(result.root).review_time == datetime(2026, 1, 1, 10)
    assert result.review_time.tzinfo is None
    assert len(json.loads((result.root / "workspace/data/case.json").read_text())["records"]) == 3


def test_naive_review_accepts_fixture_with_offset_timestamps(tmp_path):
    source, _ = source_fixture(tmp_path)
    result = prepare(source, tmp_path / "no_offset", review_time=datetime(2026, 1, 1, 10))
    assert result.review_time == datetime(2026, 1, 1, 10)
    assert len(json.loads((result.root / "workspace/data/case.json").read_text())["records"]) == 3
