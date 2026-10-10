# ruff: noqa: F811, ASYNC210
import csv
import io
import json
import threading
import urllib.error
import urllib.request

import pytest
from test_application import api, app, no_network  # noqa: F401
from test_review import complete

from amsagent.application.http import server_for
from amsagent.tasks import load_task_package


async def test_exact_analysis_annotator_gate_and_readonly_export(app):
    s, case, ep = app
    first = await complete(s, case, ep)
    second = await complete(s, case, ep)
    rid = first["id"]
    tasks = load_task_package().tasks
    for task in tasks:
        r = s.annotation_get(rid, task.id, "A")
        s.annotation_save(
            rid,
            task.id,
            "A",
            {"quality": "5", "sufficiency": "full"},
            r["schema_digest"],
            submit=task.id != "F8",
        )
    assert s.annotation_progress(rid, "A") == {
        "analysis_id": rid, "annotator_id": "A", "saved": 24, "submitted": 23, "total": 24, "complete": False
    }
    assert s.annotation_progress(rid, "B")["saved"] == 0
    assert s.annotation_progress(second["id"], "A")["submitted"] == 0
    with pytest.raises(ValueError, match="incomplete"):
        s.annotation_download(rid, "A")
    server = server_for(s, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = (
            f"http://127.0.0.1:{server.server_port}/analyses/{rid}/annotation-export?annotator_id=A"
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url)
        assert error.value.code == 400
        r = s.annotation_get(rid, "F8", "A")
        s.annotation_save(
            rid, "F8", "A", r["response"], r["schema_digest"], r["updated_at"], submit=True
        )
        before = {p.relative_to(s.root): p.read_bytes() for p in s.root.rglob("*") if p.is_file()}
        assert s.annotation_progress(rid, "A")["complete"]
        for format in ["csv", "jsonl"]:
            with urllib.request.urlopen(url + "&format=" + format) as response:
                text = response.read().decode()
                assert "attachment" in response.headers["Content-Disposition"]
                rows = (
                    [json.loads(r["record_json"]) for r in csv.DictReader(io.StringIO(text))]
                    if format == "csv"
                    else [json.loads(r) for r in text.splitlines()]
                )
                assert [r["task_id"] for r in rows] == [t.id for t in tasks]
                assert {r["analysis_id"] for r in rows} == {rid}
                assert {r["annotator_id"] for r in rows} == {"A"}
        assert before == {
            p.relative_to(s.root): p.read_bytes() for p in s.root.rglob("*") if p.is_file()
        }
        # Legacy complete was inferred, not explicit submission: never formal-complete it.
        r = s.listing("annotations")[0]
        r.pop("lifecycle_version")
        r["status"] = "complete"
        with s.db() as db:
            s.put("annotations", r, db)
        assert not s.annotation_progress(rid, "A")["complete"]
        with pytest.raises(ValueError):
            s.annotation_download(rid, "A")
        assert "lifecycle_version" not in s.get("annotations", r["id"])
        # Foreign task data cannot qualify or export even when the other 23 are submitted.
        r["task_id"] = "X1"
        with s.db() as db:
            s.put("annotations", r, db)
        with pytest.raises(ValueError):
            s.annotation_progress(rid, "A")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
