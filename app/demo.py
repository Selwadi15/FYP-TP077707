"""The presenter page /demo/live. It shows EXACT locations, so a request is served only when ALL of these hold:
  * DEMO_MODE is on (otherwise 404);
  * it comes from 127.0.0.1 or ::1;
  * no proxy or tunnel header is present (a Cloudflare tunnel reaches Flask from 127.0.0.1, so the address alone proves
    nothing);
  * the Host header is 127.0.0.1 or localhost.
Every refusal is a plain 404. The data comes from DATABASE_URL_DEMO (role wildlife_demo, SELECT only, read-only
transactions), never from the public or contact connection."""

import re
from datetime import datetime, timezone

from flask import Blueprint, abort, current_app, jsonify, render_template, request

bp = Blueprint("demo", __name__)

LOCAL_ADDRS = ("127.0.0.1", "::1")
LOCAL_HOSTS = ("127.0.0.1", "localhost")
FORWARD_HEADERS = ("X-Forwarded-For", "CF-Connecting-IP", "Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto",
                   "X-Real-IP", "True-Client-IP", "CF-Ray", "CF-Visitor")
ROWS = 15
_HOST = re.compile(r"^(?P<name>[^:\s]+)(:\d{1,5})?$")


def presenter_request(demo_mode, remote_addr, headers, host):
    """True only for a request from the laptop itself that did not come through a proxy or tunnel."""
    if not demo_mode:
        return False
    if remote_addr not in LOCAL_ADDRS:
        return False
    present = {name.lower() for name in headers.keys()}
    if present & {name.lower() for name in FORWARD_HEADERS}:
        return False
    match = _HOST.match((host or "").strip().lower())
    return bool(match) and match.group("name") in LOCAL_HOSTS


def _guard():
    c = current_app.extensions["wildlife"]
    if not presenter_request(c["config"].get("DEMO_MODE", False), request.remote_addr, request.headers,
                             request.headers.get("Host", "")):
        abort(404)
    return c


@bp.get("/demo/live")
def live_page():
    _guard()
    resp = current_app.make_response(render_template("demo_live.html", rows=ROWS))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/demo/live/data")
def live_data():
    c = _guard()
    demo_db = c.get("demo_db")
    if demo_db is None or not demo_db.enabled:
        return jsonify({"error": "DATABASE_URL_DEMO is not set"}), 503
    try:
        with demo_db.connect_readonly() as conn:
            scans = demo_db.demo_scans(conn, ROWS)
            alerts = demo_db.demo_alerts(conn, ROWS)
            users = demo_db.demo_users(conn, ROWS)
            audit = demo_db.demo_audit(conn, ROWS)
            corrections = demo_db.demo_corrections(conn, ROWS)
    except Exception:
        current_app.logger.exception("presenter page query failed")
        return jsonify({"error": "database unavailable"}), 503
    return jsonify({"generated_at": datetime.now(timezone.utc).isoformat(), "scans": scans, "alerts": alerts,
                    "users": users, "audit": audit, "corrections": corrections})
