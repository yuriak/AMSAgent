"""MIMIC source tables carried by a single-case package."""

from datetime import datetime
from pathlib import Path

import pandas as pd

from ...case_package import CasePackage, write_case_package
from .._csv_transfer import decode_tables, encode_tables
from .backends import TABLES, RecordingMimicSource
from .snapshot import MimicSnapshot

CATALOG = "mimic_columns"


def validate_frames(frames, locator):
    """No unrelated patient/admission/stay/note may travel in the one-case source."""
    subject = locator["subject_id"]
    admission = locator["hadm_id"]
    for frame in frames.values():
        if "subject_id" in frame and not frame["subject_id"].dropna().eq(subject).all():
            raise ValueError("Unrelated patient in MIMIC package")
        if "hadm_id" in frame and not frame["hadm_id"].dropna().eq(admission).all():
            raise ValueError("Unrelated admission in MIMIC package")
    micro = frames["microbiologyevents"]
    if (
        "micro_specimen_id" not in micro
        or not micro["micro_specimen_id"].eq(locator["micro_specimen_id"]).any()
    ):
        raise ValueError("Package trigger not found")
    for table, parent, column in [
        ("vitalsign", "icustays", "stay_id"),
        ("radiology_detail", "radiology", "note_id"),
        ("d_labitems", "labevents", "itemid"),
    ]:
        frame = frames[table]
        if not frame.empty and (
            column not in frame
            or column not in frames[parent]
            or not frame[column].isin(frames[parent][column]).all()
        ):
            raise ValueError("Unrelated MIMIC linked records")


class CsvPackageMimicSource:
    def __init__(self, package: CasePackage):
        if package.source != "mimic" or set(package.locator) != {
            "subject_id",
            "hadm_id",
            "micro_specimen_id",
        }:
            raise ValueError("Invalid MIMIC package locator")
        self.locator = {key: int(value) for key, value in package.locator.items()}
        self.frames = decode_tables(package.files, table_names=TABLES, catalog_name=CATALOG)
        validate_frames(self.frames, self.locator)

    def read_table(self, table, *, subject_id, hadm_id, ids=None):
        if subject_id != self.locator["subject_id"] or hadm_id != self.locator["hadm_id"]:
            raise ValueError("Package case mismatch")
        frame = self.frames[table]
        if ids is not None and not frame.empty:
            column = {
                "vitalsign": "stay_id",
                "d_labitems": "itemid",
                "radiology_detail": "note_id",
            }[table]
            frame = frame[frame[column].isin(ids)]
        return frame.copy(deep=True)


def export_mimic_case_package(
    source,
    *,
    subject_id: int,
    hadm_id: int,
    micro_specimen_id: int,
    review_time: datetime,
    output: Path,
):
    locator = {
        "subject_id": int(subject_id),
        "hadm_id": int(hadm_id),
        "micro_specimen_id": int(micro_specimen_id),
    }
    recording = RecordingMimicSource(source)
    snapshot = MimicSnapshot(**locator).load_all(recording)
    reference = snapshot._get_reference_time(
        snapshot.anchor.final, snapshot.anchor.prelim, snapshot.anchor.collect
    )
    if reference is None or reference != pd.Timestamp(review_time.replace(tzinfo=None)):
        raise ValueError("Review time must match the specimen reference")
    validate_frames(recording.frames, locator)
    return write_case_package(
        output,
        source="mimic",
        locator={k: str(v) for k, v in locator.items()},
        review_time=review_time,
        files=encode_tables(recording.frames, catalog_name=CATALOG),
    )
