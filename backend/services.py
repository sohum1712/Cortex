"""
backend/services.py — Who is asking, what they may do, and their project data.

Visitors are guests (a random id in a signed cookie) until they create an
account. Everything they own is stored under an "owner" key.
"""

import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from flask import current_app, request, session

from backend import db, mail
from config import settings
from core.vector_store import VectorStore

logger = logging.getLogger(__name__)

DEFAULT_PROJECT = "My documents"


def plans() -> dict:
    return {
        "guest": {"label": "Guest", "projects": 2, "sources": 5,
                  "questions": settings.GUEST_DAILY_QUESTIONS},
        "free": {"label": "Free", "projects": 10, "sources": settings.MAX_SOURCES,
                 "questions": settings.FREE_DAILY_QUESTIONS},
        "pro": {"label": "Pro", "projects": 50, "sources": 100,
                "questions": settings.PRO_DAILY_QUESTIONS},
    }


@dataclass
class Actor:
    owner: str
    user: dict | None
    plan: str

    @property
    def limits(self) -> dict:
        limits = plans()[self.plan]
        if self.user and not self.user["verified"] and mail.configured():
            # until the address is confirmed, allow only what a guest gets
            limits["questions"] = min(limits["questions"], settings.GUEST_DAILY_QUESTIONS)
        return limits

    def quota_keys(self) -> list[tuple[str, int]]:
        keys = [(self.owner, self.limits["questions"])]
        if not self.user:  # clearing cookies must not reset a guest's allowance
            digest = hmac.new(current_app.secret_key.encode(), (request.remote_addr or "").encode(),
                              hashlib.sha256).hexdigest()[:24]
            keys.append((f"ip:{digest}", self.limits["questions"] * 3))
        return keys + [("all", settings.DAILY_QUESTION_LIMIT)]


def current_actor() -> Actor:
    user_id = session.get("uid")
    if user_id:
        user = db.user_by_id(user_id)
        if user and session.get("sv") == user["session_version"]:
            plan = user["plan"] if user["plan"] in plans() else "free"
            return Actor(f"u:{user_id}", user, plan)
        session.clear()  # deleted, or signed out everywhere
    guest = session.get("wid")
    if not guest:
        guest = session["wid"] = secrets.token_hex(16)
        session.permanent = True
    return Actor(f"g:{guest}", None, "guest")


def sign_in(user_id: str) -> None:
    """Start a fresh session and keep what the visitor made as a guest."""
    guest = session.get("wid")
    session.clear()
    session["uid"] = user_id
    session["sv"] = db.user_by_id(user_id)["session_version"]
    session.permanent = True
    if not guest:
        return
    owner = f"u:{user_id}"
    has_projects = bool(db.projects(owner))
    for project in db.projects(f"g:{guest}"):
        if has_projects and not project_store(project["id"]).sources() and not db.chats(project["id"]):
            remove_project(project["id"])  # nothing in it worth keeping
    db.move_projects(f"g:{guest}", owner)


def project_store(project_id: str) -> VectorStore:
    return VectorStore(project_id)


def remove_project(project_id: str) -> None:
    project_store(project_id).clear()
    db.delete_project(project_id)


def purge_expired_guests() -> None:
    """Delete guest projects nobody has opened for WORKSPACE_TTL_DAYS."""
    days = settings.WORKSPACE_TTL_DAYS
    if days <= 0:
        return
    for project_id in db.stale_guest_projects(time.time() - days * 86400):
        try:
            remove_project(project_id)
        except Exception:
            logger.exception("Could not remove project %s", project_id[:8])


class RateLimiter:
    """Sliding one-minute window, in memory (run a single gunicorn worker)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits.clear()
            hits = self._hits[key]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True


limiter = RateLimiter()
