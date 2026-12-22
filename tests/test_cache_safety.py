"""A file planted in the cache is refused, not run (core/cache.py)."""

import os
import pickle

import numpy as np
import pytest

from decomposer.analyzers.bassline import BassNote
from decomposer.core.cache import DiskCache


class Evil:
    def __init__(self, call):
        self.call = call

    def __reduce__(self):
        return self.call


@pytest.mark.parametrize(
    "call",
    [
        (os.system, ("touch {ran}",)),
        (eval, ("open('{ran}', 'w')",)),
        (np.load, ("{ran}",)),  # numpy, but not one of the pieces of an array
    ],
)
def test_planted_code_never_runs(tmp_path, call):
    ran = tmp_path / "ran"
    f, args = call
    cache = DiskCache(tmp_path)
    cache.put("aa11", {"x": 1})
    path = cache._path("aa11")
    path.write_bytes(pickle.dumps(Evil((f, tuple(a.format(ran=ran) for a in args)))))
    assert cache.get("aa11") == (False, None)
    assert not ran.exists() and not path.exists()


def test_functions_of_ours_are_not_reachable_either(tmp_path):
    from decomposer.audio import save_audio

    cache = DiskCache(tmp_path)
    cache.put("aa11", None)
    cache._path("aa11").write_bytes(pickle.dumps(save_audio))
    assert cache.get("aa11") == (False, None)
    # Neither through what a module of ours imported.
    cache.put("aa12", None)
    cache._path("aa12").write_bytes(b"cdecomposer.core.cache\nos.system\n(S'true'\ntR.")
    assert cache.get("aa12") == (False, None)


def test_real_results_still_come_back(tmp_path):
    cache = DiskCache(tmp_path)
    note = BassNote(*range(len(BassNote._fields)))
    value = {
        "n": note,
        "a": np.arange(5.0),
        "b": np.float32(2),
        "c": np.zeros((2, 3), dtype=np.float32)[:, ::2],
    }
    cache.put("bb22", value)
    ok, back = cache.get("bb22")
    assert ok and np.array_equal(back["a"], value["a"]) and np.array_equal(back["c"], value["c"])
    assert back["n"] == note
    assert oct(cache.root.stat().st_mode)[-3:] == "700"
