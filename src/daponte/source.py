"""Source files and spans."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path


class SourceFile:
    """A named piece of source text with fast offset → line/column lookup."""

    def __init__(self, name: str, text: str) -> None:
        self.name = name
        self.text = text
        self._line_starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                self._line_starts.append(i + 1)

    def line_col(self, offset: int) -> tuple[int, int]:
        """Return the 1-based (line, column) of an offset."""
        line_index = bisect.bisect_right(self._line_starts, offset) - 1
        bom = 1 if line_index == 0 and offset > 0 and self.text.startswith("\ufeff") else 0  # not a character (179h-7)
        return line_index + 1, offset - self._line_starts[line_index] + 1 - bom

    def line_text(self, line: int) -> str:
        start = self._line_starts[line - 1]
        end = self._line_starts[line] - 1 if line < len(self._line_starts) else len(self.text)
        text = self.text[start:end].rstrip("\r")
        return text[1:] if line == 1 and text.startswith("\ufeff") else text

    def __repr__(self) -> str:
        return f"SourceFile({self.name!r})"


@dataclass(frozen=True, eq=False)
class Span:
    source: SourceFile
    start: int
    end: int

    def to(self, other: "Span") -> "Span":
        return Span(self.source, self.start, other.end)

    @property
    def text(self) -> str:
        return self.source.text[self.start : self.end]

    def location(self) -> str:
        line, col = self.source.line_col(self.start)
        return f"{self.source.name}:{line}:{col}"


def named(root: Path, name: str) -> str:
    """The name a package's file has in its folder: `name` ("daponte.toml"), or the name from when the language was
    called Veyra ("veyra.toml") where only that one is there."""
    old = "veyra" + name.removeprefix("daponte")
    return old if not (root / name).is_file() and (root / old).is_file() else name


def source_files(folder: Path) -> list[Path]:
    """Every source under a folder: .dp, and .vey from when the language was called Veyra."""
    return [*folder.rglob("*.dp"), *folder.rglob("*.vey")]
