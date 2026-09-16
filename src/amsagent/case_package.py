"""Single-case ZIP envelope. Source-specific payloads never reach reasoning directly."""

import hashlib
import json
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

FORMAT = "amsagent-case-package"
VERSION = 1


@dataclass(frozen=True)
class PackageLimits:
    max_files: int = 64
    max_file_bytes: int = 128 * 1024 * 1024
    max_total_bytes: int = 512 * 1024 * 1024
    max_manifest_bytes: int = 1024 * 1024


@dataclass(frozen=True)
class CasePackage:
    source: str
    locator: dict[str, str]
    review_time: datetime
    files: dict[str, bytes]


def _path(name):
    p = PurePosixPath(name)
    if (
        not name
        or "\\" in name
        or ":" in name
        or any(ord(c) < 32 for c in name)
        or p.is_absolute()
        or ".." in p.parts
        or str(p) != name
        or name == "."
    ):
        raise ValueError("Unsafe package path")
    return name


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest key")
        result[key] = value
    return result


def _manifest(raw):
    try:
        value = json.loads(raw, object_pairs_hook=_unique_object)
        if (
            not isinstance(value, dict)
            or value.get("format") != FORMAT
            or type(value.get("version")) is not int
            or value["version"] != VERSION
        ):
            raise ValueError("Unsupported package format/version")
        if value.get("source") not in {"mimic", "alf"}:
            raise ValueError("Unknown package source")
        locator = value["locator"]
        if (
            not isinstance(locator, dict)
            or not locator
            or not all(
                isinstance(k, str) and isinstance(v, str) and k and v for k, v in locator.items()
            )
        ):
            raise ValueError("Invalid package locator")
        review = datetime.fromisoformat(value["review_time"])
        inventory = value["files"]
        if not isinstance(inventory, dict) or not inventory:
            raise ValueError("Missing file inventory")
        for name, digest in inventory.items():
            if not _path(name).startswith("data/") or not name.endswith(".csv"):
                raise ValueError("Payload must be data CSV files")
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise ValueError("Invalid checksum")
        return value, review
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid package manifest") from exc


def load_case_package(path: Path, *, limits: PackageLimits | None = None) -> CasePackage:
    """Validate all archive content in memory; never extract over filesystem paths."""
    limits = limits or PackageLimits()
    try:
        with ZipFile(path) as archive:
            infos = archive.infolist()
            if (
                len(infos) > limits.max_files
                or sum(i.file_size for i in infos) > limits.max_total_bytes
            ):
                raise ValueError("Package expansion limit exceeded")
            names = set()
            for info in infos:
                name = _path(info.filename)
                mode = stat.S_IFMT(info.external_attr >> 16)
                if info.is_dir() or mode not in {0, stat.S_IFREG} or info.flag_bits & 1:
                    raise ValueError("Nonregular or encrypted package entry")
                if name in names:
                    raise ValueError("Duplicate archive path")
                names.add(name)
                if info.file_size > limits.max_file_bytes:
                    raise ValueError("Package file limit exceeded")
            if "manifest.json" not in names:
                raise ValueError("Missing manifest")
            if archive.getinfo("manifest.json").file_size > limits.max_manifest_bytes:
                raise ValueError("Manifest size limit exceeded")
            manifest, review = _manifest(archive.read("manifest.json"))
            if names != {"manifest.json", *manifest["files"]}:
                raise ValueError("Missing or undeclared package files")
            payload = {}
            for name, expected in manifest["files"].items():
                with archive.open(name) as stream:
                    raw = stream.read(limits.max_file_bytes + 1)
                if len(raw) > limits.max_file_bytes:
                    raise ValueError("Package file limit exceeded")
                if hashlib.sha256(raw).hexdigest() != expected:
                    raise ValueError("Package checksum mismatch")
                payload[name] = raw
            return CasePackage(manifest["source"], manifest["locator"], review, payload)
    except (BadZipFile, RuntimeError, NotImplementedError, EOFError) as exc:
        raise ValueError("Invalid or unsupported ZIP package") from exc


def write_case_package(
    path: Path,
    *,
    source: str,
    locator: dict[str, str],
    review_time: datetime,
    files: dict[str, bytes],
) -> Path:
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "source": source,
        "locator": locator,
        "review_time": review_time.isoformat(),
        "files": {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()},
    }
    raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    _manifest(raw)
    limits = PackageLimits()
    if (
        len(files) + 1 > limits.max_files
        or len(raw) > limits.max_manifest_bytes
        or len(raw) + sum(map(len, files.values())) > limits.max_total_bytes
        or any(len(v) > limits.max_file_bytes for v in files.values())
    ):
        raise ValueError("Package size limit exceeded")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output, ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", raw)
        for name, content in sorted(files.items()):
            archive.writestr(name, content)
    return path


def prepare_from_case_package(package_path: Path, *, output: Path, max_table_rows: int = 50):
    """Locator/reference are authoritative in the package; only presentation is configurable."""
    package = load_case_package(package_path)
    if package.source == "mimic":
        from .adapters.mimic import prepare_mimic
        from .adapters.mimic.package import CsvPackageMimicSource

        source = CsvPackageMimicSource(package)
        return prepare_mimic(
            source,
            **source.locator,
            review_time=package.review_time,
            output=output,
            max_table_rows=max_table_rows,
        )
    from .adapters.alf import prepare_alf
    from .adapters.alf.package import CsvPackageAlfSource

    source = CsvPackageAlfSource(package)
    return prepare_alf(
        source, cohort_accession=source.accession, review_time=package.review_time, output=output
    )
