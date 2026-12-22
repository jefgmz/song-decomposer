"""One app per library.

`make app` and Docker share ./data. Two at once would analyse the same songs and overwrite each other's
files. A file lock does not cross from the Mac into Docker's virtual machine, so the owner refreshes a small
file every few seconds, and a second app that sees it fresh does not start.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path

from decomposer.i18n import t

NAME = ".song-decomposer-lock"
BEAT_S = 3.0
STALE_S = 10.0  # three missed beats: the owner is gone (killed, or the computer slept)


class LibraryInUse(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            t(
                "This library is already open in another window of the app (maybe in Docker). "
                "Close that one and open it again.",
                "Esta biblioteca ya está abierta en otra ventana de la app (quizá en Docker). "
                "Cierra esa y vuelve a abrir.",
            )
        )


class LibraryLock:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / NAME
        self.me = uuid.uuid4().hex
        self._stop = threading.Event()

    def _read(self) -> str | None:
        try:
            return self.path.read_text()
        except OSError:
            return None

    def acquire(self) -> None:
        """Watches the content change rather than the clock, which may differ inside Docker."""
        seen, deadline = self._read(), time.monotonic() + STALE_S
        while seen is not None and time.monotonic() < deadline:
            time.sleep(0.25)
            now = self._read()
            if now is None:
                break
            if now != seen:
                raise LibraryInUse
        self._beat()
        time.sleep(0.05)
        if not (self._read() or "").startswith(self.me):  # two starting at the same instant
            raise LibraryInUse
        threading.Thread(target=self._keep, name="library-lock", daemon=True).start()

    def _beat(self) -> None:
        tmp = self.path.with_name(f"{NAME}.{self.me}")
        tmp.write_text(f"{self.me} {time.time()}")
        os.replace(tmp, self.path)

    def _keep(self) -> None:
        while not self._stop.wait(BEAT_S):
            try:
                self._beat()
            except OSError:
                pass  # a full disk: the next beat may work

    def release(self) -> None:
        self._stop.set()
        if (self._read() or "").startswith(self.me):
            self.path.unlink(missing_ok=True)
