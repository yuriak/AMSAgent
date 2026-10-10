"""Deployment paths and compatible, verified interpretation of historical locations."""

import copy
import os
import tomllib
from pathlib import Path

from .storage import atomic, read


class DeploymentPathError(ValueError):
    """Actionable location/configuration error, safe for CLI presentation."""


def within(root, relative):
    """Resolve a managed reference without traversal or symlink escape."""
    relative = str(relative)
    if Path(relative).is_absolute() or "\\" in relative or ".." in relative.split("/"):
        raise ValueError("Invalid managed path reference")
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("Managed path escapes its root")
    return result


class Deployment:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.root = self.path.parent
        with self.path.open("rb") as handle:
            self.config = tomllib.load(handle)
        if set(self.config) - {"paths", "knowledge", "external", "legacy_resources", "annotation"}:
            raise ValueError("Unknown deployment configuration section")
        if any(not isinstance(v, dict) for v in self.config.values()):
            raise ValueError("Deployment sections must be tables")
        paths = self.config.get("paths", {})
        if set(paths) - {"application", "case_packages", "clinical_knowledge", "embedding_cache"}:
            raise ValueError("Unknown deployment path")
        self.application = self.configured(paths.get("application", "data/application"))
        defaults = {
            "case_packages": "data/case_packages",
            "clinical_knowledge": "data/clinical_knowledge",
            "embedding_cache": "data/embedding_cache",
        }
        self.resources = {k: self.configured(paths.get(k, v)) for k, v in defaults.items()}
        for name, value in self.config.get("external", {}).items():
            if not name or any(c in name for c in "/\\:") or name in self.resources:
                raise ValueError("Invalid external resource name")
            self.resources[name] = self.configured(value)
        self.legacy_resources = self.config.get("legacy_resources", {})
        if any(not Path(k).is_absolute() or Path(k) == Path("/") for k in self.legacy_resources):
            raise DeploymentPathError(
                "Legacy resource mappings require absolute old paths below filesystem root"
            )
        if any(
            not isinstance(v, str)
            or not v.startswith(("resource://", "deployment://", "application://"))
            for v in self.legacy_resources.values()
        ):
            raise DeploymentPathError("Legacy mappings must target a logical resource reference")
        self.knowledge_default()
        annotation = self.config.get("annotation", {})
        if set(annotation) - {"file"}:
            raise ValueError("Unknown annotation configuration setting")
        self.annotation_file = self.configured(annotation["file"]) if "file" in annotation else None
        if self.annotation_file:
            self.annotation_configuration()

    def annotation_configuration(self):
        if self.annotation_file is None:
            return None
        import json

        from .annotation_schema import configuration

        try:
            return configuration(json.loads(self.annotation_file.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError) as exc:
            raise DeploymentPathError(
                f"Cannot load annotation form {self.annotation_file}; check [annotation].file and JSON schema"
            ) from exc

    def configured(self, value):
        if not isinstance(value, str) or not value:
            raise ValueError("Deployment paths must be nonempty strings")
        path = Path(value).expanduser()
        return (path if path.is_absolute() else self.root / path).resolve()

    def knowledge_default(self):
        knowledge = self.config.get("knowledge", {})
        if set(knowledge) - {"default_build", "local_files_only"}:
            raise ValueError("Unknown deployment knowledge setting")
        if not knowledge.get("default_build"):
            return None
        return {
            "path": "resource://clinical_knowledge/" + knowledge["default_build"],
            "embedding": {
                "cache_dir": "resource://embedding_cache/.",
                "local_files_only": knowledge.get("local_files_only", False),
            },
        }


class ApplicationPaths:
    def __init__(self, root, deployment=None):
        self.root = Path(root).resolve()
        self.deployment = deployment
        self.base = deployment.root if deployment else self.root
        state = self.root / "path-migration.json"
        self.legacy_roots = (
            [Path(p) for p in read(state).get("legacy_roots", [])] if state.exists() else []
        )

    def managed(self, value):
        path = Path(value)
        if not path.is_absolute():
            return within(self.root, value)
        for root in [self.root, *self.legacy_roots]:
            if path.is_relative_to(root):
                return within(self.root, path.relative_to(root).as_posix())
        raise DeploymentPathError(
            "Unmapped legacy Application path; run app migrate-paths --from-root OLD"
        )

    def reference(self, path):
        return self.managed(path).relative_to(self.root).as_posix()

    def resource(self, value):
        value = str(value)
        if value.startswith("resource://"):
            name, _, relative = value[len("resource://") :].partition("/")
            if not self.deployment or name not in self.deployment.resources:
                raise DeploymentPathError("Resource requires a deployment configuration: " + name)
            return within(self.deployment.resources[name], relative or ".")
        if value.startswith("deployment://"):
            return within(self.base, value[len("deployment://") :])
        if value.startswith("application://"):
            return within(self.root, value[len("application://") :])
        if "://" in value:
            raise ValueError("Unknown resource reference scheme")
        path = Path(value).expanduser()
        if path.is_absolute():
            mappings = self.deployment.legacy_resources if self.deployment else {}
            for old in sorted(mappings, key=len, reverse=True):
                if path.is_relative_to(Path(old)):
                    target = mappings[old]
                    if not target.startswith(("resource://", "deployment://", "application://")):
                        raise ValueError("Legacy mappings must target a logical resource reference")
                    return within(self.resource(target), path.relative_to(old).as_posix())
            for old in [self.root, *self.legacy_roots]:
                if path.is_relative_to(old):
                    return within(self.root, path.relative_to(old).as_posix())
            return path  # Deliberate external mount; never silently rebase it.
        return within(self.base, value)

    def freeze_resource(self, value):
        path = self.resource(value)
        if self.deployment:
            for name, root in sorted(
                self.deployment.resources.items(), key=lambda pair: len(str(pair[1])), reverse=True
            ):
                if path.is_relative_to(root):
                    return f"resource://{name}/{path.relative_to(root).as_posix()}"
        if path.is_relative_to(self.root):
            return "application://" + path.relative_to(self.root).as_posix()
        if self.deployment and path.is_relative_to(self.base):
            return "deployment://" + path.relative_to(self.base).as_posix()
        return str(path)

    def knowledge(self, value, *, freeze=False):
        value = copy.deepcopy(value)
        if value:
            convert = self.freeze_resource if freeze else lambda p: str(self.resource(p))
            value["path"] = convert(value["path"])
            embedding = value.get("embedding", {})
            if embedding.get("cache_dir"):
                embedding["cache_dir"] = convert(embedding["cache_dir"])
        return value

    def configuration(self, config):
        result = copy.deepcopy(config)
        result["prepared_path"] = str(self.managed(config["prepared_path"]))
        result["knowledge"] = self.knowledge(config.get("knowledge"))
        return result


def deployment_for(root, deployment=None):
    if deployment is not None:
        return deployment if isinstance(deployment, Deployment) else Deployment(deployment)
    binding = Path(root) / "deployment.json"
    if binding.exists():
        return Deployment(Path(root) / read(binding)["config"])
    return None


def bind_deployment(root, deployment):
    atomic(Path(root) / "deployment.json", {"config": os.path.relpath(deployment.path, root)})


def deployment_is_bound(root, deployment):
    binding = Path(root) / "deployment.json"
    return binding.exists() and (Path(root) / read(binding)["config"]).resolve() == deployment.path
