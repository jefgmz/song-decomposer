"""Content-addressed result cache (see ADR-0001)."""

from __future__ import annotations

import dataclasses
import logging
import os
import pickle
import time
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel


def default_max_bytes() -> int:
    """DECOMPOSER_CACHE_GB (default 3; 0 = no limit)."""
    return int(float(os.environ.get("DECOMPOSER_CACHE_GB", "3")) * 1024**3)


def default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "song-decomposer"


log = logging.getLogger(__name__)


class Cache(Protocol):
    def get(self, key: str) -> tuple[bool, Any]: ...
    def put(self, key: str, value: Any) -> None: ...


class NullCache:
    def get(self, key: str) -> tuple[bool, Any]:
        return False, None

    def put(self, key: str, value: Any) -> None:
        return None


class ForbiddenPickle(pickle.UnpicklingError):
    """The entry asks for something an analyzer never writes."""


# What a numpy array or scalar needs to come back, besides our own result classes.
_NUMPY = {
    ("numpy", "dtype"),
    ("numpy", "ndarray"),
    ("numpy._core.numeric", "_frombuffer"),
    ("numpy._core.multiarray", "_reconstruct"),
    ("numpy._core.multiarray", "scalar"),
}


class SafeUnpickler(pickle.Unpickler):
    """A pickle can name any function and call it. Here it can only build the results of the analyzers:
    our dataclasses, named tuples and pydantic models, and numpy arrays. A planted file is refused, not run.
    """

    def find_class(self, module: str, name: str) -> Any:
        if (module, name) in _NUMPY:
            return super().find_class(module, name)
        if module.startswith("decomposer.") and "." not in name:
            found = super().find_class(module, name)
            if (module, name) == ("decomposer.core.measure", "_rebuild_measured"):
                return found
            is_result = isinstance(found, type) and (
                dataclasses.is_dataclass(found)
                or issubclass(found, BaseModel)
                or (issubclass(found, tuple) and hasattr(found, "_fields"))  # NamedTuple
            )
            if is_result and found.__module__ == module:
                return found
        raise ForbiddenPickle(f"{module}.{name}")


class DiskCache:
    """Pickle files under a private directory, read back with SafeUnpickler."""

    def __init__(self, root: Path | None = None, max_bytes: int | None = None) -> None:
        self.root = (root or default_cache_dir()) / "results"
        # Least-recently-used entries go first once the cache passes this size. Separated stems are
        # ~500 MB per 6-minute song, and every analyzer version bump leaves stale entries behind.
        self.max_bytes = default_max_bytes() if max_bytes is None else max_bytes
        for stale in self.root.glob("*/*.tmp"):  # left by a killed process
            if time.time() - stale.stat().st_mtime > 3600:
                stale.unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.pkl"

    def get(self, key: str) -> tuple[bool, Any]:
        path = self._path(key)
        try:
            with path.open("rb") as f:
                value = SafeUnpickler(f).load()
            os.utime(path)  # recently used: evicted last
            return True, value
        except FileNotFoundError:
            return False, None
        except ForbiddenPickle as e:
            log.warning("cache entry refused (%s): %s", path.name, e)
            path.unlink(missing_ok=True)
            return False, None
        except (pickle.UnpicklingError, EOFError, AttributeError, ModuleNotFoundError, TypeError):
            # Stale entry from an older code layout: drop it and recompute.
            path.unlink(missing_ok=True)
            return False, None

    def put(self, key: str, value: Any) -> None:
        path = self._path(key)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.parent.mkdir(exist_ok=True, mode=0o700)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        try:
            with tmp.open("wb") as f:
                pickle.dump(value, f, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, path)
        except OSError as e:  # disk full: the cache is optional, the analysis is not
            log.warning("cache entry not written: %s", e)
            tmp.unlink(missing_ok=True)
            return
        if self.max_bytes:
            self.evict(keep=path)

    def size(self) -> int:
        return sum(f.stat().st_size for f in self.root.glob("*/*.pkl"))

    def evict(self, keep: Path | None = None) -> int:
        """Delete least-recently-used entries until the cache fits max_bytes. Returns bytes freed."""
        entries = []
        for f in self.root.glob("*/*.pkl"):
            try:
                st = f.stat()
            except FileNotFoundError:
                continue
            entries.append((st.st_mtime, st.st_size, f))
        total = sum(e[1] for e in entries)
        freed = 0
        for _, size, f in sorted(entries):
            if total - freed <= self.max_bytes:
                break
            if keep is not None and f == keep:
                continue
            f.unlink(missing_ok=True)
            freed += size
        return freed
