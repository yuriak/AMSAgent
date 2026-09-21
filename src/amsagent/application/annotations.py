"""Current clinician annotations, independent of model inputs and clinical reports."""

import json
import re

from ..tasks import load_task_package
from .annotation_schema import clean_response, resolve
from .storage import now, uid


class Annotations:
    def _annotation_key(self, identifier, task_id, annotator_id):
        if task_id not in {t.id for t in load_task_package().tasks}:
            raise ValueError("invalid_annotation_task")
        if (
            not isinstance(annotator_id, str)
            or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,100}", annotator_id)
            or annotator_id != annotator_id.strip()
        ):
            raise ValueError("invalid_annotator_id")
        self.review_report(identifier)  # Only a completed, validated report can be annotated.

    def _annotation_record(self, identifier, task_id, annotator_id, db):
        row = db.execute(
            "SELECT data FROM annotations WHERE analysis_id=? AND task_id=? AND annotator_id=?",
            (identifier, task_id, annotator_id),
        ).fetchone()
        if row:
            return json.loads(row[0])
        schema, digest = resolve(self.settings.get("annotation_configuration"), task_id)
        return {
            "analysis_id": identifier,
            "task_id": task_id,
            "annotator_id": annotator_id,
            "schema_id": schema["id"],
            "schema_version": schema["version"],
            "schema_digest": digest,
            "schema": schema,
            "response": {},
            "status": "untouched",
            "updated_at": None,
        }

    def annotation_get(self, identifier, task_id, annotator_id):
        self._annotation_key(identifier, task_id, annotator_id)
        with self.db() as db:
            return self._annotation_record(identifier, task_id, annotator_id, db)

    def annotation_save(
        self, identifier, task_id, annotator_id, response, schema_digest, expected_updated_at=None
    ):
        self._annotation_key(identifier, task_id, annotator_id)
        with self.db() as db:
            record = self._annotation_record(identifier, task_id, annotator_id, db)
            if record["schema_digest"] != schema_digest:
                raise ValueError("annotation_schema_changed")
            if record["updated_at"] != expected_updated_at:
                raise ValueError("annotation_changed_elsewhere")
            cleaned, status = clean_response(record["schema"], response)
            insert = "id" not in record
            timestamp = now()
            record.update(
                id=record.get("id", uid()),
                created_at=record.get("created_at", timestamp),
                updated_at=timestamp,
                response=cleaned,
                status=status,
            )
            self.put("annotations", record, db, insert=insert)
        return record

    def annotation_statuses(self, identifier, annotator_id):
        self._annotation_key(identifier, "M1", annotator_id)
        with self.db() as db:
            records = [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT data FROM annotations WHERE analysis_id=? AND annotator_id=?",
                    (identifier, annotator_id),
                )
            ]
        states = {r["task_id"]: r["status"] for r in records}
        return {t.id: states.get(t.id, "untouched") for t in load_task_package().tasks}
