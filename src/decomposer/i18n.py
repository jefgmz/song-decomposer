"""Product text in English and Spanish.

Every sentence a person reads (report, UI messages from the API, CLI) is written once in each language at the
place it is produced:

    t("Bass on every beat.", "Bajo en todos los tiempos.")
    t("{n} notes", "{n} notas", n=12)

The language is a context variable, so the analyzers need no extra argument. An analyzer that writes text sets
``localized = True``: its cache entry then depends on the language (core/graph.py). English is the default; the
web app asks for the user's language with ``?lang=``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

Lang = Literal["en", "es"]
LANGS: tuple[Lang, ...] = ("en", "es")
DEFAULT: Lang = "en"

_current: ContextVar[Lang] = ContextVar("lang", default=DEFAULT)


def current() -> Lang:
    return _current.get()


def parse(value: str | None) -> Lang:
    """'es', 'es-MX', 'es_MX.UTF-8' → 'es'; anything else → English."""
    return "es" if value and value.strip().lower()[:2] == "es" else "en"


def from_env() -> Lang:
    """DECOMPOSER_LANG, else the shell's locale (LC_ALL, LANG)."""
    for var in ("DECOMPOSER_LANG", "LC_ALL", "LANG"):
        if os.environ.get(var):
            return parse(os.environ[var])
    return DEFAULT


@contextmanager
def use(lang: str) -> Iterator[Lang]:
    token = _current.set(parse(lang))
    try:
        yield _current.get()
    finally:
        _current.reset(token)


def set_lang(lang: str) -> None:
    """For a whole process (the CLI, the sandboxed analysis child)."""
    _current.set(parse(lang))


def t(en: str, es: str, /, **values: object) -> str:
    """The sentence in the current language, with {placeholders} filled in."""
    text = es if _current.get() == "es" else en
    return text.format(**values) if values else text


def pick(en: str, es: str) -> str:
    """Like t() without formatting: for text that contains literal braces."""
    return es if _current.get() == "es" else en


def report_name(lang: str, ext: str = "json") -> str:
    """report.json (English) or report.es.json."""
    return f"report.{ext}" if parse(lang) == "en" else f"report.{parse(lang)}.{ext}"
