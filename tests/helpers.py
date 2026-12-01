"""Test helpers that read the docs, so tests check the build against the spec rather than a copy of it."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def fenced_blocks(doc: str, language: str) -> list[str]:
    """Every fenced block of one language in a doc, in order."""
    blocks = re.findall(rf"```{language}\n(.*?)```", read(doc), re.DOTALL)
    assert blocks, f"no {language} block in {doc}"
    return blocks
