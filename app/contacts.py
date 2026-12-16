"""Input checks for the registration of a conservation contact."""

from . import auth

ROLES = ("scientist", "ngo", "vet", "ranger")
LIMITS = {"name": 120, "organisation": 160, "email": 254}


class RegistrationError(ValueError):
    pass


def clean_registration(data):
    """Return {name, organisation, role, email, password}: the email in lower case, the password as sent, or raise
    RegistrationError. role is the type of organisation (scientist, ngo, vet or ranger)."""
    if not isinstance(data, dict):
        raise RegistrationError("send name, organisation, role, email and password")
    out = {}
    for key in ("name", "organisation", "role", "email"):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise RegistrationError(f"{key} is required")
        value = value.strip()
        if any(ord(ch) < 32 for ch in value):
            raise RegistrationError(f"{key} has a control character")
        out[key] = value
    for key, limit in LIMITS.items():
        if len(out[key]) > limit:
            raise RegistrationError(f"{key} is longer than {limit} characters")
    out["role"] = out["role"].lower()
    if out["role"] not in ROLES:
        raise RegistrationError("role must be scientist, ngo, vet or ranger")
    try:
        out["email"] = auth.clean_email(out["email"])
        out["password"] = auth.clean_password(data.get("password"))
    except auth.InputError as e:
        raise RegistrationError(f"{e} is not valid")
    return out
