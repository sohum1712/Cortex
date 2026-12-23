"""
config.py — Centralised application configuration.

A project-root .env file (local development) takes priority over variables
already set on the machine, so a stale system-wide key cannot shadow it. Hosted
deployments have no .env file (it is git- and docker-ignored).
"""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent.resolve()
ENV_FILE = ROOT_DIR / ".env"

# tests set CORTEX_ENV_FILE="" so real keys and databases are never touched
if os.environ.get("CORTEX_ENV_FILE", str(ENV_FILE)):
    load_dotenv(ENV_FILE, override=True)


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip().strip("\ufeff\"'") or default


def _int(name: str, default: int) -> int:
    return int(_str(name, str(default)))


class Settings:
    """Read on every access so tests can change the environment."""

    FRONTEND_DIR = ROOT_DIR / "frontend"
    TEMPLATE_DIR = FRONTEND_DIR / "templates"
    STATIC_DIR = FRONTEND_DIR / "static"

    # ── Storage ─────────────────────────────────────────────────────────────
    DATA_DIR = property(lambda s: Path(_str("DATA_DIR", str(ROOT_DIR / "data"))))
    WORKSPACE_TTL_DAYS = property(lambda s: _int("WORKSPACE_TTL_DAYS", 30))  # 0 = keep forever

    DATABASE_URL = property(lambda s: _str("DATABASE_URL"))  # Postgres; empty = SQLite

    # ── Accounts: email and social sign-in ──────────────────────────────────
    PUBLIC_URL = property(lambda s: (_str("PUBLIC_URL") or _str("RENDER_EXTERNAL_URL")).rstrip("/"))
    BREVO_API_KEY = property(lambda s: _str("BREVO_API_KEY"))
    MAIL_FROM = property(lambda s: _str("MAIL_FROM"))
    GOOGLE_CLIENT_ID = property(lambda s: _str("GOOGLE_CLIENT_ID"))
    GOOGLE_CLIENT_SECRET = property(lambda s: _str("GOOGLE_CLIENT_SECRET"))
    GITHUB_CLIENT_ID = property(lambda s: _str("GITHUB_CLIENT_ID"))
    GITHUB_CLIENT_SECRET = property(lambda s: _str("GITHUB_CLIENT_SECRET"))

    # ── LLM ─────────────────────────────────────────────────────────────────
    GROQ_API_KEY = property(lambda s: _str("GROQ_API_KEY"))
    GROQ_MODEL = property(lambda s: _str("GROQ_MODEL", "openai/gpt-oss-20b"))

    # ── Embeddings & retrieval ──────────────────────────────────────────────
    EMBED_PROVIDER = property(lambda s: _str("EMBED_PROVIDER", "onnx").lower())
    EMBED_MODEL = property(lambda s: _str("EMBED_MODEL", "all-MiniLM-L6-v2"))
    EMBED_CACHE_DIR = property(lambda s: _str("EMBED_CACHE_DIR"))
    CHUNK_SIZE = property(lambda s: _int("CHUNK_SIZE", 800))
    CHUNK_OVERLAP = property(lambda s: _int("CHUNK_OVERLAP", 100))
    TOP_K = property(lambda s: _int("TOP_K", 8))
    GROQ_FALLBACK_MODELS = property(lambda s: [m.strip() for m in _str(
        "GROQ_FALLBACK_MODELS", "openai/gpt-oss-120b,llama-3.3-70b-versatile").split(",") if m.strip()])
    # projects with less text than this are sent to the model whole
    FULL_CONTEXT_CHARS = property(lambda s: _int("FULL_CONTEXT_CHARS", 10000))

    # ── Limits ──────────────────────────────────────────────────────────────
    MAX_UPLOAD_MB = property(lambda s: _int("MAX_UPLOAD_MB", 20))
    MAX_SOURCES = property(lambda s: _int("MAX_SOURCES", 20))
    MAX_CHUNKS_PER_SOURCE = property(lambda s: _int("MAX_CHUNKS_PER_SOURCE", 1500))
    MAX_QUESTION_CHARS = 2000
    CHAT_PER_MINUTE = property(lambda s: _int("CHAT_PER_MINUTE", 20))
    INGEST_PER_MINUTE = property(lambda s: _int("INGEST_PER_MINUTE", 10))

    AUTH_PER_MINUTE = property(lambda s: _int("AUTH_PER_MINUTE", 10))
    GUEST_DAILY_QUESTIONS = property(lambda s: _int("GUEST_DAILY_QUESTIONS", 20))
    FREE_DAILY_QUESTIONS = property(lambda s: _int("FREE_DAILY_QUESTIONS", 100))
    PRO_DAILY_QUESTIONS = property(lambda s: _int("PRO_DAILY_QUESTIONS", 1000))
    DAILY_QUESTION_LIMIT = property(lambda s: _int("DAILY_QUESTION_LIMIT", 2000))  # whole site

    # ── OCR, monitoring, site details ───────────────────────────────────────
    OCR_MAX_PAGES = property(lambda s: _int("OCR_MAX_PAGES", 30))  # 0 disables OCR
    SENTRY_DSN = property(lambda s: _str("SENTRY_DSN"))
    CONTACT_EMAIL = property(lambda s: _str("CONTACT_EMAIL"))

    # ── Web server ──────────────────────────────────────────────────────────
    SECRET_KEY = property(lambda s: _str("SECRET_KEY"))
    COOKIE_SECURE = property(lambda s: _str("COOKIE_SECURE", "false").lower() == "true")
    TRUST_PROXY = property(lambda s: _int("TRUST_PROXY", 0))  # number of reverse proxies
    FLASK_HOST = property(lambda s: _str("FLASK_HOST", "127.0.0.1"))
    FLASK_PORT = property(lambda s: _int("PORT", _int("FLASK_PORT", 5000)))
    FLASK_DEBUG = property(lambda s: _str("FLASK_DEBUG", "false").lower() == "true")


settings = Settings()
