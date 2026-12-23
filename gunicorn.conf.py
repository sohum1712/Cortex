"""Gunicorn settings:  gunicorn -c gunicorn.conf.py wsgi:application"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT') or os.environ.get('FLASK_PORT') or '5000'}"

# One process, many threads: the embedding model is loaded once (fits small
# instances), and ChromaDB and the rate limiter are only safe in one process.
workers = 1
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", 8))

timeout = int(os.environ.get("GUNICORN_TIMEOUT", 180))
graceful_timeout = 30
keepalive = 5

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")

limit_request_line = 4094
limit_request_fields = 100
