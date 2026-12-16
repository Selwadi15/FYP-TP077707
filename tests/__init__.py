"""The tests never read .env or .env.local (WILDLIFE_SKIP_ENV_FILES is set here, before the app is imported), so they
cannot touch a real database."""

import os

os.environ.setdefault("WILDLIFE_SKIP_ENV_FILES", "1")
