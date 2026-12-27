"""Tokenizer for Da Ponte source (UTF-8 `.dp`)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .diagnostics import Diagnostic, Severity, DaPonteError
from .source import SourceFile, Span

KEYWORDS = {
    "module", "import", "export", "const", "fn", "record", "enum", "as",
    "return", "true", "false", "choose", "var", "if", "else", "for", "match", "none",
    "while", "break", "continue",
}

# Longest first.
PUNCT = [
    "+/-", "..", "->", "=>", "==", "!=", "<=", ">=", "&&", "||",
    "{", "}", "(", ")", "[", "]", ",", ";", ":", ".", "=", "<", ">",
    "+", "-", "*", "/", "%", "^", "@", "!", "±",
]


@dataclass(frozen=True, eq=False)
class Token:
    kind: str  # IDENT, KEYWORD, NUMBER, STRING, PUNCT, EOF
    text: str
    span: Span
    value: object = None
    doc: str | None = None  # text of the `///` lines just before this token, if any

    def is_(self, kind: str, text: str | None = None) -> bool:
        return self.kind == kind and (text is None or self.text == text)

    def __repr__(self) -> str:
        return f"Token({self.kind}, {self.text!r})"


# A text's escapes (spec 5.1); \u{HEX} names any other character (item 179d).
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
_UNICODE = re.compile(r"\\u\{([0-9a-fA-F]{1,6})\}")
_ESCAPE_LIST = r'the escapes are \n, \t, \r, \", \\ and \u{...}'
_UNICODE_WANTED = r"a \u{...} escape names a character by 1 to 6 hex digits, as \u{e9}"


def _err(source: SourceFile, start: int, end: int, msg: str) -> DaPonteError:
    return DaPonteError(
        Diagnostic("SYNTAX_ERROR", Severity.ERROR, msg, Span(source, start, end))
    )


def _is_ident_start(ch: str) -> bool:
    return ch == "_" or ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch in "µ°"


def _is_ident_char(ch: str) -> bool:
    return _is_ident_start(ch) or ch.isdigit()


class _Tokens(list):
    """Token list that hands any waiting `///` text to the next token appended."""

    pending: str | None = None

    def append(self, tok: Token) -> None:  # type: ignore[override]
        if self.pending is not None:
            tok = Token(tok.kind, tok.text, tok.span, tok.value, self.pending)
            self.pending = None
        super().append(tok)


def block_comment_end(source: SourceFile, i: int) -> int:
    """The index just past the block comment opening at i, counting nested /* */ pairs."""
    text, n = source.text, len(source.text)
    depth, j = 0, i
    while j < n:
        if text.startswith("/*", j):
            depth += 1
            j += 2
        elif text.startswith("*/", j):
            depth -= 1
            j += 2
            if depth == 0:
                return j
        else:
            j += 1
    raise _err(source, i, i + 2, "this block comment is never closed: every /* needs its */ (block comments "
               "nest, so an inner /* needs one too)")


def tokenize(source: SourceFile) -> list[Token]:
    text = source.text
    i = 0
    n = len(text)
    out = _Tokens()
    doc_lines: list[str] = []  # `///` lines waiting for the token they document
    while i < n:
        ch = text[i]
        if ch in " \t\r\n﻿":
            i += 1
            continue
        if text.startswith("///", i) and not text.startswith("////", i):
            j = text.find("\n", i)
            line = text[i + 3:j if j >= 0 else n].rstrip("\r")
            doc_lines.append(line[1:] if line.startswith(" ") else line)
            i = j if j >= 0 else n
            continue
        if ch == "#" or text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        if text.startswith("/*", i):  # a block comment, nesting: /* off /* inner */ still off */
            i = block_comment_end(source, i)
            continue
        if doc_lines:
            out.pending = "\n".join(doc_lines)
            doc_lines = []
        start = i
        if ch.isdigit():
            while i < n and (text[i].isdigit() or text[i] == "_"):
                i += 1
            if i + 1 < n and text[i] == "." and text[i + 1].isdigit():
                i += 1
                while i < n and (text[i].isdigit() or text[i] == "_"):
                    i += 1
            if i < n and text[i] in "eE":
                j = i + 1
                if j < n and text[j] in "+-":
                    j += 1
                if j < n and text[j].isdigit():
                    i = j
                    while i < n and text[i].isdigit():
                        i += 1
            raw = text[start:i]
            after = text[i] if i < n else ""
            if raw == "0" and after in "xX" and after and i + 1 < n and _is_ident_char(text[i + 1]):
                j = i + 1
                while j < n and _is_ident_char(text[j]):
                    j += 1
                raise _err(source, start, j, "numbers are written in decimal: Da Ponte has no 0x numbers")
            if after and after in "eE":
                j = i + 2 if i + 1 < n and text[i + 1] in "+-" else i + 1
                if j > i + 1 or j >= n or not _is_ident_char(text[j]):
                    raise _err(source, start, j, "an exponent needs digits after the e: write 1e3, not 1e")
            if after == "." and (i + 1 >= n or (text[i + 1] != "." and not _is_ident_char(text[i + 1]))):
                raise _err(source, start, i + 1, "a number cannot end with a point: write 1.0 (or 1)")
            digits = raw.replace("_", "")
            # no point and no exponent: an integer literal, kept exact (spec 5.1)
            value = int(digits) if digits.isdigit() else float(digits)
            if isinstance(value, float) and math.isinf(value):
                raise _err(source, start, i, f"the number {raw} is too large: a number is at most about 1.8e308")
            if value == 0 and any(c in "123456789" for c in re.split("[eE]", digits)[0]):
                raise _err(source, start, i, f"the number {raw} is too small: it would be 0 (a number other than 0 is at least about 5e-324)")
            out.append(Token("NUMBER", raw, Span(source, start, i), value))
            continue
        if _is_ident_start(ch):
            while i < n and _is_ident_char(text[i]):
                i += 1
            word = text[start:i]
            kind = "KEYWORD" if word in KEYWORDS else "IDENT"
            out.append(Token(kind, word, Span(source, start, i)))
            continue
        if ch == '"':
            i += 1
            buf = []
            while i < n and text[i] != '"':
                if text[i] == "\n":
                    raise _err(source, start, i, "unterminated text literal")
                if text[i] == "\\" and i + 1 < n:
                    esc = text[i + 1]
                    if esc in _ESCAPES:
                        buf.append(_ESCAPES[esc])
                        i += 2
                        continue
                    if esc == "\n":
                        raise _err(source, start, i + 1, "unterminated text literal")
                    if esc == "u":
                        m = _UNICODE.match(text, i)
                        v = int(m.group(1), 16) if m else -1
                        if 0 <= v <= 0x10FFFF and not 0xD800 <= v <= 0xDFFF:
                            buf.append(chr(v))
                            i = m.end()
                            continue
                        raise _err(source, i, m.end() if m else i + 2, _UNICODE_WANTED)
                    raise _err(source, i, i + 2, "unknown escape \\" + esc + " in a text: " + _ESCAPE_LIST)
                buf.append(text[i])
                i += 1
            if i >= n:
                raise _err(source, start, i, "unterminated text literal")
            i += 1
            out.append(Token("STRING", text[start:i], Span(source, start, i), "".join(buf)))
            continue
        for p in PUNCT:
            if text.startswith(p, i):
                i += len(p)
                out.append(Token("PUNCT", "±" if p == "+/-" else p, Span(source, start, i)))
                break
        else:
            raise _err(source, i, i + 1, f"unexpected character {ch!r}")
    if doc_lines:
        out.pending = "\n".join(doc_lines)  # a trailing /// documents nothing; the parser reports it
    out.append(Token("EOF", "", Span(source, n, n)))
    return list(out)
