"""Regression tests: schema creation is serialized across concurrently booting processes.

On a fresh PostgreSQL database, Gunicorn workers + Celery workers all call
create_app() at once. Concurrent CREATE TABLE statements race in PostgreSQL
system catalogs (duplicate key on pg_type_typname_nsp_index /
pg_class_relname_nsp_index). init_db() holds a PostgreSQL advisory lock.
"""

import pytest
from flask import Flask

from app import SCHEMA_INIT_ADVISORY_LOCK_KEY, db, init_db

ACQUIRE = "SELECT pg_advisory_lock(:key)"
RELEASE = "SELECT pg_advisory_unlock(:key)"


class FakeResult:
    def __init__(self, value=None):
        self.value = value

    def scalar(self):
        return self.value


class FakeConnection:
    def __init__(self, log):
        self.log = log
        self.executed = []
        self.commits = 0

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.executed.append((sql, parameters))
        self.log.append(("execute", sql))
        return FakeResult(True)

    def commit(self):
        self.commits += 1
        self.log.append(("commit", None))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeDialect:
    def __init__(self, name):
        self.name = name


class FakeEngine:
    def __init__(self, conn, dialect_name):
        self.conn = conn
        self.dialect = FakeDialect(dialect_name)

    def connect(self):
        return self.conn


def _make_app(monkeypatch, engine, log):
    app = Flask(__name__)
    monkeypatch.setattr(type(db), "engine", property(lambda _self: engine))

    def fake_create_all():
        log.append(("create_all", None))

    monkeypatch.setattr(db, "create_all", fake_create_all)
    return app


def test_postgresql_create_all_runs_under_advisory_lock(monkeypatch):
    log = []
    conn = FakeConnection(log)
    engine = FakeEngine(conn, "postgresql")
    app = _make_app(monkeypatch, engine, log)

    init_db(app)

    sql_statements = [sql for sql, _ in conn.executed]
    assert sql_statements == [ACQUIRE, RELEASE]

    params = {"key": SCHEMA_INIT_ADVISORY_LOCK_KEY}
    assert conn.executed[0][1] == params
    assert conn.executed[1][1] == params

    # lock acquired -> create_all -> lock released, in that order
    kinds = [kind for kind, _ in log if kind in ("execute", "create_all")]
    acquire_idx = log.index(("execute", ACQUIRE))
    create_idx = log.index(("create_all", None))
    release_idx = log.index(("execute", RELEASE))
    assert acquire_idx < create_idx < release_idx
    assert kinds[0] == "execute"


def test_postgresql_lock_released_when_create_all_fails(monkeypatch):
    log = []
    conn = FakeConnection(log)
    engine = FakeEngine(conn, "postgresql")
    app = Flask(__name__)
    monkeypatch.setattr(type(db), "engine", property(lambda _self: engine))

    def boom():
        raise RuntimeError("schema creation failed")

    monkeypatch.setattr(db, "create_all", boom)

    with pytest.raises(RuntimeError, match="schema creation failed"):
        init_db(app)

    sql_statements = [sql for sql, _ in conn.executed]
    assert sql_statements == [ACQUIRE, RELEASE]


def test_non_postgresql_backends_use_plain_create_all(monkeypatch):
    log = []

    class NoConnectEngine(FakeEngine):
        def connect(self):  # pragma: no cover - must not be called
            raise AssertionError("connect() must not be called on non-PostgreSQL")

    engine = NoConnectEngine(FakeConnection(log), "sqlite")
    app = _make_app(monkeypatch, engine, log)

    init_db(app)

    assert log == [("create_all", None)]
