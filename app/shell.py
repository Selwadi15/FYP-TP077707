"""The files of the app shell and a hash of them. The service worker caches these files, and the hash changes the
cache name whenever one of them changes.
"""

import hashlib
from pathlib import Path

SHELL_SUFFIXES = (".css", ".js", ".png", ".webmanifest")
# static files that are not part of the Kenali shell
NOT_SHELL = {"demo.css", "demo_live.js", "admin.css", "admin.js", "reviewer.js"}

_cache = {}


def shell_files(static_folder):
    """Sorted paths of the shell files below the static folder."""
    root = Path(static_folder)
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in SHELL_SUFFIXES and p.name not in NOT_SHELL)


def shell_urls(static_folder):
    root = Path(static_folder)
    return ["/static/" + p.relative_to(root).as_posix() for p in shell_files(static_folder)]


def version(static_folder, extra_files=()):
    """A short hash of the shell files and extra files, recomputed when a size or modified time changes."""
    files = shell_files(static_folder) + [Path(f) for f in extra_files]
    signature = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files)
    if _cache.get("signature") != signature:
        digest = hashlib.sha256()
        for p in files:
            digest.update(p.name.encode("utf-8"))
            digest.update(p.read_bytes())
        _cache["signature"] = signature
        _cache["version"] = digest.hexdigest()[:12]
    return _cache["version"]
