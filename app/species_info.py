"""What the result card shows about a confirmed species (FR-04). The text comes from the species table or
db/species_info.csv. The status meaning and the links are built here, and the links are search URLs. All public text.
"""

from urllib.parse import quote

# The meaning of each IUCN Red List category in plain words.
IUCN_MEANINGS = {
    "EX": "Extinct: no individuals are left.",
    "EW": "Extinct in the wild: it survives only in captivity.",
    "CR": "Critically Endangered: faces an extremely high risk of extinction in the wild.",
    "EN": "Endangered: faces a very high risk of extinction in the wild.",
    "VU": "Vulnerable: faces a high risk of extinction in the wild.",
    "NT": "Near Threatened: close to qualifying as threatened, or likely to qualify soon.",
    "LC": "Least Concern: not at risk of extinction in the wild at present.",
    "DD": "Data Deficient: there is not enough information to judge its risk.",
    "NE": "Not Evaluated: it has not been assessed yet.",
}


def external_links(scientific_name):
    """Search URLs for the species on the IUCN Red List and on iNaturalist, from the scientific name only."""
    q = quote(scientific_name, safe="")
    return {"iucn_redlist": f"https://www.iucnredlist.org/search?query={q}&searchType=species",
            "inaturalist": f"https://www.inaturalist.org/search?q={q}"}


def _text(value):
    value = (value or "").strip() if isinstance(value, str) else ""
    return value or None


def species_card(scientific_name, info):
    """The species part of a confirmed result. Only what exists is included."""
    info = info or {}
    card = {"scientific_name": scientific_name, "links": external_links(scientific_name)}
    code = info.get("iucn_status")
    if code in IUCN_MEANINGS:
        card["iucn"] = {"code": code, "meaning": IUCN_MEANINGS[code]}
    for key in ("description", "habitat", "diet"):
        if _text(info.get(key)):
            card[key] = _text(info[key])
    name, note = _text(info.get("look_alike")), _text(info.get("look_alike_note"))
    if name or note:
        card["look_alike"] = {"scientific_name": name, "common_name": _text(info.get("look_alike_common_name")),
                              "note": note}
    return card
