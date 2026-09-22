"""One process, one frozen Job. SQLite is owned by the scheduler."""

import asyncio
import os
import signal
import sys
from pathlib import Path

from ..execution import RunExecutor
from ..preparation import digest_bytes
from .configuration import components, probe
from .paths import ApplicationPaths, deployment_for
from .storage import atomic, now, process_identity, read


async def run(path, expected_digest):
    if digest_bytes(path.read_bytes()) != expected_digest:
        return 2
    config = read(path)
    directory = path.resolve().parent
    app_root = directory.parent.parent
    paths = ApplicationPaths(app_root, deployment_for(app_root))
    status = {
        "job_id": config["job_id"],
        "worker_token": config["worker_token"],
        "pid": os.getpid(),
        "process_identity": process_identity(os.getpid()),
        "phase": "starting",
        "updated_at": now(),
    }

    def publish(**changes):
        status.update(changes, updated_at=now())
        atomic(directory / "status.json", status)

    publish()

    async def heartbeat():
        while True:
            publish()
            await asyncio.sleep(1)

    beat = asyncio.create_task(heartbeat())
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    cancellation_requested = False

    def cancel_once():
        nonlocal cancellation_requested
        if not cancellation_requested:
            cancellation_requested = True
            task.cancel()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, cancel_once)
    code = 1
    try:
        # Await scheduler launch handshake. Orphans can be adopted by the next owner.
        while not (directory / "launch.json").exists():
            await asyncio.sleep(0.05)
        if read(directory / "launch.json").get("worker_token") != config["worker_token"]:
            raise ValueError("Invalid launch handshake")
        await asyncio.to_thread(probe, config["configuration"]["endpoint"])
        prepared, engine, tasks = components(paths.configuration(config["configuration"]))
        executor = RunExecutor(app_root / "runs")
        run = executor.load_run(config["analysis_id"], prepared, engine, tasks)
        publish(phase="running")
        result = await executor.execute(run, prepared, engine, tasks)
        code = 0 if result.status == "completed" else 1
        publish(phase=result.status, failure_code=result.failure_code, exit_code=code)
    except asyncio.CancelledError:
        code = 130
        publish(phase="cancelled", failure_code="cancelled", exit_code=code)
    except Exception as exc:  # noqa: BLE001 -- persist safe terminal worker status
        failure = (
            "model_endpoint_unavailable"
            if str(exc) == "model_endpoint_unavailable"
            else "worker_" + type(exc).__name__
        )
        publish(phase="failed", failure_code=failure, exit_code=code)
    finally:
        beat.cancel()
        await asyncio.gather(beat, return_exceptions=True)
    return code


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(Path(sys.argv[1]), sys.argv[2])))
