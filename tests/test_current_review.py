# ruff: noqa: F811
"""Current deployment status and selected execution history contracts."""

import pytest
from test_application import api, app, no_network  # noqa: F401
from test_review import complete

from amsagent.application.paths import DeploymentPathError


async def test_safe_review_statuses(app, monkeypatch):
    s, case, ep = app
    pending = s.create_analysis(case, ep["id"])
    assert s.review_payload(pending["id"])["review_status"]["code"] == "report_unavailable"
    a = await complete(s, case, ep)
    assert s.review_payload(a["id"])["review_status"]["code"] == "ready"
    for error, code in [
        (DeploymentPathError("/private/resource secret"), "resource_unavailable"),
        (ValueError("changed /private/config"), "integrity_failure"),
        (ValueError("report_structurally_invalid"), "invalid_report"),
    ]:

        def fail(*args, error=error):
            raise error

        with monkeypatch.context() as m:
            m.setattr(s, "review_report", fail)
            r = s.review_payload(a["id"])
            assert not r["reviewable"] and r["review_status"]["code"] == code
            assert "/private" not in r["review_status"]["message"]


async def test_selected_report_history(app):
    s, case, ep = app
    previous = s.create_analysis(case, ep["id"])
    selected = await complete(s, case, ep)
    previous["review_selected"] = False
    previous["status"] = "failed"
    selected["previous_analysis_ids"] = [previous["id"]]
    with s.db() as db:
        s.put("analyses", previous, db)
        s.put("analyses", selected, db)
    assert [a["id"] for a in s.listing("analyses")] == [selected["id"]]
    assert len(s.listing("analyses", include_history=True)) == 2
    assert s.diagnostics_index(selected["id"])["previous_analyses"][0]["id"] == previous["id"]
    selected["previous_analysis_ids"] = [selected["id"]]
    with s.db() as db:
        s.put("analyses", selected, db)
    with pytest.raises(ValueError, match="invalid_execution_history"):
        s.diagnostics_index(selected["id"])


def test_diagnostic_mount_paths_are_redacted():
    from amsagent.application.diagnostics import sanitize

    assert "/fs12/" not in sanitize("Read /fs12/example/case/report.md")
    assert "/scratch/" not in sanitize("Read /scratch/example/report.md")
