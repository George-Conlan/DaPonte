"""`daponte fmt`: the canonical layout of Da Ponte source (roadmap item 29).

The formatter works on the token stream, so it never changes what a program means and never drops
a comment. Each token keeps its exact source text (numbers like 1_000, `+/-`, strings); only the
space between tokens is rewritten:

- 4-space indentation from braces and brackets. A line that opens several brackets indents once,
  and a line that continues an unfinished expression gets one extra level.
- The author's line breaks stay. Runs of blank lines become one, with none just inside an opening brace.
- One space around binary operators (except a simple power like `cm^2` or `(a + b)^2`), `=`, `=>`, `->` and
  `±`, and after `,` and `:`. No space inside `( )` and `[ ]`, around `.`, after unary `-` and `!`, inside
  unit brackets like `[m/s^2]` or type arguments like `Array<Length>`, or around `..` between plain numbers,
  names and parentheses (`0..n`, `(i + 1)..n`). The words the parser reads by place (`in`, `subject to`,
  `minimizing`) are spaced like keywords, so `for x in [1, 2]` keeps its space.
- Comments keep their text; a comment after code gets two spaces before it. A block comment (`/* */`,
  nesting) keeps its lines as written after its first, which is indented like the code it sits in.
- LF line endings, no trailing whitespace, exactly one newline at the end.

Two properties are tested on every example: formatting twice changes nothing, and the parsed
program is identical before and after (tests/test_fmt.py).
"""

from __future__ import annotations

from dataclasses import dataclass

from .lexer import tokenize
from .source import SourceFile

INDENT = "    "
OPENERS = ("{", "(", "[")
CLOSERS = ("}", ")", "]")
COMMENT = ("//", "#", "/*")



@dataclass(eq=False)
class _Open:
    generic: bool = False  # Array<...>
    unit: bool = False  # 9.81 [m/s^2]
    indents: bool = False  # the last opener left open on its line indents the lines after it


def format_source(text: str, name: str = "<input>") -> str:
    """The canonical layout of `text`. Raises DaPonteError if the text does not parse: a file that does
    not parse has no meaning to preserve, so it is left for the author to fix first."""
    from .parser import parse_source

    text = text.replace("\r\n", "\n").replace("\t", INDENT)
    parse_source(SourceFile(name, text))
    toks = [t for t in tokenize(SourceFile(name, text)) if t.kind != "EOF"]
    if not toks:
        return _comments_only(text)
    raw = [text[t.span.start:t.span.end] for t in toks]
    out: list[str] = []
    cur = ""
    stack: list[_Open] = []
    line_opens: list[_Open] = []
    prev: int | None = None
    pos = 0

    def level(first: str) -> int:
        n = sum(1 for o in stack if o.indents)
        if first in CLOSERS and stack and stack[-1].indents:
            n -= 1
        return n

    def end_line() -> None:
        nonlocal cur, line_opens
        out.append(cur.rstrip())
        cur = ""
        still_open = [o for o in line_opens if o in stack]
        if still_open:
            still_open[-1].indents = True
        line_opens = []

    for i, tok in enumerate(toks):
        t = raw[i]
        gap = text[pos:tok.span.start]
        pos = tok.span.end
        glines = gap.split("\n")
        comments = _comments(gap)
        if prev is not None and comments and comments[0][2] == 0:
            cur += "  " + comments.pop(0)[1]  # a comment after code on the same line
        if prev is None or len(glines) > 1:  # this token starts a line
            continuation = False
            if prev is not None:
                ends = raw[prev]
                continuation = not (ends in (";", "{", "}", ",") or ends in OPENERS or t in CLOSERS
                                    or any(o.generic or o.unit for o in stack))
                end_line()
            for blank_before, ctext, _ in comments:
                if blank_before and out and out[-1] and not out[-1].endswith("{"):
                    out.append("")
                first, *rest = ctext.split("\n")
                out.append(INDENT * level(t) + first)
                out.extend(r.rstrip() for r in rest)  # a block comment's later lines, as written
            if _blank_before_token(gap) and out and out[-1] and not out[-1].endswith("{") and t not in CLOSERS:
                out.append("")
            cur = INDENT * (level(t) + (1 if continuation else 0))
        else:
            cur += _space(toks, raw, prev, i, stack)
        cur += t
        if t in OPENERS or (t == "<" and _generic_open(toks, raw, i)):
            o = _Open(generic=(t == "<"), unit=(t == "[" and prev is not None and toks[prev].kind == "NUMBER"))
            stack.append(o)
            line_opens.append(o)
        elif (t in CLOSERS or (t == ">" and stack and stack[-1].generic)) and stack:
            stack.pop()
        prev = i
    comments = _comments(text[pos:])
    if comments and comments[0][2] == 0:
        cur += "  " + comments.pop(0)[1]
    end_line()
    for blank_before, ctext, _ in comments:
        if blank_before and out[-1]:
            out.append("")
        first, *rest = ctext.split("\n")
        out.append(first)
        out.extend(r.rstrip() for r in rest)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out) + "\n"


def _scan(gap: str) -> list[tuple[int, int, int]]:
    """Each comment in the text between two tokens: (start, end, line it starts on)."""
    found, i, n = [], 0, len(gap)
    while i < n:
        if gap.startswith("/*", i):
            depth, j = 0, i
            while j < n:
                if gap.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif gap.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                    if depth == 0:
                        break
                else:
                    j += 1
            found.append((i, j, gap.count("\n", 0, i)))
            i = j
        elif gap[i] == "#" or gap.startswith("//", i):
            j = gap.find("\n", i)
            j = n if j < 0 else j
            found.append((i, j, gap.count("\n", 0, i)))
            i = j
        else:
            i += 1
    return found


def _comments(gap: str) -> list[tuple[bool, str, int]]:
    """(is there a blank line before it?, text, line it starts on) for each comment between two tokens."""
    out = []
    prev_end = 0
    for k, (a, b, line) in enumerate(_scan(gap)):
        between = gap[prev_end:a].split("\n")
        blank = len(between) > 2 and any(not s.strip() for s in between[1:-1]) and (k > 0 or line > 1)
        out.append((blank, gap[a:b].strip(), line))
        prev_end = b
    return out


def _blank_before_token(gap: str) -> bool:
    """Is there a blank line between the last comment (or the code before) and the next token?"""
    found = _scan(gap)
    rest = gap[found[-1][1]:] if found else gap
    lines = rest.split("\n")
    return any(not s.strip() for s in lines[1:-1])


def _comments_only(text: str) -> str:
    out: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s or (out and out[-1]):
            out.append(s)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out) + "\n" if out else ""


def _generic_open(toks, raw, i: int) -> bool:
    """Is this `<` the start of type arguments (Array<Length>, fn f<T>) rather than less-than?"""
    if i == 0 or toks[i - 1].kind != "IDENT":
        return False
    return raw[i - 1][:1].isupper() or (i >= 2 and raw[i - 2] in ("fn", "record"))


def _space(toks, raw, prev: int, i: int, stack: list[_Open]) -> str:
    a, b = raw[prev], raw[i]
    if stack and stack[-1].unit:
        return ""  # inside [m/s^2]
    if a == "@" or b in (",", ";", ":") or a in ("(", "[") or b in (")", "]") or a == "." or b == ".":
        return ""
    if b == "°":
        return ""  # 90° keeps its degree sign attached
    if b == "<" and _generic_open(toks, raw, i):
        return ""
    if stack and stack[-1].generic and (a == "<" or b == ">"):
        return ""
    if ".." in (a, b):
        left = prev if b == ".." else prev - 1  # last token of the left operand
        right = i if a == ".." else i + 1  # first token of the right operand
        tight = (0 <= left and (toks[left].kind in ("NUMBER", "IDENT") or raw[left] == ")" or _index_end(toks, raw, left))
                 and not (left >= 1 and toks[left].kind == "IDENT" and toks[left - 1].kind == "NUMBER")  # a unit
                 and right < len(toks) and (toks[right].kind in ("NUMBER", "IDENT") or raw[right] == "(")
                 and not (toks[right].kind == "NUMBER" and right + 1 < len(toks) and toks[right + 1].kind == "IDENT"))
        return "" if tight else " "
    if "^" in (a, b):  # a power of a name or number is written tight, as in cm^2 and r^3
        left, right = (prev, i + 1) if b == "^" else (prev - 1, i)
        tight = (0 <= left and (toks[left].kind in ("NUMBER", "IDENT") or raw[left] == ")")
                 and right < len(toks) and toks[right].kind in ("NUMBER", "IDENT"))
        return "" if tight else " "
    word = _word(toks, raw, prev)
    if b == "(":
        return "" if (toks[prev].kind == "IDENT" and not word) or a in (")", "]", ">", "fn") else " "
    if b == "[":
        return "" if (toks[prev].kind == "IDENT" and not word) or a in (")", "]") else " "
    if a in ("-", "!") and _unary(toks, raw, prev):
        return ""
    return " "


def _index_end(toks, raw, j: int) -> bool:
    """Is the `]` at index j the end of an index like `xs[0]` (not a list or a unit like `[m/s^2]`)?"""
    if raw[j] != "]":
        return False
    depth = 0
    for k in range(j, -1, -1):
        depth += {"]": 1, "[": -1}.get(raw[k], 0)
        if depth == 0:
            return k >= 1 and (toks[k - 1].kind == "IDENT" or raw[k - 1] in (")", "]"))
    return False


def _word(toks, raw, j: int) -> bool:
    """Is the name at index j a word the parser reads by its place, like a keyword: `in` after `for x` or `choose`,
    `to` after `subject`, `minimizing` and `maximizing`?"""
    if j < 0 or toks[j].kind != "IDENT" or (j >= 1 and raw[j - 1] == "."):
        return False
    t = raw[j]
    if t == "in":
        return (j >= 2 and raw[j - 2] == "for") or (j >= 1 and raw[j - 1] == "choose")
    if t == "to":
        return j >= 1 and raw[j - 1] == "subject"
    return t in ("minimizing", "maximizing")


def _unary(toks, raw, j: int) -> bool:
    """Is the `-` or `!` at index j a unary operator?"""
    if raw[j] == "!" or j == 0 or _word(toks, raw, j - 1):
        return True
    p, pt = toks[j - 1], raw[j - 1]
    if p.kind in ("NUMBER", "IDENT", "STRING") or pt in (")", "]"):
        return False
    if p.kind == "KEYWORD":
        return pt not in ("true", "false", "none")
    return True
