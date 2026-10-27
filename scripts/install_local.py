"""Linux bootstrap: project-local uv/Python, locked base install, non-overwriting config."""

import argparse
import platform
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UV_VERSION = "0.8.22"


def ensure_uv():
    target = ROOT / ".tools/bin/uv"
    if target.is_file():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".partial")
    existing = shutil.which("uv")
    if existing:
        shutil.copyfile(existing, staged)
    else:
        machine = platform.machine()
        if machine not in {"x86_64", "aarch64"}:
            raise ValueError("Install a compatible uv executable on PATH first")
        archive = ROOT / ".cache/downloads/uv.tar.gz"
        archive.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-{machine}-unknown-linux-gnu.tar.gz"
        with urllib.request.urlopen(url, timeout=120) as source, archive.open("wb") as out:
            shutil.copyfileobj(source, out)
        with tarfile.open(archive) as bundle:
            member = next(
                m for m in bundle.getmembers() if Path(m.name).name == "uv" and m.isfile()
            )
            with bundle.extractfile(member) as source, staged.open("wb") as out:
                shutil.copyfileobj(source, out)
    staged.chmod(0o755)
    staged.replace(target)
    return target


def seed():
    for name in ("annotation", "endpoints", "reasoning"):
        target = ROOT / f"configs/{name}.json"
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            with target.open("x", encoding="utf-8") as out:
                out.write((ROOT / f"configs/{name}.example.json").read_text(encoding="utf-8"))
    config = ROOT / "amsagent.toml"
    if not config.exists():
        with config.open("x", encoding="utf-8") as out:
            out.write((ROOT / "amsagent.example.toml").read_text(encoding="utf-8"))
            out.write('\n[annotation]\nfile = "configs/annotation.json"\n')
    for path in (
        "data/application",
        "data/case_packages",
        "data/clinical_knowledge",
        "data/embedding_cache",
    ):
        (ROOT / path).mkdir(parents=True, exist_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extra",
        action="append",
        choices=["knowledge", "excel", "bigquery", "bigquery-storage"],
        default=[],
    )
    args = parser.parse_args()
    stage = "platform check"
    try:
        if platform.system() != "Linux":
            raise ValueError("This installer supports Linux only")
        stage = "project-local uv bootstrap"
        uv = ensure_uv()
        stage = "locked Python 3.12 base environment"
        command = [
            str(uv),
            "sync",
            "--locked",
            "--no-dev",
            "--python",
            "3.12",
            "--project",
            str(ROOT),
        ]
        for extra in args.extra:
            command += ["--extra", extra]
        subprocess.run(command, check=True)
        stage = "configuration seeding"
        seed()
        subprocess.run(
            [str(ROOT / ".venv/bin/python"), "-m", "amsagent.runtime.readiness"], check=True
        )
        print(
            "Installed. Run bash scripts/start.sh.\nProvide your own OpenAI-compatible LLM endpoint in Settings before inference.\nNo model/server was installed or started; Node is only needed for frontend development."
        )
    except (OSError, ValueError, subprocess.SubprocessError, StopIteration) as exc:
        raise SystemExit(
            f"Installation failed during {stage}: {exc}. Existing configuration and data are preserved."
        ) from None


if __name__ == "__main__":
    main()
