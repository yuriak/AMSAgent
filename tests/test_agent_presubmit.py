"""Public contract for the ordinary pre-submit instructions, not clinical correctness."""

from importlib.resources import files

from amsagent.runtime import AgentRuntimeConfig, MiniSweAgentRunner, ModelProfile
from amsagent.runtime.mini import TOOLS


def instructions():
    return files("amsagent").joinpath("resources/agentic/runtime.md").read_text()


def test_presubmit_obligations_and_concise_conditional_conclusions():
    text = instructions()
    for obligation in (
        "re-read the completed ANALYSIS.md",
        "Correct material errors",
        "orders from administrations",
        "collection location",
        "review-time",
        "24-hour, 7-day and 6-month",
        "Unavailable information",
        "use run_python to verify",
        "minimum/maximum",
        "Preserve conditional recommendations",
        "Do not repeat the whole patient history",
        "specific supported clause",
        "Remove citation-only source lists",
        "Never invent a CK identifier",
    ):
        assert obligation in text
    for task in ("F2", "F3", "F6", "F7", "F8"):
        assert task in text


def test_instructions_are_clinical_and_operational_only():
    text = instructions().lower()
    for forbidden in (
        "pilot",
        "benchmark",
        "evaluation",
        "judge",
        "development set",
        "preparedrun",
        "analysis run",
        "retry",
        "qwen",
        "mimic",
        "alf",
        "llm-old",
        "agent-refined",
        "context_finalization_steps",
        "/home/",
        "../",
    ):
        assert forbidden not in text


def test_instruction_change_is_part_of_identity_without_new_tools():
    runner = MiniSweAgentRunner(ModelProfile(model="synthetic-model"))
    first = runner.identity
    runner.instructions += "\nReview the record."
    assert runner.identity != first
    assert {t["function"]["name"] for t in TOOLS} == {
        "run_python",
        "run_bash",
        "search_clinical_knowledge",
        "submit",
    }
    limits = AgentRuntimeConfig(context_soft_limit_tokens=196608)
    assert (
        limits.step_limit,
        limits.tool_limit,
        limits.wall_time_seconds,
        limits.context_soft_limit_tokens,
        limits.context_finalization_steps,
    ) == (40, 120, 7200, 196608, 2)


def test_preserves_evidence_and_all_sections_without_quotas():
    text = instructions()
    for obligation in (
        "Do not remove a relevant supporting citation merely to reduce citation risk",
        "Preserve an appropriate exact CK citation",
        "narrow or rewrite a compound claim",
        "duplicates that add no distinct support",
        "already contains another citation",
        "do not search to inflate citation count or meet a citation quota",
        "do not repeat searches when existing evidence is adequate",
        "perform a focused verification search as needed",
        "concise but clinically sufficient",
        "material evidence, conditions and next actions",
        "do not delete clinically useful reasoning merely to shorten",
        "all 24 required task sections exactly once",
        "M1–M6, E1–E10 and F1–F8",
    ):
        assert obligation in text
    assert "minimum conclusion" not in text
    assert "F5" in text
