"""Reading reports safely and formatting numbers and names in the current language."""

from __future__ import annotations

from typing import Any

from decomposer.i18n import current, t

STEMS_EN = {"drums": "drums", "bass": "bass", "vocals": "vocals", "other": "synths and FX"}
STEMS_ES = {"drums": "batería", "bass": "bajo", "vocals": "voces", "other": "synths y FX"}
KEY_ES = {"major": "mayor", "minor": "menor"}


def dig(d: Any, *path: str) -> Any:
    for p in path:
        d = d.get(p) if isinstance(d, dict) else None
    return d


def measured(report: dict[str, Any], *path: str) -> tuple[Any, float]:
    """(value, confidence) of a Measured field; (None, 0) when missing."""
    m = dig(report, *path)
    if not isinstance(m, dict) or m.get("value") is None:
        return None, 0.0
    return m["value"], float(m.get("confidence") or 0.0)


def num(x: float, digits: int = 1) -> str:
    """Decimals as the language writes them (comma in Spanish) and a real minus sign; trailing zeros dropped."""
    s = f"{x:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    if current() == "es":
        s = s.replace(".", ",")
    return s.replace("-", "−")


def signed(x: float, digits: int = 1) -> str:
    s = num(x, digits)
    return s if s.startswith("−") or s == "0" else f"+{s}"


def stem(name: str) -> str:
    """drums → 'drums' / 'batería'; unknown names unchanged."""
    return (STEMS_ES if current() == "es" else STEMS_EN).get(name, name)


def key_name(key: str) -> str:
    """'G# minor' → 'G♯ minor' / 'G♯ menor'."""
    tonic, _, mode = key.partition(" ")
    if current() == "es":
        mode = KEY_ES.get(mode, mode)
    return f"{tonic.replace('#', '♯')} {mode}"


def bars(n: int) -> str:
    return t("{n} bar", "{n} compás", n=n) if n == 1 else t("{n} bars", "{n} compases", n=n)
