"""
backend/routes.py — Application API (accounts live in auth.py, pages in pages.py).

GET    /api/health
GET    /api/state?project=&chat=
POST   /api/projects                      {"name"}
PATCH  /api/projects/<pid>                {"name"}
DELETE /api/projects/<pid>
POST   /api/projects/<pid>/upload         multipart "files"
POST   /api/projects/<pid>/url            {"urls": [...]}
POST   /api/projects/<pid>/sample
DELETE /api/projects/<pid>/sources/<sid>
POST   /api/projects/<pid>/chats
DELETE /api/chats/<cid>
POST   /api/chats/<cid>/messages          {"message", "sources"?}  → Server-Sent Events
"""

import json
import logging
import unicodedata
from pathlib import PurePosixPath

from flask import Blueprint, Response, jsonify, request
from langchain_core.documents import Document

from backend import db, mail
from backend.services import (DEFAULT_PROJECT, current_actor, project_store, remove_project)
from backend.web import (block_cross_site_writes, error, json_body, rate_limited, text_field)
from config import settings
from core import llm_rag
from core.loaders import LoadError, load_file, load_url
from core.sample import SAMPLE_NAME, SAMPLE_TEXT

logger = logging.getLogger(__name__)
bp = Blueprint("api", __name__)
bp.before_request(block_cross_site_writes)


def _owned_project(project_id: str):
    actor = current_actor()
    return actor, db.project(project_id, actor.owner)


def _sources(project_id: str) -> list[dict]:
    return [{k: s[k] for k in ("id", "name", "kind", "chunks")}
            for s in project_store(project_id).sources()]


def clean_name(filename: str) -> str:
    """Keep the readable name (any language) but drop paths and control characters."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    return name[:120] or "document"


@bp.get("/api/health")
def health():
    return jsonify({"status": "ok", "llm_configured": bool(settings.GROQ_API_KEY)})


@bp.get("/api/state")
def state():
    actor = current_actor()
    projects = db.projects(actor.owner) or [db.create_project(actor.owner, DEFAULT_PROJECT)]
    db.touch_projects(actor.owner)
    chat = db.chat(request.args.get("chat", ""), actor.owner)
    wanted = chat["project_id"] if chat else request.args.get("project")
    project = next((p for p in projects if p["id"] == wanted), projects[0])
    chats = db.chats(project["id"])
    if not chat and chats:
        chat = chats[0]
    return jsonify({
        "user": {"email": actor.user["email"], "name": actor.user["name"],
                 "avatar": actor.user["avatar"], "verified": bool(actor.user["verified"]) or not mail.configured()}
        if actor.user else None,
        "plan": actor.limits,
        "used": db.used(actor.owner),
        "projects": projects,
        "project": project["id"],
        "sources": _sources(project["id"]),
        "chats": [{"id": c["id"], "title": c["title"]} for c in chats],
        "chat": chat["id"] if chat else None,
        "messages": db.messages(chat["id"]) if chat else [],
        "llm_configured": bool(settings.GROQ_API_KEY),
    })


# ── Projects ────────────────────────────────────────────────────────────────
@bp.post("/api/projects")
@rate_limited("ingest", "INGEST_PER_MINUTE")
def create_project():
    actor = current_actor()
    name = text_field("name", 60)
    if not name:
        return error("Give the project a name.")
    if len(db.projects(actor.owner)) >= actor.limits["projects"]:
        hint = " Create a free account for more." if not actor.user else ""
        return error(f"Your plan allows {actor.limits['projects']} projects.{hint}", 403)
    return jsonify(db.create_project(actor.owner, name)), 201


@bp.patch("/api/projects/<project_id>")
def rename_project(project_id: str):
    _, project = _owned_project(project_id)
    if not project:
        return error("Project not found.", 404)
    name = text_field("name", 60)
    if not name:
        return error("Give the project a name.")
    db.rename_project(project_id, name)
    return jsonify({"id": project_id, "name": name})


@bp.delete("/api/projects/<project_id>")
def delete_project(project_id: str):
    _, project = _owned_project(project_id)
    if not project:
        return error("Project not found.", 404)
    remove_project(project_id)
    return jsonify({"status": "deleted"})


# ── Sources ─────────────────────────────────────────────────────────────────
def _ingest(project_id: str, items):
    """items: (name, kind, loader) triples; each is reported separately."""
    actor, project = _owned_project(project_id)
    if not project:
        return error("Project not found.", 404)
    store = project_store(project_id)
    results = []
    for name, kind, loader in items:
        try:
            results.append({"name": name, **store.add(name, kind, loader(), actor.limits["sources"])})
        except LoadError as exc:
            results.append({"name": name, "status": "error", "error": str(exc)})
        except Exception:
            logger.exception("Indexing failed")
            results.append({"name": name, "status": "error", "error": "Indexing failed."})
    return jsonify({"results": results, "sources": _sources(project_id)})


@bp.post("/api/projects/<project_id>/upload")
@rate_limited("ingest", "INGEST_PER_MINUTE")
def upload(project_id: str):
    files = [f for f in request.files.getlist("files") if f.filename][:10]
    if not files:
        return error("Choose at least one file.")
    items = []
    for file in files:
        name = clean_name(file.filename)
        items.append((name, "file", lambda f=file, n=name: load_file(n, f.read())))
    return _ingest(project_id, items)


@bp.post("/api/projects/<project_id>/url")
@rate_limited("ingest", "INGEST_PER_MINUTE")
def add_urls(project_id: str):
    urls = json_body().get("urls")
    if not isinstance(urls, list):
        return error("Send a list of links.")
    urls = [u.strip() for u in urls if isinstance(u, str) and u.strip()][:5]
    if not urls:
        return error("Enter at least one link.")
    return _ingest(project_id, [(u, "url", lambda u=u: load_url(u)[1]) for u in urls])


@bp.post("/api/projects/<project_id>/sample")
@rate_limited("ingest", "INGEST_PER_MINUTE")
def add_sample(project_id: str):
    return _ingest(project_id, [
        (SAMPLE_NAME, "sample", lambda: [Document(page_content=SAMPLE_TEXT)])])


@bp.delete("/api/projects/<project_id>/sources/<source_id>")
def delete_source(project_id: str, source_id: str):
    _, project = _owned_project(project_id)
    if not project or not project_store(project_id).remove(source_id):
        return error("That source no longer exists.", 404)
    return jsonify({"sources": _sources(project_id)})


# ── Chats ───────────────────────────────────────────────────────────────────
@bp.post("/api/projects/<project_id>/chats")
def create_chat(project_id: str):
    _, project = _owned_project(project_id)
    if not project:
        return error("Project not found.", 404)
    empty = next((c for c in db.chats(project_id) if not db.messages(c["id"])), None)
    chat = empty or db.create_chat(project_id)
    return jsonify({"id": chat["id"], "title": chat["title"]}), 200 if empty else 201


@bp.delete("/api/chats/<chat_id>")
def delete_chat(chat_id: str):
    if not db.chat(chat_id, current_actor().owner):
        return error("Chat not found.", 404)
    db.delete_chat(chat_id)
    return jsonify({"status": "deleted"})


@bp.post("/api/chats/<chat_id>/messages")
@rate_limited("chat", "CHAT_PER_MINUTE")
def ask(chat_id: str):
    question = json_body().get("message")
    question = question.strip() if isinstance(question, str) else ""
    if not question:
        return error("Type a question first.")
    if len(question) > settings.MAX_QUESTION_CHARS:
        return error(f"Questions are limited to {settings.MAX_QUESTION_CHARS} characters.")
    actor = current_actor()
    chat = db.chat(chat_id, actor.owner)
    if not chat:
        return error("Chat not found.", 404)
    if not settings.GROQ_API_KEY:
        return error("The server has no AI API key yet. Set GROQ_API_KEY.", 503)
    store = project_store(chat["project_id"])
    library = store.sources()
    if not library:
        return error("Add a document first.")
    chosen = json_body().get("sources")  # optional: search only these files
    chosen = [s["id"] for s in library if isinstance(chosen, list) and s["id"] in chosen]
    names = [s["name"] for s in library if not chosen or s["id"] in chosen]

    quota = actor.quota_keys()
    full = db.consume(quota)
    if full == "all":
        return error("Cortex has reached its limit for today. Please try again tomorrow.", 429)
    if full:
        hint = " Create a free account for more." if not actor.user else ""
        return error(f"You have used today's {actor.limits['questions']} questions.{hint}", 429)

    history = db.messages(chat_id)
    try:
        passages = llm_rag.retrieve(store, question, history, chosen or None)
    except Exception:
        db.refund(quota)
        logger.exception("Retrieval failed")
        return error("Could not search your documents. Please try again.", 500)

    def event(payload: dict) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def generate():
        answer = ""
        failed = False
        yield event({"sources": passages})
        try:
            messages = llm_rag.build_messages(question, passages, history, names)
            for kind, value in llm_rag.split_followups(llm_rag.stream_answer(messages)):
                if kind == "token":
                    answer += value
                    yield event({"token": value})
                else:
                    yield event({"followups": value})
            yield event({"done": True})
        except Exception as exc:
            failed = True
            logger.exception("Generation failed")
            yield event({"error": llm_rag.friendly_error(exc)})
        finally:  # also runs when the visitor presses Stop
            if answer and not failed:
                db.add_turn(chat_id, question, answer, passages)
            elif failed:
                db.refund(quota)

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
