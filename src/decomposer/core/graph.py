"""Analyzer graph: declarative dependencies, topological execution and content-addressed caching.

See docs/adr/0001-analyzer-graph.md.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, NamedTuple

from pydantic import BaseModel, ConfigDict

from decomposer import i18n
from decomposer.audio import Audio
from decomposer.core.cache import Cache, NullCache

log = logging.getLogger(__name__)


class AnalyzerConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Text(NamedTuple):
    """A sentence in both languages, kept as data and read in the current language (str()).

    For text inside the output of an analyzer whose cache must not depend on the language because the whole
    graph runs on it (the drum hits' notes), and for text written outside an analyzer run.
    """

    en: str
    es: str

    def __str__(self) -> str:
        return i18n.pick(self.en, self.es)


class AnalyzerSkipped(Exception):
    """The analyzer does not apply to this input. Not an error: recorded in the report.

    AnalyzerSkipped("English reason", "motivo en español"): the reason is read in the language of the run.
    """

    def __init__(self, message: str, es: str | None = None) -> None:
        super().__init__(message)
        self.text = Text(message, es) if es is not None else None

    def __str__(self) -> str:
        return str(self.text) if self.text is not None else super().__str__()


class GraphError(Exception):
    pass


@dataclass(frozen=True)
class AnalysisContext:
    audio: Audio
    fingerprint: str


class Analyzer(ABC):
    name: ClassVar[str]
    version: ClassVar[str]
    requires: ClassVar[tuple[str, ...]] = ()
    optional: ClassVar[tuple[str, ...]] = ()
    config_model: ClassVar[type[AnalyzerConfig]] = AnalyzerConfig
    cacheable: ClassVar[bool] = True
    # Writes sentences for people (decomposer.i18n.t): its cache entry depends on the language.
    localized: ClassVar[bool] = False

    def __init__(self, config: AnalyzerConfig | None = None, **overrides: Any) -> None:
        if config is not None and overrides:
            raise ValueError("Pass either a config object or keyword overrides, not both")
        self.config = config if config is not None else self.config_model(**overrides)

    @abstractmethod
    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> Any: ...

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.config!r})"


REGISTRY: dict[str, type[Analyzer]] = {}


def register(cls: type[Analyzer]) -> type[Analyzer]:
    if cls.name in REGISTRY and REGISTRY[cls.name] is not cls:
        raise GraphError(f"Analyzer name '{cls.name}' registered twice")
    REGISTRY[cls.name] = cls
    return cls


@dataclass
class RunResult:
    outputs: dict[str, Any] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)
    cache_hits: set[str] = field(default_factory=set)
    versions: dict[str, str] = field(default_factory=dict)


class Pipeline:
    def __init__(self, analyzers: Iterable[Analyzer], cache: Cache | None = None) -> None:
        self.analyzers: dict[str, Analyzer] = {}
        for a in analyzers:
            if a.name in self.analyzers:
                raise GraphError(f"Duplicate analyzer '{a.name}' in pipeline")
            self.analyzers[a.name] = a
        self.cache: Cache = cache or NullCache()

    def plan(self, targets: Sequence[str]) -> list[str]:
        order: list[str] = []
        state: dict[str, str] = {}

        def visit(name: str, path: tuple[str, ...]) -> None:
            if state.get(name) == "done":
                return
            if state.get(name) == "visiting":
                raise GraphError("Dependency cycle: " + " -> ".join((*path, name)))
            if name not in self.analyzers:
                needed_by = path[-1] if path else "targets"
                raise GraphError(f"No analyzer provides '{name}' (needed by {needed_by})")
            state[name] = "visiting"
            analyzer = self.analyzers[name]
            for dep in analyzer.requires:
                visit(dep, (*path, name))
            for dep in analyzer.optional:
                if dep in self.analyzers:
                    visit(dep, (*path, name))
            state[name] = "done"
            order.append(name)

        for t in targets:
            visit(t, ())
        return order

    @staticmethod
    def _key(analyzer: Analyzer, fingerprint: str, dep_keys: dict[str, str]) -> str:
        payload = json.dumps(
            {
                "analyzer": analyzer.name,
                "version": analyzer.version,
                "config": analyzer.config.model_dump(mode="json"),
                "audio": fingerprint,
                "deps": dep_keys,
                **({"lang": i18n.current()} if analyzer.localized else {}),
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def run(
        self,
        audio: Audio,
        targets: Sequence[str] | None = None,
        fingerprint: str | None = None,
        on_progress: Callable[[str, int, int], None] | None = None,
    ) -> RunResult:
        """Run the plan for targets. on_progress(name, index, total) fires before each analyzer."""
        ctx = AnalysisContext(audio=audio, fingerprint=fingerprint or audio.fingerprint())
        result = RunResult()
        keys: dict[str, str] = {}

        order = self.plan(list(targets) if targets else list(self.analyzers))
        for i, name in enumerate(order):
            analyzer = self.analyzers[name]
            if on_progress is not None:
                on_progress(name, i, len(order))
            result.versions[name] = analyzer.version

            missing = [d for d in analyzer.requires if d in result.skipped]
            if missing:
                result.skipped[name] = i18n.t(
                    "depends on skipped analyses: {names}",
                    "depende de análisis omitidos: {names}",
                    names=", ".join(missing),
                )
                continue

            deps = [*analyzer.requires, *(d for d in analyzer.optional if d in self.analyzers)]
            dep_keys = {d: keys.get(d, "skipped") for d in deps}
            key = self._key(analyzer, ctx.fingerprint, dep_keys)
            keys[name] = key

            if analyzer.cacheable:
                hit, value = self.cache.get(key)
                if hit:
                    result.outputs[name] = value
                    result.cache_hits.add(name)
                    continue

            inputs = {d: result.outputs[d] for d in deps if d in result.outputs}
            t0 = time.perf_counter()
            try:
                value = analyzer.run(ctx, inputs)
            except AnalyzerSkipped as e:
                result.skipped[name] = str(e)
                log.info("skipped %s: %s", name, e)
                continue
            result.timings[name] = time.perf_counter() - t0
            log.info("ran %s in %.2fs", name, result.timings[name])

            result.outputs[name] = value
            if analyzer.cacheable:
                self.cache.put(key, value)

        return result
