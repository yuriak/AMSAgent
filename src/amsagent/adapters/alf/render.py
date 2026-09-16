"""Render the prepared ALF clinical snapshot."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .fields import (
    AST_NOTATION_MD,
    DATETIME_COLUMNS,
)
from .formatting import (
    _as_frame,
)
from .medications import Medications
from .microbiology import Microbiology
from .observations import Observations
from .patient import Patient
from .radiology import Radiology


class AlfContext(Microbiology, Medications, Observations, Patient, Radiology):
    def __init__(self, bundle: dict[str, Any], template_dir: str | Path | None = None):
        self.bundle = bundle
        self.cohort = dict(bundle["cohort"])
        for column in DATETIME_COLUMNS.intersection(self.cohort):
            self.cohort[column] = pd.to_datetime(self.cohort[column], errors="coerce")
        self.reference_time = pd.Timestamp(bundle["reference_time"])
        self.anchor_cult = pd.Timestamp(self.cohort["anchor_cult"])
        self.tables = {
            name: _as_frame(name, records) for name, records in bundle["safe_tables"].items()
        }
        default_template_dir = Path(__file__).resolve().parent / "templates"
        self.template_dir = Path(template_dir) if template_dir else default_template_dir
        self.environment = Environment(
            loader=FileSystemLoader(self.template_dir),
            undefined=StrictUndefined,
            autoescape=False,
            keep_trailing_newline=True,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def report_context(self) -> dict[str, Any]:
        context = {"case_id": self.bundle["case_id"], "ast_notation_md": AST_NOTATION_MD}
        for builder in (
            self._anchor_context,
            self._patient_context,
            self._microbiology_context,
            self._antibiotic_context,
            self._allergy_context,
            self._results_context,
            self._radiology_context,
        ):
            context.update(builder())
        return context

    def to_report(self) -> str:
        template = self.environment.get_template("context.md.j2")
        return template.render(**self.report_context()).rstrip() + "\n"
