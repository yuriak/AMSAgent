"""The canonical clinical task definition, independent of execution instructions."""

import hashlib
import json
from dataclasses import dataclass
from importlib.resources import files

CANONICAL_IDS = tuple(
    [f"M{i}" for i in range(1, 7)]
    + [f"E{i}" for i in range(1, 11)]
    + [f"F{i}" for i in range(1, 9)]
)


@dataclass(frozen=True)
class Task:
    id: str
    question: str
    considerations: str = ""


@dataclass(frozen=True)
class TaskPackage:
    id: str
    version: str
    tasks: tuple[Task, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.tasks, tuple):
            raise TypeError("Tasks must be an immutable tuple")
        if tuple(task.id for task in self.tasks) != CANONICAL_IDS:
            raise ValueError("Task Package must contain M1–M6, E1–E10, F1–F8 exactly in order")
        if not self.id or not self.version or any(not t.question.strip() for t in self.tasks):
            raise ValueError("Task Package identity, version and questions must be non-empty")

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()

    def to_json(self) -> str:
        return json.dumps(
            {
                "id": self.id,
                "version": self.version,
                "tasks": [
                    {"id": t.id, "question": t.question, "considerations": t.considerations}
                    for t in self.tasks
                ],
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    def to_markdown(self) -> str:
        return (
            "# Blood Culture AMS Task Package\n\n"
            + "\n\n".join(
                f"## {task.id}. {task.question}\n\n{task.considerations}".rstrip()
                for task in self.tasks
            )
            + "\n"
        )


def load_task_package() -> TaskPackage:
    resource = files("amsagent").joinpath("resources/tasks/blood_culture.json")
    payload = json.loads(resource.read_text(encoding="utf-8"))
    return TaskPackage(
        payload["id"], payload["version"], tuple(Task(**task) for task in payload["tasks"])
    )


def load_instructions(engine: str) -> str:
    if engine not in {"llm", "agentic"}:
        raise ValueError(f"Unknown instruction resource: {engine}")
    return (
        files("amsagent")
        .joinpath(f"resources/{engine}/instructions.md")
        .read_text(encoding="utf-8")
    )
