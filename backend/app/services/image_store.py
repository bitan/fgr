"""Retained enrolment photos.

``db/schema.sql`` records one ``image_asset`` row per photo pointing at an object
key, and nothing in this repo is an object store. Until one is wired up the bytes
live on local disk, one directory per session, and only the enrolment roles can
read them back - the console fetches them through
``GET /v1/admin/samples/{sample_id}/image``.

Removing a photo deletes the file as well as the row, and whatever enforces
``image_asset.purge_after`` is expected to call :func:`remove` too. A key with no
file on disk is normal, not an error: every photo stored before this module
existed has none, and the console says so rather than showing a broken image.
"""

from pathlib import Path

from ..config import settings

# backend/var/samples - outside the package, so a wheel install does not try to
# write into site-packages.
_DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "var" / "samples"


def root() -> Path:
    return Path(settings.image_dir) if settings.image_dir else _DEFAULT_ROOT


def path_for(key: str) -> Path:
    """Map an asset key to a path, refusing anything that escapes the store.

    The key is written by this server, but a delete request names one too, so it
    is treated as untrusted input rather than a promise.
    """
    base = root().resolve()
    target = (base / key).resolve()
    if target != base and base not in target.parents:
        raise ValueError("asset key outside the image store")
    return target


def save(key: str, data: bytes) -> None:
    """Write the bytes for a key, replacing any earlier copy atomically."""
    target = path_for(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    partial.write_bytes(data)
    partial.replace(target)


def exists(key: str) -> bool:
    try:
        return path_for(key).is_file()
    except ValueError:
        return False


def load(key: str) -> bytes | None:
    try:
        target = path_for(key)
    except ValueError:
        return None
    return target.read_bytes() if target.is_file() else None


def remove(key: str) -> None:
    try:
        target = path_for(key)
    except ValueError:
        return
    try:
        target.unlink()
    except FileNotFoundError:
        return
    # An emptied session directory is noise; drop it if nothing else is in it.
    try:
        target.parent.rmdir()
    except OSError:
        pass
