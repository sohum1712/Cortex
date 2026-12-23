"""
backend/mail.py — Account emails, sent through Brevo's HTTPS API.

An HTTP API is used because free web hosts block the usual email ports. Without
a key, messages are written to the server log so local development still works.
"""

import html
import logging
import threading
from urllib.parse import urlparse

import requests
from flask import request
from itsdangerous import BadData, URLSafeTimedSerializer

from config import settings

logger = logging.getLogger(__name__)


def configured() -> bool:
    return bool(settings.BREVO_API_KEY and settings.MAIL_FROM)


def base_url() -> str | None:
    """Where links in emails point. Never trusts the Host header of a public server."""
    if settings.PUBLIC_URL:
        return settings.PUBLIC_URL
    if urlparse(request.host_url).hostname in ("localhost", "127.0.0.1"):
        return request.host_url.rstrip("/")
    logger.error("Set PUBLIC_URL so that emails can link back to the site.")
    return None


def token(secret: str, purpose: str, data: dict) -> str:
    return URLSafeTimedSerializer(secret, salt=purpose).dumps(data)


def read_token(secret: str, purpose: str, value: str, max_age: int) -> dict | None:
    try:
        data = URLSafeTimedSerializer(secret, salt=purpose).loads(value, max_age=max_age)
    except BadData:
        return None
    return data if isinstance(data, dict) else None


def _deliver(to: str, subject: str, body: str) -> None:
    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email", timeout=15,
            headers={"api-key": settings.BREVO_API_KEY},
            json={"sender": {"name": "Cortex", "email": settings.MAIL_FROM},
                  "to": [{"email": to}], "subject": subject, "htmlContent": body})
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.error("Email could not be sent: %s", exc)


def send(to: str, subject: str, intro: str, button: str, link: str) -> None:
    """Send one action email without making the visitor wait."""
    if not configured():
        logger.warning("Email is not configured. %s for %s: %s", subject, to, link)
        return
    safe = html.escape(link, quote=True)
    body = (f"<p>{html.escape(intro)}</p><p><a href=\"{safe}\" style=\"display:inline-block;"
            "background:#000;color:#fff;padding:12px 20px;border-radius:10px;text-decoration:none\">"
            f"{html.escape(button)}</a></p><p style=\"color:#666;font-size:13px\">If you did not ask "
            "for this, you can ignore this email.</p>")
    threading.Thread(target=_deliver, args=(to, subject, body), daemon=True).start()
