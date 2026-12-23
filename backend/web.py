"""backend/web.py — Shared request helpers."""

from functools import wraps
from urllib.parse import urlparse

from flask import jsonify, request

from backend.services import limiter
from config import settings


def error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def rate_limited(bucket: str, setting: str):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not limiter.allow(f"{bucket}:{request.remote_addr}", getattr(settings, setting)):
                return error("Too many requests. Please wait a minute and try again.", 429)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def block_cross_site_writes():
    origin = request.headers.get("Origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
        if urlparse(origin).netloc != request.host:
            return error("Cross-site request blocked.", 403)


def json_body() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def text_field(name: str, limit: int) -> str:
    value = json_body().get(name)
    return value.strip()[:limit] if isinstance(value, str) else ""
