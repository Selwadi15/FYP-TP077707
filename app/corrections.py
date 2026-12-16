"""'This is wrong': a person suggests another species for a scan. Only the uploader (token) can, a few times and while
the scan is new. A suggestion changes nothing else."""

import hashlib
import hmac

from flask import Blueprint, current_app, g, jsonify, request

from . import auth

bp = Blueprint("corrections", __name__)


def token_for(scan_id):
    key = current_app.config["SECRET_KEY"]
    key = key.encode("utf-8") if isinstance(key, str) else key
    return hmac.new(key, f"correction:{scan_id}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]


@bp.post("/api/scans/<int:scan_id>/correction")
def add_correction(scan_id):
    c = current_app.extensions["wildlife"]
    cfg, db = c["config"], c["db"]
    if auth.limited("correction"):
        return auth.json_error("too many suggestions, try again later", 429, "rate")
    data = request.get_json(silent=True)
    name = data.get("species") if isinstance(data, dict) else None
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not hmac.compare_digest(token.encode("utf-8"), token_for(scan_id).encode("utf-8")):
        return auth.json_error("this scan cannot be corrected from here", 403, "token")
    if not isinstance(name, str) or name not in c["classifier"].classes:
        return auth.json_error("choose one of the species in the guide", 400, "species")
    if not db.enabled:
        return auth.json_error("suggestions need the database, which is not configured", 503)
    try:
        with db.connect() as conn:
            info = db.species_info(conn, [name]).get(name)
            if not info or info.get("id") is None:
                return auth.json_error("choose one of the species in the guide", 400, "species")
            ctx = db.correction_context(conn, scan_id)
            if ctx is None:
                return auth.json_error("no such scan", 404)
            if ctx["age_seconds"] >= cfg["CORRECTION_MAX_AGE_HOURS"] * 3600:
                return auth.json_error("this scan is too old to correct", 409, "too_old")
            if ctx["species_id"] == info["id"]:
                return auth.json_error("that is the species Kenali gave", 400, "same")
            if ctx["corrections"] >= cfg["CORRECTION_MAX_PER_SCAN"]:
                return auth.json_error("this scan already has the most suggestions", 409, "limit")
            db.add_correction(conn, scan_id, g.user["id"] if g.user else None, info["id"])
    except Exception:
        current_app.logger.exception("saving a correction failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"status": "saved"}), 201
