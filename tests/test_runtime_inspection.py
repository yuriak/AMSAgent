"""Sealed identity compatibility and import-free offline inspection."""

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from amsagent.engines.agentic import AgenticReasoningEngine
from amsagent.runtime.agent_contract import TOOLS, AgentRuntimeConfig
from amsagent.runtime.inspection import AgentIdentity
from amsagent.runtime.profile import ModelProfile
from amsagent.runtime.sandbox import SandboxConfig


def test_prechange_identity_fixtures():
    for row in json.loads((Path(__file__).parent / "fixtures/agent_identity.json").read_text()):
        options = dict(row["config"])
        options["sandbox"] = SandboxConfig(**options["sandbox"])
        runner = AgentIdentity(ModelProfile(**row["profile"]), config=AgentRuntimeConfig(**options))
        assert runner.identity == row["runner"]
        assert (
            json.loads(json.dumps(asdict(AgenticReasoningEngine(runner).identity))) == row["engine"]
        )
    assert [t["function"]["name"] for t in TOOLS] == [
        "run_python",
        "run_bash",
        "search_clinical_knowledge",
        "submit",
    ]


def test_offline_imports_do_not_load_model_packages():
    code = """
import sys
from amsagent.application import ApplicationService
from amsagent.runtime import AgentRuntimeConfig
from amsagent.runtime.inspection import AgentIdentity, TaskIdentity
from amsagent.runtime.profile import ModelProfile
p = ModelProfile('synthetic', structured_output_mode='json_schema')
assert AgentIdentity(p).identity
assert TaskIdentity(p).identity
assert not any(n.split('.')[0] in {'litellm','minisweagent','fastembed','torch'} for n in sys.modules)
"""
    subprocess.run([sys.executable, "-c", code], env=os.environ, check=True, capture_output=True)
