"""backend/factory.py — Flask application factory."""

import gzip
import logging
import os
import secrets
from datetime import timedelta

from flask import Flask, jsonify, render_template, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

from config import settings

logger = logging.getLogger(__name__)

CSP = (
    "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https://*.googleusercontent.com https://avatars.githubusercontent.com; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def _secret_key() -> str:
    """Use SECRET_KEY, or create one and keep it next to the data."""
    if settings.DATABASE_URL and not settings.SECRET_KEY:
        raise RuntimeError("Set SECRET_KEY: hosted disks are wiped, which would log everyone out.")
    if settings.SECRET_KEY and not settings.SECRET_KEY.startswith("change-me"):
        return settings.SECRET_KEY
    path = settings.DATA_DIR / ".secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
        logger.warning("SECRET_KEY not set; generated one at %s", path)
    return path.read_text(encoding="utf-8").strip()


def _init_monitoring() -> None:
    """Report errors to Sentry when SENTRY_DSN is set (no personal data is sent)."""
    if not settings.SENTRY_DSN:
        return
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed.")
        return
    sentry_sdk.init(dsn=settings.SENTRY_DSN, send_default_pii=False,
                    max_request_body_size="never", include_local_variables=False)


def _speed_up(app: Flask) -> None:
    """Version static links so browsers can cache them for a year, and gzip text."""
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31_536_000

    @app.url_defaults
    def version_static(endpoint, values):
        if endpoint == "static" and "filename" in values:
            try:
                values["v"] = int(os.stat(os.path.join(app.static_folder, values["filename"])).st_mtime)
            except OSError:
                pass

    @app.after_request
    def compress(response):
        text = response.mimetype.startswith("text/") or response.mimetype in (
            "application/javascript", "application/json", "image/svg+xml")
        if (response.status_code != 200 or not text or response.mimetype == "text/event-stream"
                or "gzip" not in request.headers.get("Accept-Encoding", "")
                or "Content-Encoding" in response.headers):
            return response
        response.direct_passthrough = False
        data = response.get_data()
        if len(data) >= 1000:
            response.set_data(gzip.compress(data, 6))
            response.headers["Content-Encoding"] = "gzip"
            response.vary.add("Accept-Encoding")
        return response


def create_app() -> Flask:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _init_monitoring()

    app = Flask(__name__, template_folder=str(settings.TEMPLATE_DIR),
                static_folder=str(settings.STATIC_DIR))
    app.config.update(
        SECRET_KEY=_secret_key(),
        MAX_CONTENT_LENGTH=settings.MAX_UPLOAD_MB * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.COOKIE_SECURE,
        PERMANENT_SESSION_LIFETIME=timedelta(days=180),
    )
    if settings.TRUST_PROXY:
        hops = settings.TRUST_PROXY
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    from backend import auth, db, oauth, pages, routes
    from backend.services import purge_expired_guests

    db.init()
    for module in (pages, auth, oauth, routes):
        app.register_blueprint(module.bp)

    @app.errorhandler(404)
    def not_found(_):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Not found."}), 404
        return render_template("404.html"), 404

    @app.context_processor
    def account_state():
        return {"signed_in": bool(session.get("uid")), "social": oauth.enabled()}

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.path.startswith("/api/") or request.path in ("/account", "/reset"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.errorhandler(413)
    def too_large(_):
        return jsonify({"error": f"Upload is larger than {settings.MAX_UPLOAD_MB} MB."}), 413

    purge_expired_guests()
    if not settings.GROQ_API_KEY:
        logger.warning("GROQ_API_KEY is not set — chat will not work until it is.")
    # pages and scripts must change together, even if the server is not restarted
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    _speed_up(app)
    return app
