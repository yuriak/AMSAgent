"""Small declarative rubric language; no executable conditions or mutable history."""

import json
import re
from importlib.resources import files

from ..preparation import canonical_json, digest_bytes
from ..tasks import load_task_package


def validate_schema(schema):
    try:
        if not isinstance(schema, dict) or not all(
            isinstance(schema.get(k), str) and schema[k].strip() for k in ("id", "version", "title")
        ):
            raise ValueError()
        if "description" in schema and not isinstance(schema["description"], str):
            raise ValueError()
        fields = schema["fields"]
        if not isinstance(fields, list) or not 1 <= len(fields) <= 50:
            raise ValueError()
        previous = {}
        for field in fields:
            if not isinstance(field, dict) or (
                "help" in field and not isinstance(field["help"], str)
            ):
                raise ValueError()
            fid = field["id"]
            if (
                not isinstance(fid, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", fid)
                or fid in previous
            ):
                raise ValueError()
            if not isinstance(field.get("label"), str) or not field["label"].strip():
                raise ValueError()
            if (
                field["type"] not in {"radio", "checkbox", "select", "text", "textarea"}
                or type(field.get("required", False)) is not bool
            ):
                raise ValueError()
            if field["type"] in {"radio", "checkbox", "select"}:
                options = field["options"]
                if not isinstance(options, list) or not options or len(options) > 100:
                    raise ValueError()
                values = [o["value"] for o in options]
                if not all(isinstance(v, str) and v for v in values) or len(set(values)) != len(
                    values
                ):
                    raise ValueError()
                if not all(isinstance(o.get("label"), str) and o["label"] for o in options):
                    raise ValueError()
            condition = field.get("visible_when")
            if condition is not None:
                if not isinstance(condition, dict) or condition.get("field") not in previous:
                    raise ValueError()
                if previous[condition["field"]] == "checkbox":
                    raise ValueError()
                if set(condition) == {"field", "equals"}:
                    if not isinstance(condition["equals"], str):
                        raise ValueError()
                elif set(condition) == {"field", "in"}:
                    if (
                        not isinstance(condition["in"], list)
                        or not condition["in"]
                        or not all(isinstance(v, str) for v in condition["in"])
                    ):
                        raise ValueError()
                else:
                    raise ValueError()
            previous[fid] = field["type"]
        if len(canonical_json(schema)) > 100000:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid_annotation_schema") from None
    return schema


def configuration(value=None):
    if value is None:
        value = json.loads(
            files("amsagent").joinpath("resources/annotation/configuration.json").read_text()
        )
    try:
        schemas = value["schemas"]
        if not isinstance(schemas, list) or not schemas:
            raise ValueError()
        by_id = {s["id"]: validate_schema(s) for s in schemas}
        if len(by_id) != len(schemas):
            raise ValueError()
        mapping = value["mapping"]
        if set(mapping) - {"default", "groups", "tasks"} or mapping["default"] not in by_id:
            raise ValueError()
        tasks = {t.id for t in load_task_package().tasks}
        for kind, allowed in [("groups", {t[0] for t in tasks}), ("tasks", tasks)]:
            entries = mapping.get(kind, {})
            if (
                not isinstance(entries, dict)
                or set(entries) - allowed
                or any(v not in by_id for v in entries.values())
            ):
                raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid_annotation_configuration") from None
    return value


def resolve(config, task):
    value = configuration(config)
    mapping = value["mapping"]
    identifier = mapping.get("tasks", {}).get(
        task, mapping.get("groups", {}).get(task[0], mapping["default"])
    )
    schema = next(s for s in value["schemas"] if s["id"] == identifier)
    return schema, digest_bytes(canonical_json(schema).encode())


def visible(field, response):
    condition = field.get("visible_when")
    if not condition:
        return True
    value = response.get(condition["field"])
    return value == condition["equals"] if "equals" in condition else value in condition["in"]


def clean_response(schema, response):
    validate_schema(schema)
    if not isinstance(response, dict) or set(response) - {f["id"] for f in schema["fields"]}:
        raise ValueError("invalid_annotation_response")
    clean, complete = {}, True
    for field in schema["fields"]:
        if not visible(field, clean):
            continue  # Hidden answers never remain active or stored.
        value = response.get(field["id"])
        if value is None or value == "" or (field["type"] == "checkbox" and value == []):
            if field.get("required"):
                complete = False
            continue
        allowed = {o["value"] for o in field.get("options", [])}
        if field["type"] == "checkbox":
            if (
                not isinstance(value, list)
                or not all(isinstance(v, str) and v in allowed for v in value)
                or len(set(value)) != len(value)
            ):
                raise ValueError("invalid_annotation_response")
        elif not isinstance(value, str) or len(value) > 12000 or (allowed and value not in allowed):
            raise ValueError("invalid_annotation_response")
        if isinstance(value, str) and not value.strip():
            complete = complete and not field.get("required", False)
            continue
        clean[field["id"]] = value
    if len(canonical_json(clean)) > 64000:
        raise ValueError("invalid_annotation_response")
    return clean, "untouched" if not clean else "complete" if complete else "partial"
