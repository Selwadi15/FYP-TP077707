"""HTTP routes: the page, the service worker and the public API. Account routes are in accounts.py."""

import hashlib
import json
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, make_response, render_template, request

from . import corrections, duplicates, images, privacy, reasons, shell, species_info
from .inference import to_rgb

bp = Blueprint("main", __name__)


def _ctx():
    return current_app.extensions["wildlife"]


def _error(message, status):
    return jsonify({"error": message}), status


@bp.get("/")
@bp.get("/contact")
def index():
    """The Kenali app. /contact is the same page: the script opens the sign-in tab when the path is /contact."""
    return render_template("index.html")


@bp.get("/sw.js")
def service_worker():
    """The service worker, from templates/sw.js. Its cache name has a hash of the shell files (app/shell.py)."""
    static = current_app.static_folder
    template = Path(current_app.root_path) / "templates"
    body = render_template("sw.js", cache_name="kenali-" + shell.version(static, [template / "index.html", template / "sw.js"]),
                           shell=["/"] + shell.shell_urls(static))
    resp = make_response(body)
    resp.mimetype = "text/javascript"
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/api/health")
def health():
    c = _ctx()
    body = {"status": "ok", "model_version": c["classifier"].version,
            "num_classes": len(c["classifier"].classes), "database": c["db"].state(),
            "contact_database": c["contact_db"].state(),
            "demo_live": "on" if (c["config"].get("DEMO_MODE") and c.get("demo_db") is not None
                                  and c["demo_db"].enabled) else "off"}
    if body["database"] == "connected":
        # True when the public role cannot read exact locations (NFR-03)
        body["exact_location_protected"] = c["db"].exact_location_protected()
    return jsonify(body)


def _lookup(names):
    """{scientific_name: {id, common_name, iucn_status}} from the database, or from the seed CSV."""
    c = _ctx()
    found = {n: dict(c["seed"].get(n, {}), id=None) for n in names if n in c["seed"]}
    if c["db"].enabled:
        with c["db"].connect() as conn:
            found.update(c["db"].species_info(conn, names))
    return found


@bp.get("/api/species")
def species():
    c = _ctx()
    if c["db"].enabled:
        try:
            with c["db"].connect() as conn:
                return jsonify({"source": "database", "species": c["db"].list_species(conn)})
        except Exception:
            current_app.logger.exception("species query failed")
            return _error("database unavailable", 503)
    rows = []
    for name in c["classifier"].classes:
        info = c["seed"].get(name, {})
        rows.append({"scientific_name": name, "common_name": info.get("common_name"),
                     "iucn_status": info.get("iucn_status")})
    return jsonify({"source": "model classes", "species": rows})


def _guide_entry(name, info, photo=None):
    """One species for the guide: public text only (no location, no counts, no user data)."""
    card = species_info.species_card(name, info)
    look = card.get("look_alike")
    return {"scientific_name": name, "common_name": info.get("common_name"), "group": info.get("group"),
            "iucn_status": info.get("iucn_status"), "description": card.get("description"),
            "habitat": card.get("habitat"), "diet": card.get("diet"),
            "look_alike": ({"scientific_name": look["scientific_name"], "common_name": look["common_name"],
                            "note": look["note"]} if look else None),
            "links": card["links"],
            "photo": ({k: photo[k] for k in ("image", "thumb", "credit", "credit_url", "width", "height")} if photo else None)}


@bp.get("/api/species/guide")
def species_guide():
    """The species guide, sorted by common name, with an ETag."""
    c = _ctx()
    names = list(c["classifier"].classes)
    try:
        info = _lookup(names)
    except Exception:
        current_app.logger.exception("species guide lookup failed")
        return _error("database unavailable", 503)
    rows = []
    for name in names:
        row = dict(info.get(name, {}))
        row["group"] = c["seed"].get(name, {}).get("group")          # the group is public text from db/species_groups.csv
        rows.append(_guide_entry(name, row, c.get("photos", {}).get(name)))
    rows.sort(key=lambda r: ((r["common_name"] or r["scientific_name"]).lower(), r["scientific_name"]))
    body = {"count": len(rows), "species": rows}
    etag = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:20]
    resp = jsonify(body)
    resp.set_etag(etag)
    resp.headers["Cache-Control"] = "no-cache"                        # always ask, and an unchanged guide answers 304
    return resp.make_conditional(request)


@bp.post("/api/predict")
def predict():
    c = _ctx()
    cfg = c["config"]
    upload = request.files.get("image")
    if upload is None:
        return _error("send the photo as multipart field 'image'", 400)
    data = upload.read(cfg["MAX_UPLOAD_BYTES"] + 1)
    if len(data) > cfg["MAX_UPLOAD_BYTES"]:
        return _error(f"photo is larger than {cfg['MAX_UPLOAD_BYTES'] // (1024 * 1024)} MB", 413)
    try:
        img = images.decode_upload(data, cfg["MAX_IMAGE_PIXELS"])
    except images.ImageError as e:
        return _error(str(e), 400)

    # location only with approval for this scan, else lat and lon are ignored
    gps_approved = privacy.parse_flag(request.form.get("gps_approved"))
    try:
        exact = privacy.usable_location(gps_approved, request.form.get("lat"), request.form.get("lon"))
    except privacy.LocationError as e:
        return _error(str(e), 400)
    masked = privacy.mask_point(*exact, cfg["MASK_DEGREES"]) if exact else None

    result = c["classifier"].predict(img, top_k=cfg["TOP_K"])
    names = [t["species"] for t in result["top_k"]]
    try:
        info = _lookup(names)
    except Exception:
        current_app.logger.exception("species lookup failed")
        return _error("database unavailable", 503)
    for t in result["top_k"]:
        t["common_name"] = info.get(t["species"], {}).get("common_name")
    top = result["top_k"][0]
    top_status = info.get(top["species"], {}).get("iucn_status")
    # The alert rule uses the status column of the species table, not the model: confirmed AND threatened.
    alert_triggered = result["status"] == "confirmed" and top_status in cfg["ALERT_STATUSES"]

    photo_path = images.save_without_exif(to_rgb(img), cfg["UPLOAD_DIR"]) if cfg["SAVE_UPLOADS"] else None

    scan_id = None
    if c["db"].enabled:
        try:
            with c["db"].connect() as conn:
                c["db"].ensure_model_version(conn, result["model_version"], c["classifier"].calibration)
                species_id = info.get(top["species"], {}).get("id")
                duplicate_of = None
                if alert_triggered and species_id is not None and cfg["DUPLICATE_WINDOW_MINUTES"] > 0:
                    # FR-08: the same species within the window of a scan that already sent alerts, near the same
                    # masked place, or both without a location. The scan is stored, but the contacts are not alerted
                    # a second time.
                    candidates = c["db"].duplicate_candidates(conn, species_id, cfg["DUPLICATE_WINDOW_MINUTES"])
                    duplicate_of = duplicates.find_duplicate(candidates, masked, cfg["DUPLICATE_WINDOW_MINUTES"],
                                                             cfg["DUPLICATE_RADIUS_KM"])
                scan_id = c["db"].insert_scan(conn, species_id, top["probability"], result["status"],
                                              result["model_version"], bool(exact), exact, masked, photo_path,
                                              duplicate_of=duplicate_of, user_id=g.user["id"] if g.user else None)
                if alert_triggered and duplicate_of is None:
                    if c["db"].create_alerts(conn, scan_id):
                        c["db"].mark_alerted(conn, scan_id)
        except Exception:
            current_app.logger.exception("saving the scan failed")
            return _error("could not save the scan", 503)

    body = {"status": result["status"], "top_k": result["top_k"], "threshold": result["threshold"],
            "model_version": result["model_version"], "common_name": top.get("common_name"),
            "iucn_status": top_status, "alert_triggered": alert_triggered, "scan_id": scan_id,
            "ood_score": result["ood_score"], "location_used": bool(exact)}
    if scan_id is not None:
        body["correction_token"] = corrections.token_for(scan_id)         # lets the person who made the scan correct it
    if result["status"] == "confirmed":
        # FR-04: public species text
        body["species_info"] = species_info.species_card(top["species"], info.get(top["species"]))
    else:
        # FR-09: reasons and a tip
        body["reason"] = "confidence_below_threshold"
        why = reasons.explain(result["top_k"], result["threshold"], result.get("entropy"), info,
                              margin=cfg["REASON_MARGIN"], min_second=cfg["REASON_MIN_SECOND"],
                              low_top1=cfg["REASON_LOW_TOP1"], spread_entropy=cfg["REASON_SPREAD_ENTROPY"])
        body["reasons"] = why
        body["tip"] = reasons.tip_for(why)
    return jsonify(body)


MAP_DAYS = (1, 90)


def _map_args():
    """(species, days) from the query string, or raises ValueError. species must be a species the model knows."""
    c = _ctx()
    species = request.args.get("species", "").strip() or None
    if species is not None and species not in c["classifier"].classes:
        raise ValueError("unknown species")
    try:
        days = int(request.args.get("days", "30"))
    except ValueError:
        raise ValueError("days must be a number")
    if not MAP_DAYS[0] <= days <= MAP_DAYS[1]:
        raise ValueError("days must be between 1 and 90")
    return species, days


@bp.get("/api/map")
def public_map():
    """Recent confirmed sightings as counted grid squares, read from the view public_scans."""
    c = _ctx()
    try:
        species, days = _map_args()
    except ValueError as e:
        return _error(str(e), 400)
    if not c["db"].enabled:
        return _error("the map needs the database, which is not configured", 503)
    try:
        with c["db"].connect() as conn:
            squares = c["db"].map_squares(conn, species, days)
    except Exception:
        current_app.logger.exception("map query failed")
        return _error("database unavailable", 503)
    return jsonify({"cell": c["config"]["MASK_DEGREES"], "days": days, "species": species, "squares": squares})
