"""ALF workbook adaptation into clinical context and a case workspace."""

from datetime import datetime
from pathlib import Path

import pandas as pd

from ...preparation import (
    AdapterIdentity,
    CaseWorkspace,
    CompiledPatientContext,
    PreparedRun,
    canonical_json,
    seal_prepared_run,
)
from .preparation import prepare_case
from .render import AlfContext
from .source import AlfSource, WorkbookAlfSource
from .workspace import write_workspace


def prepare_alf(
    source: Path | AlfSource, *, cohort_accession: str, review_time: datetime, output: Path
) -> PreparedRun:
    """Prepare the selected culture at the source's established rapid-report reference."""
    backend = source if hasattr(source, "load") else WorkbookAlfSource(source)
    frames, source_audit = backend.load()
    bundle = prepare_case(frames, cohort_accession)
    if pd.Timestamp(review_time.replace(tzinfo=None)) != pd.Timestamp(bundle["reference_time"]):
        raise ValueError("Review time must match the selected rapid-report reference time")
    context = AlfContext(bundle).to_report()
    output.mkdir(parents=True, exist_ok=False)
    (output / "context.md").write_text(context, encoding="utf-8")
    mapping = write_workspace(bundle, output / "workspace")
    review = {
        "cohort_accession": bundle["cohort_accession"],
        "collection_time": bundle["cohort"]["anchor_cult"],
        "review_time": review_time.isoformat(),
    }
    (output / "workspace/data/review.json").write_text(
        canonical_json(review) + "\n", encoding="utf-8"
    )
    (output / "source_audit.json").write_text(
        canonical_json(
            {"source": source_audit, "selection": bundle["audit"], "row_mapping": mapping}
        )
        + "\n",
        encoding="utf-8",
    )
    return seal_prepared_run(
        output,
        adapter=AdapterIdentity("alf", "1.0.0"),
        locator={"cohort_accession": str(cohort_accession)},
        review_time=review_time,
        context=CompiledPatientContext("context.md"),
        workspace=CaseWorkspace("workspace", "DATA_DICTIONARY.md"),
    )


__all__ = ["prepare_alf"]
