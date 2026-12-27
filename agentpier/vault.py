"""Authenticated local configuration. The key lives outside the runtime volume."""

import fcntl
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .skills import require

FORMAT = b"AgentPier:runtime-config:v1\x00"
LIMIT = 131072


def _directory(path):
    s = path.lstat()
    require(
        stat.S_ISDIR(s.st_mode)
        and s.st_uid == os.geteuid()
        and stat.S_IMODE(s.st_mode) == 0o700
    )


@contextmanager
def exclusive(home):
    """The service holds this lock until exit. Maintenance must be offline."""
    _directory(home)
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _paths(home, keys):
    _directory(home)
    _directory(keys)
    require(not home.samefile(keys))
    return home / "credentials.enc", keys / "credentials.key"


def _read(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(fd)
        require(
            stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.geteuid()
        )
        require(stat.S_IMODE(s.st_mode) == 0o600 and 0 < s.st_size <= LIMIT)
        data = f.read(LIMIT + 1)
        require(len(data) == s.st_size)
        return data


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path, data):
    require(len(data) <= LIMIT)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".pier-save-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        _sync(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def _load(home, keys):
    blob, secret = map(_read, _paths(home, keys))
    if blob is None and secret is None:
        return None, None
    require(secret is not None and len(secret) == 32)
    require(blob is not None and blob.startswith(FORMAT))
    payload = blob[len(FORMAT) :]
    require(len(payload) > 28)
    try:
        raw = AESGCM(secret).decrypt(payload[:12], payload[12:], FORMAT)
    except InvalidTag:
        raise ValueError("configuration authentication failed") from None
    return json.loads(raw), secret


def load(home, keys):
    return _load(home, keys)[0]


def save(home, keys, values):
    previous, secret = _load(home, keys)
    if previous == values:
        return
    cipher, key = _paths(home, keys)
    if secret is None:
        secret = AESGCM.generate_key(bit_length=256)
        _write(key, secret)
    nonce = os.urandom(12)
    raw = json.dumps(values, separators=(",", ":")).encode()
    _write(cipher, FORMAT + nonce + AESGCM(secret).encrypt(nonce, raw, FORMAT))
    require(load(home, keys) == values)


def forget(home, keys):
    for path in reversed(_paths(home, keys)):
        path.unlink(missing_ok=True)
        _sync(path.parent)
