"""
Admin tasks:
  python manage.py check                          test database, email, sign-in and AI settings
  python manage.py set-plan someone@example.com pro
"""

import sys

from backend import db, mail, oauth
from backend.factory import create_app
from backend.services import plans
from config import settings


def check() -> int:
    ok = True
    print(f"Database : {'Postgres' if settings.DATABASE_URL else 'SQLite (lost on free hosts)'}")
    try:
        with db.connect() as connection:
            count = connection.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        print(f"           connected, {count} account(s)")
    except Exception as exc:  # report every kind of connection problem
        ok = False
        print(f"           FAILED: {type(exc).__name__}: {str(exc).splitlines()[0]}")
    print(f"AI key   : {'set' if settings.GROQ_API_KEY else 'MISSING (GROQ_API_KEY)'}")
    print(f"Email    : {'set' if mail.configured() else 'off (BREVO_API_KEY, MAIL_FROM)'}")
    for name, spec in oauth.PROVIDERS.items():
        print(f"{spec['label']:9}: {'set' if name in oauth.enabled() else 'off'}")
    print(f"Public URL: {settings.PUBLIC_URL or 'not set (fine locally)'}")
    return 0 if ok and settings.GROQ_API_KEY else 1


def main(args: list[str]) -> int:
    if args == ["check"]:
        create_app()
        return check()
    if len(args) != 3 or args[0] != "set-plan" or args[2] not in ("free", "pro"):
        print(__doc__)
        return 1
    create_app()
    if not db.set_plan(args[1].strip().lower(), args[2]):
        print("No account with that email.")
        return 1
    print(f"Plan is now {plans()[args[2]]['label']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
