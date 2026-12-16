"""The admin page (/admin) and its API, for a signed in admin only. It uses the role wildlife_admin: no password
hashes, exact positions only through the logging SQL function, no deletes. Every change goes to the audit log."""

import datetime
import secrets

from flask import Blueprint, current_app, g, jsonify, render_template, request

from . import auth, backfill, contacts

bp = Blueprint("admin", __name__)

PAGE_SIZE = 50
MAX_LOCATION_SCANS = 100
TEMP_PASSWORD_LETTERS = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ROLE_CHOICES = ("hiker", "contact", "reviewer")           # roles an admin can give (hiker is shown as visitor); never admin

# action -> (status it leads to, statuses it may start from, audit action). Only the approval stamps approved_by.
CHANGES = {
    "approve": ("approved", ("pending", "rejected"), "approve_user", True),
    "reject": ("rejected", ("pending",), "reject_user", False),
    "deactivate": ("deactivated", ("approved",), "deactivate_user", False),
    "reactivate": ("approved", ("deactivated",), "reactivate_user", False),
}


def _ctx():
    return current_app.extensions["wildlife"]


def _db():
    return _ctx()["admin_db"]


@bp.get("/admin")
def page():
    """The page shell. It holds no data, the script asks the API."""
    c = _ctx()
    from .demo import presenter_request                       # the link shows only where /demo/live would answer
    demo_db = c.get("demo_db")
    live = bool(demo_db is not None and demo_db.enabled and presenter_request(
        c["config"].get("DEMO_MODE", False), request.remote_addr, request.headers, request.headers.get("Host", "")))
    return render_template("admin.html", live_view=live)


def _admin_only():
    """None for a signed in admin, else an error response."""
    if g.user is None:
        return auth.json_error("sign in first", 401)
    if g.user["role"] != "admin" or g.user["status"] != "approved":
        return auth.json_error("this is for the admin", 403)
    if g.user["must_change_password"]:
        return auth.json_error("change your password first", 403, "change_password")
    if not _db().enabled:
        return auth.json_error("the admin database is not configured", 503)
    return None


@bp.before_request
def guard():
    if request.path.startswith("/api/admin/"):
        return _admin_only()
    return None


def _page_args():
    try:
        page = max(int(request.args.get("page", "1")), 1)
    except ValueError:
        page = 1
    return (page - 1) * PAGE_SIZE


def _day(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError(name)


def _text(name, limit=120):
    value = request.args.get(name, "").strip()
    return value[:limit] if value else None


def _listing(fn):
    """Rows of a list query, whether there is a next page, and the page number."""
    try:
        with _db().connect() as conn:
            rows, more = fn(conn)
    except ValueError:
        return auth.json_error("a date must look like 2026-12-31", 400)
    except Exception:
        current_app.logger.exception("admin listing failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"rows": rows, "more": more, "page": _page_args() // PAGE_SIZE + 1})


# accounts

@bp.get("/api/admin/users")
def users():
    status, role = _text("status"), _text("role")
    if status not in (None, "pending", "approved", "rejected", "deactivated") or role not in (None, "hiker", "contact", "reviewer", "admin"):
        return auth.json_error("unknown status or role", 400)
    try:
        with _db().connect() as conn:
            rows = _db().list_users(conn, status, role)
    except Exception:
        current_app.logger.exception("listing users failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"rows": rows})


@bp.post("/api/admin/users/<int:user_id>/<action>")
def change_user(user_id, action):
    """approve, reject, deactivate or reactivate. An approval also backfills alerts, in the same transaction."""
    if action not in CHANGES:
        return auth.json_error("unknown action", 404)
    new, allowed, audit_action, stamp = CHANGES[action]
    cfg, db = _ctx()["config"], _db()
    try:
        with db.connect() as conn:
            user = db.get_user(conn, user_id)
            if user is None:
                return auth.json_error("no such account", 404)
            if user["role"] == "admin" or user["id"] == g.user["id"]:
                return auth.json_error("an admin account cannot be changed here", 403)
            if not db.set_status(conn, user_id, new, allowed, g.user["id"] if stamp else None):
                return auth.json_error(f"cannot {action} an account that is {user['status']}", 409)
            given = 0
            if action == "approve" and user["role"] == "contact":
                rows = db.backfill_candidates(conn, user_id, cfg["BACKFILL_HOURS"])
                for scan_id in backfill.eligible(rows, cfg["BACKFILL_HOURS"], cfg["ALERT_STATUSES"]):
                    given += db.add_alert(conn, scan_id, user_id)
            db.add_audit(conn, g.user["id"], audit_action, f"user {user_id}",
                         f"{user['status']} -> {new}" + (f", {given} earlier alerts" if action == "approve" else ""))
    except Exception:
        current_app.logger.exception("changing an account failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"status": new, "alerts_given": given})


@bp.post("/api/admin/users/<int:user_id>/role")
def change_role(user_id):
    """Move an account between hiker (visitor), contact and reviewer. Never to or from admin, never your own account. The
    SQL function checks all of this again and writes the audit row (who, whom, old role, new role) in the same call."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    role, org = data.get("role"), data.get("organisation_type")
    if role not in ROLE_CHOICES:
        return auth.json_error("role must be hiker, contact or reviewer", 400)
    if org is not None and org not in contacts.ROLES:
        return auth.json_error("organisation type must be scientist, ngo, vet or ranger", 400)
    if user_id == g.user["id"]:
        return auth.json_error("you cannot change your own role", 403)
    db = _db()
    try:
        with db.connect() as conn:
            user = db.get_user(conn, user_id)
            if user is None:
                return auth.json_error("no such account", 404)
            if user["role"] == "admin":
                return auth.json_error("an admin account cannot be changed here", 403)
            org = None if role == "hiker" else (org or user.get("organisation_type"))
            if role == "contact" and org is None:
                return auth.json_error("a contact needs an organisation type", 400)
            if role == user["role"] and org == user.get("organisation_type"):
                return auth.json_error("the account already has that role", 409)
            done = db.set_role(conn, g.user["id"], user_id, role, org)
    except Exception:
        current_app.logger.exception("changing a role failed")
        return auth.json_error("database unavailable", 503)
    return jsonify(dict(done, organisation_type=org))


@bp.post("/api/admin/users/<int:user_id>/admin")
def change_admin(user_id):
    """Make an approved account an admin, or remove the admin role from another admin. The admin must type the email of
    the account (spaces and capitals do not count). The SQL function checks the rest again and writes the audit row."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    make_admin, typed = data.get("make_admin"), data.get("confirm_email")
    if not isinstance(make_admin, bool):
        return auth.json_error("make_admin must be true or false", 400)
    if not isinstance(typed, str):
        return auth.json_error("type the email of the account to confirm", 400)
    if user_id == g.user["id"]:
        return auth.json_error("you cannot change your own role", 403)
    db = _db()
    try:
        with db.connect() as conn:
            user = db.get_user(conn, user_id)
            if user is None:
                return auth.json_error("no such account", 404)
            if typed.strip().lower() != user["email"].strip().lower():
                return auth.json_error("the email does not match the account", 400)
            if make_admin and user["role"] == "admin":
                return auth.json_error("the account is already an admin", 409)
            if make_admin and user["status"] != "approved":
                return auth.json_error("only an approved account can become an admin", 409)
            if not make_admin and user["role"] != "admin":
                return auth.json_error("the account is not an admin", 409)
            done = db.set_admin(conn, g.user["id"], user_id, make_admin)
    except Exception:
        current_app.logger.exception("changing the admin role failed")
        return auth.json_error("database unavailable", 503)
    return jsonify(done)


@bp.post("/api/admin/users/<int:user_id>/reset-password")
def reset_password(user_id):
    """A temporary password, shown once. The user must change it at sign in."""
    if user_id == g.user["id"]:
        return auth.json_error("use change password for your own account", 403)
    temp = "".join(secrets.choice(TEMP_PASSWORD_LETTERS) for _ in range(14))
    db = _db()
    try:
        with db.connect() as conn:
            if not db.reset_password(conn, user_id, auth.hash_password(temp)):
                return auth.json_error("no such account", 404)
            db.add_audit(conn, g.user["id"], "password_reset", f"user {user_id}", None)
    except Exception:
        current_app.logger.exception("resetting a password failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"temporary_password": temp})


# scans, alerts, audit, settings

@bp.get("/api/admin/scans")
def scans():
    status = _text("status")
    if status not in (None, "confirmed", "unconfirmed"):
        return auth.json_error("unknown status", 400)
    return _listing(lambda conn: _db().list_scans(conn, _text("species"), status, _day("from"), _day("to"),
                                                  PAGE_SIZE, _page_args()))


@bp.get("/api/admin/alerts")
def alerts():
    state = _text("status")
    if state not in (None, "new", "seen"):
        return auth.json_error("unknown status", 400)
    seen = None if state is None else state == "seen"
    return _listing(lambda conn: _db().list_alerts(conn, _text("species"), seen, _day("from"), _day("to"),
                                                   PAGE_SIZE, _page_args()))


@bp.get("/api/admin/audit")
def audit():
    return _listing(lambda conn: _db().list_audit(conn, _text("action", 60), PAGE_SIZE, _page_args()))


@bp.get("/api/admin/filters")
def filters():
    """The values for the filter boxes: the species names and the audit actions that exist."""
    try:
        with _db().connect() as conn:
            species = _db().list_species(conn)
            actions = _db().audit_actions(conn)
    except Exception:
        current_app.logger.exception("reading the filters failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"species": species, "actions": actions})


@bp.post("/api/admin/locations")
def locations():
    """Exact positions of scans that sent alerts. One audit row per call, written by the SQL function."""
    data = request.get_json(silent=True)
    ids = data.get("scan_ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not ids or len(ids) > MAX_LOCATION_SCANS or \
            not all(isinstance(i, int) and not isinstance(i, bool) and i > 0 for i in ids):
        return auth.json_error("send up to 100 scan numbers", 400)
    try:
        with _db().connect() as conn:
            found = _db().exact_locations(conn, g.user["id"], ids)
    except Exception:
        current_app.logger.exception("reading exact locations failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"locations": {str(k): {"lat": v[0], "lon": v[1]} for k, v in found.items()}})


@bp.get("/api/admin/map")
def exact_map():
    """The exact places of recent scans that sent alerts, for the map. One audit row per call (the SQL function)."""
    species = _text("species")
    try:
        days = int(request.args.get("days", "30"))
    except ValueError:
        days = 0
    if not 1 <= days <= 90:
        return auth.json_error("days must be between 1 and 90", 400)
    db = _db()
    try:
        with db.connect() as conn:
            scans = db.alert_scans(conn, species, days)
            places = db.exact_locations(conn, g.user["id"], [s["id"] for s in scans]) if scans else {}
    except Exception:
        current_app.logger.exception("reading the admin map failed")
        return auth.json_error("database unavailable", 503)
    points = [dict(s, lat=places[s["id"]][0], lon=places[s["id"]][1]) for s in scans if s["id"] in places]
    return jsonify({"points": points})


@bp.get("/api/admin/model")
def model():
    """The model bundle and app settings, read only."""
    c = _ctx()
    cal, cfg = c["classifier"].calibration, c["config"]
    return jsonify({
        "model_version": c["classifier"].version, "architecture": cal.get("arch"), "species_count": len(c["classifier"].classes),
        "temperature": cal.get("temperature"), "threshold": cal.get("threshold"), "source_run": cal.get("source_run"),
        "splits_file": cal.get("splits_file"), "alert_statuses": list(cfg["ALERT_STATUSES"]),
        "mask_degrees": cfg["MASK_DEGREES"], "duplicate_window_minutes": cfg["DUPLICATE_WINDOW_MINUTES"],
        "duplicate_radius_km": cfg["DUPLICATE_RADIUS_KM"], "backfill_hours": cfg["BACKFILL_HOURS"]})
