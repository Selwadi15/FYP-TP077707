"""Accounts: register, sign in and out, change password, and a contact's alerts (role wildlife_contact).
The exact position of an alert comes only from the SQL function view_my_alert_locations, which writes an audit row."""

from flask import Blueprint, current_app, g, jsonify, request, session

from . import auth, contacts

bp = Blueprint("accounts", __name__)

AUDIT_TARGET_MAX = 254


def _ctx():
    return current_app.extensions["wildlife"]


def _db():
    return _ctx()["contact_db"]


def _body():
    return request.get_json(silent=True) or request.form.to_dict()


def _need_db():
    if not _db().enabled:
        return auth.json_error("accounts need the database, which is not configured", 503)
    return None


@bp.get("/api/auth/me")
def me():
    """Who is signed in (or null), and the CSRF token for the next state-changing request."""
    return jsonify({"user": auth.public_user(g.user) if g.user else None, "csrf": auth.csrf_token()})


@bp.post("/api/contacts/register")
def register():
    """Sign up as a pending contact. A repeated email gets the same answer, so emails are not revealed."""
    if auth.limited("register"):
        return auth.json_error("too many attempts, try again later", 429)
    error = _need_db()
    if error:
        return error
    try:
        data = contacts.clean_registration(_body())
    except contacts.RegistrationError as e:
        return auth.json_error(str(e), 400)
    try:
        with _db().connect() as conn:
            _db().register_user(conn, data["email"], auth.hash_password(data["password"]), "contact", data["name"],
                                data["organisation"], data["role"])
    except Exception:
        current_app.logger.exception("registering a contact failed")
        return auth.json_error("could not save the registration", 503)
    return jsonify({"status": "pending"}), 202


@bp.post("/api/auth/login")
def login():
    """A wrong email and a wrong password get the same answer. Failed logins are counted in the database."""
    if auth.limited("login"):
        return auth.json_error("too many attempts, try again later", 429)
    error = _need_db()
    if error:
        return error
    cfg = _ctx()["config"]
    data = _body()
    password = data.get("password") if isinstance(data, dict) else None
    password = password if isinstance(password, str) and len(password) <= auth.MAX_PASSWORD else ""
    try:
        email = auth.clean_email(data.get("email") if isinstance(data, dict) else None)
    except auth.InputError:
        auth.waste_time(password)
        return auth.json_error("wrong email or password", 401)
    db = _db()
    try:
        with db.connect() as conn:
            user = db.user_by_email(conn, email)
            if user is None:
                auth.waste_time(password)
                db.add_audit(conn, None, "login_failed", email[:AUDIT_TARGET_MAX], "unknown email")
                return auth.json_error("wrong email or password", 401)
            if user["locked"]:
                return auth.json_error("too many wrong passwords, try again in a few minutes", 429)
            if not auth.check_password(user["password_hash"], password):
                locked = db.record_failed_login(conn, user["id"], cfg["LOGIN_MAX_FAILED"], cfg["LOGIN_LOCK_MINUTES"])
                db.add_audit(conn, user["id"], "login_failed", f"user {user['id']}", None)
                if locked:
                    db.add_audit(conn, user["id"], "login_lockout", f"user {user['id']}",
                                 f"{cfg['LOGIN_LOCK_MINUTES']} minutes")
                return auth.json_error("wrong email or password", 401)
            if user["status"] not in auth.ACTIVE_STATUSES:
                db.add_audit(conn, user["id"], "login_refused", f"user {user['id']}", user["status"])
                return auth.json_error("this account is not active", 403, "inactive")
            db.record_login_ok(conn, user["id"])
            db.add_audit(conn, user["id"], "login", f"user {user['id']}", None)
    except Exception:
        current_app.logger.exception("login failed")
        return auth.json_error("database unavailable", 503)
    token = auth.start_session(user)
    return jsonify({"user": auth.public_user(user), "csrf": token})


@bp.get("/api/me/species")
def my_species():
    """The species this account has had confirmed (for the count in History). Own scans only."""
    if g.user is None:
        return auth.json_error("sign in first", 401)
    try:
        with _db().connect() as conn:
            rows = _db().found_species(conn, g.user["id"])
    except Exception:
        current_app.logger.exception("reading the species count failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"species": rows, "total": len(rows)})


@bp.post("/api/auth/logout")
def logout():
    auth.end_session()
    return jsonify({"user": None, "csrf": auth.csrf_token()})


@bp.post("/api/auth/password")
def change_password():
    if g.user is None:
        return auth.json_error("sign in first", 401)
    data = _body()
    if not isinstance(data, dict):
        return auth.json_error("send the current and the new password", 400)
    try:
        new = auth.clean_password(data.get("new_password"))
    except auth.InputError:
        return auth.json_error("the new password must have at least 10 characters", 400)
    db = _db()
    try:
        with db.connect() as conn:
            row = db.user_by_id(conn, g.user["id"], with_hash=True)
            current = data.get("current_password")
            if not isinstance(current, str) or not auth.check_password(row["password_hash"], current):
                db.add_audit(conn, g.user["id"], "password_change_failed", f"user {g.user['id']}", None)
                return auth.json_error("the current password is wrong", 403)
            if new == current:
                return auth.json_error("choose a different password", 400)
            db.set_password(conn, g.user["id"], auth.hash_password(new))
            db.add_audit(conn, g.user["id"], "password_changed", f"user {g.user['id']}", None)
    except Exception:
        current_app.logger.exception("changing the password failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"status": "changed"})


# the alerts of a contact

def _verified_contact():
    """(user, None) for an approved contact, else (None, error response)."""
    if g.user is None:
        return None, auth.json_error("sign in first", 401)
    if g.user["must_change_password"]:
        return None, auth.json_error("change your password first", 403)
    if g.user["role"] != "contact":
        return None, auth.json_error("this is for conservation contacts", 403)
    if g.user["status"] != "approved":
        return None, auth.json_error("your account has not been approved yet", 403)
    return g.user, None


@bp.get("/api/contact/alerts")
def contact_alerts():
    user, error = _verified_contact()
    if error:
        return error
    db = _db()
    try:
        with db.connect() as conn:
            alerts = db.contact_alerts(conn, user["id"])
            if any(a["gps_approved"] for a in alerts):
                places = db.alert_locations(conn, user["id"])          # logs one audit row
                for a in alerts:
                    p = places.get(a["id"])
                    a["location"] = {"lat": p[0], "lon": p[1]} if p else None
    except Exception:
        current_app.logger.exception("reading alerts failed")
        return auth.json_error("database unavailable", 503)
    for a in alerts:
        a.pop("gps_approved", None)
    return jsonify({"contact": {"name": user["display_name"], "organisation": user["organisation"], "verified": True},
                    "alerts": alerts})


@bp.get("/api/contact/unread")
def contact_unread():
    """The number of new alerts, for the badge on the Alerts tab. No place is read and no audit row is written."""
    user, error = _verified_contact()
    if error:
        return error
    db = _db()
    try:
        with db.connect() as conn:
            count = db.unread_alert_count(conn, user["id"])
    except Exception:
        current_app.logger.exception("counting alerts failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"unread": count})


@bp.get("/api/contact/map")
def contact_map():
    """Exact places of the contact's own alerts, for the map. The SQL function logs the view."""
    user, error = _verified_contact()
    if error:
        return error
    species = request.args.get("species", "").strip() or None
    db = _db()
    try:
        with db.connect() as conn:
            alerts = [a for a in db.contact_alerts(conn, user["id"]) if a["gps_approved"] and species in (None, a["species"])]
            places = db.alert_locations(conn, user["id"]) if alerts else {}
    except Exception:
        current_app.logger.exception("reading the map failed")
        return auth.json_error("database unavailable", 503)
    points = [{"id": a["id"], "species": a["species"], "common_name": a["common_name"], "created_at": a["created_at"],
               "lat": places[a["id"]][0], "lon": places[a["id"]][1]} for a in alerts if a["id"] in places]
    return jsonify({"points": points})


@bp.post("/api/contact/alerts/<int:alert_id>/acknowledge")
def acknowledge_alert(alert_id):
    user, error = _verified_contact()
    if error:
        return error
    try:
        with _db().connect() as conn:
            found = _db().acknowledge_alert(conn, user["id"], alert_id)
    except Exception:
        current_app.logger.exception("acknowledging an alert failed")
        return auth.json_error("database unavailable", 503)
    if not found:
        return auth.json_error("alert not found", 404)
    return jsonify({"status": "acknowledged"})
