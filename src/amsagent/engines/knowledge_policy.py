"""Reasoning configuration, independent of clinician-authored questions."""

from dataclasses import dataclass

from ..tasks import CANONICAL_IDS

NEVER_TASKS = frozenset({"M1", "M2", "M4", "E1", "E2"})


@dataclass(frozen=True)
class KnowledgePolicy:
    default: str = "adaptive"
    overrides: tuple[tuple[str, str], ...] = tuple(
        (key, "never") for key in CANONICAL_IDS if key in NEVER_TASKS
    )
    max_queries: int = 3
    top_k_per_query: int = 3
    max_total_passages: int = 8
    preliminary_retries: int = 2

    def __post_init__(self):
        if self.default not in {"never", "adaptive"} or not isinstance(self.overrides, tuple):
            raise ValueError("Invalid knowledge policy")
        if len(dict(self.overrides)) != len(self.overrides):
            raise ValueError("Duplicate task policy")
        if any(
            key not in CANONICAL_IDS or value not in {"never", "adaptive"}
            for key, value in self.overrides
        ):
            raise ValueError("Unknown task or retrieval policy")
        if (
            not 1 <= self.max_queries <= 3
            or not 1 <= self.top_k_per_query <= 3
            or not 1 <= self.max_total_passages <= 8
            or self.preliminary_retries < 0
        ):
            raise ValueError("Invalid knowledge policy limits")

    def for_task(self, task_id):
        return dict(self.overrides).get(task_id, self.default)
