r"""Make the admin account, or set a new password for it. Run it as the database owner.

An admin can only be made here: the web app and its database logins cannot create one (the trigger on users refuses).
The owner login is read from DATABASE_URL_ADMIN in the environment, .env.local or .env. The web app never reads it.

  .\.venv\Scripts\python.exe tools/seed_admin.py --email you@example.org --name "Your Name"
  .\.venv\Scripts\python.exe tools/seed_admin.py --email you@example.org --reset     (new password for that admin)

  .\.venv\Scripts\python.exe tools/seed_admin.py --demo-contacts      (three approved test contacts for a demo)

The password is asked twice and is never printed or stored in plain text. Email is only a login name; nothing is sent.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import auth  # noqa: E402


def admin_url(root=ROOT, env=None):
    """The owner connection string: the environment first, then .env.local, then .env. None if it is not set."""
    env = os.environ if env is None else env
    if env.get("DATABASE_URL_ADMIN"):
        return env["DATABASE_URL_ADMIN"]
    for name in (".env.local", ".env"):
        value = dotenv_values(Path(root) / name).get("DATABASE_URL_ADMIN")
        if value:
            return value
    return None


def connect(url):
    import psycopg2
    return psycopg2.connect(url, connect_timeout=5)


def ask_hidden(prompt):
    """getpass on a real terminal. On Windows getpass reads the console, not stdin, so when the input is a pipe or a
    task window it waits for keys nobody can type and prints nothing. In that case read a visible line instead."""
    if sys.stdin is not None and sys.stdin.isatty():
        return getpass.getpass(prompt)
    print(prompt + "(input is not a terminal, so it is not hidden) ", end="", flush=True)
    return sys.stdin.readline().rstrip(chr(13) + chr(10))


def read_password(ask, who="the admin"):
    first = ask(f"Password for {who} (at least 10 characters): ")
    if ask("Again: ") != first:
        raise ValueError("the two passwords are not the same")
    return auth.clean_password(first)


def create_admin(cur, email, name, password_hash):
    cur.execute("INSERT INTO users (email, password_hash, role, display_name, status, approved_at) "
                "VALUES (%s, %s, 'admin', %s, 'approved', now()) ON CONFLICT DO NOTHING", (email, password_hash, name))
    return cur.rowcount == 1


def reset_admin(cur, email, password_hash):
    cur.execute("UPDATE users SET password_hash = %s, must_change_password = false, failed_login_count = 0, "
                "locked_until = NULL, status = 'approved' WHERE email = %s AND role = 'admin'", (password_hash, email))
    return cur.rowcount == 1


DEMO_CONTACTS = (("demo.scientist@example.org", "Demo Scientist", "scientist"),
                 ("demo.ngo@example.org", "Demo NGO", "ngo"),
                 ("demo.vet@example.org", "Demo Vet", "vet"))


def create_demo_contacts(cur, password_hash):
    """Approved test contacts, made with the owner login (a web login can only make pending ones). Returns (made,
    skipped): the emails that were new and the ones that were already there, which are left alone."""
    made, skipped = [], []
    for email, name, kind in DEMO_CONTACTS:
        cur.execute("INSERT INTO users (email, password_hash, role, display_name, organisation, organisation_type, status, "
                    "approved_at) VALUES (%s, %s, 'contact', %s, 'Demo', %s, 'approved', now()) ON CONFLICT DO NOTHING",
                    (email, password_hash, name, kind))
        (made if cur.rowcount == 1 else skipped).append(email)
    return made, skipped


def main(argv=None, ask=ask_hidden, out=print, connector=connect, root=ROOT, env=None):
    parser = argparse.ArgumentParser(description="Make the admin account of Kenali.")
    parser.add_argument("--email", help="the login name of the admin")
    parser.add_argument("--name", default="Admin", help="the display name (default: Admin)")
    parser.add_argument("--reset", action="store_true", help="set a new password for an existing admin")
    parser.add_argument("--demo-contacts", action="store_true", help="make three approved test contacts instead")
    args = parser.parse_args(argv)

    email = None
    if not args.demo_contacts:
        try:
            email = auth.clean_email(args.email)
        except auth.InputError:
            out("That does not look like an email address." if args.email else "--email is needed.")
            return 2
    url = admin_url(root, env)
    if not url:
        out("DATABASE_URL_ADMIN is not set (environment, .env.local or .env).")
        return 2
    try:
        password_hash = auth.hash_password(read_password(ask, "the demo contacts" if args.demo_contacts else "the admin"))
    except auth.InputError:
        out("No account was changed: the password needs at least 10 characters.")
        return 1
    except ValueError as e:
        out(f"No account was changed: {e}.")
        return 1

    out("Connecting as the database owner...")
    try:
        conn = connector(url)
    except Exception as e:                                   # a wrong password or a stopped server
        out(f"Could not connect to the database: {type(e).__name__}. Is PostgreSQL running and is DATABASE_URL_ADMIN right?")
        return 1
    try:
        with conn:
            with conn.cursor() as cur:
                if args.demo_contacts:
                    made, skipped = create_demo_contacts(cur, password_hash)
                    done = True
                else:
                    done = reset_admin(cur, email, password_hash) if args.reset else create_admin(cur, email, args.name.strip() or "Admin", password_hash)
    finally:
        conn.close()
    if args.demo_contacts:
        for email in made:
            out(f"Created {email} (approved)")
        for email in skipped:
            out(f"Skipped {email} (already exists, password not changed)")
        out(f"Done: {len(made)} created, {len(skipped)} skipped." + (" The new ones use the password you typed." if made else ""))
        return 0
    if not done:
        out("There is no admin with that email." if args.reset else "That email already has an account. Use --reset to change an admin's password.")
        return 1
    out("The admin password was changed." if args.reset else "The admin account was created. Sign in at /admin.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
