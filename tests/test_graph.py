from typing import Any, ClassVar

import numpy as np
import pytest

from decomposer.audio import Audio
from decomposer.core.cache import DiskCache
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    GraphError,
    Pipeline,
)


class Cfg(AnalyzerConfig):
    k: int = 1


def make(name: str, requires=(), fn=None, version="1", optional=()):
    calls = {"n": 0}

    class A(Analyzer):
        config_model = Cfg

        def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> Any:
            calls["n"] += 1
            return fn(inputs) if fn else name

    A.name, A.version, A.requires, A.optional = name, version, tuple(requires), tuple(optional)
    return A, calls


AUDIO = Audio.from_mono(np.zeros(1000, dtype=np.float32), 1000)


def test_runs_in_dependency_order_and_passes_inputs():
    a, _ = make("a")
    b, _ = make("b", ["a"], lambda i: i["a"] + "b")
    c, _ = make("c", ["b"], lambda i: i["b"] + "c")
    res = Pipeline([c(), a(), b()]).run(AUDIO, ["c"])
    assert res.outputs["c"] == "abc"


def test_cycle_and_missing_dependency_are_reported():
    a, _ = make("a", ["b"])
    b, _ = make("b", ["a"])
    with pytest.raises(GraphError, match="cycle"):
        Pipeline([a(), b()]).plan(["a"])
    c, _ = make("c", ["nope"])
    with pytest.raises(GraphError, match="nope"):
        Pipeline([c()]).plan(["c"])


def test_skip_propagates_to_dependents_only():
    def boom(_):
        raise AnalyzerSkipped("no bass")

    a, _ = make("a", fn=boom)
    b, _ = make("b", ["a"])
    c, _ = make("c")
    res = Pipeline([a(), b(), c()]).run(AUDIO)
    assert res.skipped["a"] == "no bass"
    assert "b" in res.skipped and "c" in res.outputs


def test_cache_hits_and_invalidation_by_version_and_config(tmp_path):
    cache = DiskCache(tmp_path)
    a, calls = make("a")
    Pipeline([a()], cache).run(AUDIO)
    res = Pipeline([a()], cache).run(AUDIO)
    assert calls["n"] == 1 and "a" in res.cache_hits

    Pipeline([a(k=2)], cache).run(AUDIO)  # config change → recompute
    assert calls["n"] == 2

    a2, calls2 = make("a", version="2")
    Pipeline([a2()], cache).run(AUDIO)  # version change → recompute
    assert calls2["n"] == 1


def test_dependent_recomputes_when_upstream_changes(tmp_path):
    cache = DiskCache(tmp_path)
    a, _ = make("a")
    b, calls_b = make("b", ["a"], lambda i: i["a"])
    Pipeline([a(), b()], cache).run(AUDIO)
    Pipeline([a(k=3), b()], cache).run(AUDIO)
    assert calls_b["n"] == 2


class _Unused:
    marker: ClassVar[int] = 0


def test_cache_roundtrips_parametrized_measured(tmp_path):
    from decomposer.core.cache import DiskCache
    from decomposer.core.measure import Measured

    cache = DiskCache(tmp_path)
    value = {"bpm": Measured[float](value=124.0, confidence=0.9, unit="bpm")}
    cache.put("abcd", value)
    hit, got = cache.get("abcd")
    assert hit
    assert got["bpm"].value == 124.0
    assert got["bpm"].tier == "high"
    assert got["bpm"].unit == "bpm"


def test_disk_cache_evicts_least_recently_used(tmp_path):
    import os
    import time

    from decomposer.core.cache import DiskCache

    c = DiskCache(tmp_path, max_bytes=2500)
    blob = b"x" * 1000
    c.put("aa1", blob)
    c.put("bb2", blob)
    old = time.time() - 100
    os.utime(c._path("aa1"), (old, old))
    os.utime(c._path("bb2"), (old + 10, old + 10))
    assert c.get("aa1")[0]  # touching it makes bb2 the oldest
    c.put("cc3", blob)  # 3 × ~1 KB > 2.5 KB: one entry must go
    assert c.get("aa1")[0] and c.get("cc3")[0]
    assert not c.get("bb2")[0]
    assert c.size() <= 2500
