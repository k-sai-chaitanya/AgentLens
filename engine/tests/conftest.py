"""Shared fixtures: the legacy content samples and the engine-generated fixture batch."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


def load_fixture(name: str) -> Any:
    """Load one JSON file from the repository-wide fixture directory."""
    path = FIXTURES / name
    if not path.exists():
        raise FileNotFoundError(
            f"missing fixture {path}; generated fixtures come from "
            "`agentlens fixtures --run <scenario> --out tests/fixtures/generated`"
        )
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def fixture() -> Callable[[str], Any]:
    return load_fixture
