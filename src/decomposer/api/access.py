"""The key that opens the app to other devices (docs/adr/0005-security.md).

On this computer alone the app asks for nothing. Opened to the network it always has a key: the one in
DECOMPOSER_ACCESS_KEY, or a new one on every start, shown in the terminal. The key is exchanged once for a
cookie that no script and no other site can use.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import socket
import threading
import time
from pathlib import Path

from decomposer.i18n import t

COOKIE = "song_decomposer"
SESSION_S = 30 * 86_400
MIN_KEY = 12
# No 0/O, 1/I/L: it gets typed on a phone.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
TRIES = 8
WAIT_S = 60.0


def new_key() -> str:
    """12 characters, 59 bits: with `Access.wait`, far beyond guessing."""
    chars = [secrets.choice(ALPHABET) for _ in range(12)]
    return "-".join("".join(chars[i : i + 4]) for i in (0, 4, 8))


def key_from_env() -> str | None:
    key = os.environ.get("DECOMPOSER_ACCESS_KEY", "").strip()
    if key and len(_plain(key)) < MIN_KEY:
        raise ValueError(
            t(
                "DECOMPOSER_ACCESS_KEY must have at least {n} characters",
                "DECOMPOSER_ACCESS_KEY debe tener al menos {n} caracteres",
                n=MIN_KEY,
            )
        )
    return key or None


def _plain(key: str) -> bytes:
    """Typed with or without dashes, in capitals or not."""
    return "".join(c for c in key.upper() if c not in "- ").encode()


class Access:
    def __init__(self, key: str) -> None:
        self._key = _plain(key)
        self._sign = hashlib.sha256(b"song-decomposer session" + self._key).digest()
        self._failed: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def _mac(self, expires: str) -> str:
        return hmac.new(self._sign, expires.encode(), hashlib.sha256).hexdigest()

    def session(self) -> str:
        expires = str(int(time.time()) + SESSION_S)
        return f"{expires}.{self._mac(expires)}"

    def valid(self, session: str) -> bool:
        expires, _, mac = session.partition(".")
        if not (expires.isascii() and expires.isdecimal() and mac.isascii()):
            return False
        return hmac.compare_digest(mac, self._mac(expires)) and int(expires) > time.time()

    def wait(self, who: str) -> float:
        """Seconds this address has to wait before trying again."""
        with self._lock:
            n, last = self._failed.get(who, (0, 0.0))
            left = last + WAIT_S - time.monotonic()
            return left if n >= TRIES and left > 0 else 0.0

    def open(self, key: str, who: str) -> str | None:
        """The session for the right key, or None."""
        ok = hmac.compare_digest(_plain(key), self._key)
        with self._lock:
            now = time.monotonic()
            # Forget old failures, so the table cannot grow for ever.
            self._failed = {k: v for k, v in self._failed.items() if now - v[1] < WAIT_S}
            if not ok:
                self._failed[who] = (self._failed.get(who, (0, 0.0))[0] + 1, now)
        return self.session() if ok else None


def lan_address() -> str | None:
    """This computer's address in its network, for the user to type on another device."""
    if Path("/.dockerenv").exists():
        return None  # a container only knows its own address, which nobody else can reach
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # picks a route; a datagram socket sends nothing on connect
        except OSError:
            return None
        return s.getsockname()[0]
