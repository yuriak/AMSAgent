"""Public-safe browser smoke harness. All model traffic stays on loopback."""
import os
import sys
import tempfile
from pathlib import Path

# Reuse public synthetic fixtures; never read a development parent repository.
repository = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repository / "tests"))
from test_application import api
from test_case_packages import make_package
from amsagent.application import ApplicationService
from amsagent.application.http import serve

root = Path(os.environ.get("AMSAGENT_E2E_ROOT", tempfile.mkdtemp(prefix="amsagent-browser-")))
root.mkdir(parents=True, exist_ok=True)
for source in ("mimic", "alf"):
    directory = root / source
    directory.mkdir(exist_ok=True)
    make_package(source, directory)
(root / "invalid.zip").write_text("Invalid package")
backend = api.__wrapped__()
state = next(backend)
state["delay"] = 0.15
service = ApplicationService(root / "application")
service.endpoint({**state["config"], "max_active_runs": 2})
service.update_settings({"analysis_defaults": {"engine_options": {"llm": {"concurrency": 2}}}})
try:
    serve(service, port=int(os.environ.get("AMSAGENT_E2E_PORT", "8765")))
finally:
    backend.close()
