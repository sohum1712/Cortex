"""
backend/oauth.py — "Continue with Google / GitHub" (OAuth 2 authorisation code).

GET /auth/<provider>            sends the visitor to the provider
GET /auth/<provider>/callback   signs them in, or connects the account
"""

import logging
import secrets
from urllib.parse import urlencode

import requests
from flask import Blueprint, abort, redirect, request, session, url_for

from backend import db, mail
from backend.services import current_actor, sign_in
from config import settings

logger = logging.getLogger(__name__)
bp = Blueprint("oauth", __name__)

PROVIDERS = {
    "google": {
        "label": "Google", "scope": "openid email profile",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
    },
    "github": {
        "label": "GitHub", "scope": "read:user user:email",
        "authorize": "https://github.com/login/oauth/authorize",
        "token": "https://github.com/login/oauth/access_token",
    },
}


def credentials(name: str) -> tuple[str, str]:
    prefix = name.upper()
    return getattr(settings, f"{prefix}_CLIENT_ID"), getattr(settings, f"{prefix}_CLIENT_SECRET")


def enabled() -> dict:
    """Providers that have keys: {"google": "Google", ...}."""
    return {name: p["label"] for name, p in PROVIDERS.items() if all(credentials(name))}


def _callback_url(name: str) -> str:
    path = url_for("oauth.callback", provider=name)
    return f"{mail.base_url() or request.host_url.rstrip('/')}{path}"


def fetch_profile(name: str, code: str) -> dict:
    """Trade the code for {"subject", "email", "name", "avatar"} with a verified email."""
    client, secret = credentials(name)
    reply = requests.post(PROVIDERS[name]["token"], timeout=15, headers={"Accept": "application/json"},
                          data={"client_id": client, "client_secret": secret, "code": code,
                                "grant_type": "authorization_code", "redirect_uri": _callback_url(name)})
    reply.raise_for_status()
    access = reply.json()["access_token"]
    headers = {"Authorization": f"Bearer {access}", "Accept": "application/json"}

    def get(url):
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        return response.json()

    if name == "google":
        info = get("https://openidconnect.googleapis.com/v1/userinfo")
        email = info.get("email") if info.get("email_verified") else None
        return {"subject": info["sub"], "email": email, "name": info.get("name", ""),
                "avatar": info.get("picture", "")}
    info = get("https://api.github.com/user")
    email = next((e["email"] for e in get("https://api.github.com/user/emails")
                  if e.get("primary") and e.get("verified")), None)
    return {"subject": str(info["id"]), "email": email,
            "name": info.get("name") or info.get("login", ""), "avatar": info.get("avatar_url", "")}


def _fail(kind: str):
    return redirect(url_for("pages.notice", kind=kind))


@bp.get("/auth/<provider>")
def start(provider: str):
    if provider not in enabled():
        abort(404)
    state = session["oauth_state"] = secrets.token_urlsafe(24)
    return redirect(PROVIDERS[provider]["authorize"] + "?" + urlencode({
        "client_id": credentials(provider)[0], "redirect_uri": _callback_url(provider),
        "response_type": "code", "scope": PROVIDERS[provider]["scope"], "state": state}))


@bp.get("/auth/<provider>/callback")
def callback(provider: str):
    if provider not in enabled():
        abort(404)
    expected = session.pop("oauth_state", None)
    code = request.args.get("code")
    if not code or not expected or not secrets.compare_digest(expected, request.args.get("state", "")):
        return _fail("signin-failed")
    try:
        profile = fetch_profile(provider, code)
    except (requests.RequestException, KeyError, ValueError):
        logger.exception("%s sign-in failed", provider)
        return _fail("signin-failed")

    linked = db.identity_user(provider, profile["subject"])
    current = current_actor().user
    if current:  # connecting from the account page
        if linked and linked != current["id"]:
            return _fail("already-linked")
        db.link_identity(provider, profile["subject"], current["id"])
        return redirect(url_for("pages.account"))
    if linked and db.user_by_id(linked):
        sign_in(linked)
        return redirect(url_for("pages.workspace"))

    email = (profile["email"] or "").lower()
    if not email:
        return _fail("no-email")
    user = db.user_by_email(email)
    if user and not user["verified"]:
        # Anyone could have registered this address without owning it, so never
        # attach to it silently. A password reset proves ownership.
        return _fail("confirm-first")
    user_id = user["id"] if user else db.create_user(
        email, "", profile["name"], profile["avatar"], verified=True)
    db.link_identity(provider, profile["subject"], user_id)
    sign_in(user_id)
    return redirect(url_for("pages.workspace"))
