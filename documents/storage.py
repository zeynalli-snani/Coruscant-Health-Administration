import os
import secrets
from pathlib import Path

from django.conf import settings


def root():
    path = Path(settings.DOCUMENT_STORAGE_DIR)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _path(name):
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError("Invalid storage name")
    return root() / name[:2] / name


def write(payload):
    name = secrets.token_hex(24)
    path = _path(name)
    path.parent.mkdir(exist_ok=True, mode=0o700)
    temp = path.with_suffix(".part")
    with open(temp, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temp, 0o600)
    os.replace(temp, path)
    return name


def read(name):
    return _path(name).read_bytes()


def delete(name):
    _path(name).unlink(missing_ok=True)
