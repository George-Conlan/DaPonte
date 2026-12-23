"""Structured diagnostics (spec Section 17.1).

Every diagnostic has a stable code, a severity, a primary span, a concise
message, optional secondary spans, notes, and an optional suggestion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .source import Span


class Severity(Enum):
    ERROR = "error"
    WARNING = "warning"
    NOTE = "note"


@dataclass
class Diagnostic:
    code: str
    severity: Severity
    message: str
    span: Span | None = None
    secondary: list[tuple[Span, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    help: str | None = None

    def render(self) -> str:
        out = [f"{self.severity.value}[{self.code}]: {self.message}"]
        if self.span is not None:
            out.extend(_snippet(self.span, "-->"))
        for span, label in self.secondary:
            out.extend(_snippet(span, ":::", label))
        for note in self.notes:
            out.append(f"   = note: {note}")
        if self.help:
            out.append(f"   = help: {self.help}")
        return "\n".join(out)


def _snippet(span: Span, arrow: str, label: str = "") -> list[str]:
    line, col = span.source.line_col(span.start)
    end_line, end_col = span.source.line_col(max(span.start, span.end - 1))
    text = span.source.line_text(line)
    width = len(str(line))
    pad = " " * width
    if end_line == line:
        carets = "^" * max(1, end_col - col + 1)
    else:
        carets = "^" * max(1, len(text) - col + 1) + "..."
    lines = [
        f"{pad}{arrow} {span.location()}",
        f"{pad} |",
        f"{line} | {text}",
        f"{pad} | {' ' * (col - 1)}{carets}{(' ' + label) if label else ''}",
    ]
    return lines


class DiagnosticBag:
    def __init__(self) -> None:
        self.items: list[Diagnostic] = []

    def add(self, diag: Diagnostic) -> Diagnostic:
        self.items.append(diag)
        return diag

    def error(self, code: str, message: str, span: Span | None = None, **kw) -> Diagnostic:
        return self.add(Diagnostic(code, Severity.ERROR, message, span, **kw))

    def warning(self, code: str, message: str, span: Span | None = None, **kw) -> Diagnostic:
        return self.add(Diagnostic(code, Severity.WARNING, message, span, **kw))

    @property
    def has_errors(self) -> bool:
        return any(d.severity is Severity.ERROR for d in self.items)

    def codes(self) -> list[str]:
        return [d.code for d in self.items]

    def __iter__(self):
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)


class DaPonteError(Exception):
    """A fatal diagnostic that stops the current phase (e.g. a syntax error)."""

    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic
