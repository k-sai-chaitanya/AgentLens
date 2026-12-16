"""The closed transform set a profile may apply.

A profile is data, so it cannot run code. These functions are the whole vocabulary: a mapping can
rename, select, map a value, convert a number, parse a timestamp or apply a default. Anything else is
a code change and a review, not a configuration edit.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import datetime

Transform = Callable[..., object]

_TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%d-%m-%Y %H:%M",
    "%Y/%m/%d %H:%M:%S",
)


def identity(value: str) -> str:
    return value


def strip(value: str) -> str:
    return value.strip()


def to_int(value: str) -> int:
    """Parse a whole number. A decimal spelling of an integer (`420.0`) is accepted."""
    text = value.strip().replace(",", "")
    if not text:
        raise ValueError("empty number")
    try:
        return int(text)
    except ValueError:
        try:
            number = float(text)
        except ValueError as exc:
            raise ValueError(f"{value!r} is not a number") from exc
        if not number.is_integer():
            raise ValueError(f"{value!r} is not a whole number") from None
        return int(number)


def to_bool(value: str) -> bool:
    text = value.strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"{value!r} is not a boolean")


_CLOCK = re.compile(r"\d{1,3}:\d{2}(?::\d{2})?")


def parse_timestamp(value: str, fmt: str | None = None) -> str:
    """Return an ISO-8601 timestamp, a preserved relative clock time, or raise.

    A transcript often carries `00:06` rather than a date. That value is kept verbatim: converting it
    to a wall-clock date would invent information the source does not contain.
    """
    text = value.strip()
    if not text:
        raise ValueError("empty timestamp")
    if _CLOCK.fullmatch(text):
        return text
    if fmt:
        try:
            return datetime.strptime(text, fmt).isoformat()
        except ValueError as exc:
            raise ValueError(f"{value!r} does not match {fmt!r}") from exc
    candidate = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(candidate).isoformat()
    except ValueError:
        pass
    for pattern in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(text, pattern).isoformat()
        except ValueError:
            continue
    raise ValueError(f"{value!r} is not a recognised timestamp")


TRANSFORMS: Mapping[str, Transform] = {
    "identity": identity,
    "strip": strip,
    "to_int": to_int,
    "to_bool": to_bool,
    "parse_timestamp": parse_timestamp,
}


def apply_transform(
    name: str,
    value: str,
    *,
    fmt: str | None = None,
    mapping: Mapping[str, str] | None = None,
) -> object:
    """Apply one named transform. Mapping is handled here because it needs the profile's table."""
    if name == "map_value":
        if not mapping:
            raise ValueError("map_value needs a map")
        if value in mapping:
            return mapping[value]
        folded = {key.casefold(): result for key, result in mapping.items()}
        return folded.get(value.casefold(), value)
    try:
        transform = TRANSFORMS[name]
    except KeyError as exc:
        raise ValueError(f"unknown transform {name!r}") from exc
    if name == "parse_timestamp":
        return transform(value, fmt)
    return transform(value)


__all__ = [
    "TRANSFORMS",
    "apply_transform",
    "identity",
    "parse_timestamp",
    "strip",
    "to_bool",
    "to_int",
]
