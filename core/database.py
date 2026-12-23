"""core/database.py — One small interface over SQLite and Postgres, and the schema."""

import logging
import sqlite3
import threading
import time
from contextlib import contextmanager

from config import settings

logger = logging.getLogger(__name__)

try:
    import psycopg
    from psycopg.rows import dict_row
    IntegrityError: tuple = (sqlite3.IntegrityError, psycopg.IntegrityError)
except ImportError:  # only needed when DATABASE_URL is set
    psycopg = None
    IntegrityError = (sqlite3.IntegrityError,)

# {serial}, {blob} and {float} differ between the two databases
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
  plan TEXT NOT NULL DEFAULT 'free', created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS identities (
  provider TEXT NOT NULL, subject TEXT NOT NULL, user_id TEXT NOT NULL,
  PRIMARY KEY (provider, subject));
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
  created {float} NOT NULL, seen BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS projects_owner ON projects(owner);
CREATE TABLE IF NOT EXISTS chats (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  title TEXT NOT NULL, created {float} NOT NULL, updated {float} NOT NULL);
CREATE INDEX IF NOT EXISTS chats_project ON chats(project_id);
CREATE TABLE IF NOT EXISTS messages (
  id {serial}, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
  role TEXT NOT NULL, content TEXT NOT NULL, sources TEXT);
CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id);
CREATE TABLE IF NOT EXISTS usage (
  key TEXT NOT NULL, day TEXT NOT NULL, questions INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (key, day));
CREATE TABLE IF NOT EXISTS sources (
  project_id TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
  hash TEXT NOT NULL, chunks INTEGER NOT NULL, added {float} NOT NULL,
  PRIMARY KEY (project_id, id));
CREATE TABLE IF NOT EXISTS passages (
  project_id TEXT NOT NULL, source_id TEXT NOT NULL, idx INTEGER NOT NULL,
  content TEXT NOT NULL, meta TEXT NOT NULL, embedding {blob} NOT NULL,
  PRIMARY KEY (project_id, source_id, idx))
"""
# columns added after the first release
USER_COLUMNS = {
    "name": "TEXT NOT NULL DEFAULT ''",
    "avatar": "TEXT NOT NULL DEFAULT ''",
    "verified": "INTEGER NOT NULL DEFAULT 0",
    "session_version": "INTEGER NOT NULL DEFAULT 0",
}


class _Sqlite:
    lock = ""

    def __init__(self, connection):
        self.execute, self.executemany = connection.execute, connection.executemany


class _Postgres:
    lock = " FOR UPDATE"

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, args=()):
        return self._connection.execute(sql.replace("?", "%s"), args)

    def executemany(self, sql, rows):
        cursor = self._connection.cursor()
        cursor.executemany(sql.replace("?", "%s"), rows)
        return cursor


_idle: list = []  # (connection, time returned): connecting to a hosted database is slow
_idle_lock = threading.Lock()


def _checkout(url: str):
    while True:
        with _idle_lock:
            if not _idle:
                break
            connection, since = _idle.pop()
        try:
            if time.monotonic() - since > 30:  # the server may have closed it while idle
                connection.execute("SELECT 1")
                connection.rollback()
            return connection
        except psycopg.Error:
            connection.close()
    # prepare_threshold=None keeps poolers such as Neon's working
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=15, prepare_threshold=None)


@contextmanager
def connect(exclusive: bool = False):
    """A connection for one unit of work; commits on success."""
    url = settings.DATABASE_URL
    if not url:
        connection = sqlite3.connect(settings.DATA_DIR / "cortex.db", timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                if exclusive:
                    connection.execute("BEGIN IMMEDIATE")
                yield _Sqlite(connection)
        finally:
            connection.close()
        return
    if psycopg is None:
        raise RuntimeError("DATABASE_URL is set but psycopg is not installed.")
    connection = _checkout(url)
    try:
        yield _Postgres(connection)
        connection.commit()
    except BaseException:
        if not connection.closed:
            connection.rollback()
        raise
    finally:
        if not connection.closed and not connection.broken:
            with _idle_lock:
                if len(_idle) < 8:
                    _idle.append((connection, time.monotonic()))
                else:
                    connection.close()


def init() -> None:
    hosted = bool(settings.DATABASE_URL)
    if not hosted:
        settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    schema = SCHEMA.format(serial="BIGSERIAL PRIMARY KEY" if hosted else "INTEGER PRIMARY KEY AUTOINCREMENT",
                           blob="BYTEA" if hosted else "BLOB",
                           float="DOUBLE PRECISION" if hosted else "REAL")
    with connect() as db:
        for statement in schema.split(";"):
            db.execute(statement)
        if hosted:
            for name, kind in USER_COLUMNS.items():
                db.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {name} {kind}")
        else:
            have = {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}
            for name, kind in USER_COLUMNS.items():
                if name not in have:
                    db.execute(f"ALTER TABLE users ADD COLUMN {name} {kind}")
