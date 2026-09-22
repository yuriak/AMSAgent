"""Rebuild fictional Case Packages without a database, credentials or model calls."""

import argparse
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from source_records import REVIEW, alf_workbook, mimic_source

from amsagent.adapters.alf.package import export_alf_case_package
from amsagent.adapters.mimic.package import export_mimic_case_package
from amsagent.case_package import prepare_from_case_package


def canonical_zip(source, target):
    # Fixed archive metadata makes independent rebuilds byte-identical.
    with ZipFile(source) as incoming, target.open("xb") as handle, ZipFile(handle, "w") as outgoing:
        for name in sorted(incoming.namelist()):
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            outgoing.writestr(info, incoming.read(name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        export_mimic_case_package(
            mimic_source(),
            subject_id=101,
            hadm_id=201,
            micro_specimen_id=301,
            review_time=REVIEW,
            output=root / "mimic.zip",
        )
        alf_workbook(root / "alf.xlsx")
        export_alf_case_package(
            root / "alf.xlsx",
            cohort_accession="culture-A",
            review_time=REVIEW,
            output=root / "alf.zip",
        )
        for source in ("mimic", "alf"):
            target = args.output / f"{source}.zip"
            canonical_zip(root / f"{source}.zip", target)
            prepared = prepare_from_case_package(target, output=root / f"prepared-{source}")
            prepared.verify()
            print(target)


if __name__ == "__main__":
    main()
