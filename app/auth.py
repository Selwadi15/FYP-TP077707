"""Passwords, the login session, CSRF and the rate limit. The email is only a login name and nothing is sent to it."""

import hmac
import re
import secrets
import time
from collections import deque

from flask import abort, current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

MIN_PASSWORD = 10
MAX_PASSWORD = 200                  # a very long password would only make the hash slow
# name@domain.tld, with a last part of at least 2 letters
EMAIL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._%+-]*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$")
ACTIVE_STATUSES = ("pending", "approved")           # rejected and deactivated accounts have no session

_dummy = {}


class InputError(ValueError):
    pass


def hash_password(password):
    return generate_password_hash(password)


def check_password(stored, password):
    """False for an account with no password ('!') or a stored value that is not a hash."""
    if not stored or stored == "!":
        return False
    try:
        return check_password_hash(stored, password)
    except ValueError:
        return False


def waste_time(password):
    """Hash a made up password, so an unknown email takes as long as a wrong password."""
    if "hash" not in _dummy:
        _dummy["hash"] = generate_password_hash(secrets.token_urlsafe(8))
    check_password_hash(_dummy["hash"], password)


def clean_email(value):
    if not isinstance(value, str):
        raise InputError("email")
    value = value.strip().lower()
    if len(value) > 254 or not EMAIL_RE.fullmatch(value) or len(value.split("@")[0]) > 64:
        raise InputError("email")
    return value


def clean_password(value):
    if not isinstance(value, str) or not (MIN_PASSWORD <= len(value) <= MAX_PASSWORD):
        raise InputError("password")
    return value


# rate limit per address. In memory, so it starts again when the app restarts.

class RateLimiter:
    """At most `limit` hits per `seconds` for one key. The key is the address of the caller. Behind a tunnel every
    request may come from 127.0.0.1, so the limits are generous: they stop a script, not a crowd."""

    def __init__(self, limit, seconds, clock=time.monotonic):
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self.hits = {}

    def allow(self, key):
        now = self.clock()
        q = self.hits.setdefault(key, deque())
        while q and now - q[0] > self.seconds:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self.hits) > 5000:                    # forget old keys
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > self.seconds]:
                del self.hits[k]
        return True


def limited(name):
    """True if this caller is over the limit named `name` (a RateLimiter kept in the app extensions)."""
    return not current_app.extensions["wildlife"]["limits"][name].allow(request.remote_addr or "unknown")


# session. The user row is read on every request to the API, so a deactivation works at once.

STATE_CHANGING = ("POST", "PUT", "PATCH", "DELETE")
CSRF_ALWAYS = ("accounts.login", "accounts.register")      # no session yet: the token comes from GET /api/auth/me


def csrf_token():
    if not session.get("csrf"):
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def start_session(user):
    """A new session for this user, with a new CSRF token."""
    session.clear()
    now = int(time.time())
    session.update(uid=user["id"], start=now, last=now)
    session.permanent = True
    return csrf_token()


def end_session():
    session.clear()


def _cfg():
    return current_app.extensions["wildlife"]["config"]


def before_request():
    """Load the signed-in user into g.user and check the CSRF token of state-changing requests."""
    g.user = None
    if not (request.path.startswith("/api/") or request.path.startswith("/admin") or request.path.startswith("/reviewer")):
        return None
    uid = session.get("uid")
    if uid is not None:
        cfg = _cfg()
        now = time.time()
        if now - session.get("last", 0) > cfg["SESSION_IDLE_MINUTES"] * 60 or \
                now - session.get("start", 0) > cfg["SESSION_ABSOLUTE_HOURS"] * 3600:
            session.clear()
        else:
            db = current_app.extensions["wildlife"]["contact_db"]
            try:
                with db.connect() as conn:
                    user = db.user_by_id(conn, uid)
            except Exception:
                current_app.logger.exception("reading the signed-in user failed")
                user = False                           # database problem: keep the session, but nobody is signed in
            if user is None or (user and user["status"] not in ACTIVE_STATUSES):
                session.clear()
            elif user:
                g.user = user
                session["last"] = int(now)
    if request.method in STATE_CHANGING and (session.get("uid") is not None or request.endpoint in CSRF_ALWAYS):
        sent = request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8")):
            abort(403, "CSRF token missing or wrong")
    return None


def public_user(user):
    return {"id": user["id"], "email": user["email"], "role": user["role"], "name": user["display_name"],
            "organisation": user["organisation"], "organisation_type": user["organisation_type"],
            "status": user["status"], "verified": user["role"] == "contact" and user["status"] == "approved",
            "must_change_password": user["must_change_password"]}


def json_error(message, status, code=None):
    body = {"error": message}
    if code:
        body["code"] = code                  # a short word the page can act on; the page never shows the message
    return jsonify(body), status
