"""Local alert file: a permanent record of every alert, whatever happens to the push."""

from __future__ import annotations

from pathlib import Path


def append(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{text}\n\n")
