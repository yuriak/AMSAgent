"""Fixed reasoning-facing artifacts, without a universal source-input schema."""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath


class InputIntegrityError(ValueError):
    """A prepared artifact no longer matches its recorded identity."""


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def relative_path(value: str) -> str:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or str(path) != value or value == ".":
        raise ValueError(f"Expected a normalized relative artifact path: {value!r}")
    return value


def artifact_path(root: Path, relative: str) -> Path:
    path = root / relative_path(relative)
    if not path.resolve().is_relative_to(root.resolve()):
        raise InputIntegrityError("Artifact escapes its root")
    current = path
    while current != root:
        if current.is_symlink():
            raise InputIntegrityError("Artifact symlinks are not supported")
        current = current.parent
    return path


def file_inventory(root: Path) -> tuple[tuple[str, str], ...]:
    entries = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise InputIntegrityError("Prepared inputs cannot contain symlinks")
        if path.is_file():
            entries.append((path.relative_to(root).as_posix(), digest_bytes(path.read_bytes())))
    return tuple(entries)


@dataclass(frozen=True)
class AdapterIdentity:
    name: str
    version: str


@dataclass(frozen=True)
class CompiledPatientContext:
    path: str

    def read(self, root: Path) -> str:
        return artifact_path(root, self.path).read_text(encoding="utf-8")


@dataclass(frozen=True)
class CaseWorkspace:
    path: str
    data_dictionary: str  # relative to workspace, not a prescribed source schema


@dataclass(frozen=True)
class PreparedRun:
    id: str
    root: Path
    adapter: AdapterIdentity
    locator: tuple[tuple[str, str], ...]
    review_time: datetime
    context: CompiledPatientContext
    workspace: CaseWorkspace
    artifacts: tuple[tuple[str, str], ...]

    def _payload(self) -> dict:
        return {
            "schema_version": "1",
            "adapter": asdict(self.adapter),
            "locator": dict(self.locator),
            "review_time": self.review_time.isoformat(),
            "context": asdict(self.context),
            "workspace": asdict(self.workspace),
            "artifacts": dict(self.artifacts),
        }

    def verify(self) -> None:
        if digest_bytes(canonical_json(self._payload()).encode()) != self.id:
            raise InputIntegrityError("PreparedRun metadata does not match its identity")
        try:
            # Validate the inventory before reading metadata to reject symlink substitutions.
            inventory = file_inventory(self.root)
            metadata = json.loads(
                artifact_path(self.root, "prepared.json").read_text(encoding="utf-8")
            )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise InputIntegrityError("Prepared inputs or metadata are unreadable") from exc
        if metadata != {"id": self.id, **self._payload()}:
            raise InputIntegrityError("PreparedRun metadata changed")
        actual = tuple((name, digest) for name, digest in inventory if name != "prepared.json")
        if actual != self.artifacts:
            raise InputIntegrityError("Prepared input inventory or content changed")

    @classmethod
    def load(cls, root: Path) -> "PreparedRun":
        root = root.resolve()
        if (root / "prepared.json").is_symlink():
            raise InputIntegrityError("Prepared metadata cannot be a symlink")
        payload = json.loads((root / "prepared.json").read_text(encoding="utf-8"))
        if payload["schema_version"] != "1":
            raise ValueError("Unsupported PreparedRun schema")
        review_time = datetime.fromisoformat(payload["review_time"])
        if review_time.utcoffset() is None:
            raise ValueError("Review time must include a timezone")
        context = CompiledPatientContext(**payload["context"])
        workspace = CaseWorkspace(**payload["workspace"])
        artifact_path(root, context.path)
        artifact_path(artifact_path(root, workspace.path), workspace.data_dictionary)
        for name in payload["artifacts"]:
            artifact_path(root, name)
        result = cls(
            payload["id"],
            root,
            AdapterIdentity(**payload["adapter"]),
            tuple(sorted(payload["locator"].items())),
            review_time,
            context,
            workspace,
            tuple(sorted(payload["artifacts"].items())),
        )
        result.verify()
        return result


def seal_prepared_run(
    root: Path,
    *,
    adapter: AdapterIdentity,
    locator: dict[str, str],
    review_time: datetime,
    context: CompiledPatientContext,
    workspace: CaseWorkspace,
) -> PreparedRun:
    """Seal adapter-produced files. The adapter owns source availability semantics.

    No common Adapter request method is imposed: source-specific preparation
    functions converge here only after producing both required representations.
    """
    root = root.resolve()
    if review_time.utcoffset() is None:
        raise ValueError("Review time must include a timezone")
    if not adapter.name or not adapter.version or not locator:
        raise ValueError("Adapter identity and source locator are required")
    if not all(isinstance(k, str) and isinstance(v, str) and k and v for k, v in locator.items()):
        raise ValueError("Locator provenance must contain non-empty string keys and values")
    if (root / "prepared.json").exists():
        raise FileExistsError("PreparedRun is already sealed")
    if not context.read(root).strip():
        raise ValueError("Compiled Patient Context is empty")
    workspace_root = artifact_path(root, workspace.path)
    if not workspace_root.is_dir():
        raise ValueError("Case Workspace is required")
    dictionary = artifact_path(workspace_root, workspace.data_dictionary)
    if not dictionary.read_text(encoding="utf-8").strip():
        raise ValueError("Data Dictionary is empty")
    inputs = file_inventory(root)
    provisional = PreparedRun(
        "", root, adapter, tuple(sorted(locator.items())), review_time, context, workspace, inputs
    )
    payload = provisional._payload()
    prepared_id = digest_bytes(canonical_json(payload).encode())
    with (root / "prepared.json").open("x", encoding="utf-8") as handle:
        handle.write(canonical_json({"id": prepared_id, **payload}) + "\n")
    return PreparedRun.load(root)
