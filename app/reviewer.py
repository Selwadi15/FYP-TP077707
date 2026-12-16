"""The reviewer page (/reviewer) and its API, for a signed in, approved reviewer. It reads the view reviewer_scans through
the account login (wildlife_contact): confirmed scans with the masked position only, newest first. It changes nothing."""

import datetime

from flask import Blueprint, current_app, g, jsonify, redirect, render_template, request

from . import auth

bp = Blueprint("reviewer", __name__)

PAGE_SIZE = 50


def _ctx():
    return current_app.extensions["wildlife"]


def _db():
    return _ctx()["contact_db"]


def _is_reviewer(user):
    return user["role"] == "reviewer" and user["status"] == "approved"


def _reviewer_only():
    """None for a signed in, approved reviewer, else an error response."""
    if g.user is None:
        return auth.json_error("sign in first", 401)
    if not _is_reviewer(g.user):
        return auth.json_error("this is for reviewers", 403)
    if g.user["must_change_password"]:
        return auth.json_error("change your password first", 403, "change_password")
    if not _db().enabled:
        return auth.json_error("the database is not configured", 503)
    return None


@bp.before_request
def guard():
    if request.path.startswith("/api/reviewer/"):
        return _reviewer_only()
    return None


@bp.get("/reviewer")
def page():
    """The page shell. Nobody signed in goes to the sign in of the app, anybody who is not an approved reviewer gets 403."""
    if g.user is None:
        return redirect("/contact")
    if not _is_reviewer(g.user):
        return auth.json_error("this is for reviewers", 403)
    if g.user["must_change_password"]:
        return redirect("/contact")                              # the app asks for a new password first
    return render_template("reviewer.html")


def _day(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError(name)


@bp.get("/api/reviewer/scans")
def scans():
    species = request.args.get("species", "").strip()[:120] or None
    alerted_only = request.args.get("alerted", "") in ("1", "true")
    try:
        page_no = max(int(request.args.get("page", "1")), 1)
    except ValueError:
        page_no = 1
    try:
        day_from, day_to = _day("from"), _day("to")
        with _db().connect() as conn:
            rows, more = _db().reviewer_scans(conn, species, day_from, day_to, alerted_only, PAGE_SIZE, (page_no - 1) * PAGE_SIZE)
    except ValueError:
        return auth.json_error("a date must look like 2026-12-31", 400)
    except Exception:
        current_app.logger.exception("reading the reviewer scans failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"rows": rows, "more": more, "page": page_no})


@bp.get("/api/reviewer/filters")
def filters():
    """The species names for the filter box."""
    try:
        with _db().connect() as conn:
            species = _db().list_species(conn)
    except Exception:
        current_app.logger.exception("reading the species list failed")
        return auth.json_error("database unavailable", 503)
    return jsonify({"species": species})
