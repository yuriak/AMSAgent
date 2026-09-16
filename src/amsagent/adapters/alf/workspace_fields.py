"""Clinical columns and identifier relationships in the ALF workspace."""

import json
from dataclasses import asdict, dataclass
from importlib.resources import files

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


def _load_specs():
    rows = json.loads(files(__package__).joinpath("resources/workspace_schema.json").read_text())
    return tuple(
        AgentTableSpec(
            **{**row, "columns": tuple(row["columns"]), "sort_columns": tuple(row["sort_columns"])}
        )
        for row in rows
    )


AGENT_TABLE_SPECS = _load_specs()
AGENT_TABLE_BY_FILENAME = {spec.filename: spec for spec in AGENT_TABLE_SPECS}
LAB_RESULT_TYPE_SET = frozenset(LAB_RESULT_TYPES)
