import socket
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
            case_id="synthetic-case-001",
            specimen_id="synthetic-blood-001",
            review_time=datetime.fromisoformat("2026-01-01T10:00:00+00:00"),
            output=tmp_path / "prepared",
        )
