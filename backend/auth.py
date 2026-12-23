"""
backend/auth.py — Accounts: passwords, email links and account settings.
Google and GitHub sign-in are in oauth.py.

POST   /api/auth/signup        {"email", "password"}
POST   /api/auth/login         {"email", "password"}
POST   /api/auth/logout
POST   /api/auth/forgot        {"email"}
POST   /api/auth/reset         {"token", "password"}
POST   /api/auth/resend
GET    /verify?token=          confirms an address
GET    /confirm-email?token=   confirms a changed address
PATCH  /api/account            {"name"}
POST   /api/account/password   {"current", "password"}
POST   /api/account/email      {"email", "current"}
POST   /api/account/logout-all
DELETE /api/account/providers/<name>
GET    /api/account/export
DELETE /api/account            {"password"} or {"confirm": "DELETE"}
"""

import json
import re

from flask import (Blueprint, Response, current_app, jsonify, redirect, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from backend import db, mail
from backend.services import current_actor, project_store, remove_project, sign_in
from backend.web import block_cross_site_writes, error, json_body, rate_limited, text_field

bp = Blueprint("auth", __name__)
bp.before_request(block_cross_site_writes)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DUMMY_HASH = generate_password_hash("timing-equaliser")
HOUR, DAY = 3600, 86400


def _field(name: str) -> str:
    value = json_body().get(name)
    return value if isinstance(value, str) else ""


def _email_field() -> str:
    email = _field("email").strip().lower()
    return email if len(email) <= 254 and _EMAIL.match(email) else ""


def _weak(password: str):
    if not 8 <= len(password) <= 128:
        return error("Use a password of 8 to 128 characters.")


def _matches(user: dict, password: str) -> bool:
    return bool(user["password"]) and check_password_hash(user["password"], password[:128])


def _token(purpose: str, data: dict) -> str:
    return mail.token(current_app.secret_key, purpose, data)


def _read(purpose: str, value: str, max_age: int):
    return mail.read_token(current_app.secret_key, purpose, value, max_age)


def send_verification(user_id: str, email: str) -> None:
    base = mail.base_url()
    if base:
        link = f"{base}{url_for('auth.verify')}?token={_token('verify', {'u': user_id, 'e': email})}"
        mail.send(email, "Confirm your email for Cortex",
                  "Confirm this address to finish setting up your account.", "Confirm email", link)


def _signed_in():
    user = current_actor().user
    return (user, None) if user else (None, error("You are not logged in.", 401))


# ── Sign up, log in ─────────────────────────────────────────────────────────
@bp.post("/api/auth/signup")
@rate_limited("auth", "AUTH_PER_MINUTE")
def signup():
    email, password = _email_field(), _field("password")
    if not email:
        return error("Enter a valid email address.")
    if weak := _weak(password):
        return weak
    user_id = db.create_user(email, generate_password_hash(password))
    if not user_id:
        return error("An account with this email already exists. Log in instead.", 409)
    sign_in(user_id)
    send_verification(user_id, email)
    return jsonify({"status": "created"}), 201


@bp.post("/api/auth/login")
@rate_limited("auth", "AUTH_PER_MINUTE")
def login():
    email, password = _field("email").strip().lower(), _field("password")
    user = db.user_by_email(email)
    stored = user["password"] if user and user["password"] else _DUMMY_HASH
    valid = check_password_hash(stored, password[:128])
    if not user or not user["password"] or not valid:
        return error("Wrong email or password.", 401)
    sign_in(user["id"])
    return jsonify({"status": "ok"})


@bp.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"status": "ok"})


# ── Forgotten password and email confirmation ───────────────────────────────
@bp.post("/api/auth/forgot")
@rate_limited("auth", "AUTH_PER_MINUTE")
def forgot():
    email = _email_field()
    if not email:
        return error("Enter a valid email address.")
    user, base = db.user_by_email(email), mail.base_url()
    if user and base:
        # the session version makes the link stop working once the password changes
        value = _token("reset", {"u": user["id"], "v": user["session_version"]})
        mail.send(email, "Reset your Cortex password", "Choose a new password. The link lasts one hour.",
                  "Reset password", f"{base}/reset?token={value}")
    # the same reply either way, so addresses cannot be discovered
    return jsonify({"message": "If that address has an account, a reset link is on its way."})


@bp.post("/api/auth/reset")
@rate_limited("auth", "AUTH_PER_MINUTE")
def reset():
    password = _field("password")
    data = _read("reset", _field("token"), HOUR)
    user = data and db.user_by_id(data.get("u", ""))
    if not user or user["session_version"] != data.get("v"):
        return error("This reset link has expired or was already used. Ask for a new one.")
    if weak := _weak(password):
        return weak
    db.set_password(user["id"], generate_password_hash(password))
    db.set_verified(user["id"], user["email"])  # the link proved they read this inbox
    sign_in(user["id"])
    return jsonify({"status": "ok"})


@bp.post("/api/auth/resend")
@rate_limited("auth", "AUTH_PER_MINUTE")
def resend():
    user, refused = _signed_in()
    if refused:
        return refused
    if user["verified"]:
        return jsonify({"message": "Your email is already confirmed."})
    send_verification(user["id"], user["email"])
    return jsonify({"message": "Confirmation email sent."})


@bp.get("/verify")
def verify():
    from flask import request
    data = _read("verify", request.args.get("token", ""), 3 * DAY)
    ok = bool(data) and db.set_verified(data.get("u", ""), data.get("e", ""))
    return redirect(url_for("pages.notice", kind="verified" if ok else "expired"))


@bp.get("/confirm-email")
def confirm_email():
    from flask import request
    data = _read("email", request.args.get("token", ""), DAY)
    user = data and db.user_by_id(data.get("u", ""))
    ok = bool(user) and user["email"] == data.get("old") and db.set_email(user["id"], data.get("new", ""))
    return redirect(url_for("pages.notice", kind="email-changed" if ok else "expired"))


# ── Account settings ────────────────────────────────────────────────────────
@bp.patch("/api/account")
def update_profile():
    user, refused = _signed_in()
    if refused:
        return refused
    db.set_name(user["id"], text_field("name", 60))
    return jsonify({"message": "Profile saved."})


@bp.post("/api/account/password")
@rate_limited("auth", "AUTH_PER_MINUTE")
def change_password():
    user, refused = _signed_in()
    if refused:
        return refused
    if user["password"] and not _matches(user, _field("current")):
        return error("Your current password is wrong.", 403)
    if weak := _weak(_field("password")):
        return weak
    db.set_password(user["id"], generate_password_hash(_field("password")))
    sign_in(user["id"])  # this device stays signed in, others are signed out
    return jsonify({"message": "Password saved. Other devices were signed out."})


@bp.post("/api/account/email")
@rate_limited("auth", "AUTH_PER_MINUTE")
def change_email():
    user, refused = _signed_in()
    if refused:
        return refused
    email, base = _email_field(), mail.base_url()
    if not mail.configured() or not base:
        return error("Changing email needs the site's email service, which is not set up.", 503)
    if not email or email == user["email"]:
        return error("Enter a new, valid email address.")
    if user["password"] and not _matches(user, _field("current")):
        return error("Your current password is wrong.", 403)
    if not db.user_by_email(email):  # same reply either way
        value = _token("email", {"u": user["id"], "old": user["email"], "new": email})
        mail.send(email, "Confirm your new email for Cortex", "Confirm this as your new sign-in address.",
                  "Confirm new email", f"{base}{url_for('auth.confirm_email')}?token={value}")
    return jsonify({"message": "Check the new address for a confirmation link."})


@bp.post("/api/account/logout-all")
def logout_all():
    user, refused = _signed_in()
    if refused:
        return refused
    db.end_sessions(user["id"])
    sign_in(user["id"])
    return jsonify({"message": "Signed out on every other device."})


@bp.delete("/api/account/providers/<name>")
def disconnect(name: str):
    user, refused = _signed_in()
    if refused:
        return refused
    linked = db.providers(user["id"])
    if name not in linked:
        return error("That account is not connected.", 404)
    if not user["password"] and len(linked) == 1:
        return error("Set a password first, or you would have no way to sign in.")
    db.unlink_identity(name, user["id"])
    return jsonify({"message": "Disconnected."})


@bp.get("/api/account/export")
@rate_limited("auth", "AUTH_PER_MINUTE")
def export():
    actor = current_actor()
    if not actor.user:
        return error("You are not logged in.", 401)
    projects = []
    for project in db.projects(actor.owner):
        projects.append({
            "name": project["name"],
            "sources": [s["name"] for s in project_store(project["id"]).sources()],
            "chats": [{"title": c["title"], "messages": db.messages(c["id"])}
                      for c in db.chats(project["id"])],
        })
    data = {"email": actor.user["email"], "name": actor.user["name"], "plan": actor.plan,
            "connected": db.providers(actor.user["id"]), "projects": projects}
    return Response(json.dumps(data, ensure_ascii=False, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=cortex-data.json"})


@bp.delete("/api/account")
@rate_limited("auth", "AUTH_PER_MINUTE")
def delete_account():
    actor = current_actor()
    if not actor.user:
        return error("You are not logged in.", 401)
    if actor.user["password"]:
        if not _matches(actor.user, _field("password")):
            return error("Wrong password.", 403)
    elif _field("confirm") != "DELETE":
        return error("Type DELETE to confirm.", 403)
    for project in db.projects(actor.owner):
        remove_project(project["id"])
    db.delete_user(actor.user["id"])
    session.clear()
    return jsonify({"status": "deleted"})
