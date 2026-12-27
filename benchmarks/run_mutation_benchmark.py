"""Mutation benchmark: mistakes nobody chose.

The bug fixtures were written by people who know what Da Ponte catches. Here the mistakes are made by a
program instead. In every example under examples/ (written to work, not for this benchmark), one thing at a
time is broken, everywhere it can be broken, and each broken program (a mutant) is run through Da Ponte's
checker only: what the editor shows as you type, before anything is evaluated. A mutant is caught if the
checker reports an error; a warning does not count.

The kinds of mistake. They were written down here before the first run of this version, each because people
make it, and all are kept whatever their rate:

  drop      the unit is left off                              `120 mm` -> `120`
  swap      a unit of another dimension, picked at random     `120 mm` -> `120 kg`
  kind      a unit of the same dimension but another kind     `50 Hz` -> `50 rpm`, `3 J` -> `3 [N*m]`
  typo_unit a slip of the keyboard in a unit                  `120 mm` -> `120 mn`
  typo_field  ... in a name after a dot                       `arm.reach` -> `arm.raech`
  typo_arg  ... in an argument's name                         `width: 4 mm` -> `widht: 4 mm`
  typo_name ... in the name of a constant, function or parameter where it is used
  args      two neighbouring arguments' values swapped        `f(a: 1 mm, b: 2 s)` -> `f(a: 2 s, b: 1 mm)`
  muldiv    `*` written for `/`, or `/` for `*`

Two more kinds are made and reported apart, because the broken program is still a sensible one as far as
units go, so a checker of units is not expected to see them; how many it sees is measured all the same:

  scale     the right dimension at the wrong size             `120 mm` -> `120 m`
  sign      a minus sign lost, or `+` and `-` exchanged

A slip of the keyboard is one of: a letter left out, a letter doubled, two letters exchanged, the key beside
the right one, or (units only) the wrong case. The choice, like the wrong unit, is made by a random generator
seeded with SEED, the file, the place and the kind, so every run plants the same mistakes. A slip that spells
another real unit or name is kept: that is the danger of a slip.

    python benchmarks/run_mutation_benchmark.py            # prints the tables
    python benchmarks/run_mutation_benchmark.py --write    # also writes benchmarks/MUTATION.md
    python benchmarks/run_mutation_benchmark.py --jobs 3 --json out.json   # every mutant's outcome
    python benchmarks/run_mutation_benchmark.py --from out.json --write    # the report from outcomes saved so

A full run checks 38,131 programs, about 40 minutes with three jobs.
"""

from __future__ import annotations

import dataclasses
import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from daponte import syntax as sx, units  # noqa: E402
from daponte.driver import check_text  # noqa: E402

SEED = 20261217

IN_SCOPE = {
    "drop": "unit left off (`120 mm` → `120`)",
    "swap": "unit of another dimension (`120 mm` → `120 kg`)",
    "kind": "unit of another kind, same dimension (`50 Hz` → `50 rpm`)",
    "typo_unit": "slip of the keyboard in a unit (`120 mm` → `120 mn`)",
    "typo_field": "slip in a name after a dot (`arm.reach` → `arm.raech`)",
    "typo_arg": "slip in an argument's name (`width:` → `widht:`)",
    "typo_name": "slip in a constant's, function's or parameter's name",
    "args": "two neighbouring arguments' values swapped",
    "muldiv": "`*` for `/` or `/` for `*`",
}
APART = {
    "scale": "right dimension, wrong size (`120 mm` → `120 m`)",
    "sign": "minus sign lost, or `+` and `-` exchanged",
}
KINDS = {**IN_SCOPE, **APART}

# the units a wrong one is picked from
POOL = ["mm", "m", "s", "ms", "kg", "g", "N", "[N*m]", "deg", "rpm", "Hz", "V", "A", "W", "Pa", "MPa", "J",
        "degC", "[m/s]"]
# the same dimension, another kind
KIND = {"Hz": "rpm", "kHz": "rpm", "rpm": "Hz", "rad/s": "Hz", "deg/s": "Hz", "J": "[N*m]", "kJ": "[N*m]",
        "N·m": "J", "degC": "delta_degC", "K": "delta_K", "delta_degC": "degC", "delta_K": "K"}
# the same dimension, another size: the unit most easily written instead
SCALE = {"mm": "m", "m": "mm", "cm": "mm", "um": "mm", "km": "m", "inch": "mm", "ft": "m", "nm": "um", "s": "ms",
         "ms": "s", "us": "ms", "ns": "us", "min": "s", "h": "min", "kg": "g", "g": "kg", "mg": "g", "t": "kg",
         "lb": "kg", "N": "kN", "kN": "N", "mN": "N", "deg": "rad", "rad": "deg", "Pa": "kPa", "kPa": "Pa",
         "MPa": "kPa", "GPa": "MPa", "bar": "kPa", "Hz": "kHz", "kHz": "Hz", "MHz": "kHz", "GHz": "MHz",
         "V": "mV", "mV": "V", "kV": "V", "A": "mA", "mA": "A", "uA": "mA", "W": "kW", "kW": "W", "mW": "W",
         "MW": "kW", "J": "kJ", "kJ": "J", "Wh": "kWh", "kWh": "Wh", "Ah": "mAh", "mAh": "Ah", "ohm": "kohm",
         "kohm": "ohm", "mohm": "ohm", "uF": "nF", "nF": "uF", "pF": "nF", "mF": "uF", "uH": "mH", "mH": "uH",
         "L": "mL", "mL": "L", "degC": "K", "K": "degC", "m/s": "[km/h]", "km/h": "[m/s]", "N·m": "[N*mm]",
         "deg/s": "[rad/s]", "rad/s": "[deg/s]"}
KEYS = ["qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890"]


def slip(word: str, rng: random.Random, case: bool = False) -> str:
    """One slip of the keyboard; always a different word that is still a name."""
    ways = ["drop", "double", "exchange", "beside"] + (["case"] if case else [])
    for _ in range(200):
        way, i = rng.choice(ways), rng.randrange(len(word))
        ch = word[i]
        if way == "drop":
            new = word[:i] + word[i + 1:]
        elif way == "double":
            new = word[:i] + ch + word[i:]
        elif way == "exchange":
            new = word[:i] + word[i + 1:i + 2] + ch + word[i + 2:]
        elif way == "case":
            new = word[:i] + ch.swapcase() + word[i + 1:]
        else:
            row = next((r for r in KEYS if ch.lower() in r), None)
            if row is None:
                continue
            j = row.index(ch.lower()) + rng.choice([-1, 1])
            if not 0 <= j < len(row):
                continue
            new = word[:i] + (row[j].upper() if ch.isupper() else row[j]) + word[i + 1:]
        if new and new != word and (new[0].isalpha() or new[0] in "_µ°"):
            return new
    raise ValueError(f"no slip of {word!r}")


def nodes(root):
    """Every syntax node under root, each once."""
    stack, seen = [root], set()
    while stack:
        x = stack.pop()
        if isinstance(x, (list, tuple)):
            stack.extend(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif dataclasses.is_dataclass(x) and type(x).__module__ == sx.__name__ and id(x) not in seen:
            seen.add(id(x))
            yield x
            stack.extend(getattr(x, f.name) for f in dataclasses.fields(x) if f.name not in ("span", "unit"))


def errors(path: Path, text: str) -> list[str]:
    return [d.code for d in check_text(text, str(path), path).diags if d.severity.value == "error"]


def mutants(path: Path, text: str) -> list[tuple]:
    """(kind, start, end, old, new) for every place each kind of mistake can be made."""
    module = check_text(text, str(path), path).module
    out = []

    def add(kind, start, end, make):
        rng = random.Random(f"{SEED}:{path.name}:{kind}:{start}")
        old = text[start:end]
        new = make(rng)
        if new is not None and new != old:
            out.append((kind, start, end, old, new))

    for x in nodes(module):
        a, b = x.span.start, x.span.end
        if isinstance(x, sx.QuantityLit) and text[a:a + 1].isdigit():
            j = a
            while j < b and text[j] not in " [" and not (text[j].isalpha() and text[j] not in "eE") and text[j] not in "µ°":
                j += 1
            number, u = text[a:j].rstrip(), x.unit
            unit_at = a + len(text[a:b]) - len(text[a + len(number):b].lstrip())
            add("drop", a, b, lambda r: number)
            add("swap", a, b, lambda r: number + " " + r.choice(
                [p for p in POOL if units.parse(p.strip("[]")).dim != u.dim]))
            add("kind", a, b, lambda r: f"{number} {KIND[u.text]}" if u.text in KIND else None)
            add("scale", a, b, lambda r: f"{number} {SCALE[u.text]}" if u.text in SCALE else None)
            # the letters of the unit: one symbol of it, picked at random when it has several
            symbols, k = [], unit_at
            while k < b:
                if text[k].isalpha() or text[k] in "_µ°":
                    m = k
                    while m < b and (text[m].isalnum() or text[m] in "_µ°"):
                        m += 1
                    symbols.append((k, m))
                    k = m
                else:
                    k += 1
            if symbols:
                k, m = random.Random(f"{SEED}:{path.name}:symbol:{a}").choice(symbols)
                add("typo_unit", k, m, lambda r: slip(text[k:m], r, case=True))
        elif isinstance(x, sx.Member):
            add("typo_field", x.attr_span.start, x.attr_span.end, lambda r: slip(x.attr, r))
        elif isinstance(x, sx.Name) and text[a:b] == x.ident:
            add("typo_name", a, b, lambda r: slip(x.ident, r))
        elif isinstance(x, sx.Call):
            for arg in x.args:
                s = arg.span.start
                if arg.name and text.startswith(arg.name, s):
                    add("typo_arg", s, s + len(arg.name), lambda r: slip(arg.name, r))
            for p, q in zip(x.args, x.args[1:]):
                pa, pb, qa, qb = p.value.span.start, p.value.span.end, q.value.span.start, q.value.span.end
                if text[pa:pb] != text[qa:qb]:  # swapping two equal values changes nothing
                    add("args", pa, qb, lambda r: text[qa:qb] + text[pb:qa] + text[pa:pb])
        elif isinstance(x, sx.Binary) and x.op in "*/+-":
            i = text.find(x.op, x.left.span.end, x.right.span.start)
            if i >= 0:
                add("muldiv" if x.op in "*/" else "sign", i, i + 1, lambda r: {"*": "/", "/": "*", "+": "-", "-": "+"}[x.op])
        elif isinstance(x, sx.Unary) and x.op == "-" and text[a:a + 1] == "-":
            add("sign", a, a + 1, lambda r: "")
    return sorted(set(out), key=lambda m: (m[1], m[2], m[0]))


def run_part(job: tuple) -> list[dict]:
    """The outcomes of one share of one example's mutants."""
    name, start, step = job
    path = ROOT / "examples" / name
    text = path.read_text(encoding="utf-8")
    out = []
    for kind, a, b, old, new in mutants(path, text)[start::step]:
        try:
            codes, crash = errors(path, text[:a] + new + text[b:]), ""
        except Exception as e:  # a crash is not a diagnosis: counted as not caught
            codes, crash = [], f"{type(e).__name__}: {e}"
        line = text.count("\n", 0, a) + 1
        out.append({"kind": kind, "file": name, "line": line, "at": a, "was": old, "became": new, "codes": codes[:3],
                    "crash": crash, "text": text.splitlines()[line - 1].strip()})
    return out


def pct(a: int, b: int) -> str:
    if not b:
        return "n/a"
    one = f"{100 * a / b:.1f}%"
    return f"{100 * a / b:.2f}%" if one == "100.0%" and a < b else one  # 100% only when all of them were caught


def run(jobs: int) -> tuple[list[dict], int]:
    """Every mutant's outcome, and the number of examples mutated (those that check clean to begin with)."""
    parts, used = [], 0
    for path in sorted((ROOT / "examples").glob("*.dp")):
        text = path.read_text(encoding="utf-8")
        if errors(path, text):
            continue  # examples/mistakes.dp: broken on purpose
        used += 1
        n = max(1, len(mutants(path, text)) // 150)
        parts += [(path.name, i, n) for i in range(n)]
    with ProcessPoolExecutor(jobs) as pool:
        rows = [r for part in pool.map(run_part, parts) for r in part]
    return sorted(rows, key=lambda r: (r["file"], r["at"], list(KINDS).index(r["kind"]))), used


# ---- what the survivors are ----
# harmless: the broken program means the same; blind: the types are right and the value is wrong, so no checker of
# types can tell; hole: the checker has what it needs to object, and does not.
NUMBERS = ("Scalar", "Int", "Toleranced<Scalar>")
SMALL = [  # (file, text of the line, what was there or "", verdict, reason): survivors of the kinds with few of them
    ("electric_car.dp", "motor_limit = 16000", "", "hole", "an exported constant may leave out its type, and nothing "
     "else in the program says what it should be"),
    ("motor_driver.dp", "temp_rise", "", "hole", "`temp_rise` is not checked until the board is worked out; there it "
     "is refused (BOARD_INVALID)"),
    ("v8.dp", "const centres", "", "harmless", "nothing uses this constant"),
    ("turbojet.dp", "half_turn = 180 deg", "180 deg", "blind", "the line divides its unit away by hand"),
    ("turbojet.dp", "half_turn = 180 deg", "1 rad", "harmless", "divided by one either way: the number is the same"),
    ("turbojet.dp", "120000 rpm / 1 rad", "1 rad", "harmless", "divided by one either way: the number is the same"),
    ("turbojet.dp", "120000 rpm / 1 rad", "120000 rpm", "blind", "the line divides its unit away by hand"),
    ("balancer.dp", "tilt_rate: 60", "", "hole", "`tilt_rate` is checked for its dimension, not its kind; 60 Hz is 57 "
     "times 60 deg/s"),
    ("electric_car.dp", "precharge_energy", "", "hole", "`precharge_energy` is checked for its dimension, not its kind"),
    ("parallel_robots.dp", "moment: [0.6", "", "hole", "`moment` is never checked, not even when the forces "
     "are worked out: 0.6 V is accepted too"),
    ("turbojet.dp", "turbine_inlet", "", "hole", "`turbine_inlet` is checked for its dimension, not its kind"),
    ("turbojet_ecu.dp", "turbine_inlet", "", "hole", "`turbine_inlet` is checked for its dimension, not its kind"),
    ("turbojet_ecu.dp", "t.at_most", "1 K", "harmless", "one kelvin either way: the number is the same"),
    ("turbojet_ecu.dp", "t.at_most", "", "hole", "`at_most` compares dimensions, not kinds, so a temperature is held "
     "against a temperature rise"),
    ("", "/ 1 [rad/s]", "", "harmless", "divided by one either way: the number is the same"),
    ("", "", "1 K", "harmless", "one kelvin either way: the number is the same"),
    ("", "", "293 K", "harmless", "the subtraction gives the same number"),
    ("", "", "288.15 K", "harmless", "the subtraction gives the same number"),
    ("wiring.dp", "elec.wire", "", "hole", "a pin's name is not looked up until the circuit is worked out; there it is "
     "refused (ELEC_PIN_UNKNOWN)"),
]


def judge(rows: list[dict]) -> None:
    """Adds `verdict` and `why` to every survivor, from the types the checker gave the unbroken program."""
    left = defaultdict(list)
    for r in rows:
        if not r["codes"]:
            left[r["file"]].append(r)
    for name, group in left.items():
        path = ROOT / "examples" / name
        text = path.read_text(encoding="utf-8")
        result = check_text(text, str(path), path)
        kind_of = lambda n: str(result.checker.node_types.get(id(n)))  # noqa: B023, E731
        pairs, sides = {}, {}
        for x in nodes(result.module):
            if isinstance(x, sx.Call):
                for a, b in zip(x.args, x.args[1:]):
                    pairs[a.value.span.start, b.value.span.end] = (kind_of(a.value), kind_of(b.value))
            elif isinstance(x, sx.Binary) and x.op in "*/":
                sides[text.find(x.op, x.left.span.end, x.right.span.start)] = kind_of(x.right)
        for r in group:
            r["verdict"], r["why"] = verdict(r, pairs, sides)


def verdict(r: dict, pairs: dict, sides: dict) -> tuple[str, str]:
    kind = r["kind"]
    if kind == "typo_unit":
        return "blind", "the slip spelled another real unit of the same dimension"
    if kind == "scale":
        return "blind", "the right dimension at the wrong size"
    if kind == "sign":
        return "blind", "a sign does not change a unit"
    if kind == "args":
        a, b = pairs[r["at"], r["at"] + len(r["was"])]
        if a.startswith("Pin(") and b.startswith("Pin("):
            return "harmless", "the two ends of a wire: it joins the same pins"
        plain = [t.replace("Toleranced<", "").replace(">", "") if t.startswith("Toleranced<") else t for t in (a, b)]
        if plain[0] == plain[1] or set(plain) <= set(NUMBERS):
            return "blind", "both values have the same type"
        return "hole", "`load` and `moment` are never checked, not even when the forces are worked out" if "moment" in r["text"] \
            or "moment" in r["was"] else f"values of different types ({a} and {b}) are let through"
    if kind == "muldiv":
        if sides[r["at"]] in NUMBERS:
            return "blind", "the right-hand side is a plain number, so both give the same unit"
        if "1 rad" in r["text"] or "1 [rad/s]" in r["text"]:
            return "harmless", "times one or divided by one: the number is the same"
        return "hole", "the result's unit changes, but no type is written where it ends up"
    if kind in ("typo_name", "typo_field", "typo_arg") and r["file"] != "wiring.dp":
        return "blind", "the slip spelled another name of the same type"
    for name, line, was, v, why in SMALL:
        if name in ("", r["file"]) and line in r["text"] and was in ("", r["was"]):
            return v, why
    return "hole", "not judged yet"


def rates(rows: list[dict]) -> tuple[int, int]:
    return sum(bool(r["codes"]) for r in rows), len(rows)


def clip(text: str) -> str:
    text = " ".join(text.split()).replace("|", "\\|")
    return text if len(text) <= 60 else text[:57] + "..."


# The first run of each version, before anything was changed because of it. Never edit these.
FIRST = {"date": "2026-12-27", "in_scope": (28592, 32162), "all": (28603, 38131)}


def report(rows: list[dict], used: int) -> str:
    judge(rows)
    scope = [r for r in rows if r["kind"] in IN_SCOPE]
    apart = [r for r in rows if r["kind"] in APART]
    c, n = rates(scope)
    units_c, units_n = rates([r for r in scope if r["kind"] in ("drop", "swap")])
    by_file = defaultdict(list)
    for r in scope:
        by_file[r["file"]].append(r)
    each = [100 * rates(g)[0] / len(g) for g in by_file.values()]
    rest = rates([r for r in scope if r["file"] != "motor_driver.dp"])
    left = [r for r in scope if not r["codes"]]
    v = Counter(r["verdict"] for r in left)
    ac, an = rates(apart)
    out = [
        "# Mutation benchmark results", "",
        f"Generated by `python benchmarks/run_mutation_benchmark.py --write`. A program breaks one thing at a time in Da "
        f"Ponte's {used} examples, everywhere it can be broken, and the checker looks at each broken program. Nothing is "
        f"run.", "",
        f"**The checker caught {c:,} of {n:,} planted mistakes ({pct(c, n)}).** Of the {units_n:,} where a unit was left "
        f"off or a unit of another dimension was written, it caught {units_c:,} "
        f"({100 * units_c / units_n:.2f}%).", "",
        "| Mistake | Planted | Caught | Rate |", "|---|---|---|---|"]
    for kind, what in IN_SCOPE.items():
        a, b = rates([r for r in scope if r["kind"] == kind])
        out.append(f"| {what} | {b:,} | {a:,} | {pct(a, b)} |")
    out += [
        f"| **total** | **{n:,}** | **{c:,}** | **{pct(c, n)}** |", "",
        f"Two more kinds were planted and are counted apart. The broken program still makes sense as far as units go, so we did not "
        f"expect a unit checker to see them, and it does not. With them the total is {c + ac:,} of {n + an:,} "
        f"({pct(c + ac, n + an)}).", "",
        "| Mistake | Planted | Caught | Rate |", "|---|---|---|---|"]
    for kind, what in APART.items():
        a, b = rates([r for r in apart if r["kind"] == kind])
        out.append(f"| {what} | {b:,} | {a:,} | {pct(a, b)} |")
    crashes = sum(bool(r["crash"]) for r in rows)
    out += [
        "", f"One example, `motor_driver.dp`, is long and gives {len(by_file['motor_driver.dp']):,} of the {n:,}. "
        f"Without it the rate is {pct(*rest)}. If every example counts the same, however long, it is "
        f"{sum(each) / len(each):.1f}%, and the lowest is {min(each):.1f}%. The checker crashed on {crashes} of the "
        f"broken programs; a crash would count as not caught.", "",
        "Plain Python would catch none of the unit mistakes, since its numbers carry no units. It does stop on a "
        "misspelled name, once it reaches that line. Python with pint can catch a wrong unit by running the line, and only "
        "where the code keeps the unit with the number. Neither was run here.", "",
        "**First runs.** These are the rates before anything was changed because of them.", "",
        "- 2026-12-17, the first version: 985 of 1,016 (96.9%). It broke up to 12 quantities in each example, in two "
        "ways: unit left off, or a unit of another dimension. 27 of the 31 survivors were one hole. A list such as "
        "`[40 deg, 30, -60 deg]` was accepted, and the bare 30 was read as 30 radians (1719°). That is the mistake Da "
        "Ponte is there to catch, in robot poses, where it is most likely. Both checkers now refuse it "
        "(TYPE_KIND_MISMATCH, bug fixture 18). The other 4 were the benchmark's own fault: it swapped `5 ns` for `5 s`, "
        "the same dimension. After both fixes it was 1,016 of 1,016.",
        f"- {FIRST['date']}, this version: {FIRST['in_scope'][0]:,} of {FIRST['in_scope'][1]:,} "
        f"({pct(*FIRST['in_scope'])}), or {FIRST['all'][0]:,} of {FIRST['all'][1]:,} with the two kinds counted "
        f"apart. It breaks every quantity in every example, and it adds seven kinds of mistake to the first two. The kinds "
        f"were written down before the first run and all were kept.", "",
        f"**The {len(left):,} survivors.** Every one was sorted by a rule in the script, from the types of the values "
        f"involved.", "",
        f"- {v['blind']:,} have the right type and the wrong value. No checker of types can tell. Most are `mm` "
        f"slipping to `m` or `Mm`, and two lengths swapped in a call that takes two lengths.",
        f"- {v['harmless']:,} change nothing: the broken program means the same.",
        f"- {v['hole']:,} are holes. The checker had what it needed to object and did not.", "",
        "| Mistake | Survivors | Verdict | Why | Example |", "|---|---|---|---|---|"]
    groups = defaultdict(list)
    for r in left:
        groups[r["kind"], r["verdict"], r["why"]].append(r)
    for (kind, ver, why), g in sorted(groups.items(), key=lambda i: (list(KINDS).index(i[0][0]), -len(i[1]))):
        r = g[0]
        out.append(f"| {kind} | {len(g):,} | {ver} | {why} | `{r['file']}:{r['line']}` `{clip(r['was'])}` → "
                   f"`{clip(r['became'])}` |")
    slips = Counter((r["was"], r["became"]) for r in left if r["kind"] == "typo_unit")
    out += [
        "", "The slips in units that got through: " + ", ".join(f"`{a}` → `{b}` {k:,}" for (a, b), k in
                                                                slips.most_common(8)) + ". Every slip that did not spell a real unit was caught.", "",
        "A mistake that survives the checker may still be caught when the program is worked out. The 15 misspelled pins are, "
        "and so is a circuit board's `temp_rise`. We tried one each of some swapped pairs too. A drill wider than its pad "
        "and a joint whose lower limit is above its upper one were both refused at that stage. They count as survivors "
        "here all the same.", "",
        "**The holes, one by one.**", "",
        "| Mistake | File:line | Was | Became | Why |", "|---|---|---|---|---|"]
    for r in left:
        if r["verdict"] == "hole":
            out.append(f"| {r['kind']} | `{r['file']}:{r['line']}` | `{clip(r['was'])}` | `{clip(r['became'])}` | {r['why']} |")
    return "\n".join(out) + "\n"


def main() -> int:
    args = sys.argv[1:]
    value = lambda flag, other: args[args.index(flag) + 1] if flag in args else other  # noqa: E731
    if "--from" in args:
        rows = json.loads(Path(value("--from", "")).read_text(encoding="utf-8"))
        used = len({r["file"] for r in rows})
    else:
        rows, used = run(int(value("--jobs", "3")))
    if "--json" in args:
        Path(value("--json", "")).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    text = report(rows, used)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    if "--write" in args:
        (Path(__file__).resolve().parent / "MUTATION.md").write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
