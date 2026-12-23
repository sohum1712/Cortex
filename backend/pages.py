"""
backend/pages.py — HTML pages and site files.

/  /app  /login  /signup  /forgot  /reset  /notice/<kind>  /account  /pricing  /privacy  /terms
/favicon.ico  /site.webmanifest  /robots.txt
"""

from flask import (Blueprint, Response, abort, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)

from backend import db, mail, oauth
from backend.services import current_actor, plans
from config import settings

bp = Blueprint("pages", __name__)


@bp.get("/")
def landing():
    return render_template("landing.html", plans=plans())


@bp.get("/app")
def workspace():
    current_actor()
    return render_template("app.html", max_mb=settings.MAX_UPLOAD_MB)


@bp.get("/login")
def login():
    if current_actor().user:
        return redirect(url_for("pages.workspace"))
    return render_template("auth.html", mode="login")


@bp.get("/signup")
def signup():
    if current_actor().user:
        return redirect(url_for("pages.workspace"))
    return render_template("auth.html", mode="signup")


@bp.get("/account")
def account():
    actor = current_actor()
    if not actor.user:
        return redirect(url_for("pages.login"))
    return render_template("account.html", user=actor.user, limits=actor.limits,
                           used=db.used(actor.owner), projects=len(db.projects(actor.owner)),
                           linked=db.providers(actor.user["id"]), providers=oauth.enabled(),
                           can_email=mail.configured())


@bp.get("/forgot")
def forgot():
    return render_template("forgot.html")


@bp.get("/reset")
def reset():
    return render_template("reset.html", token=request.args.get("token", ""))


NOTICES = {
    "verified": ("Email confirmed", "Your account is ready."),
    "email-changed": ("Email changed", "Use your new address the next time you log in."),
    "expired": ("That link no longer works", "It has expired or was already used. Ask for a new one."),
    "signin-failed": ("Sign-in did not finish", "Please try again."),
    "no-email": ("No confirmed email", "That account has no verified email address we can use."),
    "confirm-first": ("Confirm your account first",
                      "An account with this email exists but was never confirmed. Use "
                      "\"Forgot password\" to prove the address is yours, then connect it from your account."),
    "already-linked": ("Already connected", "That sign-in belongs to a different Cortex account."),
}


@bp.get("/notice/<kind>")
def notice(kind: str):
    if kind not in NOTICES:
        abort(404)
    title, message = NOTICES[kind]
    return render_template("notice.html", title=title, message=message)


@bp.get("/pricing")
def pricing():
    return redirect(url_for("pages.landing") + "#plans")


@bp.get("/privacy")
def privacy():
    return render_template("privacy.html", ttl=settings.WORKSPACE_TTL_DAYS,
                           contact=settings.CONTACT_EMAIL, sentry=bool(settings.SENTRY_DSN))


@bp.get("/terms")
def terms():
    return render_template("terms.html", contact=settings.CONTACT_EMAIL)


@bp.get("/favicon.ico")
def favicon():
    return send_from_directory(settings.STATIC_DIR / "icons", "favicon.ico", max_age=86400)


@bp.get("/site.webmanifest")
def manifest():
    icon = lambda name, size: {"src": url_for("static", filename=f"icons/{name}"),
                               "sizes": f"{size}x{size}", "type": "image/png"}
    response = jsonify({
        "name": "Cortex", "short_name": "Cortex", "description": "Ask your documents.",
        "start_url": "/app", "display": "standalone",
        "background_color": "#f9f9f9", "theme_color": "#000000",
        "icons": [icon("icon-192.png", 192), icon("icon-512.png", 512)],
    })
    response.mimetype = "application/manifest+json"
    return response


@bp.get("/robots.txt")
def robots():
    return Response("User-agent: *\nDisallow: /api/\nDisallow: /account\nDisallow: /reset\n", mimetype="text/plain")
