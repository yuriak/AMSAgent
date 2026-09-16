"""MIMIC-IV clinical adaptation with injectable semantic source retrieval."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pandas as pd

from ...preparation import (
    AdapterIdentity,
    CaseWorkspace,
    CompiledPatientContext,
    PreparedRun,
    seal_prepared_run,
)
from .backends import MimicSource
from .snapshot import MimicSnapshot
from .workspace import write_workspace


def prepare_mimic(
    run_sql: MimicSource | Callable[[str], pd.DataFrame],
    *,
    subject_id: int,
    hadm_id: int,
    micro_specimen_id: int,
    review_time: datetime,
    output: Path,
    max_table_rows: int = 50,
) -> PreparedRun:
    """Prepare a caller-selected specimen at its final/preliminary/collection reference."""
    if max_table_rows < 1:
        raise ValueError("max_table_rows must be positive")
    snapshot = MimicSnapshot(subject_id, hadm_id, micro_specimen_id).load_all(run_sql)
    reference = snapshot._get_reference_time(
        snapshot.anchor.final, snapshot.anchor.prelim, snapshot.anchor.collect
    )
    if reference is None or pd.Timestamp(review_time.replace(tzinfo=None)) != reference:
        raise ValueError(
            "Review time must match the specimen final/preliminary/collection reference"
        )
    if snapshot.bcx.result_rows is None or snapshot.bcx.result_rows.empty:
        raise ValueError("The selected specimen has no culture records")
    context = snapshot.to_report(max_table_rows=max_table_rows)
    output.mkdir(parents=True, exist_ok=False)
    (output / "context.md").write_text(context, encoding="utf-8")
    write_workspace(snapshot, context, output / "workspace")
    return seal_prepared_run(
        output,
        adapter=AdapterIdentity("mimic", "1.0.0"),
        locator={
            "subject_id": str(subject_id),
            "hadm_id": str(hadm_id),
            "micro_specimen_id": str(micro_specimen_id),
        },
        review_time=review_time,
        context=CompiledPatientContext("context.md"),
        workspace=CaseWorkspace("workspace", "DATA_DICTIONARY.md"),
    )


__all__ = ["prepare_mimic"]
