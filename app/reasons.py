"""Why a result is unconfirmed (FR-09). Model output in, codes and plain sentences out.

It uses only the calibrated probabilities, the model's threshold, the entropy of the answer and the look-alike
columns, never a location, a scan or an alert (NFR-03). The cases, with the default settings:
  low_confidence   the top guess is below the threshold (true for every unconfirmed result)
  look_alike_pair  the top two are a known look-alike pair and the second has at least 0.10 probability
  close_call       the top two are less than 0.15 apart and the second has at least 0.10
  spread_out       the top guess is below 0.40 and the normalised entropy is at least 0.40
The defaults are starting points, not tuned on the test split.
"""

DEFAULTS = {"margin": 0.15, "min_second": 0.10, "low_top1": 0.40, "spread_entropy": 0.40}

# Which tip to show: the most specific case that applies. One tip per result.
PRIORITY = ("look_alike_pair", "close_call", "spread_out", "low_confidence")
TIPS = {
    "look_alike_pair": "Take a side view with the whole animal in the frame, so the features that tell the two "
                       "species apart can be seen.",
    "close_call": "Try another photo from a different angle, with the whole animal in view.",
    "spread_out": "Move closer so the animal fills more of the picture, and use better light.",
    "low_confidence": "Get closer, keep the whole animal in view, and photograph it from the side in good light.",
}


def _pct(p):
    return f"{round(p * 100)}%"


def _name(species, lookups):
    return (lookups.get(species) or {}).get("common_name") or species


def _pair_note(a, b, lookups):
    """(is_pair, note): a pair when either species names the other as its look-alike."""
    la, lb = lookups.get(a) or {}, lookups.get(b) or {}
    if la.get("look_alike") == b:
        return True, la.get("look_alike_note") or lb.get("look_alike_note")
    if lb.get("look_alike") == a:
        return True, lb.get("look_alike_note") or la.get("look_alike_note")
    return False, None


def explain(top_k, threshold, entropy=None, lookups=None, *, margin=DEFAULTS["margin"],
            min_second=DEFAULTS["min_second"], low_top1=DEFAULTS["low_top1"], spread_entropy=DEFAULTS["spread_entropy"]):
    """List of {code, text}; empty when the result is confirmed. top_k is [{species, probability}], best first.
    entropy is normalised to [0, 1] or None. lookups maps a scientific name to its common name and look-alike."""
    lookups = lookups or {}
    if not top_k or top_k[0]["probability"] >= threshold:
        return []
    first = top_k[0]
    p1 = first["probability"]
    out = [{"code": "low_confidence",
            "text": f"The best guess is only {_pct(p1)} likely, and the model needs at least {_pct(threshold)} "
                    "to confirm a species."}]
    if len(top_k) > 1:
        second = top_k[1]
        p2 = second["probability"]
        a, b = _name(first["species"], lookups), _name(second["species"], lookups)
        is_pair, note = _pair_note(first["species"], second["species"], lookups)
        if is_pair and p2 >= min_second:
            out.append({"code": "look_alike_pair", "text": f"{a} and {b} look alike." + (f" {note}" if note else "")})
        if p1 - p2 < margin and p2 >= min_second:
            out.append({"code": "close_call",
                        "text": f"The top two guesses, {a} and {b}, are close ({_pct(p1)} and {_pct(p2)}), "
                                "so the model cannot separate them."})
    if entropy is not None and p1 < low_top1 and entropy >= spread_entropy:
        out.append({"code": "spread_out",
                    "text": "No species fits well: all the model's scores are low and spread over many species."})
    return out


def tip_for(reasons):
    """The tip for the most specific reason."""
    codes = {r["code"] for r in reasons}
    for code in PRIORITY:
        if code in codes:
            return TIPS[code]
    return TIPS["low_confidence"]
