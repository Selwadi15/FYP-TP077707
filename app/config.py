"""App settings from environment variables, then .env.local, then .env (see .env.local.example).
The tests set WILDLIFE_SKIP_ENV_FILES=1 so they never read these files."""

import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]

# The owner login is only for tools/seed_admin.py, so the web app never loads it.
NEVER_LOADED = ("DATABASE_URL_ADMIN",)


def load_env_files(root=ROOT):
    """Copy .env.local, then .env, into the environment. A variable already set is kept."""
    for name in (".env.local", ".env"):
        for key, value in dotenv_values(root / name).items():
            if key not in NEVER_LOADED and value is not None and key not in os.environ:
                os.environ[key] = value


if os.environ.get("WILDLIFE_SKIP_ENV_FILES") != "1":
    load_env_files()

DEFAULT_ALERT_STATUSES = ("VU", "EN", "CR")


def _bool(name, default=False):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _tuple(name, default):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return tuple(default)
    return tuple(v.strip().upper() for v in value.split(",") if v.strip())


def load_config():
    """The settings dict, read once by create_app()."""
    model_dir = Path(os.environ.get("MODEL_DIR", ROOT / "app" / "model"))
    version = os.environ.get("MODEL_VERSION", "r50_ft40_s42")
    max_mb = float(os.environ.get("MAX_UPLOAD_MB", "10"))
    demo_mode = _bool("DEMO_MODE", False)
    return {
        "DATABASE_URL": os.environ.get("DATABASE_URL") or None,                  # public routes: role wildlife_app
        "DATABASE_URL_CONTACT": os.environ.get("DATABASE_URL_CONTACT") or None,  # account routes: role wildlife_contact
        "DATABASE_URL_SITE_ADMIN": os.environ.get("DATABASE_URL_SITE_ADMIN") or None,   # admin pages: role wildlife_admin
        # without a SECRET_KEY a new one is made at each start and everybody is signed out
        "SECRET_KEY": os.environ.get("SECRET_KEY") or None,
        "SESSION_COOKIE_SECURE": _bool("SESSION_COOKIE_SECURE", False),
        "SESSION_IDLE_MINUTES": int(os.environ.get("SESSION_IDLE_MINUTES", "30")),
        "SESSION_ABSOLUTE_HOURS": int(os.environ.get("SESSION_ABSOLUTE_HOURS", "8")),
        # the limits per address are loose because behind a tunnel every request has the same address
        "LOGIN_MAX_FAILED": int(os.environ.get("LOGIN_MAX_FAILED", "5")),
        "LOGIN_LOCK_MINUTES": int(os.environ.get("LOGIN_LOCK_MINUTES", "15")),
        "RATE_LOGIN_PER_10_MIN": int(os.environ.get("RATE_LOGIN_PER_10_MIN", "40")),
        "RATE_REGISTER_PER_HOUR": int(os.environ.get("RATE_REGISTER_PER_HOUR", "20")),
        # "This is wrong": scan age limit, suggestions per scan, suggestions per hour per address
        "CORRECTION_MAX_AGE_HOURS": int(os.environ.get("CORRECTION_MAX_AGE_HOURS", "24")),
        "CORRECTION_MAX_PER_SCAN": int(os.environ.get("CORRECTION_MAX_PER_SCAN", "3")),
        "RATE_CORRECTION_PER_HOUR": int(os.environ.get("RATE_CORRECTION_PER_HOUR", "30")),
        "MODEL_DIR": model_dir,
        "MODEL_VERSION": version,
        "TOP_K": int(os.environ.get("TOP_K", "3")),
        "MAX_UPLOAD_BYTES": int(max_mb * 1024 * 1024),
        "MAX_IMAGE_PIXELS": int(os.environ.get("MAX_IMAGE_PIXELS", str(50_000_000))),
        # threatened = Vulnerable or higher. Open decision: add NT
        "ALERT_STATUSES": _tuple("ALERT_STATUSES", DEFAULT_ALERT_STATUSES),
        "MASK_DEGREES": float(os.environ.get("MASK_DEGREES", "0.1")),
        # FR-08 duplicates. Masked positions are cell centres, so a radius under about 11 km means "the same cell"
        "DUPLICATE_WINDOW_MINUTES": int(os.environ.get("DUPLICATE_WINDOW_MINUTES", "60")),
        "DUPLICATE_RADIUS_KM": float(os.environ.get("DUPLICATE_RADIUS_KM", "1.0")),
        # FR-09 reasons for an unconfirmed result (rules in app/reasons.py)
        "REASON_MARGIN": float(os.environ.get("REASON_MARGIN", "0.15")),
        "REASON_MIN_SECOND": float(os.environ.get("REASON_MIN_SECOND", "0.10")),
        "REASON_LOW_TOP1": float(os.environ.get("REASON_LOW_TOP1", "0.40")),
        "REASON_SPREAD_ENTROPY": float(os.environ.get("REASON_SPREAD_ENTROPY", "0.40")),
        # alerts of the last hours that a newly approved contact gets (app/backfill.py); 0 turns it off
        "BACKFILL_HOURS": int(os.environ.get("BACKFILL_HOURS", "24")),
        # /demo/live exists only in DEMO_MODE, and its login is not loaded otherwise
        "DEMO_MODE": demo_mode,
        "DATABASE_URL_DEMO": (os.environ.get("DATABASE_URL_DEMO") or None) if demo_mode else None,
        "SAVE_UPLOADS": _bool("SAVE_UPLOADS", False),
        "UPLOAD_DIR": Path(os.environ.get("UPLOAD_DIR", ROOT / "instance" / "uploads")),
        "SPECIES_SEED_CSV": ROOT / "db" / "seed_species.csv",
        "SPECIES_INFO_CSV": ROOT / "db" / "species_info.csv",
        "SPECIES_GROUPS_CSV": ROOT / "db" / "species_groups.csv",
        "SPECIES_PHOTO_DIR": ROOT / "app" / "static" / "species",
        "SPECIES_PHOTO_CREDITS_CSV": ROOT / "db" / "species_photo_credits.csv",
    }
