"""app.py — Entry point for local development (`python app.py`)."""

from backend.factory import create_app
from config import settings

app = create_app()

if __name__ == "__main__":
    app.run(host=settings.FLASK_HOST, port=settings.FLASK_PORT,
            debug=settings.FLASK_DEBUG, threaded=True, use_reloader=False)
