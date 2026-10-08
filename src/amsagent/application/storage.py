"""Local registry and process ownership primitives (Linux/POSIX)."""

import contextlib
import fcntl
import json
import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(UTC).isoformat()


def uid():
    return uuid4().hex


def read(path):
    return json.loads(Path(path).read_text())


def atomic(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + "." + uid() + ".tmp")
    with tmp.open("x") as f:
        os.chmod(tmp, 0o600)
        json.dump(value, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def process_identity(pid):
    try:
        # starttime distinguishes PID reuse; zombies are not live workers.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] == "Z":
            return None
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + fields[19]
    except (OSError, IndexError):
        return None


class Ownership:
    def __init__(self, root):
        self.path = root / "scheduler.lock"
        self.handle = None
        self.token = None

    def acquire(self, mode):
        if self.handle:
            raise ValueError("Scheduler already owned by this service")
        handle = self.path.open("a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            handle.close()
            raise ValueError("Application root has a live scheduler owner") from exc
        self.handle, self.token = handle, uid()
        handle.seek(0)
        handle.truncate()
        json.dump(
            {
                "mode": mode,
                "pid": os.getpid(),
                "token": self.token,
                "process_identity": process_identity(os.getpid()),
                "started_at": now(),
            },
            handle,
        )
        handle.flush()

    def release(self):
        if self.handle:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
            self.handle.close()
            self.handle = self.token = None


class Registry:
    TABLES = frozenset({"import_batches", "cases", "endpoints", "analyses", "jobs", "annotations"})

    def __init__(self, root, *, read_only=False):
        self.read_only = read_only
        self.root = Path(root).resolve()
        if not read_only:
            self.root.mkdir(parents=True, exist_ok=True)
        self.mutex = threading.RLock()
        self.ownership = Ownership(self.root)
        if read_only:
            if not (self.root / "app.sqlite").is_file():
                raise ValueError("Application registry does not exist")
            return
        if (self.root / "app.sqlite").exists():
            with sqlite3.connect(self.root / "app.sqlite") as check:
                version = check.execute("PRAGMA user_version").fetchone()[0]
            if version == 2:
                return
            if version not in (0, 1):
                raise ValueError("Unsupported application registry version")
        with self.guard(), self.db() as db:
            for name in ("imports", "cases", "prepared", "analyses", "jobs", "runs"):
                (self.root / name).mkdir(exist_ok=True)
            schema = """
                CREATE TABLE IF NOT EXISTS import_batches(id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS endpoints(id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS analyses(id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
                    endpoint_id TEXT NOT NULL REFERENCES endpoints(id), data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, analysis_id TEXT NOT NULL REFERENCES analyses(id),
                    state TEXT NOT NULL CHECK(state IN ('queued','running','completed','failed','cancelled','lost')),
                    data TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_job ON jobs(analysis_id)
                    WHERE state IN ('queued','running');
                CREATE TABLE IF NOT EXISTS annotations(id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL REFERENCES analyses(id), task_id TEXT NOT NULL,
                    annotator_id TEXT NOT NULL, data TEXT NOT NULL,
                    UNIQUE(analysis_id, task_id, annotator_id));
                PRAGMA user_version=2;
            """
            for statement in schema.split(";"):
                if statement.strip():
                    db.execute(statement)
        os.chmod(self.root / "app.sqlite", 0o600)

    @contextlib.contextmanager
    def db(self):
        if getattr(self, "read_only", False):
            db = sqlite3.connect(
                (self.root / "app.sqlite").as_uri() + "?mode=ro", uri=True, timeout=30
            )
        else:
            db = sqlite3.connect(self.root / "app.sqlite", timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.execute("BEGIN" if getattr(self, "read_only", False) else "BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @contextlib.contextmanager
    def guard(self):
        if getattr(self, "read_only", False):
            raise ValueError("Read-only Application")
        with self.mutex:
            acquired = self.ownership.handle is None
            if acquired:
                self.ownership.acquire("administration")
            try:
                yield
            finally:
                if acquired:
                    self.ownership.release()

    def get(self, table, identifier, db=None):
        if table not in self.TABLES:
            raise ValueError("Unknown entity")
        if db is None:
            with self.db() as connection:
                return self.get(table, identifier, connection)
        row = db.execute(f"SELECT data FROM {table} WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("Unknown entity ID")
        return json.loads(row[0])

    def listing(self, table, *, include_history=False):
        if table not in self.TABLES:
            raise ValueError("Unknown entity")
        with self.db() as db:
            records = [
                json.loads(r[0]) for r in db.execute(f"SELECT data FROM {table} ORDER BY rowid")
            ]
            if table == "analyses" and not include_history:
                records = [r for r in records if r.get("review_selected", True)]
            return records

    def put(self, table, value, db, *, insert=False):
        if table not in self.TABLES:
            raise ValueError("Unknown entity")
        fields = {"id": value["id"], "data": json.dumps(value, sort_keys=True)}
        if table == "cases":
            fields["digest"] = value["package_sha256"]
        if table == "analyses":
            fields.update(case_id=value["case_id"], endpoint_id=value["endpoint_id"])
        if table == "annotations":
            fields.update({k: value[k] for k in ("analysis_id", "task_id", "annotator_id")})
        if table == "jobs":
            fields.update(analysis_id=value["analysis_id"], state=value["state"])
        if insert:
            db.execute(
                f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
                tuple(fields.values()),
            )
        else:
            db.execute(
                f"UPDATE {table} SET {','.join(k + '=?' for k in fields if k != 'id')} WHERE id=?",
                tuple(v for k, v in fields.items() if k != "id") + (value["id"],),
            )
