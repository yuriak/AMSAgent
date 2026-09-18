"""Networkless Bubblewrap tools over an execution-owned case workspace."""

import json
import os
import selectors
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class SandboxConfig:
    timeout: float = 180
    max_command_chars: int = 200_000
    max_output_bytes: int = 100_000

    def __post_init__(self):
        if self.timeout <= 0 or self.max_command_chars < 1 or self.max_output_bytes < 100:
            raise ValueError("Invalid sandbox limits")


class BubblewrapEnvironment:
    def __init__(self, request, *, config=None, stop=None):
        self.request = request
        self.config = config or SandboxConfig()
        self.stop = stop or threading.Event()
        self.workspace = request.workspace.resolve()
        if request.runtime_dir is None:
            raise ValueError("An explicit runtime directory is required")
        self.runtime = request.runtime_dir.resolve()
        if self.runtime.is_relative_to(self.workspace) or self.workspace.is_relative_to(
            self.runtime
        ):
            raise ValueError("Runtime directory must be separate from workspace")
        self.executable = shutil.which("bwrap")
        if not self.executable:
            raise RuntimeError("Bubblewrap is required for tool execution")
        for name in ("INSTRUCTIONS.md", "TASKS.md", request.data_dictionary, "scratch"):
            if not (self.workspace / name).exists():
                raise ValueError("Required workspace input is missing")
        if any(p.is_symlink() for p in self.workspace.rglob("*")):
            raise ValueError("Sandbox workspace must not contain symlinks")
        self.runtime.mkdir(parents=True, exist_ok=True)
        for name in ("tmp", "home", "tool_calls"):
            (self.runtime / name).mkdir(exist_ok=True)
        report = self.workspace / "ANALYSIS.md"
        if report.exists() and not report.is_file():
            raise ValueError("Report must be a regular file")
        report.touch(exist_ok=True)
        self._process = None
        self._lock = threading.Lock()
        self.deadline = None

    def cancel(self):
        self.stop.set()
        with self._lock:
            if self._process is not None:
                self._kill(self._process)

    @staticmethod
    def _kill(process):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def command(self, command):
        args = [self.executable, "--die-with-parent", "--new-session", "--unshare-all"]
        for name in ("/usr", "/bin", "/lib", "/lib64"):
            if Path(name).exists():
                args += ["--ro-bind", name, name]
        if Path("/etc/ld.so.cache").exists():
            args += ["--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache"]
        # Relocate the interpreter and packages to neutral sandbox paths. A uv
        # venv symlink must not require mounting a user's home or source checkout.
        version = f"python{sys.version_info.major}.{sys.version_info.minor}"
        packages = Path(sys.prefix) / "lib" / version / "site-packages"
        args += ["--ro-bind", str(Path(sys.base_prefix).resolve()), "/opt/python"]
        if packages.is_dir():
            args += ["--ro-bind", str(packages), f"/opt/python/lib/{version}/site-packages"]
        args += [
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--ro-bind",
            str(self.workspace),
            "/workspace",
            "--bind",
            str(self.workspace / "ANALYSIS.md"),
            "/workspace/ANALYSIS.md",
            "--bind",
            str(self.workspace / "scratch"),
            "/workspace/scratch",
            "--bind",
            str(self.runtime / "home"),
            "/agent-home",
            "--bind",
            str(self.runtime / "tmp"),
            "/tmp",
            "--chdir",
            "/workspace",
            "--setenv",
            "HOME",
            "/agent-home",
            "--setenv",
            "PATH",
            "/opt/python/bin:/usr/bin:/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "TMPDIR",
            "/tmp",
            "--setenv",
            "PYTHONNOUSERSITE",
            "1",
            "--setenv",
            "PYTHONDONTWRITEBYTECODE",
            "1",
        ]
        return args + command

    def _run(self, command, source=None):
        start = time.monotonic()
        deadline = min(start + self.config.timeout, self.deadline or float("inf"))
        limit = self.config.max_output_bytes
        head, tail, total = b"", b"", 0
        reason = None
        # A regular input file avoids deadlock on large Python stdin while output is drained.
        input_path = self.runtime / "input.py"
        if source is not None:
            input_path.write_text(source, encoding="utf-8")
        with input_path.open("rb") if source is not None else open(os.devnull, "rb") as stdin:
            with self._lock:
                if self.stop.is_set():
                    return {
                        "output": "Execution cancelled.",
                        "returncode": -1,
                        "exception_info": "cancelled",
                    }
                process = subprocess.Popen(
                    self.command(command),
                    stdin=stdin,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    env={},
                )
                self._process = process
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while selector.get_map():
                        if self.stop.is_set() or time.monotonic() >= deadline:
                            reason = "cancelled" if self.stop.is_set() else "timeout"
                            self._kill(process)
                        for key, _ in selector.select(0.05):
                            chunk = os.read(key.fileobj.fileno(), 65536)
                            if not chunk:
                                selector.unregister(key.fileobj)
                                continue
                            total += len(chunk)
                            if len(head) < limit // 2:
                                head += chunk[: limit // 2 - len(head)]
                            tail = (tail + chunk)[-limit:]
                    process.wait()
            finally:
                self._kill(process)
                process.wait()
                process.stdout.close()
                with self._lock:
                    self._process = None
        if total > limit:
            output = (
                head
                + b"\n[Tool output shortened; use a more selective query.]\n"
                + tail[-limit // 2 :]
            )
        else:
            output = tail
        # System errors may include host interpreter paths; the model sees neutral paths.
        text = output.decode("utf-8", errors="replace")
        for path in (str(self.workspace), str(self.runtime), sys.prefix, sys.base_prefix):
            text = text.replace(path, "/workspace" if path == str(self.workspace) else "<runtime>")
        return {
            "output": text,
            "returncode": process.returncode,
            "exception_info": reason or "",
            "extra": {
                "elapsed_seconds": time.monotonic() - start,
                "output_truncated": total > limit,
                "output_bytes": total,
            },
        }

    def execute(self, action, **kwargs):
        name = action.get("tool_name")
        start = time.monotonic()
        if self.stop.is_set():
            result = {
                "output": "Execution cancelled.",
                "returncode": -1,
                "exception_info": "cancelled",
            }
        elif name in {"run_python", "run_bash"}:
            payload = action.get("code" if name == "run_python" else "command")
            if (
                not isinstance(payload, str)
                or "\0" in payload
                or len(payload) > self.config.max_command_chars
            ):
                result = {
                    "output": "Tool input is invalid or too long.",
                    "returncode": 2,
                    "exception_info": "invalid_input",
                }
            else:
                try:
                    result = (
                        self._run(["/opt/python/bin/python3", "-"], payload)
                        if name == "run_python"
                        else self._run(["/bin/bash", "--noprofile", "--norc", "-c", payload])
                    )
                except OSError:
                    result = {
                        "output": "Tool environment could not execute the command.",
                        "returncode": -1,
                        "exception_info": "environment_failure",
                    }
        elif name == "search_clinical_knowledge":
            query, top_k = action.get("query"), action.get("top_k", 3)
            if (
                not isinstance(query, str)
                or not query.strip()
                or len(query) > self.config.max_command_chars
                or type(top_k) is not int
                or not 1 <= top_k <= 3
            ):
                result = {
                    "output": "Use a nonempty query and top_k from 1 to 3.",
                    "returncode": 2,
                    "exception_info": "invalid_input",
                }
            else:
                output = (
                    self.request.search_clinical_knowledge(query, top_k)
                    if self.request.search_clinical_knowledge
                    else "No external reference passages are available for this query."
                )
                result = {"output": output, "returncode": 0, "exception_info": ""}
        elif name == "submit":
            from minisweagent.exceptions import Submitted

            report = self.workspace / "ANALYSIS.md"
            if report.is_file() and not report.is_symlink() and report.read_text().strip():
                self._record(action, {"returncode": 0, "output": "Report submitted."}, start)
                raise Submitted(
                    {
                        "role": "exit",
                        "content": "Report submitted.",
                        "extra": {"exit_status": "Submitted", "submission": "ANALYSIS.md"},
                    }
                )
            result = {
                "output": "Write the completed report to ANALYSIS.md before submitting.",
                "returncode": 2,
                "exception_info": "missing_report",
            }
        else:
            result = {"output": "Unknown tool.", "returncode": 2, "exception_info": "unknown_tool"}
        self._record(action, result, start)
        return result

    def _record(self, action, result, start):
        record = {"action": action, "result": result, "elapsed_seconds": time.monotonic() - start}
        with (self.runtime / "tools.jsonl").open("a") as f:
            f.write(json.dumps(record) + "\n")

    def get_template_vars(self):
        return {"cwd": "/workspace"}

    def serialize(self):
        return {"info": {"sandbox": "bubblewrap", "sandbox_limits": asdict(self.config)}}
