"""Bounded, unprivileged Bubblewrap readiness notice; never blocks LLM-only use."""

import shutil
import subprocess
import sys


def bubblewrap_status():
    executable = shutil.which("bwrap")
    if not executable:
        return "missing"
    try:
        result = subprocess.run(
            [
                executable,
                "--die-with-parent",
                "--unshare-all",
                "--ro-bind",
                "/",
                "/",
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--",
                "/bin/true",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return "ready" if result.returncode == 0 else "unusable"
    except (OSError, subprocess.TimeoutExpired):
        return "unusable"


def main():
    status = bubblewrap_status()
    if status != "ready":
        print(
            f"Notice: Bubblewrap is {status}. UI and LLM Reasoning remain available. "
            "Agentic Reasoning requires working bwrap and user namespaces on this host. "
            "See docs/configuration.md#bubblewrap-troubleshooting.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
