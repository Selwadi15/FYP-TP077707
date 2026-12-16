"""Flask app factory. The model bundle is loaded once here, on the CPU."""

import mimetypes
import secrets
from datetime import timedelta

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from .auth import RateLimiter
from .config import load_config
from .admin_db import AdminDatabase
from .db import Database
from .demo_data import DemoDatabase
from .inference import Classifier
from .species import load_groups, load_info, load_photos, load_seed, merge_groups, merge_info


def create_app(overrides=None, classifier=None, db=None, contact_db=None, demo_db=None, admin_db=None):
    """overrides replaces settings (tests use it). classifier, db, contact_db, admin_db and demo_db can be passed in
    (tests pass stand-ins); by default each database is made from its own URL and role. The app never connects as the owner.
    """
    config = load_config()
    config.update(overrides or {})

    mimetypes.add_type("application/manifest+json", ".webmanifest")
    app = Flask(__name__)
    # Flask rejects bigger bodies with 413 before the route runs; the slack covers the multipart envelope.
    app.config["MAX_CONTENT_LENGTH"] = config["MAX_UPLOAD_BYTES"] + 64 * 1024

    app.config.update(
        SECRET_KEY=config["SECRET_KEY"] or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config["SESSION_COOKIE_SECURE"],
        PERMANENT_SESSION_LIFETIME=timedelta(hours=config["SESSION_ABSOLUTE_HOURS"]))

    classifier = classifier or Classifier(config["MODEL_DIR"] / config["MODEL_VERSION"])
    app.extensions["wildlife"] = {
        "config": config,
        "classifier": classifier,
        "db": db or Database(config["DATABASE_URL"]),
        "contact_db": contact_db or Database(config["DATABASE_URL_CONTACT"]),
        "admin_db": admin_db or AdminDatabase(config["DATABASE_URL_SITE_ADMIN"]),
        "demo_db": demo_db or (DemoDatabase(config["DATABASE_URL_DEMO"]) if config["DEMO_MODE"] else None),
        "seed": merge_groups(merge_info(load_seed(config["SPECIES_SEED_CSV"]), load_info(config["SPECIES_INFO_CSV"])),
                             load_groups(config["SPECIES_GROUPS_CSV"])),
        "photos": load_photos(config["SPECIES_PHOTO_DIR"], config["SPECIES_PHOTO_CREDITS_CSV"]),
        "limits": {"login": RateLimiter(config["RATE_LOGIN_PER_10_MIN"], 600),
                   "register": RateLimiter(config["RATE_REGISTER_PER_HOUR"], 3600),
                   "correction": RateLimiter(config["RATE_CORRECTION_PER_HOUR"], 3600)},
    }

    from . import auth
    from .accounts import bp as accounts_bp
    from .admin import bp as admin_bp
    from .corrections import bp as corrections_bp
    from .demo import bp as demo_bp
    from .reviewer import bp as reviewer_bp
    from .routes import bp
    app.register_blueprint(bp)
    app.register_blueprint(accounts_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(reviewer_bp)
    app.register_blueprint(corrections_bp)
    app.before_request(auth.before_request)
    app.register_blueprint(demo_bp)

    @app.errorhandler(HTTPException)
    def json_errors(e):
        return jsonify({"error": e.description}), e.code

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if resp.mimetype == "application/json" and "Cache-Control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    return app
