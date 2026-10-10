# ruff: noqa: F811
import json
import shutil

import pytest
from test_application import api, app, no_network  # noqa: F401
from test_review import complete

from amsagent.application.annotation_schema import configuration
from amsagent.application.paths import Deployment, DeploymentPathError


async def test_file_precedence_new_records_and_frozen_old_records(app, tmp_path):
    service, case, ep = app
    analysis = await complete(service, case, ep)
    rid = analysis["id"]
    old = service.annotation_get(rid, "M1", "reviewer")
    service.annotation_save(rid, "M1", "reviewer", {"quality": "5"}, old["schema_digest"])
    value = configuration()
    value["schemas"][0]["version"] = "site-version"
    path = tmp_path / "form.json"
    path.write_text(json.dumps(value))
    config = tmp_path / "site.toml"
    config.write_text('[annotation]\nfile = "form.json"\n')
    service.deployment = Deployment(config)
    assert service.annotation_get(rid, "M1", "reviewer")["schema_version"] == old["schema_version"]
    assert service.annotation_get(rid, "M2", "reviewer")["schema_version"] == "site-version"
    value["schemas"][0]["version"] = "edited"
    path.write_text(json.dumps(value))
    assert service.annotation_get(rid, "M3", "reviewer")["schema_version"] == "edited"
    path.write_text("{broken")
    # Saved records remain readable even if the current rubric becomes invalid.
    assert service.annotation_get(rid, "M1", "reviewer")["schema_version"] == old["schema_version"]
    with pytest.raises(DeploymentPathError, match="annotation form"):
        service.annotation_get(rid, "M4", "reviewer")


def test_relative_form_mapping_and_relocation(tmp_path, monkeypatch):
    root = tmp_path / "site"
    root.mkdir()
    (root / "configs").mkdir()
    value = configuration()
    other = dict(value["schemas"][0], id="other", version="2")
    value["schemas"].append(other)
    value["mapping"]["groups"]["E"] = "other"
    value["mapping"]["tasks"]["M1"] = "other"
    (root / "configs/annotation.json").write_text(json.dumps(value))
    (root / "site.toml").write_text('[annotation]\nfile="configs/annotation.json"\n')
    moved = tmp_path / "moved"
    shutil.move(root, moved)
    monkeypatch.chdir(tmp_path)
    d = Deployment(moved / "site.toml")
    assert d.annotation_file == moved / "configs/annotation.json"
    assert d.annotation_configuration() == value
    d.annotation_file.unlink()
    with pytest.raises(DeploymentPathError, match="annotation form"):
        Deployment(moved / "site.toml")
