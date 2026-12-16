"""A deliberately small JSON path selector.

It supports the shapes a profile needs: dotted keys, list indexes, one-level wildcards and `|`
alternatives. It is not JSONPath and does not evaluate expressions; a profile cannot use it to run
anything.
"""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"[^.\[\]]+|\[[^\]]*\]")


class PathError(LookupError):
    """A path does not exist in the document, or its shape is not selectable."""


def _tokens(path: str) -> list[str]:
    text = path.strip()
    if text.startswith("$"):
        text = text[1:]
    text = text.lstrip(".")
    tokens = _TOKEN.findall(text)
    if not tokens and text:
        raise PathError(f"cannot parse path {path!r}")
    return tokens


def select_one(document: Any, path: str) -> Any:
    """Select one value. Raises `PathError` when a key, index or list is missing."""
    current = document
    for token in _tokens(path):
        if token.startswith("["):
            inner = token[1:-1].strip()
            if inner == "*":
                if not isinstance(current, list):
                    raise PathError(f"{path!r}: '*' needs a list")
                return current
            try:
                index = int(inner)
            except ValueError as exc:
                raise PathError(f"{path!r}: invalid index {token!r}") from exc
            if not isinstance(current, list) or not -len(current) <= index < len(current):
                raise PathError(f"{path!r}: index {index} does not exist")
            current = current[index]
            continue
        if not isinstance(current, dict) or token not in current:
            raise PathError(f"{path!r}: key {token!r} does not exist")
        current = current[token]
    return current


def select(document: Any, path: str) -> Any:
    """Select a value, returning `None` instead of raising for a missing path."""
    try:
        return select_one(document, path)
    except PathError:
        return None


def select_first(document: Any, path: str) -> Any:
    """Try `a|b|c` in order and return the first value that exists."""
    last_error: PathError | None = None
    for candidate in path.split("|"):
        try:
            return select_one(document, candidate)
        except PathError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    return None


def select_list(document: Any, path: str) -> list[Any]:
    """Select a list; a single object is wrapped, anything else is a shape error."""
    value = select_first(document, path)
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


__all__ = ["PathError", "select", "select_first", "select_list", "select_one"]
