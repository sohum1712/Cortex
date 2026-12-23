"""
backend/db.py — Accounts, projects, chats and usage.

SQLite on your machine; Postgres when DATABASE_URL is set (free hosts wipe
their disks, so hosted deployments need a database elsewhere).
"""

import json
import secrets
import time
from datetime import datetime, timezone

from core.database import IntegrityError, connect, init  # noqa: F401  (re-exported)

MAX_MESSAGES_PER_CHAT = 200


def new_id() -> str:
    return secrets.token_hex(16)


def _one(sql, *args):
    with connect() as db:
        row = db.execute(sql, args).fetchone()
    return dict(row) if row else None


def _all(sql, *args):
    with connect() as db:
        return [dict(r) for r in db.execute(sql, args).fetchall()]


def _run(sql, *args) -> int:
    with connect() as db:
        return db.execute(sql, args).rowcount


# ── Users ───────────────────────────────────────────────────────────────────
def create_user(email: str, password_hash: str, name: str = "", avatar: str = "",
                verified: bool = False) -> str | None:
    """Return the new id, or None if the email is taken. An empty hash means no password."""
    user_id = new_id()
    try:
        _run("INSERT INTO users (id, email, password, name, avatar, verified, created) "
             "VALUES (?,?,?,?,?,?,?)", user_id, email, password_hash, name[:60], avatar[:500],
             int(verified), int(time.time()))
    except IntegrityError:
        return None
    return user_id


def user_by_id(user_id: str):
    return _one("SELECT * FROM users WHERE id=?", user_id)


def user_by_email(email: str):
    return _one("SELECT * FROM users WHERE email=?", email)


def set_name(user_id: str, name: str) -> None:
    _run("UPDATE users SET name=? WHERE id=?", name, user_id)


def set_password(user_id: str, password_hash: str) -> None:
    """Changing the password signs every other device out."""
    _run("UPDATE users SET password=?, session_version=session_version+1 WHERE id=?",
         password_hash, user_id)


def end_sessions(user_id: str) -> None:
    _run("UPDATE users SET session_version=session_version+1 WHERE id=?", user_id)


def set_verified(user_id: str, email: str) -> bool:
    return _run("UPDATE users SET verified=1 WHERE id=? AND email=?", user_id, email) == 1


def set_email(user_id: str, email: str) -> bool:
    try:
        return _run("UPDATE users SET email=?, verified=1 WHERE id=?", email, user_id) == 1
    except IntegrityError:
        return False


def set_plan(email: str, plan: str) -> bool:
    return _run("UPDATE users SET plan=? WHERE email=?", plan, email) == 1


def delete_user(user_id: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM identities WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM users WHERE id=?", (user_id,))


# ── Google / GitHub identities ──────────────────────────────────────────────
def identity_user(provider: str, subject: str) -> str | None:
    row = _one("SELECT user_id FROM identities WHERE provider=? AND subject=?", provider, subject)
    return row["user_id"] if row else None


def link_identity(provider: str, subject: str, user_id: str) -> None:
    _run("INSERT INTO identities (provider, subject, user_id) VALUES (?,?,?) "
         "ON CONFLICT (provider, subject) DO NOTHING", provider, subject, user_id)


def unlink_identity(provider: str, user_id: str) -> None:
    _run("DELETE FROM identities WHERE provider=? AND user_id=?", provider, user_id)


def providers(user_id: str) -> list[str]:
    return [r["provider"] for r in _all(
        "SELECT DISTINCT provider FROM identities WHERE user_id=? ORDER BY provider", user_id)]


# ── Projects ────────────────────────────────────────────────────────────────
def projects(owner: str) -> list[dict]:
    return _all("SELECT id, name FROM projects WHERE owner=? ORDER BY created, id", owner)


def project(project_id: str, owner: str):
    return _one("SELECT id, name FROM projects WHERE id=? AND owner=?", project_id, owner)


def create_project(owner: str, name: str) -> dict:
    project_id, now = new_id(), time.time()
    _run("INSERT INTO projects (id, owner, name, created, seen) VALUES (?,?,?,?,?)",
         project_id, owner, name, now, int(now))
    return {"id": project_id, "name": name}


def rename_project(project_id: str, name: str) -> None:
    _run("UPDATE projects SET name=? WHERE id=?", name, project_id)


def delete_project(project_id: str) -> None:
    _run("DELETE FROM projects WHERE id=?", project_id)


def touch_projects(owner: str) -> None:
    _run("UPDATE projects SET seen=? WHERE owner=?", int(time.time()), owner)


def move_projects(old_owner: str, new_owner: str) -> None:
    _run("UPDATE projects SET owner=? WHERE owner=?", new_owner, old_owner)


def stale_guest_projects(before: float) -> list[str]:
    return [r["id"] for r in _all(
        "SELECT id FROM projects WHERE owner LIKE ? AND seen < ?", "g:%", int(before))]


# ── Chats and messages ──────────────────────────────────────────────────────
def chats(project_id: str) -> list[dict]:
    return _all("SELECT id, title FROM chats WHERE project_id=? ORDER BY updated DESC, id",
                project_id)


def chat(chat_id: str, owner: str):
    return _one("SELECT c.id, c.title, c.project_id FROM chats c JOIN projects p "
                "ON p.id = c.project_id WHERE c.id=? AND p.owner=?", chat_id, owner)


def create_chat(project_id: str, title: str = "New chat") -> dict:
    chat_id, now = new_id(), time.time()
    _run("INSERT INTO chats (id, project_id, title, created, updated) VALUES (?,?,?,?,?)",
         chat_id, project_id, title, now, now)
    return {"id": chat_id, "title": title, "project_id": project_id}


def delete_chat(chat_id: str) -> None:
    _run("DELETE FROM chats WHERE id=?", chat_id)


def messages(chat_id: str) -> list[dict]:
    rows = _all("SELECT role, content, sources FROM messages WHERE chat_id=? ORDER BY id", chat_id)
    return [{"role": r["role"], "content": r["content"],
             **({"sources": json.loads(r["sources"])} if r["sources"] else {})} for r in rows]


def add_turn(chat_id: str, question: str, answer: str, sources: list) -> None:
    with connect() as db:
        row = db.execute("SELECT title FROM chats WHERE id=?", (chat_id,)).fetchone()
        if not row:  # deleted while the answer was streaming
            return
        line = " ".join(question.split())
        short = line if len(line) <= 60 else line[:59] + "…"
        title = short if row["title"] == "New chat" else row["title"]
        db.execute("UPDATE chats SET title=?, updated=? WHERE id=?", (title, time.time(), chat_id))
        db.executemany("INSERT INTO messages (chat_id, role, content, sources) VALUES (?,?,?,?)", [
            (chat_id, "user", question, None),
            (chat_id, "assistant", answer, json.dumps(sources, ensure_ascii=False)),
        ])
        db.execute("DELETE FROM messages WHERE chat_id=? AND id NOT IN "
                   "(SELECT id FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?)",
                   (chat_id, chat_id, MAX_MESSAGES_PER_CHAT))


# ── Daily usage ─────────────────────────────────────────────────────────────
def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def used(key: str) -> int:
    row = _one("SELECT questions FROM usage WHERE key=? AND day=?", key, today())
    return row["questions"] if row else 0


def consume(limits: list[tuple[str, int]]) -> str | None:
    """Count one question against every key, or return the first key that is full."""
    day = today()
    with connect(exclusive=True) as db:
        for key, limit in limits:
            db.execute("INSERT INTO usage (key, day, questions) VALUES (?,?,0) "
                       "ON CONFLICT (key, day) DO NOTHING", (key, day))
            row = db.execute("SELECT questions FROM usage WHERE key=? AND day=?" + db.lock,
                             (key, day)).fetchone()
            if row["questions"] >= limit:
                return key
        for key, _ in limits:
            db.execute("UPDATE usage SET questions = questions + 1 WHERE key=? AND day=?", (key, day))
        db.execute("DELETE FROM usage WHERE day < ?", (day,))
    return None


def refund(limits: list[tuple[str, int]]) -> None:
    for key, _ in limits:
        _run("UPDATE usage SET questions = questions - 1 WHERE key=? AND day=? AND questions > 0",
             key, today())
