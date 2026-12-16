"""Species names, status and text from the CSV files, used when there is no database."""

import csv
from pathlib import Path


def load_seed(path):
    """scientific_name -> {common_name, iucn_status}. iucn_status is None where the CSV leaves it empty."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["scientific_name"]: {"common_name": r["common_name"], "iucn_status": r["iucn_status"].strip() or None}
                for r in csv.DictReader(f)}


INFO_FIELDS = ("description", "habitat", "diet", "look_alike", "look_alike_note")


def load_info(path):
    """scientific_name -> text columns; an empty cell is None, a missing file gives {}."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["scientific_name"]: {k: (r.get(k) or "").strip() or None for k in INFO_FIELDS}
                for r in csv.DictReader(f)}


GROUPS = ("Mammals", "Birds", "Reptiles")


def load_groups(path):
    """scientific_name -> group, from db/species_groups.csv."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["scientific_name"]: r["group"].strip() for r in csv.DictReader(f)}


def merge_groups(seed, groups):
    """Add the group to each seed row; a species with no valid group gets None."""
    for name, row in seed.items():
        group = groups.get(name)
        row["group"] = group if group in GROUPS else None
    return seed


def merge_info(seed, info):
    """Add the species text to the seed rows, and the common name of each look-alike for the result card."""
    for name, row in seed.items():
        extra = info.get(name, {})
        for key in INFO_FIELDS:
            row[key] = extra.get(key)
        other = row["look_alike"]
        row["look_alike_common_name"] = seed.get(other, {}).get("common_name") if other else None
    return seed


# display photos (app/static/species, credits in db/species_photo_credits.csv)
PHOTO_LICENCES = {"CC0": "CC0", "CC-BY": "CC BY", "CC-BY-SA": "CC BY-SA", "CC-BY-NC": "CC BY-NC"}


def photo_slug(scientific_name):
    return scientific_name.strip().lower().replace(" ", "_")


def load_photos(photo_dir, credits_path):
    """scientific_name -> {image, thumb, credit, credit_url, width, height}. A species has an entry only if its credit
    row is valid and both files exist. The ?v= part changes when the photo changes."""
    import hashlib
    photo_dir, credits_path = Path(photo_dir), Path(credits_path)
    if not credits_path.is_file():
        return {}
    out = {}
    with open(credits_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            name = r["scientific_name"].strip()
            licence = PHOTO_LICENCES.get(r["license"].strip())
            url = r["observation_url"].strip()
            slug = photo_slug(name)
            main, thumb = photo_dir / f"{slug}.jpg", photo_dir / f"{slug}_thumb.jpg"
            if not (licence and url.startswith("https://www.inaturalist.org/observations/")
                    and main.is_file() and thumb.is_file()):
                continue

            def versioned(path):
                return f"/static/species/{path.name}?v={hashlib.sha256(path.read_bytes()).hexdigest()[:8]}"

            try:
                from PIL import Image
                with Image.open(main) as im:
                    width, height = im.size
            except Exception:
                continue                                         # an unreadable photo is the same as no photo
            out[name] = {"image": versioned(main), "thumb": versioned(thumb), "width": width, "height": height,
                         "credit": f"Photo: {r['observer'].strip()}, {licence}", "credit_url": url}
    return out
