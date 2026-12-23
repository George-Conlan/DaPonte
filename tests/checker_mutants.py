"""Mutants of Da Ponte sources, for comparing two checkers where the test suite's own sources do not reach.

Each mutant changes one small thing in a source: a unit, an argument's name, a word in quotes, a number, a name
used, a member asked for, a declared type, an operator between two values, a line left out. Most mutants are wrong
programs, and a wrong program is where a checker's rules show: the checker written in Da Ponte must say of each
exactly what the Python checker says (tests/test_selfhost_checker.py).

    mutants(sources, seed, count) -> list of texts, the same for the same seed
"""

from __future__ import annotations

import random
import re

UNITS = ["mm", "m", "kg", "g", "s", "ms", "deg", "rad", "N", "V", "A", "Hz", "W", "K", "Pa", "MPa", "rpm"]
WORDS = ["x", "z", "steel", "pla", "fast", "none", "left", "", "6061-t6", "a b", "Up"]
MEMBERS = ["x", "time", "value", "features", "mass", "rate", "props", "pins", "report", "zz", "force", "w", "at",
           "inertia", "com", "design", "to_next", "sigma"]
TYPES = ["Int", "Length", "Text", "Bool", "Angle", "Array<Length>", "Scalar", "Mass", "Option<Length>"]
NUMBERS = ["0", "-1", "1", "2", "3", "1000000", "0.5", "true", '"a"']
OPERATORS = ["+", "-", "*", "/", "==", "<", "&&"]
KINDS = ["unit", "unit", "bracket_unit", "argname", "dropnamed", "dup", "word", "number", "name", "swapargs", "list",
         "member", "member", "annotate", "annotate", "retype", "binop", "binop", "dropline"]

NAMED_ARG = r", [a-z_]+: (\"[^\"]*\"|-?[0-9.]+( [A-Za-z]+)?|[a-z_.]+|\[[^\[\]]*\])(?=[,)])"
CONST = r"const ([a-z_][a-z_0-9]*)"


def _uses(name: str, s: str, not_before: str) -> list:
    """Where a constant is used (not where it is declared, nor as a member of something else)."""
    found = re.finditer(r"\b" + re.escape(name) + r"\b(?!" + not_before + ")", s)
    return [m for m in found if not s[:m.start()].endswith("const ") and not s[:m.start()].endswith(".")]


def mutate(s: str, kind: str, rng: random.Random) -> str | None:
    """One mutant of `s` of this kind, or None when the source has no place for it."""
    def pick(pattern: str):
        ms = list(re.finditer(pattern, s))
        return rng.choice(ms) if ms else None

    if kind == "unit":  # 40 mm -> 40 kg
        m = pick(r"(?<=\d) (mm|m|kg|g|s|ms|deg|rad|N|V|A|Hz|W|K|Pa|MPa|rpm)\b")
        if m is None:
            return None
        return s[:m.start(1)] + rng.choice([u for u in UNITS if u != m.group(1)]) + s[m.end(1):]
    if kind == "bracket_unit":  # 3 [N*m] -> 3 kg
        ms = [m for m in re.finditer(r"\[([A-Za-z*/^0-9 ]+)\]", s) if re.search(r"\d\s*$", s[:m.start()])]
        if not ms:
            return None
        m = rng.choice(ms)
        return s[:m.start()] + rng.choice(UNITS) + s[m.end():]
    if kind == "argname":  # an argument's name: another one's, or one that does not exist
        ms = list(re.finditer(r"(?<=[(,] )([a-z_]+)(?=: )|(?<=\()([a-z_]+)(?=: )", s))
        if not ms:
            return None
        m, other = rng.choice(ms), rng.choice(ms).group(0)
        new = other if other != m.group(0) and rng.random() < 0.6 else m.group(0) + "x"
        return s[:m.start()] + new + s[m.end():]
    if kind == "dropnamed":  # a named argument left out
        m = pick(NAMED_ARG)
        return None if m is None else s[:m.start()] + s[m.end():]
    if kind == "dup":  # a named argument given twice
        m = pick(NAMED_ARG)
        return None if m is None else s[:m.end()] + m.group(0) + s[m.end():]
    if kind == "word":  # a text in quotes: another of the source's, or a stock word
        ms = list(re.finditer(r'"([^"\n]*)"', s))
        if not ms:
            return None
        m = rng.choice(ms)
        others = [x.group(1) for x in ms if x.group(1) != m.group(1)]
        new = rng.choice(others) if others and rng.random() < 0.5 else rng.choice(WORDS)
        return s[:m.start(1)] + new + s[m.end(1):]
    if kind == "number":
        m = pick(r"(?<![A-Za-z_0-9.])\d+(\.\d+)?(?![A-Za-z_0-9.]*\")")
        return None if m is None else s[:m.start()] + rng.choice(NUMBERS) + s[m.end():]
    if kind == "name":  # one constant used where another was
        consts = re.findall(CONST, s)
        if len(consts) < 2:
            return None
        a, b = rng.sample(consts, 2)
        ms = [m for m in re.finditer(r"\b" + re.escape(a) + r"\b", s) if not s[:m.start()].endswith("const ")]
        if not ms:
            return None
        m = rng.choice(ms)
        return s[:m.start()] + b + s[m.end():]
    if kind == "swapargs":  # the first two arguments the other way round
        m = pick(r"\(([^(),\n]+), ([^(),\n]+)([,)])")
        return None if m is None else s[:m.start()] + "(" + m.group(2) + ", " + m.group(1) + m.group(3) + s[m.end():]
    if kind == "list":  # a list one shorter or one longer
        m = pick(r"\[([^\[\],\n]+), ([^\[\]\n]+)\]")
        if m is None:
            return None
        short = "[" + m.group(1) + "]"
        longer = "[" + m.group(1) + ", " + m.group(1) + ", " + m.group(2) + "]"
        return s[:m.start()] + (short if rng.random() < 0.5 else longer) + s[m.end():]
    if kind == "member":  # a member asked of a constant
        consts = re.findall(CONST, s)
        ms = _uses(rng.choice(consts), s, r"[(:]") if consts else []
        if not ms:
            return None
        m = rng.choice(ms)
        return s[:m.end()] + "." + rng.choice(MEMBERS) + s[m.end():]
    if kind == "annotate":  # a type declared for a constant that had none
        m = pick(r"const ([a-z_][a-z_0-9]*) =")
        return None if m is None else s[:m.end(1)] + ": " + rng.choice(TYPES) + s[m.end(1):]
    if kind == "retype":  # a declared type changed
        m = pick(r": (Int|Length|Text|Bool|Angle|Scalar|Mass|Time|Force)\b")
        if m is None:
            return None
        return s[:m.start(1)] + rng.choice([t for t in TYPES if t != m.group(1)]) + s[m.end(1):]
    if kind == "binop":  # an operator between two constants
        consts = re.findall(CONST, s)
        if len(consts) < 2:
            return None
        a, b = rng.sample(consts, 2)
        ms = _uses(a, s, r"[(:.]")
        if not ms:
            return None
        m = rng.choice(ms)
        return s[:m.start()] + "(" + a + " " + rng.choice(OPERATORS) + " " + b + ")" + s[m.end():]
    if kind == "dropline":  # a declaration left out
        lines = s.split("\n")
        ks = [k for k, line in enumerate(lines) if re.match(r"\s*(export )?(const|fn|record|frame) .*;\s*$", line)]
        if not ks:
            return None
        k = rng.choice(ks)
        return "\n".join(lines[:k] + lines[k + 1:])
    raise ValueError(kind)


def mutants(sources: list, seed: int, count: int, kinds: list | None = None) -> list:
    """`count` different mutants of these sources; the same list for the same seed."""
    rng = random.Random(seed)
    out: list = []
    seen: set = set()
    tries = 0
    while len(out) < count and tries < 50 * count:
        tries += 1
        src = rng.choice(sources)
        m = mutate(src, rng.choice(kinds or KINDS), rng)
        if m is None or m == src or m in seen:
            continue
        seen.add(m)
        out.append(m)
    return out
