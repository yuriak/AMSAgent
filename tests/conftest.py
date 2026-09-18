import os
import socket
import tempfile
from datetime import datetime
from importlib.resources import as_file, files

import pytest

from amsagent.adapters.synthetic import prepare_synthetic
from amsagent.tasks import load_task_package


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def reject(*args, **kwargs):
        raise AssertionError("Core tests must not connect to the network")

    monkeypatch.setattr(socket.socket, "connect", reject)
    monkeypatch.setattr(socket.socket, "connect_ex", reject)


@pytest.fixture
def tasks():
    return load_task_package()


@pytest.fixture
def prepared(tmp_path):
    with as_file(files("amsagent").joinpath("resources/examples/case.json")) as source:
        return prepare_synthetic(
            source,
            case_id="case-001",
            specimen_id="blood-001",
            review_time=datetime.fromisoformat("2026-01-01T10:00:00+00:00"),
            output=tmp_path / "prepared",
        )


def pytest_configure(config):
    # Isolate upstream startup configuration before test modules import the Agent.
    config._mini_config = tempfile.TemporaryDirectory(prefix="amsagent-mini-test-")
    config._mini_previous = {
        key: os.environ.get(key) for key in ("MSWEA_GLOBAL_CONFIG_DIR", "MSWEA_SILENT_STARTUP")
    }
    os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = config._mini_config.name
    os.environ["MSWEA_SILENT_STARTUP"] = "1"


def pytest_unconfigure(config):
    for key, value in config._mini_previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    config._mini_config.cleanup()
