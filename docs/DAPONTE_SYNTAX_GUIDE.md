# Writing Da Ponte: a syntax guide with examples

Da Ponte is a programming language for designing and building robots. You describe parts, mechanisms, motors, checks and
controllers in one language. Every number carries its unit, and the compiler checks the units, the coordinate frames
and the engineering rules before anything runs.

This guide teaches the syntax from the ground up. Every example in it has been run through the compiler.

**Contents**

1. [Running Da Ponte](#1-running-daponte)
2. [Hello, world](#2-hello-world)
3. [Files, modules and comments](#3-files-modules-and-comments)
4. [Numbers and units](#4-numbers-and-units)
5. [Tolerances](#5-tolerances)
6. [Text, truth values and lists](#6-text-truth-values-and-lists)
7. [Constants and functions](#7-constants-and-functions)
8. [Records and enums](#8-records-and-enums)
9. [Option, Result and match](#9-option-result-and-match)
10. [Generic functions](#10-generic-functions)
11. [Frames, points and transforms](#11-frames-points-and-transforms)
12. [Domain modules](#12-domain-modules)
13. [Choosing a value with `choose`](#13-choosing-a-value-with-choose)
14. [Beyond serial arms](#14-beyond-serial-arms)
15. [A controller that remembers: PID](#15-a-controller-that-remembers-pid)
16. [What `daponte build` writes](#16-what-daponte-build-writes)
17. [Common mistakes](#17-common-mistakes)
18. [Quick reference](#18-quick-reference)

---

## 1. Running Da Ponte

Da Ponte source files end in `.dp`. The command-line tool is `daponte`, one program with nothing else to install (see
the README for the installers).

| Command | What it does |
| --- | --- |
| `daponte check file.dp` | Type-check and unit-check the file; report errors with stable codes |
| `daponte eval file.dp` | Check, then evaluate and print every exported constant |
| `daponte test file.dp -v` | Run the file's `@test` modules: each check is pass, fail or unknown |
| `daponte build file.dp` | Write the artifacts: CAD files, G-code, firmware projects, simulation models |
| `daponte compile file.dp` | Compile functions and controllers to C++ (`--target java` for Java, `--target js` for JavaScript) |
| `daponte resolve file.dp` | Search the candidates of every `choose` and record the answers |
| `daponte explain CODE` | Explain a diagnostic code, such as `daponte explain TYPE_UNIT_MISMATCH` |
| `daponte setup gmsh` | Fetch Gmsh, once, for CAD, meshing and FEA, and for `@native` modules that call its C API (`std.solid`) |
| `daponte setup mujoco` | Fetch MuJoCo's viewer, once, for `daponte run --target T --view` (MuJoCo's simulation and LAPACK come with Da Ponte) |
| `daponte fmt file.dp` | Format the file |

The VS Code extension shows errors as you type, with hover information (types, units, tolerances) and
go-to-definition.

## 2. Hello, world

Da Ponte has no print statement. A program's results are its exported constants, and `daponte eval` prints them.

```daponte
module hello {
    export const greeting = "Hello, world!";
}
```

```text
$ daponte eval hello.dp
greeting = 'Hello, world!'
```

A slightly bigger program: a function that counts the odd numbers in a list.

```daponte
module odds {
    /// How many numbers in the list are odd.
    export fn count_odds(xs: Array<Int>) -> Int {
        var n = 0;
        for x in xs {
            if x % 2 != 0 { n = n + 1; }
        }
        return n;
    }

    export const sample = [3, 8, -5, 12, 7];
    export const odd_count = count_odds(sample);   // 3
}
```

```text
$ daponte eval odds.dp
sample    = [3, 8, -5, 12, 7]
odd_count = 3
```

`%` is the *floored* remainder: its result takes the divisor's sign. So `-5 % 2` is `1`, and `x % 2 != 0` is a
correct odd test even for negative numbers.

## 3. Files, modules and comments

A file holds exactly **one root module**. Everything else goes inside it, including more modules.

```daponte
module workshop {                  // the root module
    const secret = 42;             // private: only this module sees it
    export const shared = 7;       // visible to other modules

    export module helpers {        // a nested module
        export fn double(x: Int) -> Int = x * 2;
    }

    export const fourteen = helpers.double(shared);   // a nested module's export
}
```

- **Visibility.** Declarations are private unless marked `export`. A nested module's exports are reached through its
  name (`helpers.double`). Code inside a nested module can use the enclosing module's names directly. A module is
  not a value: `const h = helpers;` is an error, MODULE_NOT_A_VALUE; write `helpers.double` where it is used.
- **Statements** end with `;`. Blocks `{ ... }` do not need one after them.
- **Source files are UTF-8.** Brackets of any kind nest at most 1000 deep, and at most 1000 signs (`-`, `!`) stand in
  a row; deeper is a syntax error. A long chain such as `"a" + "b" + ...` has no limit.
- **Comments.** `//` and `#` start line comments. `/* ... */` is a block comment, and block comments nest, so a block of code that already has one in it can be switched off with another: `/* off /* inner */ still off */`.
- **Doc comments.** `///` documents the declaration that follows. The editor shows it on hover, and `daponte docs`
  collects it into reference pages. A `///` that documents nothing is a warning, so a doc is never silently lost.
- **Imports.** `import std.cad as cad;` brings in a standard-library domain. `import self.parts as parts;` brings in
  another file of the same package (`parts.dp`). Dots in a path are folders.

## 4. Numbers and units

### Plain numbers

| Written | Type | Notes |
| --- | --- | --- |
| `12`, `1_000` | `Int` | 64-bit, overflow is an error (never wraps) |
| `0.75`, `1e3` | `Scalar` | 64-bit floating point |
| `7 / 2` | `Scalar` | `/` always gives a `Scalar`: `3.5`, never a silent truncation |
| `round(2.5)` | `Int` | also `floor`, `ceil`; halves round away from zero |

An `Int` is accepted wherever a `Scalar` is; the reverse needs `round`, `floor` or `ceil`.

### Quantities

A number followed by a unit is a *quantity*. Write a space between them:

```daponte
export const arm = 180 mm;
export const reach = arm + 0.12 m;         // 300 mm: units convert automatically
export const speed = 2 m / 4 s;            // 0.5 m/s
export const turn = -30 deg % 360 deg;     // 330 deg: angles wrap into one turn
```

**Compound units go in square brackets:**

```daponte
export const gravity = 9.81 [m/s^2];
export const torque = 1.5 kg * gravity * 0.1 m;  // 1.4715 N·m, a Torque
export const feed = 600 [mm/min];
export const stiffness = 25 [N/mm];
```

`100 km/h` without brackets is an error. Write `100 [km/h]`. Parentheses are not allowed inside brackets: write
`[kg/kW/h]`, not `[kg/(kW*h)]`. An exponent is a whole number from -12 to 12 (`[m^2]`, `[s^-1]`).

The SI prefixes run from `f` (1e-15) and `p` through `n`, `u`, `m`, `k`, `M`, `G` and `T` to `P`, `E`, `Z` and `Y`
(1e24), on m, s, N, Hz, A, V, W, J and Pa: `4 Gm`, `2 Tm`, `1.5 TW`, `382.8 YW`. Mass is in g up to `kg`, then in
tonnes: `t`, `kt`, `Mt`, `Gt`. Long distances have `AU`, `ly` and `pc`; lengths hold any size, so `1 AU` and
`4.2 ly` work as constants and in builds.

A result is shown in the unit it was written in. When that unit is lost in arithmetic it is shown in a named
unit where one fits: `1361 W / 1 [m^2]` is `1361 W/m^2`, `5 kg / 1 [m^2]` is `5 kg/m^2`, a mass times a speed
squared is in J, and a force times a length stays in N·m.

A type can be written as a unit in brackets too, for quantities that have no name of their own. The type is the
unit's dimension, so any unit of it fits:

```daponte
record Film { coefficient: [W/m^2/K]; conductivity: [W/m/K]; }
export const film = Film(coefficient: 45 [W/m^2/K], conductivity: 0.026 [W/m/K]);
export const spring: [N/mm] = 2 [kN/m];     // 2 N/mm
```

A constant declared in a unit is shown in that unit: `const density: [N*m/kg] = 1.2 [N*m] / 0.05 kg` prints as
`24 N·m/kg`, not `24 m^2·s^-2`.

`pi` and `tau` (2 pi) are built in: `2 * pi * 3 mm` is 18.8496 mm. A file that declares its own `pi` uses its own.

### What the checker enforces

- **Dimensions.** `180 mm + 2 s` is `TYPE_UNIT_MISMATCH`.
- **Kinds.** Some quantities share dimensions but mean different things, and they do not mix silently:
  - torque is not energy;
  - an angle (`deg`, `rad`) is not a plain number; `radians(a)` makes one a number. An angle times an angle, or
    the square root of one, is a plain number in radians, as in SI (`1 deg * 1 deg` is 0.000304617);
  - an angular velocity (`rpm`, `[deg/s]`) is not a frequency (`Hz`).
- **Temperatures.** An absolute temperature (`K`, `degC`, `degF`) is not a temperature difference (`delta_K`,
  `delta_degC`). Subtracting two absolute temperatures gives a difference. A negative temperature written down is
  fine (`-20 degC` is 253.15 K), but negating a temperature value (`-t`) is an error: it has no physical meaning.
  Multiplying or dividing an absolute temperature by a plain number is an error too: `20 degC * 2` would scale it
  from absolute zero and give 313.15 degC. Scale a difference instead (`(t - 0 degC) * 2`), or the number of
  kelvin (`t / 1 K * 2`). A number times `1 K` makes a temperature (`x * 1 K`), and a temperature times a unit
  that is not a plain number works in kelvin: `1 [W/K] * 20 degC` is 293.15 W.
  A temperature worked out by multiplying or dividing (power times a thermal resistance) is a difference, so it
  cannot be declared `Temperature`: declare it `TemperatureDifference`, or add it to one (`ambient + rise`).

Named quantity types for declarations include `Length`, `Mass`, `Time`, `Angle`, `Force`, `Torque`, `Energy`,
`Power`, `Voltage`, `Current`, `Resistance`, `Frequency`, `LinearSpeed`, `AngularVelocity`, `Acceleration`,
`AngularAcceleration`, `Pressure`, `Area`, `Volume`, `Density`, `VolumeFlow`, `MassFlow`, `Momentum`,
`AngularMomentum`, `MomentOfInertia`, `GravitationalParameter`, `Irradiance`, `ArealDensity` and `Scalar`.

```daponte
export fn average_speed(distance: Length, duration: Time) -> LinearSpeed =
    distance / duration;
```

**Directions.** A single number is often measured one way along an axis: a height up-positive, a sink rate
down-positive (the NED frame autopilots use). Write the direction in the type, and the checker keeps the two
apart:

```daponte
const height: Length<up> = 12 m;                // from two altitudes
const sink: LinearSpeed<down> = 2 [m/s];        // from the NED velocity
export const wrong = height - sink * 3 s;       // TYPE_KIND_MISMATCH: up-positive and down-positive
export const right: Length<up> = height + (-sink) * 3 s;   // 6 m: -sink is the same speed measured up
```

The directions are `up`/`down`, `north`/`south`, `east`/`west`, `forward`/`backward` and `left`/`right`. Values
measured along opposite or different directions cannot be added, compared or passed for each other. A minus sign
turns a value to the opposite direction. Multiplying or dividing by an undirected quantity keeps the direction (a
down-positive speed times a time is a down-positive length), two directed values multiply to an undirected one,
and `abs()` gives a size with no direction. A plain value (`1 m`) goes with either. Only plain quantities take a
direction: `Length<up>` and `Force<down>`, not `Angle<up>` or `Scalar<up>`.

**Angles carry their unit.** `atan(y / x)` is an Angle, and it prints in degrees or radians as you ask, so it never
needs `* 180 / pi`. A factor of 180/pi or pi/180 written out next to an Angle (`57.2958`, `180 / 3.14159`,
`3.14159 / 180`) converts it a second time and gives a warning, ANGLE_CONVERTED_BY_HAND. To hand a plain number of
degrees to something that wants one, divide: `heading / 1 deg`. An angle in radians written as a rounded pi
(`3.1416 rad`, `1.5708 rad`, `6.28 rad`) gives the warning ANGLE_NEAR_PI: write it exactly, `180 deg`.

## 5. Tolerances

Real parts are not exact. A tolerance is part of the value, and it follows the value through arithmetic.

```daponte
export const rod = 120 mm ± 0.1 mm;              // or: 120 mm +/- 0.1 mm
export const two_rods = rod * 2;                 // 240 mm ± 0.2 mm
export const shim = 8 mm + 0.1 mm - 0 mm tol;    // asymmetric: +0.1 mm, -0 mm
```

The asymmetric form is a grammar rule of its own, not ordinary arithmetic: a sum and difference of three quantities
followed by `tol`, `nominal + upper - lower tol`, is one toleranced value (8 mm, up to 0.1 mm over, nothing under).
It must be written exactly that way; to compute with it, put it in a constant or in parentheses first.

`daponte eval` reports a toleranced result three ways: worst case, root-sum-square, and a guaranteed interval. It also
lists which inputs contribute most.

A comparison involving a tolerance has no single answer, so the checker refuses it (`TOLERANCE_DROPPED`); so are
`max()` and `min()` of a toleranced value, and `round()`. Say which end you mean:

```daponte
export const fits = upper(two_rods) < 241 mm;    // also lower(x) and nominal(x)
```

Checks in `@test` modules ask for a method instead (section 12).

## 6. Text, truth values and lists

```daponte
export const label = "rod: " + text(rod, unit: "mm", digits: 1);
                                        // 'rod: 120.0 mm ± 0.1 mm'
export const fits_box = nominal(reach) > 250 mm && arm < 200 mm;
export const stops = [0 deg, 45 deg, 90 deg];
export const middle = stops[1];                                     // 45 deg
```

- **Text** is for labels and messages. `+` joins two texts, and `==` and `!=` compare them. To include a number,
  write it out with `text(value)`, `text(value, unit: "mm", digits: 1)` (decimals) or
  `text(value, unit: "N", significant: 4)` (significant figures). These write the number's exact value rounded to
  the digits asked for, a tie to the even digit as C and Python write numbers (`text(2.5, digits: 0)` is "2");
  `round(2.5)` is 3, since `round` rounds halves away from zero. A temperature difference asked for in `degC` or
  `degF` is written as a difference: `text(5 delta_K, unit: "degC")` is "5 K".
- **Reading text.** `t[i]` is the character at position `i` (from 0), and `len(t)` counts characters.
  `slice(t, start, end)`, `find(t, part)` (an `Option<Int>`), `starts_with`, `ends_with`, `split(t, ",")`,
  `join(pieces, ", ")` and `trim(t)` take text apart and put it together; `code("A")` is 65 and `char(65)` is
  `"A"`. `parse_int("42")` and `parse_number("2.5e-3")` read numbers (an `Option`: `none` if the text is not
  one), and `text(x, exact: true)` writes a number so that `parse_number` gets exactly the same number back.
- **Escapes in text.** `\n` (a new line), `\t` (a tab), `\r` (a carriage return), `\"`, `\\`, and `\u{e9}` for any
  character by its hex code (here `é`). Any other backslash is an error.
- **Bits of an Int.** `bit_and(a, b)`, `bit_or(a, b)` and `bit_xor(a, b)` work on the 64 bits of two's complement;
  `shift_left(a, n)` is `a` times 2^n and `shift_right(a, n)` divides by 2^n rounding down, `n` from 0 to 63.
  A bit shifted out of range is an overflow, as any Int arithmetic is.
- **Truth values** are `true` and `false`, combined with `&&`, `||` and `!`.
- **Lists** (`Array<T>`) hold one type. Indexes are `Int` and start at 0. `[0 s, 10 s]` is fine; `[2 mm, 3 s]` is not.
  An empty `[]` takes its element type from where it goes: `var out: Array<Length> = [];`, an argument
  `count([])`, a field, a function's result, or the other branch `if ok { [] } else { [x] }`. On its own,
  `const a = [];` says nothing about what it holds, so it is an error.
  `xs + ys` joins two lists, so a loop builds one with `out = out + [x];`, and `len(xs)` is its length.
- **Working with lists.** `[2 * x for x in xs if x > 1 mm]` builds a new list (also `for i in 0..n`). Several
  `for` clauses run nested, the first outermost, and each may have its own `if`: `[x for row in grid for x in row]`
  flattens a list of lists. A comprehension inside another builds a list of lists:
  `[[i * j for j in 1..4] for i in 1..4]`. `sum(xs)`, `min(xs)`, `max(xs)` (or `max(a, b)`), `any(flags)` and `all(flags)` reduce one; `first(xs)` and `get(xs, i)` are Options, so an empty list or an index past the end is a `none` to handle, not a fault.
- **Maps** (`Map<K, V>`) look values up by a Text, Int or enum key: `const density = ["pla": 1.24 [g/cm^3], "petg": 1.27 [g/cm^3]];`. `get(m, key)` is an Option, `has(m, key)` a Bool, `keys(m)` and `values(m)` lists in the order written, `len(m)` the count; `[:]` is an empty map, its types from a declaration: `const m: Map<Text, Length> = [:];`. `put(m, key, value)` gives a map with that entry and `remove(m, key)` one without it; `m` itself is unchanged.

## 7. Constants and functions

### Constants

```daponte
const blade = 0.25 inch;                     // type inferred: Length
export const spacing: Length = 2 * blade;    // or declared
```

Module constants never change, so there are no mutable globals. A constant may use constants declared later; a
cycle between constants is an error.

### Functions

A function with a single expression body uses `=`:

```daponte
export fn clamp(a: Angle, lo: Angle, hi: Angle) -> Angle =
    if a < lo { lo } else if a > hi { hi } else { a };
```

A function with a block body returns with `return`:

```daponte
export fn step_toward(now: Angle, goal: Angle, most: Angle) -> Angle {
    var next = goal;                              // var: may be reassigned
    if goal - now > most { next = now + most; }
    if now - goal > most { next = now - most; }
    return next;
}
```

`return` may also come earlier, inside an `if` or a loop, to leave the function at once:

```daponte
export fn first_long(parts: Array<Length>, limit: Length) -> Option<Length> {
    for p in parts {
        if p > limit { return some(p); }
    }
    return none;
}
```

The checker follows every path through the body. If one can reach the closing brace without a `return`, that is
`RETURN_MISSING`; an `if` that returns in both branches counts as returning. Code placed after a `return`, `break`
or `continue` that always runs can never run, and is reported as `STATEMENT_UNREACHABLE`.

| Statement | Form |
| --- | --- |
| Local constant | `const x = e;` |
| Local variable | `var x = e;` then `x = e;` |
| Local function | `fn name(a: T) -> R = e;` or with a block body |
| Branch | `if cond { ... } else if cond { ... } else { ... }` |
| Loop over a range | `for i in 0..n { ... }` (0 up to but not including `n`) |
| Loop over a list | `for x in xs { ... }` (loops nest: `for row in grid { for x in row { ... } }`) |
| Loop while true | `while cond { ... }` |
| Leave a loop | `break;` ends the innermost loop, `continue;` starts its next turn |
| Precondition | `require(x > 0 mm, "x must be positive");` (stops with an error at the caller) |
| Result | `return e;` (anywhere in the body) |

- **`if` as an expression** needs an `else` and braces around each value: `if a > b { a } else { b }`.
- **`while`** repeats while its `Bool` condition holds. `break` and `continue` work in `for` and `while`; written
  outside a loop they are `LOOP_CONTROL_OUTSIDE_LOOP`. A `while` the evaluator runs is held to the same step budget
  as everything else (`loop_steps` under `[limits]` in `daponte.toml`), so a loop that never ends stops with
  `EVAL_BUDGET_EXCEEDED` instead of hanging.
- **Control ticks have no `while`.** A robot's controller must finish every tick in bounded time, so a `while`
  reached from a `@control` tick is `CONTROL_LOOP_UNBOUNDED`. Loop over a constant range there and `break` when
  done: `for i in 0..MAX { if done { break; } ... }`.
- **`var x = 0` is an `Int`.** Write `var x = 0.0` for a real number, or `var total = 0 mm` for a length.
- **Locals** cannot shadow other locals or be redeclared.
- **A local function** is declared inside a body and used in the rest of it (including by itself, so it may
  recurse). It reads the enclosing function's parameters and the constants declared before it, but not its `var`s,
  whose value would depend on when it is called (`LOCAL_FN_CAPTURES_VAR`); pass those in as arguments. It cannot be
  generic (`LOCAL_FN_GENERIC`): declare a generic function at module level.

  ```daponte
  export fn bolt_circle(count: Int, radius: Length) -> Array<Length> {
      const step = 360 deg / count;
      fn x_of(k: Int) -> Length = radius * cos(k * step);
      return [x_of(k) for k in 0..count];
  }
  ```

**Calls.** Positional arguments come first, then named ones: `cnc.end_mill(number: 1, diameter: 6 mm)`. Arguments
are evaluated once, left to right. A parameter declared `Option<T>` takes a plain value as `some(value)`, so
`f(cap: 10 mm)` and `f(cap: some(10 mm))` mean the same.

**Functions as values.** A function can be passed by name where its type is written `fn(Params) -> Result`. A
parameter of that type is called like any function, with its arguments in order (it has no parameter names):

```daponte
fn doubled(x: Length) -> Length = x * 2;
fn twice(f: fn(Length) -> Length, x: Length) -> Length = f(f(x));
export const a = twice(doubled, 3 mm);      // 12 mm
```

The types must match exactly, parameters and result alike. Local constants, record fields and a function's result
can hold a function too: `const g = doubled;` then `g(1 mm)`. A generic function, a local function that reads the
values around it, and a C function of an `@native` module cannot be passed (`FUNCTION_VALUE_UNSUPPORTED`). There
are no lambdas; declare a small named function instead. Functions as values run on the host, in the evaluator and
in programs built by `daponte compile --program`. Device code and firmware cannot hold one, and the compiler says so.

**Numeric functions.** `sqrt`, `cbrt`, `abs`, `round`, `floor`, `ceil`; `sin`, `cos` and `tan` of an angle;
`asin`, `acos` and `atan` of a plain number, and `atan2(y, x)` of two quantities of one dimension, give angles;
`exp`, `ln`, `log` (the same as `ln`) and `log10` take plain numbers (divide by a unit first: `ln(p / 1 bar)`).
The square root of an area is a length, and so is the cube root of a volume: `cbrt(27 [cm^3])` is 3 cm. An
exponent is written as a number
(`x^2`, `r^0.5`), since it decides the result's units; only a plain number may be raised to a computed power
(`(p / k) ^ (1 / n)`). `verdict(ok, "why")` makes a check's pass or fail result; given an `Option<Bool>`, `none`
makes it unknown (a check that cannot be decided, such as a motor's top speed when none is given).

## 8. Records and enums

```daponte
export enum Mode { idle, moving, fault }

export record Joint {
    name: Text;
    lower: Angle;
    upper: Angle;
}

export const elbow = Joint(name: "elbow", lower: -120 deg, upper: 120 deg);
export const span = elbow.upper - elbow.lower;     // 240 deg
export const resting = Mode.idle;
```

- A record is built with **named fields only**. Every field is required, in any order, so adding a field never
  silently shifts the meaning of old code.
- **A copy with some fields changed:** give the record first, then the fields that differ:
  `const wider = Joint(elbow, upper: 150 deg);` is `elbow` with `upper` changed and the rest as they were.
- Read a field with a dot: `elbow.upper`. A field declared as a quantity keeps any tolerance it is given.
- A record can also have **computed members**, written `fn name(self) -> Type` inside it and read like fields:
  `joint.range` below is worked out from the record when it is read. A computed member may `require`, so it can
  refuse where it has no answer (a belt drive has no critical speed) without stopping the rest of the record.

  ```daponte
  export record Joint {
      name: Text; lower: Angle; upper: Angle;
      /// The joint's full travel.
      fn range(self) -> Angle = self.upper - self.lower;
  }
  ```
- Enum values are written `Enum.variant` and compared with `==` and `!=`.
- **Records compare field by field** with `==` and `!=`, when both sides are the same record type. Every field must
  be something `==` compares itself: a quantity, a `Bool`, a `Text`, an enum without data, or another such record.
  A record with a list, an Option, a map, a function or a toleranced field is not compared this way
  (`TYPE_MISMATCH` or `TOLERANCE_DROPPED` names the field); compare the fields you mean. Quantities compare exactly,
  as `==` on numbers does everywhere.

## 9. Option, Result and match

A value that may be missing is an `Option<T>`: `some(x)` or `none`. An operation that may fail returns a
`Result<T, E>`: `ok(x)` or `err(e)`. You look inside with `match`, which must cover every case.

```daponte
/// A target outside the joint's range is an error the caller must handle.
export fn check(j: Joint, a: Angle) -> Result<Angle, Text> =
    if a < j.lower || a > j.upper {
        err(j.name + " cannot reach " + text(a, unit: "deg", digits: 0))
    } else { ok(a) };

export fn describe(r: Result<Angle, Text>) -> Text = match r {
    ok(a) => "fine: " + text(a, unit: "deg", digits: 0),
    err(why) => why,
};

export const good = describe(check(elbow, 30 deg));    // 'fine: 30 deg'
export const bad = describe(check(elbow, 150 deg));   // 'elbow cannot reach 150 deg'
```

`match` works on enums too. `_` matches anything left:

```daponte
export fn next(m: Mode, ok_now: Bool) -> Mode = match m {
    Mode.fault => Mode.fault,
    _ => if ok_now { Mode.moving } else { Mode.fault },
};
```

- **Missing cases.** A missing case is `MATCH_NOT_EXHAUSTIVE`, and the message names what is missing. An arm that can
  never run is `MATCH_ARM_UNREACHABLE`.
- **Patterns nest.** `some(some(x))`, `ok(none)`, `err(Fault.jam)`: the match is still checked to cover every value, and an error names one it misses, such as `some(none)`.
- **Enums with data.** A variant can carry fields, written like a record's, and an enum can contain itself, so a
  tree is a value. Build one with every field by name; take it apart with `match`. In a pattern, a bare field
  name binds that field, `field: pattern` looks inside it, and fields you leave out match anything:

  ```daponte
  export enum Expr {
      number(value: Scalar),
      negate(inner: Expr),
      binary(op: Text, left: Expr, right: Expr),
  }

  export fn value(e: Expr) -> Scalar = match e {
      Expr.number(value) => value,
      Expr.negate(inner) => -value(inner),
      Expr.binary(op, left, right) => if op == "+" { value(left) + value(right) } else { value(left) * value(right) },
  };

  export const two = value(Expr.binary(op: "+", left: Expr.number(value: 3.0),
                                       right: Expr.negate(inner: Expr.number(value: 1.0))));   // 2
  ```

  One variant must not contain the enum (`number` here), or no value could ever be built. Values with data are
  not compared with `==` (use `match`) and live only on the host computer, not on a board.
- **Device code.** Text exists only on the host computer. Code that runs on a board uses an enum as its error type:
  `Result<Angle, Fault>`.

## 10. Generic functions

A function can work for many types. `Q: quantity` means "any quantity", so the function keeps its units.

```daponte
/// The largest of a list of lengths, times, torques. The list must not be
/// empty: xs[0] of [] is an error on the host, and a fault on a board.
export fn largest<Q: quantity>(xs: Array<Q>) -> Q {
    var best = xs[0];
    for x in xs { if x > best { best = x; } }
    return best;
}
export const longest = largest([30 mm, 120 mm, 45 mm]);    // 120 mm
```

A plain parameter `T` is any type, but supports no arithmetic. `F: frame` is a coordinate frame (next section).
A robot is written `Robot<base>` (its base frame), so a function can take one: `fn reach<F: frame>(robot: Robot<F>,
q: Array<Angle>) -> Length` works for a robot on any base.
Records can be generic too: `record Pair<T> { a: T; b: T; }`, used as `Pair<Length>`.

## 11. Frames, points and transforms

Points and vectors belong to a coordinate frame, and mixing frames is an error caught before anything runs.

```daponte
module desk_robot {
    frame base;     // fixed to the desk
    frame tool;     // fixed to the gripper

    /// takes coordinates in `tool` and gives them in `base`
    const T_tool_base = transform(from: tool, to: base,
        rotation: rot_z(30 deg),
        translation: vector(200 mm, 0 mm, 50 mm, frame: base));
    export const tip = T_tool_base.apply(point(10 mm, 0 mm, 0 mm, frame: tool));
    const wall = point(400 mm, 0 mm, 50 mm, frame: base);
    export const tip_to_wall = distance(tip, wall);
}
```

- **Naming.** A `Transform<a, b>` takes coordinates in frame `a` and gives them in `b`. Chain transforms with
  `.then`: `T_a_b.then(T_b_c)` is a `Transform<a, c>`.
- **Mixing frames.** Subtracting a `Point<tool>` from a `Point<base>` is an error.

## 12. Domain modules

An *annotation* in front of a module selects an engineering domain. The domain decides what the module may import
and what the checker verifies.

The snippets in this section are modules that sit inside one root module: the `desk_robot` module of section 11
(so `base`, `tip_to_wall` and the sibling `arm` are in scope). Put together they check and run as one file.

| Annotation | For | Typical imports |
| --- | --- | --- |
| `@cad` | Parts and assemblies | `std.cad`, `std.material`, `std.assembly` |
| `@mechanics` | Robots, kinematics, dynamics, mechanisms | `std.mechanics`, `std.kinematics`, `std.ik`, `std.linkage`, `std.parallel`, `std.balance` |
| `@motion` | Planned motion and keep-out zones | `std.motion` |
| `@sim` | Simulation | `std.sim`, `std.scenario` |
| `@test` | Checks that pass, fail or are unknown | `std.test`, `std.fea`, `std.cfd` |
| `@electrical` | Power, wiring, connectors | `std.electrical` |
| `@fabricate(process: cnc \| print3d \| laser)` | Manufacturing jobs | `std.cnc`, `std.lathe`, `std.mill3d`, `std.print3d`, `std.lpbf`, `std.laser` |
| `@control(rate: ...)` | Controllers that run on a board | `std.control` |
| `@device` | Drivers, wiring of joints to motors, firmware | `std.driver`, `std.device`, `std.firmware` |
| `@task`, `@sensor`, `@navigate`, `@measure`, `@optimize`, `@record`, `@teleop` | Behaviour, sensing, maps, calibration, search, logs, teleoperation | their `std.` namespaces |

### A part (`@cad`)

```daponte
export @cad module parts {
    import std.cad as cad;
    const blank = cad.box(size: [60 mm, 40 mm, 6 mm]);   // centred on the origin
    export const bracket = cad.hole(blank, x: 0 mm, y: 0 mm, diameter: 5 mm,
                                    name: "mount");
}
```

Solids to start from: `cad.box(size: [x, y, z])`, `cad.cylinder(radius:, height:)`, `cad.sphere(radius:)` and
`cad.sphere_cap(radius:, height:)` (a dome on a flat base at z = 0), besides sketches that are extruded, revolved,
lofted or swept.

`cad.extrude(sketch, height:)` makes a solid from a closed sketch, and `symmetric: true` grows it half each way.
`draft:` leans the sides inward by an angle, so the far end is smaller. A negative draft leans them outward. The
angle must be less than 90 deg either way. If the sides would meet before the full height, you get an error that
says where they meet. Add `closes: true` when you want the part to stop there, which is how drafted extrudes from
Onshape come across. `cad.shell` that would leave no space inside is an error too. `cad.mass(part)` uses the
density of the material `mat.assign` gave the part, and `density:` gives one instead.

`cad.holes(part, at: [...], diameter: 3.4 mm, name: "m")` drills a hole at each point and names them `m_1`,
`m_2` and so on. The checker has to know how many there are, so write the list out or build it with a
comprehension over fixed ranges, such as `[[i * 20 mm, j * 15 mm] for i in 0..5 for j in 0..4]`.

`cad.outline(start:, segments:)` draws a sketch from its start point through a list of segments. The outline closes
itself back to the start. `cad.line(to)` is a straight line. `cad.arc(to, through:)` is an arc through a middle
point. `cad.tangent(to)` is an arc that carries on from the curve before it. `cad.spline(to, through: [...])` is a
smooth curve through the points. Give it `start:` and `end:` to set the way it leaves its start and arrives at its
end. Each is two plain numbers, and only the direction counts:

```daponte
const cam = cad.outline(start: [0 mm, 0 mm], segments: [
    cad.line([40 mm, 0 mm]),
    cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm]], start: [1, 1], end: [-1, 0]),
    cad.tangent([0 mm, 20 mm])]);
```

Give both directions or neither. Splines from other CAD programs often fix their end directions, and this is how
they come across. Lengths instead of plain numbers, such as `start: [40 mm, 0 mm]`, are exact derivatives. The
curve is then a cubic that runs from 0 to 1 along the points, spaced by the square root of the distance between
them. This is Onshape's interpolated spline. Don't mix lengths and plain numbers in one spline.

A spline can also be drawn from its poles. Poles are points that pull the curve towards them. `cad.bspline(to, poles:
[...])` is a B-spline from the end of the curve before it to `to`, with the poles in between. It is cubic unless you
give `degree:`. Its knots are evenly spaced unless you give `knots:`. They need the poles' count, plus the degree,
plus one, and that count includes the start and `to`. The first and last knots repeat degree + 1 times, so the curve
starts and ends on the outline. `weights:` makes it rational, one weight for each pole. This is how a spline from
Onshape's feature list comes across, and an exact quarter circle looks like this:

```daponte
const quarter = cad.outline(start: [10 mm, 0 mm], segments: [
    cad.bspline(to: [0 mm, 10 mm], poles: [[10 mm, 10 mm]], degree: 2,
                weights: [1, 0.7071067811865476, 1]),
    cad.line(to: [0 mm, 0 mm])]);
```

A hole can go into a sloped face too. Give `z:` with `x:` and `y:` to say where the hole starts. Give `along:` to say
which way the drill goes. The hole is drilled square to `along:`. Start it on the face the drill meets first. Counterbores,
countersinks and blind depths work as they do on a flat face:

```daponte
const vent = cad.hole(wedge, x: 5 mm, y: 0 mm, z: 15 mm,
                      along: [0, 0.5, -0.866], diameter: 4 mm, name: "vent");
```

A sweep can follow a sketched path, as in Onshape or SolidWorks. `cad.path(start:, segments:)` takes the same
segments as `cad.outline`, but it is not closed back to its start. Put it on a plane with `cad.on`. Then
`cad.sweep(profile, along: path)` sweeps the profile along it. The profile stays where you drew it. Draw it across
the path's start. The profile turns with the path, a sharp corner is mitred, and the ends are capped. This bends a
paperclip from a 4 mm wire:

```daponte
const clip = cad.on(cad.path(start: [0 mm, 0 mm], segments: [
    cad.line(to: [40 mm, 0 mm]),
    cad.arc(to: [40 mm, 20 mm], through: [50 mm, 10 mm]),
    cad.line(to: [5 mm, 20 mm]),
    cad.arc(to: [5 mm, 6 mm], through: [-2 mm, 13 mm]),
    cad.line(to: [35 mm, 6 mm])]), plane: "xy");
const wire = cad.sweep(cad.on(cad.circle(2 mm), plane: "yz"), along: clip);
```

A sweep along a path can change size on the way. `scale: 0.7` shrinks the profile evenly until it is 0.7 of its size
at the far end, and a scale above 1 grows it. A scaled sweep needs a path of one segment, so draw a curved path as one
`cad.spline`. A sweep can also be thin. Then the profile's outline is swept instead of its face, and a wall grows from
it: `inside:` thick toward the middle of the profile and `outside:` thick away from it. Give one or both. This is
Onshape's thin sweep. This horn is a 2 mm wall that narrows as it bends:

```daponte
const horn_line = cad.on(cad.path(start: [0 mm, 0 mm], segments: [
    cad.spline(to: [20 mm, 40 mm], through: [[4 mm, 20 mm]])]), plane: "xz");
const horn = cad.sweep(cad.on(cad.circle(10 mm), plane: "xy"), along: horn_line, scale: 0.7,
                       inside: 1 mm, outside: 1 mm);
```

`scale:`, `inside:` and `outside:` work only with `along:`. A scale must be more than 0, and the walls can't be
negative.

A path can also become a wall. Give `cad.extrude` a path and `left:` or `right:`, or both. The wall stands up from
the path's plane by `height:` and is as thick as the two added together. Left and right are seen from the side the
plane's normal points to, facing along the path. Corners stay sharp. This is Onshape's thin extrude, and its
thicken of an extruded surface. This fence is 2 mm thick:

```daponte
const fence_line = cad.on(cad.path(start: [0 mm, 0 mm], segments: [
    cad.line(to: [40 mm, 0 mm]),
    cad.line(to: [40 mm, 25 mm])]), plane: "xy");
const fence = cad.extrude(fence_line, height: 15 mm, left: 2 mm);
```

A path is open, so it has no inside. Only `cad.on`, `cad.on_face`, `along:` and a wall's `cad.extrude` take one.
A wall takes neither `symmetric:` nor `draft:`. With `path:` instead, `cad.sweep(sketch, path: [[x, y, z], ...])`
runs along a smooth spline through the points, the sketch moved to its start.

A sketch is drawn on the xy plane. `cad.on(sketch, plane: "xz", at: 5 mm)` moves it to another main plane, 5 mm
along that plane's axis. For any other plane, give its origin, the direction of the sketch's x, and the normal:

```daponte
const tilted = cad.on(cad.rect(20 mm, 10 mm), origin: [0 mm, 0 mm, 5 mm],
                      x: [1, 0, 0], normal: [0, -0.5, 0.866]);  // 30 deg about x
```

The sketch's y runs along the normal times x, so `x: [1, 0, 0], normal: [0, 0, 1]` is the xy plane. The two directions
are plain numbers and need not be unit length, but x must be square to the normal. Extrude goes along the normal.
On such a plane, revolve turns the sketch about its own y through the origin. Use either `plane:` or `origin:`,
`x:` and `normal:`.

Wings, blades and vanes are lofted through sections. `cad.airfoil(naca: "2412", chord: 40 mm)` is a NACA 4-digit
airfoil, its leading edge at `x:`, `y:` and its chord along +x, turned anticlockwise by `angle:` about the leading
edge. `cad.blade_section(chord:, inlet:, outlet:, thickness:)` is a compressor or turbine blade section that turns the
flow from its inlet to its outlet angle (both measured from +x, the flow's direction), `thickness` its greatest
thickness per chord and `edge:` an optional trailing-edge thickness. Its centroid sits at `x:`, `y:`, so sections
stacked at one point make a blade that spinning does not bend:

```daponte
fn section(r: Length, chord: Length, inlet: Angle, outlet: Angle) -> Sketch =
    cad.on(cad.blade_section(chord: chord, inlet: inlet, outlet: outlet, thickness: 0.1, edge: 0.3 mm),
           plane: "xy", at: r);
const blade = cad.loft([section(20 mm, 11 mm, 45 deg, -58 deg), section(32 mm, 9 mm, 18 deg, -62 deg)]);
```

A blade's angles can come from its stage's analysis, so the shape follows the cycle. A `jet.axial(...)` stage gives
its flow angles at the mean radius (`rotor_inlet`, `rotor_outlet`, `vane_inlet`, `vane_outlet`, from the axis and
positive the way the rotor turns), and `jet.angles(stage, radius: 20 mm)` gives them at any radius by free vortex,
with the stage's reaction there (it says when the reaction turns negative at the hub). They are flow angles: a
blade's metal angles differ from them by the incidence and the deviation.

`cad.intersect(a, b)` keeps only what two parts share, such as a row of blades trimmed to the shroud's shape.
`cad.section(part, y: 0 mm)` cuts a part with the plane y = 0 mm (through its Z axis) and gives the cut's rings as
`[x, z]` points, such as a turned part's profile; `tolerance:` sets how closely curves are followed (1 µm by default).
`cad.triangles(part, tolerance: 0.05 mm)` gives the part's surface as triangles, each three `[x, y, z]` corners
anticlockwise seen from outside, no point of the surface further than the tolerance from them (what std.lpbf reads).
`cad.surface(points:, triangles:, cell:)` indexes a surface for toolpath planning (what std.mill3d does with
it): points sampled over it (`[x, y, z, nx, ny, nz, triangle]`), its triangles, and the cube size of the points'
index, all as plain numbers in mm. On it, `cad.nearest(surface, at:, reach:)` gives the nearest point within reach
as `[gap, triangle, x, y, z]`, the gap negative inside the part and the triangle -1 when none is that near;
`cad.in_shank(surface, at:, axis:, radius:, length:)` and `cad.in_tool(surface, tip:, axis:, radius:, reach:)` give
how deep the sampled points come into a cylinder or a tool, and `cad.holder_room(surface, tip:, axis:, radius:,
reach:)` how far they stay from the holder, each as `[value, x, y, z]`. These are built in (both compilers work them
out the same way, to the last bit) because a 5-axis plan asks them hundreds of thousands of times.
Volumes, masses and inertias are measured three ways (Open CASCADE's Gauss rule, its adaptive rule, and the
Gauss rule on a copy split at every knot), each of which is far out on some spline shapes, and the middle one
kept, so lofted blades and thin spline outlines weigh what they should.

Gears are drawn exactly: `cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm)` has involute flanks (splines
through the involute, within about 1e-5 of a module), and round tips and roots; `pressure_angle:` (14 to 30 deg,
20 by default) and `shift:` (a profile shift in modules, as std.gear rates it) change the tooth, `helix:` (under
45 deg; negative for a left hand) makes it a helical gear in ISO 21771's normal system, the transverse outline
lofted along the pitch helix within a micrometre of the involute helicoid, and `bore:` cuts a hole. `cad.ring_gear(gear_module:, teeth:, width:, outer:)` is the internal gear a planetary set's planets run in; give it
`helix:` too for helical planets, with the same sign as theirs (a ring and the planets inside it have the same
hand, unlike two outside gears in mesh). Twisting a gear along its helix does not change its volume: a helical
gear weighs what a straight gear of the same transverse section weighs.
Teeth that come to a point or meet at the root are refused (`CAD_INVALID`). `cad.cycloid_disc(pins: 21, pin_circle:
80 mm, pin: 6 mm, eccentricity: 1.5 mm, width: 8 mm)` is a cycloidal drive's disc, one lobe fewer than pins, drawn
through the same curve `gear.cycloidal` rates (within a micrometre); lobes that come to cusps, a profile that loops
back on itself (pins too large) and a bore wider than the disc are refused.

Edges no name picks out are chosen by a point on each: `cad.fillet(part, edges: cad.edges_at(points:
[[0 mm, 20 mm, 7.5 mm]]), radius: 3 mm)` rounds the one edge that point lies on. A point must lie on exactly one
edge of the part (`EDGE_SELECTION_INVALID` names the point otherwise), so a dimension changed since the points were
written is caught instead of rounding some other edge. This is how `daponte import` writes fillets and chamfers of
several sizes.

Give a fillet or chamfer a name and it becomes a feature of the part, like a hole: `cad.fillet(plate, edges:
"vertical", radius: 4 mm, name: "corners")` makes `plate.features.corners`, whose `radius` you can read (a chamfer
has a `size`). Using a name twice is an error (`FEATURE_DUPLICATE`). `daponte import` names each one it writes
(`fillet_1`, `chamfer_2`, `round_1`), or by its name in SolidWorks when it reads a SolidWorks part.

A chamfer can cut back further on one face than the other. `cad.chamfer(part, edges: "bottom", size: 6 mm, size2:
10 mm, on: "-z")` cuts 6 mm into the face that faces down and 10 mm up the other face. `on:` names the face `size`
is measured on, by the way it faces. With `angle:` in place of `size2:` the cut leaves that face at the angle given:
`cad.chamfer(part, edges: "top", size: 2 mm, angle: 30 deg, on: "+z")`.

Blades, ribs and fins standing on a base are joined with `cad.root_fillet(base: hub, walls: blades, radius: 1.5 mm)`:
a fillet both sides of each wall's root, built along where the wall meets the base and trimmed flush with its ends.
It is exact on a flat base; on a curved hub each round is the rolling ball for the hub's tightest curvature along
that root. Each wall needs two parallel flat sides.

Moving and turning a part: `cad.translate(part, x:, y:, z:)` moves it, and `cad.rotate(part, axis: "z", angle:
30 deg)` turns it about an axis through the origin (or through `about: [x, y, z]`). The axis is `"x"`, `"y"`, `"z"`
or any direction as three numbers, such as `axis: [1, 1, 0]`. `cad.circular` takes the same axes, and a count of 1 gives the
part back. `cad.torus(major:
20 mm, minor: 4 mm)` is a ring about the Z axis, centred on the origin. `major` runs from the axis to the middle of
the tube, and `minor` is the tube's radius, which must be the smaller of the two.

`cad.offset(sketch, -2 mm)` insets an outline and `cad.offset(sketch, 2 mm)` grows it. An inset can only go so far
before the outline closes up. Past that point it is refused, and the message gives the most it can be inset: a
10 mm square takes an inset of less than 5 mm. Outlines must not cross themselves either. A bow-tie polygon, or a
`cad.outline` of straight lines whose edges cross, is refused with the two edges and the point where they meet.

Parts go into an assembly with `asm.place(part, id: "base", at: [x, y, z])`, and `asm.assembly([...])` checks that no
two parts overlap. Even a part a micrometre across counts. The id can be worked out, so a loop can name its parts:

```daponte
fn hub(k: Int) -> PartInstance = asm.place(cad.translate(wheel, x: 60 mm * k), id: "hub_" + text(k));
export const row = asm.assembly([hub(k) for k in 0..3]);
```

`PartInstance` is the type of a placed part, which is what `asm.place` gives. (`cad.translate` and `cad.rotate`
give a `Part`.) A written id is checked for twins before anything runs. A worked-out one is checked when the
program runs, with the same error, `ASSEMBLY_ID_DUPLICATE`. So is an item taken from a list of placed parts:
`asm.assembly([s[0], s[1]])` is fine, and `[s[0], s[0]]` stops when it runs.

When an assembly is exported (STEP, STL, SolidWorks), each part is defined once and placed where each copy stands.
Copies made with `cad.translate` or `cad.rotate` are one part placed several times, so three coils moved apart
come out as one coil used three times, each in its place.

A part is built once, however many copies of it there are. A function that makes a part, called once for each
copy, gives the same part each time it is called with the same values. The copies then share it, and it is meshed
once for the STL. A part read with `cad.import_step`
can be placed like any other. Each part's own STEP file names its products after the part: a part of three bodies
written as `bracket.step` holds `bracket`, `bracket_body1`, `bracket_body2` and `bracket_body3`. Two such files can be
open in SolidWorks at once without their parts' names clashing.

Named features (`name: "mount"`) can be referred to later as `parts.bracket.features.mount`, by a machining step for
example. A reference to a feature that no longer exists is an error. Da Ponte never silently picks a different face.

### A robot (`@mechanics`)

```daponte
export @mechanics module arm {
    import std.mechanics as mech;

    const servo = mech.motor(continuous: 0.8 [N*m], peak: 1.5 [N*m]);
    export const robot = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 80 mm],
                      lower: -90 deg, upper: 90 deg,
                      mass: 60 g, com: [60 mm, 0 mm, 0 mm], motor: servo),
        mech.revolute("elbow", axis: "y", offset: [120 mm, 0 mm, 0 mm],
                      lower: -120 deg, upper: 120 deg,
                      mass: 40 g, com: [50 mm, 0 mm, 0 mm], motor: servo)
    ], tool: [100 mm, 0 mm, 0 mm]);

    /// where the tool is, with both joints at zero
    export const straight_out = mech.fk(robot, [0 deg, 0 deg]);
    /// what each motor must hold there
    export const holding = mech.gravity_torques(robot, [0 deg, 0 deg]);
    /// the joint angles that put the tool on a point
    export const reach_it = mech.ik(robot, point(150 mm, 0 mm, 120 mm, frame: base));
}
```

Domain operations return values with members and a `.report` that states the model's assumptions. Read the members
(`run.max_tilt`, `study.max_stress`) rather than parsing reports.

### Checks (`@test`)

```daponte
@test module checks {
    import std.test as t;

    export const clears = t.at_least(tip_to_wall, 150 mm);
    export const near_target = t.near(tip_to_wall, 190 mm, within: 5 mm);
    export const strong_enough = t.at_most(abs(arm.holding[0]), 0.8 [N*m],
                                           method: "worst_case_linear");
}
```

```text
$ daponte test desk_robot.dp -v
PASS    checks.clears: 191.405 mm is at least 150 mm
PASS    checks.near_target: 191.405 mm is within 190 mm ± 5 mm
PASS    checks.strong_enough: 0.101989 N·m is at most 0.8 N·m
3 tests: 3 passed, 0 failed, 0 unknown
```

Every check is **pass**, **fail** or **unknown**, and unknown is never counted as a pass. A finite-element study
whose mesh has not converged, for example, gives unknown. A check on a toleranced value must name its `method`:
`"worst_case_linear"`, `"rss"` or `"interval"`.

A `Bool` constant in a `@test` module is a test too: `export const ok = gap > 2 mm;` fails when it is false. So is
each element of a list of checks (`all[0]`, `all[1]`) and each check or `Bool` field of a record (`pair.clear`).
`t.expect(cond, "why")` prints its reason only when it fails. `daponte test` names the exported constants that are
not tests and leaves them out (an FEA study kept in a `@test` module, say). A run that finds no test at all, though
`@test` modules declare constants, is an error, so a check can never vanish into "0 tests".

### A controller (`@control`)

A controller runs on a board at a fixed rate. Its state is explicit: each tick takes the state and the input, and
returns the next state and a command. This one moves both of the arm's joints toward their targets, at most
1.5 deg per tick each; `fw.body` below needs its command to be a record with one angle per joint.

```daponte
export @control(rate: 100 Hz, max_input_age: 50 ms) module drive {
    import std.control as control;

    export record Joints { shoulder: Angle; elbow: Angle; }
    export record State { at: Joints; }
    export record Input { target: Joints; age: Time; }
    export record Step { state: State; command: Joints; stale: Bool; }

    const most = 1.5 deg;   // per joint per tick: 150 deg/s at 100 Hz

    /// One joint's next angle: toward the target, at most `most` per tick.
    fn toward(at: Angle, target: Angle) -> Angle {
        var next = target;
        if target - at > most { next = at + most; }
        if at - target > most { next = at - most; }
        return next;
    }

    export const initial = State(at: Joints(shoulder: 0 deg, elbow: 0 deg));
    export fn tick(state: State, input: Input) -> Step {
        const to = input.target;
        const next = Joints(shoulder: toward(state.at.shoulder, to.shoulder),
                            elbow: toward(state.at.elbow, to.elbow));
        return Step(state: State(at: next), command: next, stale: false);
    }
    /// When input stops arriving: hold still.
    export fn on_stale(state: State) -> Step =
        Step(state: state, command: state.at, stale: true);
    export const artifact = control.controller();
    /// A trial on the host: the same steps the board would take.
    const goal = Joints(shoulder: 10 deg, elbow: -5 deg);
    export const trial = control.run(inputs: [Input(target: goal, age: 1 ms),
                                              Input(target: goal, age: 1 ms)]);
}
```

- **Real-time rules.** Code reachable from `tick` must have a bounded running time: loops need constant bounds, and
  recursion and host-only operations (CAD, files, text) are rejected.
- **Stale input.** You must say what happens when input goes stale (`on_stale`). There is no silent default.
- **Faults on the board.** Where the host stops with an error, the board calls `daponte::fault` (define
  `DAPONTE_FAULT_HANDLER` to stop the motors) and carries on with 0: an Int overflow, a division by zero, an index out of
  range, and a function of a number outside its domain (`sqrt` or `ln` of a negative, `asin(2)`, `tan(90 deg)`, a
  power or `exp` that is not finite). `sin` and `cos` come from the board's own maths library, so for angles of
  millions of turns they can differ from the host's in the last few digits.
- **Compiling.** `daponte compile` turns the controller into C++. A number computed on the host, such as a gain from
  `bal.lqr(...)`, can be used in the tick through a constant, and is compiled in as its value. The C++ is written by
  the compiler written in Da Ponte.
- **Other targets.** `daponte compile --target java` writes Java (for an FTC robot's code) and `--target js` writes one
  JavaScript module, for a web page or a simulator. In JavaScript, numbers are plain SI values, an `Int` stays exact
  (a 64-bit `BigInt`, checked for overflow), and each controller is a class with a `state` and a `step(input)`. A
  number that goes wrong (an overflow, `sqrt` of a negative) is recorded in `DaPonte.lastFault` and the value becomes
  0, as on a board; it never throws. `--check` runs the output (g++, javac or Node) and compares every value with
  Da Ponte's.
- **Names that are keywords there.** A name that C++, Java or JavaScript keeps for itself gets an underscore after it
  in the code written: a function `double` is `double_`, and a field `new` is `new_`. It is the same in every
  target, and in the firmware that calls the controller.

### Wiring and firmware (`@device`)

A `@device` module binds each joint to a motor and generates the firmware. Here, a two-joint arm on an Arduino Uno
with stepper motors:

```daponte
export @device module board {
    import std.driver as drv;
    import std.device as device;
    import std.firmware as fw;

    export const nema17 = drv.stepper(name: "NEMA 17", steps_per_rev: 200,
        microsteps: 16, range: [-450 deg, 450 deg], rate: 100 Hz);
    const faults = device.fault_policy(disconnected: "stop", stale: "hold",
                                       rejected: "hold", driver_error: "stop");
    export const system = device.system(robot: arm.robot, faults: faults, bindings: [
        device.bind(joint: "shoulder", actuator: nema17, channel: 0, ratio: 3,
                    zero: 0 deg),
        device.bind(joint: "elbow", actuator: nema17, channel: 1, ratio: 3,
                    zero: 0 deg)]);
    export const uno = fw.body(name: "arm", board: "uno", controller: drive.artifact,
        system: system, outputs: [fw.stepper_out(channel: 0, step: 2, dir: 3),
                                  fw.stepper_out(channel: 1, step: 5, dir: 6)]);
}
```

- **Ratios.** A gearbox built into the actuator goes on the driver (`drv.stepper(..., ratio: 5)`), and the
  transmission between the actuator and the joint on its binding (`device.bind(..., ratio: 3)`). Both may be given:
  they multiply (15:1 here). The binding's ratio is the one `device.system` uses to check the joint's limits against
  the actuator's range, so with a 3:1 belt a joint's 120 deg needs 360 deg of the motor's 450.
- **Device checks.** `device.system` checks that every joint is bound once, that no channel is used twice, and that
  each joint's limits fit inside its motor's range.
- **Board checks.** `fw.body` checks the board's pins.
- **Build output.** `daponte build` writes a PlatformIO project for the board and a Python client for the computer
  that sends it commands.

### Machining (`@fabricate`)

A `@fabricate(process: cnc)` module turns parts into G-code and a setup sheet. On a mill (`std.cnc`), each step
names a feature of the part:

```daponte
export @fabricate(process: cnc) module mill {
    import std.cnc as cnc;

    const router = cnc.machine(name: "router", travel: [300 mm, 300 mm, 60 mm],
                               max_spindle: 24000 rpm, max_feed: 3000 [mm/min]);
    const em6 = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2);
    export const job = cnc.job(part: parts.plate, stock: cnc.stock_for(parts.plate, margin: 5 mm,
        material: "6061"), machine: router, steps: [cnc.face(em6),
        cnc.pocket(parts.plate.features.tray, em6, finish: 0.2 mm), cnc.flip(), cnc.face(em6)]);
}
```

On a lathe (`std.lathe`), a step names an operation, and the passes are worked out from the part's turned profile.
The part is anything round about its Z axis, usually a `cad.revolve`:

```daponte
export @fabricate(process: cnc) module make {
    import std.lathe as lathe;

    const lathe_2axis = lathe.machine(name: "2-axis lathe", max_spindle: 4000 rpm,
                                      max_feed: 5000 [mm/min], power: 7.5 kW);
    const rougher = lathe.turning_tool(number: 1, insert: "C", nose_radius: 0.8 mm);
    const finisher = lathe.turning_tool(number: 2, insert: "V", nose_radius: 0.4 mm);
    export const job = lathe.job(part: parts.spindle,
        stock: lathe.bar(diameter: 32 mm, length: 100 mm, material: "1018"), machine: lathe_2axis,
        steps: [lathe.face(tool: rougher), lathe.drill(tool: lathe.drill_bit(number: 5, diameter: 8 mm)),
                lathe.bore(tool: lathe.boring_bar(number: 6, min_bore: 7 mm)),
                lathe.rough(tool: rougher), lathe.finish(tool: finisher),
                lathe.groove(tool: lathe.grooving_tool(number: 3, width: 2 mm)),
                lathe.thread(tool: lathe.threading_tool(number: 4), diameter: 20 mm, pitch: 1.5 mm,
                             length: 23 mm, start: 1 mm),
                lathe.part_off(tool: lathe.parting_tool(number: 7, width: 3 mm))]);
}
```

- **Coordinates.** Z0 is the faced end, Z is negative toward the chuck, and X is a diameter. Turning and boring
  paths follow the insert's nose, so set each tool's tip at its imaginary point, with no nose radius compensation.
  `lathe.profile(part)` gives the part as the lathe sees it: its outside and bore as `[Z, X]` points, its length
  and the volume its section makes. A part that is not round (a flat, a keyway or a cross hole) is an error:
  turn the round body and mill the rest.
- **Inserts.** The insert's shape (`"C"` 80°, `"T"` 60°, `"D"` 55°, `"V"` 35°) limits how steeply it can move
  toward the chuck while cutting in (2°, 24°, 29° and 49°) and how deep it may cut (4, 3, 3 and 2 mm). Each step
  cuts only where its tool reaches. A sharper finisher after a blunter rougher takes the rest, and the setup
  sheet says how deep that cut is. What no turning tool reaches (an undercut, or a groove narrower than the tool)
  is left for `lathe.groove`, which plunges a blade into it.
- **Cutting data.** The speed and feed come from the bar's material and the tool, unless a step gives `speed:`,
  `feed:` or `depth:`. Constant surface speed is clamped to the machine's top spindle speed. The setup sheet lists
  every default used, the peak cutting power (an error above 80% of the machine's), and the finish each finishing
  pass leaves (Ra ≈ f²/32r).
- **Threads.** `lathe.thread` cuts an ISO 60° thread with flank infeed, each pass removing an equal area, then a
  spring pass. It checks the thread fits on the part, and that the part has a relief or room past the thread's end.
- **Dialects.** `lathe.machine(..., dialect: "fanuc")` (the default, which Haas also reads) or `"linuxcnc"`.
- **Checks.** Each job checks that the bar is big and long enough to grip and part off, that no tool number is
  used twice, and that a drill and a boring bar fit the bore. What a step cannot reach is named on the setup
  sheet with where it is and what to add.

For curved surfaces on a 3-axis mill, tilted or flanked on a 5-axis one, or round a bar on a rotary axis (`std.mill3d`), the steps name strategies and every path is worked out from
the part's own surface:

```daponte
export @fabricate(process: cnc) module make {
    import std.mill3d as mill3d;

    const vmc = mill3d.machine(name: "VMC", travel: [500 mm, 400 mm, 300 mm], max_spindle: 12000 rpm,
                               max_feed: 8000 [mm/min], power: 7.5 kW);
    const ball = mill3d.ball_mill(number: 2, diameter: 6 mm);
    export const job = mill3d.job(part: parts.half,
        stock: mill3d.block(size: [72 mm, 52 mm, 21 mm], material: "7075-t6"), machine: vmc,
        steps: [mill3d.rough(tool: mill3d.flat_mill(number: 1, diameter: 10 mm)),
                mill3d.finish(tool: ball, scallop: 0.02 mm),
                mill3d.walls(tool: ball, scallop: 0.02 mm)]);
}
```

- **Setup.** The part sits in the middle of the block, `top:` (1 mm unless given) below its top face, on the rest
  of the block, which the vise holds. X0 Y0 is the block's centre and Z0 its top face. Paths are for the tool's
  tip on its axis.
- **Roughing** (`mill3d.rough`, a flat or bull-nose end mill) works down in levels at most `stepdown` apart (half the diameter
  unless given), along lines `stepover` apart (40%), leaving `allowance` (0.3 mm, to within the path's 0.01 mm tolerance). A line enters from beside the
  block where it can and ramps in at 3° where it cannot. At each level a waterline pass runs round the walls,
  where the lines cannot reach (found on lines at most 0.5 mm apart, so a pocket that fits the tool and the
  allowance by less than that is left for the next tool). Rest levels `fine` apart (a quarter of the stepdown, at most 1 mm) then cut only
  the steps the levels leave on gentle slopes, so the finish never meets more than about a millimetre. Roughing
  goes no deeper than the tool's `reach` (less 0.5 mm) below the stock's top, so its wider holder never meets
  stock; the setup sheet says how much is left below that for a longer tool or another direction. (A tilted step
  reaches past it: there only the holder's clearance from the part is kept.) A waterline
  loop shorter than the tool's diameter has no room for a ramp, and the tool goes straight down into it.
- **Bull-nose end mills.** `mill3d.bull_mill(number: 1, diameter: 10 mm, corner: 1 mm)` is a flat end mill
  whose corner is rounded to `corner` (more than 0, less than the radius; a corner as big as the radius is a
  ball-nose, and is refused with that hint). It roughs like a flat end mill, and every path is found for its true
  shape, so on a slope its round corner goes lower than a sharp one's rim could, and lasts longer in steel. The
  stock it leaves at the foot of each step is rounded to the corner plus the allowance. `cad.drop(..., corner:)`
  is the same shape for any path of your own.
- **Finishing** (`mill3d.finish`, a ball-nose) runs parallel passes spaced for the `scallop` asked for, along x, y
  or `"both"`. Where a wall faces across the passes the ridges stand higher, and those stretches are finished
  again across them (`steep: true`, the default). Each pass follows the part within `tolerance` (0.005 mm).
- **Walls** (`mill3d.walls`) finish everything at least `slope` steep (60°) level by level, with the levels spaced
  for the scallop and one just over each floor, so the tool reaches into the corner at a wall's foot. Parallel
  passes leave slivers on a wall that curves round (a pocket's, a boss's); waterline passes follow it.
- **Tilted steps ("3+2").** On a 5-axis mill with a trunnion table, `mill3d.trunnion(name:, travel:, tilt:
  [-35 deg, 120 deg], max_spindle:, max_feed:)`, any step can come from a tilted direction:
  `mill3d.tilted(mill3d.walls(tool: ball), tilt: 90 deg, turn: 90 deg)`. The tool leans `tilt` from vertical (at
  most 90°) toward the side `turn` names: 0° the front (-y), 90° the right (+x), 180° the back, 270° the left.
  The step works as it does from the top, on the part as seen from there, so it reaches a side or the underside of
  an overhang. The program enters a tilted work plane for it (`G68.2 X Y Z I J K0`, Fanuc's Euler form, then
  `G53.1`) with the tool up, and leaves it the same way (`G69`, then `A0 C0`): the control works out A and C and
  where the tip goes, so the program does not depend on where the trunnion's axes cross. The block is held from
  below on a fixture no wider than it; tilted steps keep clear of anything up to 1 mm wider than the block for
  100 mm under it. A tilted roughing step clears the block as its plane sees it, so where earlier steps already
  took the stock it cuts air. A tilted step on a 3-axis machine, or tilted further than the table goes, is refused
  (`MACHINING_SETUP_INVALID`).
- **A rotary (4th) axis.** `mill3d.rotary(name:, travel:, max_spindle:, max_feed:, chuck: 80 mm, max_turn: 20 rpm)`
  is a mill with an A axis along x, and `mill3d.bar(diameter: 30 mm, length: 70 mm, material:, grip: 15 mm)` the
  round bar it holds in its chuck. Model the part round its own x axis (the bar's axis); it sits `top` from the
  bar's free end. `mill3d.indexed(mill3d.rough(tool: rougher), a: 60 deg)` turns the bar to A60 and mills it from
  the top there, so six indexes mill a hexagon. `mill3d.wrap(tool: ball, scallop: 0.01 mm)` finishes all the way
  round: the ball runs along the bar, and the bar turns a little between passes, which lie at most the scallop's
  stepover apart on its surface. The bar turns only between passes, beyond the part. Where the part meets the
  wider bar, the ball leaves its own radius in the corner. Program origin: X0 the middle
  of the milled length, Y0 on the bar's axis, Z0 on its top. A+ turns the part clockwise seen from its free end. The
  bar between the part and the chuck is never cut, and must be long enough for the tools and their holders to clear
  the chuck. A bar on a mill without a rotary axis, an index on a block, or a part wider than the bar is refused
  (`MACHINING_SETUP_INVALID`).
- **Flank milling (simultaneous 5-axis).** `mill3d.swarf(tool: side, low: 0 mm, high: 25 mm, passes: 1,
  stepover: 0.5 mm, tolerance: 0.02 mm)` finishes ruled walls (walls made of straight lines: a cone, an extrusion,
  `cad.loft([...], ruled: true)`) with the side of a flat end mill, the five axes moving together. For each wall that
  crosses both heights it finds the wall's straight lines and leans the tool along each. Where the wall twists, no
  line's offset fits exactly: the tool cuts in round its own line and leaves some along it, so it is pushed out
  until the two are even, cutting in at most half the tolerance. What it cuts and leaves is measured against the
  part's surface, not against the lines found. Passes go `stepover` apart, outermost first, in climb. The program
  turns on tool centre point control (`G43.5 H`, Fanuc's TCP type 2: X Y Z is the tool tip in work coordinates,
  I J K the tool's axis toward the spindle), so it does not depend on where the trunnion's axes cross, and turns
  it off after (`G49`, then `A0 C0`). The rim of the tool's end stays above `low`, so where a wall leans, a thin
  strip at its foot is left for the floor's finish; the setup sheet says how high. Refused: a wall not made of
  straight lines, or one that twists more than the tool's side can follow within the tolerance, or a tool or holder
  that would hit the part (`MACHINING_GOUGE`); a ball-nose, or a wall longer than the tool reaches
  (`MACHINING_TOOL_INVALID`); a 3-axis machine, or a wall leaning further than the table tilts
  (`MACHINING_SETUP_INVALID`).
- **Point milling (simultaneous 5-axis).** `mill3d.point(tool: ball, low: 0 mm, high: 16 mm, tilt: 15 deg, lead:
  10 deg, scallop: 0.01 mm, slope: 45 deg, passes: 1, stepover: 0.3 mm, tolerance: 0.01 mm)` finishes curved walls
  with a ball-nose, level by level, the five axes moving together. At each point the ball sits where it touches
  the surface and comes no nearer anywhere (in a hollow tighter than the ball, it rests on both sides). The tool
  leans `tilt` from vertical out along the wall's normal (seen from above) and `lead` back from the way it
  travels, so the ball cuts on its side, not at its tip, where it barely moves. Leaning reaches what a tool
  standing upright cannot: under an overhang, a waist, a blade leaning over its neighbour. Where the ball would
  touch the wall above its middle, its shank cut into the part, or its holder come within 0.5 mm, the step leans
  that level's tool further, 5° at a time, up to what the table tilts, and the setup sheet says where. Levels are
  spaced for `scallop` on walls at least `slope` steep; flatter stretches get a larger scallop, and the sheet says
  so. `passes`, `stepover` apart and outermost first, take down stock that earlier steps left thicker than one
  pass should cut (3-axis roughing leaves the whole overhang). It cuts in climb from the top level down, and goes
  from one level to the next without leaving the wall where the way is clear. The ball goes straight from each
  point to the next; where it would come nearer the part than its radius on the way (round a sharp edge, where the
  ball must roll), more points go between. Tool centre point control, on and off, works as in flank milling.
  Refused: a wall no lean up to the table's limit clears, or a ball that would cut in beyond the tolerance
  (`MACHINING_GOUGE`); a flat end mill (`MACHINING_TOOL_INVALID`); a 3-axis machine, or a tilt beyond the table's
  (`MACHINING_SETUP_INVALID`).
- **Blade milling (simultaneous 5-axis).** `mill3d.blades(tool: ball, inner: 11.5 mm, outer: 22 mm, floor: 0 mm,
  tilt: 15 deg, lead: 10 deg, scallop: 0.01 mm, slope: 45 deg, passes: 1, stepover: 0.3 mm, tolerance: 0.01 mm)`
  finishes the blades of a blisk or an impeller, and the floor between them, standing round the part's vertical
  axis (X0 Y0 in the part's own coordinates). Where `mill3d.point` slices the part into levels, this slices it
  into cylinders round the axis, from `inner` out to `outer`; each cylinder's ring runs over the blades and along
  the floor between them, so blades, roots and floor are finished together. The tool stands on the hub's normal:
  straight out from a cylindrical hub (an axial blisk), straight up from a disc (blades on a disc's face), between
  the two on a curved hub, found on each ring from where it crosses the hub. It leans `tilt` from that toward the
  surface's own normal and `lead` back from the way it travels; on the floor, which asks for no lean, it leans
  away from the nearest blades along the ring, fading out over half the tool's reach. Each point leans only as far
  as it must: where the shank or holder would strike a blade (under one that leans over the passage, by a blade's
  tip), it leans further, 5° at a time, turned 30° at a time round the hub's normal where leaning the surface's
  way does not clear, to 85° from the hub's normal or the table's limit; the leans are ramped along the ring by at
  most 10° a millimetre, so the rotary axes turn smoothly. Rings that reach below `floor` (a height in the part's
  coordinates) are not cut. Spacing, passes, the checks and the refusals are `mill3d.point`'s; radii the wrong way
  round are refused too (`MACHINING_SETUP_INVALID`).
- **Impeller milling (flow lines, simultaneous 5-axis).** `mill3d.impeller(tool: ball, hub: [[8 mm, 16 mm], ...,
  [22 mm, 2 mm]], shroud: [[16 mm, 16 mm], ..., [22 mm, 10 mm]], low: 0.0, high: 1.0, floor: 0 mm, ...)` finishes
  an impeller's blades along its passages. `hub` and `shroud` are the passage's inner and outer walls in the plane
  through the part's vertical axis: [r, z] points (radius and height, part coordinates) from the inlet to the
  outlet. The slices are surfaces of revolution between them: the hub's and the shroud's points at the same
  fraction of their lengths are joined by straight lines (quasi-orthogonals), and each slice runs the same fraction
  along every one, from `low` to `high` (0 the hub, 1 the shroud). On a centrifugal impeller, whose passages turn
  from along the axis to out along the radius, each ring then follows a blade from leading edge to trailing edge at
  one span, round the turn, where mill3d.blades' cylinders would cross the passage. The tool stands on the slice's
  normal (out from the hub); leaning, spacing (for the scallop where hub and shroud lie furthest apart), passes,
  the checks and the refusals are mill3d.blades'. The hub between the blades lies in no slice: finish it with
  mill3d.blades or mill3d.finish. Curves of fewer than two points, a span outside 0 to 1, or a radius below 0 are
  refused (`MACHINING_SETUP_INVALID`).
- **Wheels whose blades repeat (`copies:`).** `mill3d.blades(..., copies: 15)` and `mill3d.impeller(..., copies: 12)`
  plan one sector of 360° / copies and turn the paths round for the others, as CAM does for a pattern of passages:
  a slice beside the blades is planned in the sector holding its middle, and a ring all the way round the axis is
  cut to one sector's arc, each copy following on from where the last ended. The part is checked first: each
  corner of its mesh, turned a sector, must lie within half the tolerance of its surface, and each sector must hold
  the same slices; a wheel that does not repeat, or a wrong count, is refused (`MACHINING_SETUP_INVALID`). The
  checks on the planned sector (gouge, shank, holder, scallop) hold for every copy, since the part is the same in
  each.
- **How the paths are found.** `cad.drop(part, from:, to:, radius:, ball:, tolerance:)` lowers a ball-nose (or flat,
  or with `corner:` a bull-nose) end mill onto the part's surface along each line from `from[i]` to `to[i]` and gives the tool tip's points
  `[x, y, z]`. With `spin: [angles]`, one per line, the part is first turned that far about the x axis
  (anticlockwise seen from +x), as a rotary axis turns it. The tool stops at its first touch with a triangle, an edge or a corner. The part is meshed to a
  quarter of the tolerance, and the points are refined until a straight move between them stays within it.
  `cad.bounds(part)` gives the part's exact box, `[[x, y, z] lowest, [x, y, z] highest]`.
- **Checks.** The part must fit the block, the block must be thick enough, the machine's travel big enough and its
  power (80% of it) enough for the deepest cut. Each tool's holder must clear the part where the tool goes down.
  The setup sheet lists every step's passes, the cutting data used, the worst ridge left and what to add for it.

`cnc.program(gcode:, sheet:, minutes:, steps:)` packages G-code and a setup sheet you have worked out yourself, in
Da Ponte, so `daponte build` writes them like any job. std.lathe and std.mill3d are written this way, in Da Ponte
(`src/daponte/stdlib/lathe.dp` and `src/daponte/stdlib/mill3d.dp`).

### Metal printing (`std.lpbf`)

std.lpbf plans metal parts for laser powder-bed fusion. It is written in Da Ponte (`src/daponte/stdlib/lpbf.dp`),
in an `@fabricate(process: print3d)` module:

```daponte
import std.lpbf as lpbf;
const m = lpbf.machine(name: "250 mm machine", plate: [250 mm, 250 mm], height: 325 mm);
export const plan = lpbf.plan(parts.wheel, machine: m, alloy: "inconel-718");
export const ok = lpbf.check(plan);      // trapped powder, thin walls, one body
export const job = lpbf.job(plan);       // daponte build: the part on the plate (3MF) and a build sheet
```

- **Orientation.** Sixteen ways of standing the part are tried (as modelled, on each side, upside down, and at
  45°). The one kept fits the machine and needs the least support; among those within a tenth of the least, the
  shortest wins. `turn: some([90 deg, 0 deg])` stands it as given, turned about X and then Y. A part that fits
  no way round is `PRINT_TOO_LARGE`.
- **What it finds.** All of this comes from the part's surface as triangles (`cad.triangles(part, tolerance:)`,
  0.05 mm):
  - **support:** faces that lean less than the alloy's limit from horizontal (45°) and face down, with an
    estimate of the lattice support under them;
  - **islands:** points lower than everything next to them, where printing would start in mid-air;
  - **trapped powder:** closed hollows inside the part, with their volume;
  - **thin walls:** measured by a ray from each triangle into the part to the face opposite (a face turned
    within 60° of opposite, so a hole's side is not taken for the wall's other face), against the alloy's least
    wall (0.3 to 0.5 mm).
- **Time and mass.** The part and its support are fused at the alloy's rate, scaled by the layer and the
  machine's lasers, and every layer adds its recoat.
- **Alloys.** `"316l"`, `"inconel-718"`, `"inconel-625"`, `"hastelloy-x"`, `"ti-6al-4v"`, `"alsi10mg"` and
  `"cucrzr"`, with typical figures for each. `layer:`, `overhang:` and `least_wall:` override them for your
  machine's parameter set.
- `p3.build(part:, sheet:, hours:)` packages a build planned in Da Ponte, the way `cnc.program` packages G-code:
  `daponte build` writes the part as a 3MF and the sheet beside it.

### Lattices (`std.lattice`)

std.lattice fills a box with a repeating cell and gives a closed triangle mesh, ready to write as an STL for a
printer's software. It is written in Da Ponte (`src/daponte/stdlib/lattice.dp`):

```daponte
import std.lattice as lattice;
const sample = lattice.sheet("gyroid", x: 15 mm, y: 15 mm, z: 15 mm, cell: 5 mm, wall: 0.4 mm);
export const ok = lattice.check(sample);
// in a program: io.write_bytes("gyroid.stl", lattice.stl(sample));
```

- **Sheets.** `lattice.sheet(kind, x:, y:, z:, cell:, wall:)` is a `"gyroid"`, `"diamond"` or `"primitive"`
  surface, thickened by half the wall on each side. Each sheet splits the cell into two networks of channels that
  never meet, which is what a heat exchanger wants.
- **A heat-exchanger core.** `lattice.core(core)` meshes exactly the sheet a `heat.gyroid` core was rated on. A
  whole core is far too many triangles, so give `x:`, `y:` and `z:` for a test coupon of its cells.
- **Struts.** `lattice.struts(kind, x:, y:, z:, cell:, diameter:)` is `"cubic"`, `"bcc"` (corners to the cell's
  centre), `"bccz"` (bcc plus vertical struts) or `"octet"` (each node joined to its twelve nearest).
- **The mesh.** It is closed, every triangle faces outwards, and the box's faces come out flat and exactly on the
  box. A wall thinner than the grid is still found. `steps:` (16 by default) sets the grid points per cell; at 16
  a gyroid sheet's volume is within about 2 %, and 1 % at 24. `count`, `volume`, `area` and `solid` (the share of
  the box) are measured from the mesh.
- **Too large.** More than `most:` grid cubes (4 million by default) is `LATTICE_TOO_LARGE`.
- **Checks.** `lattice.check(l, least: 0.15 mm, overhang: 45 deg)` fails a wall or strut thinner than `least` or
  a mesh that does not close. Gyroid cells of 2 to 8 mm pass: they have been printed without supports and
  emptied of powder (316L, selective laser melting). Other cells, and struts flatter than `overhang`, are unknown:
  print a coupon.
- `lattice.stl(l)` is a binary STL's bytes (millimetres), for `io.write_bytes`.

### Heat exchangers and gas turbines (`std.heat`)

std.heat rates and sizes recuperators and works out recuperated gas turbines. It is written in Da Ponte
(`src/daponte/stdlib/heat.dp`) and imported in any module:

```daponte
import std.heat as heat;
const core = heat.checkerboard(length: 220 mm, width: 260 mm, height: 260 mm,
                               channel: 1.6 mm, wall: 0.25 mm, material: "inconel-625");
const cold = heat.stream(gas: heat.air(), flow: 0.31 [kg/s], temperature: 450 K, pressure: 3.65 bar);
const hot = heat.stream(gas: heat.products(fuel_air: 0.012), flow: 0.314 [kg/s],
                        temperature: 880 K, pressure: 1.04 bar);
export const rated = heat.recuperator(core: core, cold: cold, hot: hot);   // effectiveness 0.72
export const ok = heat.recuperator_check(rated, effectiveness: 0.7);
export const engine = heat.microturbine(flow: 0.31 [kg/s], pressure_ratio: 3.6,
                                        turbine_inlet: 1120 K, recuperator: some(core));
```

- **Gases.** `heat.air()` and `heat.products(fuel_air: 0.012, fuel: "kerosene")` (or `"natural gas"`,
  `"propane"`): cp, enthalpy and entropy from GRI-Mech 3.0's NASA polynomials, frozen composition. Viscosity and
  conductivity are air's (Incropera, Table A.4, 250 to 1500 K). `heat.properties(gas, temperature, pressure)` gives
  them, with the density and Prandtl number.
- **Effectiveness.** `heat.effectiveness(ntu, ratio, flow:)` and its inverse `heat.ntu(effectiveness, ratio,
  flow:)`, for `"counter"`, `"parallel"`, `"cross"` (both streams unmixed), `"cross, cmax mixed"`,
  `"cross, cmin mixed"` and `"shell"` (one shell pass, an even number of tube passes). An effectiveness the
  arrangement cannot give at any size is an error that says the most it can give.
- **Channels.** `heat.channel(gas:, flow:, area:, temperature:, pressure:, size:, length:, shape:)` gives the
  Reynolds and Prandtl numbers, the mean Nusselt number and film coefficient, and the Darcy friction factor, for a
  `"circle"`, `"square"`, `"triangle"` or `"plates"` passage. Laminar flow uses Shah and London's fully developed
  values with Hausen's entrance term. Turbulent flow (Re above 4000) uses Gnielinski with Petukhov's friction, and
  between 2300 and 4000 the two are blended.
- **Recuperators.** `heat.checkerboard(...)` is a core of square channels with hot and cold alternating, as 3D
  printing makes them, in counterflow. Its alloy is `"316l"`, `"inconel-625"` (the default), `"inconel-718"`,
  `"hastelloy-x"`, `"ti-6al-4v"`, `"alsi10mg"` or `"copper"`, and walls under 0.15 mm are refused because they don't
  print gas tight.
  - `heat.recuperator(core:, cold:, hot:)` rates it between two `heat.stream(gas:, flow:, temperature:, pressure:)`.
    It gives the effectiveness, NTU, duty, both outlet temperatures and pressure drops, each side's convection, the
    hottest wall temperature and the stress in a wall between the two pressures.
  - The heat that runs along the core's walls is counted (Kroeger), so a short, conductive core is not credited
    with more than it gives.
  - Pressure drop is the core's friction and the flow's acceleration. The headers that feed the core add their
    own.
  - A flow too fast for the core (over a quarter of its pressure lost, or Mach 0.3) is an error.
  - `heat.sized(cold:, hot:, effectiveness:, width:, height:, channel:, wall:)` finds the shortest core that
    reaches an effectiveness.
  - `heat.recuperator_check(r, effectiveness:, pressure_loss: 0.05, safety: 2)` passes when the core reaches the
    effectiveness, keeps each side's loss under the fraction given, runs below its alloy's temperature limit, and
    keeps its wall stress under the alloy's yield over the safety factor.
- **Gyroid cores.** `heat.gyroid(length:, width:, height:, cell:, wall:, material:)` is a core made of a gyroid
  sheet: hot gas on one side, cold on the other, in cubic cells of side `cell`. Rate and check it with the same
  `heat.recuperator` and `heat.recuperator_check`.
  - Its geometry comes from the gyroid's equation: 3.0919 cell² of sheet per cell, and the solid share and
    hydraulic diameter for the wall given. `wall` is the sheet's mean thickness; at its thinnest it is 0.881 of
    that, and that is what has to clear 0.15 mm.
  - Its friction and Nusselt number come from Da Ponte's own simulations of flow through one periodic cell
    (OpenFOAM), steady to Re about 70 and averaged over time above that, up to Re about 500. A finer mesh moved
    friction by 0.1% and Nu by 3.5%, so Nu is good to about 5%. Faster flow than the data covers is an error, not a
    guess.
  - Walls from 2.1% to 10.5% of the cell are covered (0.06 to 0.31 mm in 3 mm cells).
  - `heat.gyroid_check(core)` passes cells of 2 to 8 mm, which have been printed without supports and emptied of
    powder (316L, selective laser melting); other cell sizes are unknown.
- **Microturbines.** `heat.microturbine(flow:, pressure_ratio:, turbine_inlet:, recuperator: some(core))` works out
  a single-shaft engine: compressor, the recuperator's cold side, burner, turbine, the recuperator's hot side. Each
  state uses the real-gas properties, the fuel comes from the burner's energy balance, and the recuperator is rated
  at the cycle's own temperatures and pressures until the two agree. It gives the electric power, the efficiency on
  the fuel's lower heating value, and the efficiency the same engine would have without its recuperator. Component
  efficiencies, losses, the fuel and the ambient state can be given; the defaults are typical of a small engine.
- **Flames.** `heat.burnt(inlet:, fuel_air:, pressure:, fuel:)` burns air at the inlet temperature with the fuel
  entering at 25 °C, to chemical equilibrium with no heat lost. It gives the adiabatic flame temperature and the
  mole fractions of O2, H2O, CO2, N2, Ar, CO, H2, OH, H, O and NO, found by Gordon and McBride's method (NASA
  RP-1311) with GRI-Mech 3.0's data. Dissociation is included, so near stoichiometric the flame is some 150 to
  200 K cooler than complete burning gives, and it lands within a few kelvin of Cantera's equilibrium.
  `heat.flame(...)` gives the temperature alone. `heat.fuel_air(inlet:, outlet:, fuel:)` is the fuel a burner needs
  to heat air from one temperature to another, and `heat.stoichiometric(fuel:)` the ratio that burns all the
  oxygen.

### Heat networks and motor temperatures (`std.thermal`)

std.thermal solves steady heat networks: named nodes joined by conductances, heat put in at nodes, and some nodes
held at a temperature. It is written in Da Ponte (`src/daponte/stdlib/thermal.dp`) and imported in any module. A
motor section, from the rotor out to the air:

```daponte
import std.thermal as th;
const len = 60 mm;
const links = th.layer("rotor", inside: "shaft", outside: "rotor face", k: 30 [W/m/K],
                       inner: 10 mm, outer: 24 mm, length: len)
    + [th.link("rotor face", "bore", th.shell(0.07 [W/m/K], 24 mm, 25 mm, len))]       // the air gap
    + th.layer("winding", inside: "bore", outside: "slot", k: 1.2 [W/m/K], inner: 25 mm, outer: 32 mm, length: len)
    + th.layer("stator", inside: "slot", outside: "yoke", k: 28 [W/m/K], inner: 32 mm, outer: 45 mm, length: len)
    + [th.link("yoke", "seat", th.contact(3000 [W/m^2/K], 2 * pi * 45 mm * len))]     // the press fit
    + th.layer("housing", inside: "seat", outside: "skin", k: 160 [W/m/K], inner: 45.5 mm, outer: 50 mm, length: len)
    + [th.link("skin", "air", th.contact(25 [W/m^2/K], 2 * pi * 50 mm * len))];
const heats = [th.heat("winding", 30 W, coefficient: 0.00393 [1/K]), th.heat("stator", 10 W), th.heat("rotor", 3 W)];
export const net = th.solve(links, heats, [th.fixed("air", 25 degC)]);
export const winding = th.temperature(net, "winding");        // the winding's mean temperature
export const rated = th.rating(links, heats, [th.fixed("air", 25 degC)], node: "winding",
                               limit: 120 degC, scaled: "winding");
```

- **Links.** `th.link(a, b, conductance)` joins two nodes. The conductances come from `th.slab(k, area,
  thickness)`, `th.shell(k, inner, outer, length)` (2 pi k L / ln(outer / inner)) and `th.contact(h, area)`.
  `th.free_cylinder`, `th.free_plate` and `th.radiation` work their conductance out from the temperatures at
  their ends.
- **Parts that make heat.** `th.layer(node, inside:, outside:, k:, inner:, outer:, length:)` is a cylindrical part
  with its heat spread through it, such as a winding, a yoke or a rotor. `th.flat_layer(node, inside:, outside:, k:,
  area:, thickness:)` is the same for a flat one. Each gives three links. The part's node is its mean temperature,
  and `inside` and `outside` are its two faces. A face with nothing else linked to it lets no heat through.
  Don't put a part's heat at a node behind the part's whole `th.shell`. All the heat then starts at the far face,
  and the winding above, making 30 W, comes out 16.4 K above the slot instead of 4.8 K.
- **Pressed joints.** `th.joint(a, b, pressure:, gas:)` gives a joint's conductance per area from its two faces,
  so a press fit needs no guessed h:

  ```daponte
  const yoke = th.surface(th.metal("steel"), roughness: 1.6 um);
  const shell = th.surface(th.metal("aluminium"), roughness: 0.8 um);
  const fit = th.joint(yoke, shell, pressure: 5 MPa);      // gas: "air" by default
  const seat = th.link("yoke", "seat", th.contact(fit.h, 2 * pi * 45 mm * 60 mm));
  ```

  It adds the touching spots (Cooper, Mikic and Yovanovich's plastic model, with the softer side's
  microhardness from Song and Yovanovich) and the gas between them (Yovanovich's gap model). `fit.solid`,
  `fit.gap` and `fit.relative` (P/Hc) show the parts. `th.metal` knows `"stainless"`, `"nickel"`, `"steel"`,
  `"titanium"`, `"aluminium"` and `"copper"`. `th.brinell(name, k:, hardness:)` makes a metal from its Brinell
  hardness, and `th.Metal(name:, k:, c1:, c2:)` from a measured Vickers fit. A face's `slope:` is estimated
  from its roughness when not given, and that estimate can be well off (80% high on lapped and bead-blasted
  steel), so give it when it was measured. The gas is `"air"`, `"nitrogen"`, `"helium"`, `"argon"` or
  `"vacuum"`, with `gas_pressure:` and `temperature:`. The model takes the faces as flat, so don't trust an h
  above about 1e5 W/m^2/K: a soft joint pressed that hard is limited by its flatness.
- **Heats.** `th.heat(node, power, coefficient:, reference:)` can grow with its node's temperature (copper:
  0.00393 per K from 20 °C). If it grows faster than the network can carry it away, `net.ok` is false and
  `net.problems` says there is no steady state.
- **Results.** `net.temperatures` (in the order of `net.nodes`), `net.flows` (the heat through each link),
  `net.hottest` and `net.peak`. `th.rating(...)` finds the factor on one node's heats that brings a node to its
  limit, as a motor's continuous rating.

### Motors from a cross-section (`std.motor`)

std.motor analyses a motor's cross-section by 2D magnetic FEA (it needs Gmsh). From the analysis it gives the
torque constant, the inductances, the stator's iron loss and the magnets' eddy loss:

```daponte
import std.motor as mot;
export const sec = mot.section(pole_pairs: 14, slots: 24, outer: 46 mm, bore: 36 mm, slot_depth: 7.5 mm,
                               slot_width: 6 mm, airgap: 0.5 mm, magnet: 2.5 mm, remanence: 1.25 T, turns: 11,
                               length: 15 mm);
export const fea = mot.analyze(sec, current: 15 A, positions: 12);
export const p_fe = mot.iron_loss(fea, speed: 3000 rpm, build_factor: 1.5);
export const p_mag = mot.magnet_loss(fea, speed: 3000 rpm, segments: 4, across: 2);
```

- **Magnet loss.** `mot.magnet_loss` follows one magnet's field over one period of the machine, with the
  analysis's current on, so the slots passing and the winding's harmonics both count. It prices the eddy
  currents as resistance-limited: sintered NdFeB at 1.5e-6 ohm m, or set `resistivity:`.
  - **Pieces.** `segments:` cuts each magnet along its length and `across:` cuts it across its width (1, 2, 3,
    4, 6 or 8 pieces). Each piece is solved as a plate of its own for the field's real shape across it.
  - **What cutting buys.** A uniform field's loss falls as 1/n^2 for n pieces once they are narrower than they
    are long. A slot harmonic shorter than the pieces gains much less, because its eddies already close inside
    each piece.
  - **Too high.** The model reads too high where the skin depth is below the magnet's width (tens of kHz).
  - **Too low.** The field is sampled at 24 points across a magnet, so a harmonic only a quarter of the width long
    is caught at about 91%.
- **Speed.** `jobs:` solves that many rotor angles at a time (the answers are the same to the bit as one at a time).
  The rotor's side and the stator's side are meshed once, and only a thin band in the middle of the air gap is
  made again as the rotor turns. The band has as many nodes on its inner circle as on its outer, spaced so that
  every angle of the sweep puts the rotor's nodes straight across from the stator's. A skew's slices that fall
  between them are meshed whole. `remesh: true` meshes the whole section again at every angle, as before;
  the two agree to well within what refining the mesh changes (torque and Ld, Lq within 0.2%, cogging within
  2%). The band saves the meshing: a 24-position run took 93 s instead of 162 s in Python.

### Combustors (`std.combustor`)

std.combustor sizes a gas turbine's combustor and lays out its liner, by the design method of Lefebvre and Ballal
(*Gas Turbine Combustion*) as Melconian and Modak set it out for small engines. It is written in Da Ponte
(`src/daponte/stdlib/combustor.dp`):

```daponte
import std.combustor as comb;
export const burner = comb.can(air: 0.31 [kg/s], inlet: 780 K, pressure: 3.6 bar, outlet: 1150 K,
                               fuel: "natural gas", loss: 0.03,
                               low_pressure: some(1.8 bar), low_inlet: some(650 K));
export const ok = comb.check(burner);
```

- **Size.** The casing is the larger of two sizes. One is the pressure-loss rule: the pressure lost across the
  combustor (`loss:`, a share of the inlet pressure) sets how fast the air may flow. The other is the loading rule:
  the combustion loading parameter must reach 73e6, where combustion is about 99 % complete. The loading rule is
  applied where burning is hardest, `low_pressure:` and `low_inlet:` (at idle or altitude); leave them out and the
  design point is used, which gives the smallest combustor that will do. The liner takes 0.7 of the casing's area.
  `comb.annular(..., mean_diameter:)` does the same for an annular combustor.
- **Air.** The fuel comes from the burner's energy balance. The primary zone burns at `primary:` (equivalence
  ratio 1 unless given), part of its air coming through the dome's swirler (`swirler:`, a share of all the air). The
  secondary zone brings the mixture to 0.8, `cooling:` (a quarter unless given) cools the liner's wall, and the rest
  dilutes the gas to the outlet temperature.
- **Holes.** Each zone's row of holes passes its air with Kaddah's discharge coefficient, and its jets reach into
  the liner by Lefebvre's penetration correlation. Unless `holes: [primary, secondary, dilution]` is given, each
  row gets the number of holes that sends the primary jets to the middle and the others a third of the way across,
  keeping every hole at least 1.5 mm and the row within half the liner's circumference. An annular liner's
  inner wall has the same holes as far apart as its outer wall, so fewer of them (`inner_holes`).
- **Length.** The dilution zone is long enough for the outlet's pattern factor asked (`pattern_factor:`, 0.25
  unless given), by Lefebvre's correlation.
- **Check.** `comb.check(c)` passes when the loading reaches 73e6, the primary flame (at equilibrium, from
  std.heat) is at least 1800 K, the primary jets reach 35 to 80 % across and the others 20 to 50 %, no hole is
  under 1.5 mm, and no row's holes take more than half their wall's circumference. `comb.report(c)` gives the layout as one line. The time the gas stays in the primary zone and the
  reference speed are reported, not judged. Lean blowout from the fuel's spray, and NOx, are not modelled.

## 13. Choosing a value with `choose`

`choose` lets the compiler pick a design value from candidates, subject to constraints:

```daponte
module gear {
    const servo_torque = 0.8 [N*m];
    const load_torque = 1.9 [N*m];

    /// The smallest reduction that holds the load with a safety factor of 1.5.
    export const ratio = choose in [1, 2, 3, 4, 5] minimizing ratio subject to [
        servo_torque * ratio >= 1.5 * load_torque
    ];
    export const output = servo_torque * ratio;
}
```

```text
$ daponte resolve gear.dp
ratio = 4  (list, 5 candidates, 2 feasible; minimizing ratio = 4)
$ daponte eval gear.dp
ratio  = 4
output = 3.2 N·m
```

- **Recording.** `daponte resolve` searches the candidates and records the answer in `daponte.choices` next to the file.
  Until then, using the value is `CHOICE_UNRESOLVED`.
- **Stale answers.** If you later change something the answer depends on, the recorded choice is reported as stale
  rather than silently reused.
- **Ranges.** A range of candidates is written `choose in 1..10`.

## 14. Beyond serial arms

Arms are chains of joints, but Da Ponte describes other machines in the same way: a delta robot (three arms in
parallel), a mecanum base (wheels that roll sideways), and a legged robot (a tree: one branch per leg).

```daponte
export @mechanics module shapes {
    import std.mechanics as mech;
    import std.kinematics as kin;
    import std.parallel as par;

    /// A delta robot: three arms in parallel, solved in closed form.
    const servo = mech.motor(continuous: 1.5 [N*m], peak: 3 [N*m]);
    export const picker = par.delta(base: 100 mm, effector: 30 mm,
        upper: 120 mm, lower: 280 mm, limits: [-40 deg, 90 deg], motor: servo);
    export const angles = par.delta_ik(picker, at: [40 mm, -20 mm, -260 mm]);
    export const holds = par.delta_check(picker, at: [80 mm, 0 mm, -300 mm],
                                         payload: 200 g);

    /// A mecanum base: the wheel speeds for sliding sideways.
    export const base = kin.drive(kind: "mecanum", wheel_radius: 48 mm,
                                  track: 400 mm, wheelbase: 350 mm, mass: 12 kg);
    export const sideways = kin.wheel_speeds(base, vx: 0 [m/s], vy: 0.5 [m/s]);

    /// A quadruped: a kinematic tree with one branch per leg.
    fn leg(name: Text, x: Length, y: Length) -> Branch = kin.branch(name,
        mount: [x, y, 0 mm], tool: [0 mm, 0 mm, -110 mm], joints: [
            mech.revolute("hip", axis: "x", offset: [0 mm, 0 mm, 0 mm],
                          lower: -40 deg, upper: 40 deg),
            mech.revolute("thigh", axis: "y", offset: [0 mm, 0 mm, 0 mm],
                          lower: -90 deg, upper: 90 deg),
            mech.revolute("knee", axis: "y", offset: [0 mm, 0 mm, -110 mm],
                          lower: 0 deg, upper: 150 deg)]);
    export const dog = kin.tree(base: body, body_mass: 2 kg, branches: [
        leg("fl", 150 mm, 60 mm), leg("fr", 150 mm, -60 mm),
        leg("bl", -150 mm, 60 mm), leg("br", -150 mm, -60 mm)]);
    export const foot = kin.tip(dog, branch: "fl",
        q: [0 deg, 30 deg, 60 deg, 0 deg, 30 deg, 60 deg,
            0 deg, 30 deg, 60 deg, 0 deg, 30 deg, 60 deg]);
}
```

Other robot libraries work the same way. Each is imported like `std.kinematics` above, in the module its
annotation names:

| Library | Robots | Annotation |
| --- | --- | --- |
| `std.linkage`, `std.parallel` | Four-bars and slider-cranks; delta robots and Stewart platforms | `@mechanics` |
| `std.arm` | Seven-axis arms, precision gearboxes, two-arm cells | `@mechanics` |
| `std.ground` | Car-like, skid-steer and tracked bases, on soil | `@mechanics` |
| `std.gantry` | CNC machines, printers and plotters | `@mechanics` |
| `std.gear` | Spur and helical gear pairs with profile shift, planetary sets, cycloidal and strain-wave (harmonic) drives: undercut, pointed tips, interference, contact and overlap ratios, ISO 6336 contact stress, Lewis bending, cycloid pin loads and contact stress, flexspline bending and fatigue | `@mechanics` |
| `std.grip`, `std.safety` | Grippers and tool changers; collaborative robots beside people | `@mechanics` |
| `std.cable`, `std.continuum` | Cable robots; bending trunks and snakes | `@mechanics` |
| `std.balance`, `std.humanoid` | Self-balancers; humanoids (whole bodies, balance against a push) | `@mechanics` |
| `std.naval`, `std.medical` | Underwater housings, tethers and boats; surgical ports and exoskeletons | `@mechanics` |
| `std.aerial` | Multirotors | any |
| `std.fleet` | Fleets of mobile robots: charging and scheduling | `@navigate` |
| `std.ftc`, `std.frc` | FIRST Tech Challenge and FIRST Robotics Competition robots | any |
| `std.board`, `std.drawing` | Circuit boards; drawings with GD&T | `@electrical`, `@cad` |
| `std.sweep` | A design's parameters swept over a grid, each case run as a program, several at a time; a table and the best case | programs |
| `std.wiring` | Wires and servo cables routed through the CAD: channels, ties, splices and plugs, WAGO connectors, joints crossed, cut lists, wiring maps | `@cad` |

The `examples/` folder has a checked file for each.

## 15. A controller that remembers: PID

A controller often needs history: an integral of the error, the last measurement. It keeps them in its `State`
record, which each tick receives and returns, so nothing is hidden in globals.

```daponte
/// A PID position controller with anti-windup. Its integral lives in the
/// State record, carried from tick to tick.
export @control(rate: 500 Hz, max_input_age: 20 ms) module pid {
    import std.control as control;

    export record State { integral: Scalar; last_measured: Angle; }
    export record Input { target: Angle; measured: Angle; age: Time; }
    export record Step { state: State; effort: Scalar; stale: Bool; }

    const kp = 2.0;     // effort per radian of error
    const ki = 5.0;     // per radian-second
    const kd = 0.05;    // per radian per second
    const dt = 2 ms;
    const most = 1.0;   // the actuator's limit (duty from -1 to 1)

    fn clip(x: Scalar, lim: Scalar) -> Scalar =
        if x > lim { lim } else { if x < -lim { -lim } else { x } };

    export const initial = State(integral: 0.0, last_measured: 0 deg);
    export fn tick(state: State, input: Input) -> Step {
        const e = (input.target - input.measured) / 1 rad;
        // the measurement's derivative, not the error's: no kick
        const d = -(input.measured - state.last_measured) / 1 rad / (dt / 1 s);
        const raw = kp * e + ki * state.integral + kd * d;
        // anti-windup: integrate only while the output is not pinned
        // at its limit (or when the error would unwind it)
        var integral = state.integral;
        if raw < most && raw > -most || e * raw < 0.0 {
            integral = state.integral + e * (dt / 1 s);
        }
        return Step(state: State(integral: integral,
                                 last_measured: input.measured),
                    effort: clip(raw, most), stale: false);
    }
    export fn on_stale(state: State) -> Step =
        Step(state: state, effort: 0.0, stale: true);
    export const artifact = control.controller();
    export const trial = control.run(inputs: [
        Input(target: 10 deg, measured: 0 deg, age: 1 ms),
        Input(target: 10 deg, measured: 0.1 deg, age: 1 ms)]);
}
```

The derivative is taken of the measurement, not the error, so a new target does not kick the output. Anti-windup
stops the integral growing while the output is pinned at its limit.

## 15b. Programs: files and the console

A design is worked out once; a **program** runs and acts on the world. `daponte run tool.dp a b` calls the file's `main` with `["a", "b"]`, and what `main` returns is the exit code. The program is built by the native compiler the first time it runs, and kept. `std.io` reads and writes files and prints, only inside a program:

```daponte
module count_lines {
    import std.io as io;

    fn lines(path: Text) -> Int = match io.read_text(path) {
        ok(t) => len(split(t, "\n")),
        err(why) => -1,
    };

    export fn main(args: Array<Text>) -> Int {
        for path in args {
            io.print(path + ": " + text(lines(path)));
        }
        return 0;
    }
}
```

- `io.read_text`, `io.write_text`, `io.write_bytes` (a list of Ints, each 0 to 255), `io.read_bytes` (a file's bytes, the same), `io.list`, `io.rename` (a file or folder moved to `to:`), `io.remove_tree` (a folder and everything in it, read-only files too), `io.copy` (a file copied to `to:`), `io.link` (a second name for a file at `to:`, a hard link; an `err` where the system cannot make one), `io.size` (a file's size in bytes), `io.make_dir` (a folder
  and any missing parents; the Int it gives is 1 when this call made the folder and 0 when it was there already) and `io.remove` (a file; one not there is fine) give a `Result`: a missing file is an `err` you handle. `io.exists(path)` is a Bool; `io.print(line)` and `io.print_error(line)` write a line; `io.utc_now()` is the time now in UTC as
  Text, ISO 8601 to the second (`2026-12-10T18:04:05+00:00`); `io.working_folder()` is the folder the program was started in, as a whole path; `io.program_folder()` is the folder the running program is in, for files shipped beside it; `io.env(name)` is an environment variable as Text, `""` when it is not set.
- The standard input and output as a stream, for a program that talks to another (a language server):
  `io.read_line()` is the next line of the input without its line end, and `io.read_input(count)` that many bytes
  of it as UTF-8 text, each a `Result` that is an `err` at the end of the input; `io.write(text)` writes text as it
  is, with no line end added; `io.watch_process(id)` ends the program (exit 0) when process `id` ends.
- `io.sleep(0.5 s)` waits that long before going on: a loop that checks a file or a sensor now and then.
- `io.run(program, args: ["-v"], input: "...", limit: 30 s)` runs another program and gives a
  `Result<ProgramRun, Text>`: its `.status`, `.output` and `.errors`, or an `err` when it cannot be started
  or runs past its limit (60 s if none is given), when it is stopped with everything it started. `folder:` runs it in
  that folder (its working folder) instead of the program's own.
- `io.run_each(program, runs: [["a"], ["b"]], limit: 30 s, jobs: 4)` runs one program once for each list of
  arguments, at most `jobs` at a time (1 if none is given), and gives one `Result<ProgramRun, Text>` per run, in
  the order of `runs` whichever finishes first. Each run is as `io.run` would make it, with the same limit.
- `std.sweep` runs a design over a grid of its parameters, each case a run of a program, several at a time,
  and gives back a table. One file usually does both jobs: run on its own it is the sweep, and each case is the
  same file run again with that case's values (`sw.is_case(args)` says which):

  ```daponte
  module magnets {
      import std.io as io;
      import std.sweep as sw;

      fn one(c: sw.Case) -> Array<sw.Answer> {
          const magnet = sw.value(c, "magnet_mm") * 1 mm;
          const slot = sw.value(c, "slot_mm") * 1 mm;
          const torque = 0.8 [N*m/mm] * magnet * (1.0 - exp(-slot / 6 mm));   // your model here
          return [sw.answer("torque_Nm", torque / 1 [N*m])];
      }

      export fn main(args: Array<Text>) -> Int {
          if sw.is_case(args) {
              io.print(sw.report(one(sw.case_of(args))));
          } else {
              const cases = sw.grid([sw.over("magnet_mm", [2.0, 2.5, 3.0]),
                                     sw.over("slot_mm", sw.steps(10.0, 14.0, count: 3))]);
              const rows = sw.run(cases, command: ["daponte", "run", "magnets.dp"], jobs: 3, limit: 15 min);
              io.print(sw.table(rows));
              io.print(match sw.best(rows, by: "torque_Nm", most: true) {
                  some(r) => "most torque: " + sw.describe(r.case),
                  none => "no case finished",
              });
          }
          return 0;
      }
  }
  ```

  `sw.grid` makes every combination (the first axis changing slowest) and `sw.listed(names, rows)` takes cases
  written out by hand. The values are plain numbers with the unit in the name, and they pass to each case and
  back written exactly, so the sweep's numbers are the very ones the cases give run one at a time:
  `[sw.row(c, one(c)) for c in cases]` is the same table worked out in the one program. `command` is any
  program and its first arguments; the case's own (`sweep-case magnet_mm=2.5 slot_mm=12`) follow. A case that
  stops with an error, exits with another status or runs past `limit` is a row with `ok` false and `why`
  saying what happened; the other rows are kept and `sw.best` passes over it. `sw.got(row, "torque_Nm")` reads
  one answer.
- `io.run_attached(program, args: [...])` runs another program on this one's own input, output and errors (what it
  prints appears as it prints it) and gives a `Result<Int, Text>`: its exit status when it ends, or an `err` when it
  cannot be started. It has no time limit; `folder:` works as for `io.run`. A command-line tool uses it to start
  a program the user waits on (Da Ponte's own `daponte run` does).
- `io.call_library(library, function, input, folders)` calls a function of a shared library built for Da Ponte (one
  shaped `char* f(const char* in, size_t* n)`, its result released by the library's `vy_ffi_release`) with a text,
  and gives a `Result<Text, Text>`: what the function wrote, or an `err` when the library cannot be loaded or has no
  such function. `folders` are searched for the libraries it loads. The evaluator written in Da Ponte calls an
  `@native` module's C functions through it; a program rarely needs it.
- A call can stand alone as a statement when you want what it does, not its value: `io.print(line);`. A
  `Result` cannot be dropped that way, because it may say something failed.
- `std.io` in a constant is an error, and so is reaching it while a design is built or tested.
- `daponte compile tool.dp --program` builds the same program into a native executable, which runs much faster
  and behaves the same. It is built by the compiler written in Da Ponte, which compiled itself. It stops where
  `daponte run` stops, with the same error: a number that is not finite, `sqrt` of a negative, recursion too deep.
  A program ported from code that relies on IEEE numbers (an infinity or a NaN handed on and tested for) can say
  `ieee_floats = 1` under `[limits]` in its `daponte.toml`; the compiler written in Da Ponte does.

## 15c. Outside tools from a design: `std.tool` and `File`

A library that drives an outside tool (a synthesizer, a mesher, a solver) is written in Da Ponte with `std.tool`.
Unlike `std.io`, it may be used in a constant: a run depends only on what it is given, so the same inputs give
the same run, and a run is not repeated.

```daponte
module netlist {
    import std.tool as tool;

    /// Yosys's statistics for a design.
    fn stats(top: Text, sources: Array<File>) -> Text {
        const script = "read_verilog " + join([f.name for f in sources], " ") + "\nsynth -top " + top + "\nstat\n";
        return match tool.run("yosys", args: ["-q", "-l", "out.log", "run.ys"], files: sources,
                              write: ["run.ys": script], read: ["out.log"], linux: true) {
            ok(run) => match get(run.files, "out.log") { some(log) => log, none => run.errors },
            err(why) => why,
        };
    }

    export const counter = stats("counter", ["rtl/counter.v"]);
}
```

- A **`File`** is a file your source names. Write a text literal where a `File` is expected (a parameter,
  a list of them, or `const f: File = "data/x.csv";`) and it means the file at that path next to the source.
  It is checked when the source is checked (`ASSET_NOT_FOUND`, `ASSET_OUTSIDE_ROOTS`), and builds hash it.
  Only a literal becomes a `File`. `f.name` is its name; `tool.read(f)` is its text.
- `tool.run(program, args:, files:, write:, read:, limit:, linux:)` runs the program in a new, empty folder
  holding `files` (by name) and the `write:` texts as files. It gives a `Result<ToolRun, Text>`: `.status`,
  `.output`, `.errors`, and `.files`, a `Map<Text, Text>` of the files named in `read:` that the program
  wrote. It is an `err` when the program cannot be started, or runs past its limit (10 minutes if none is
  given). `linux: true` runs it on Linux (in WSL on Windows). Arguments reach the program as written (no shell).
- `tool.found(program, linux: true)` says whether the program is installed.
- `std.chip` is written this way (`src/daponte/stdlib/chip.dp`), and so is `std.elastic`: a `std.solid` part
  (section 15d) meshed and solved by CalculiX, fixed on one face and pushed on another:
  `elastic.static(part, mesh: 4 mm, modulus: 200 GPa, poisson: 0.3, fixed: "x_min", loaded: "x_max",
  force: [0 N, 0 N, -100 N])` gives `.max_displacement`, `.max_stress` (von Mises) and `.load_displacement`.
  A face is the side of the part's bounding box it lies on (`"x_min"` to `"z_max"`).

## 15d. Calling C: `@native`

Da Ponte calls C and C++ libraries through an `@native` module, which lists the functions it uses with their Da Ponte
types.

```daponte
module prog {
    import std.io as io;

    @native(header: "<cmath>")
    module cm {
        export fn hypot(x: Scalar, y: Scalar) -> Scalar;
    }

    @native(header: "c/shim.h", sources: ["c/shim.c"])
    module shim {
        export fn twice(x: Int) -> Int;
        export fn greet(name: Text) -> Text;
        export fn four(x: Int) -> Int = twice(twice(x));
    }

    export fn main(args: Array<Text>) -> Int {
        io.print(text(cm.hypot(3, 4)) + " " + text(shim.four(5)));
        io.print(shim.greet("Da Ponte"));
        return 0;
    }
}
```

- A function with no body in an `@native` module is a C function with that name. Functions with bodies
  beside it are ordinary Da Ponte.
- What crosses: `Scalar` is a C `double`, `Int` an `int64_t`, `Bool` a `bool`, and `Text` a UTF-8
  `const char*` (a returned one is copied; the library keeps its own). Anything else is
  `NATIVE_TYPE_UNSUPPORTED`.
- `header:` is `"<cmath>"` for a header the compiler has, or a file next to the source: a `.h` file is a C
  header, a `.hpp` file a C++ one. With no header, each C function gets a prototype from its Da Ponte types.
- `sources:` are compiled with the program (`.c` files as C), `libraries: ["m"]` are linked, and
  `include:` and `library_paths:` are folders for the compiler and linker.
- `daponte compile --program` builds it into a program. A constant and `daponte run` call the same functions:
  the module's C code is built once into a library (a few seconds, the first time) and called with the same
  values. C code that does not build is `NATIVE_BUILD_FAILED`.

With a C header (a `.h` file, beside the source or `"<lib.h>"`), the C function's own types are read from it, so a C function can also take arrays and give more than one result:

```daponte
// int gmshModelOccAddBox(double x, ..., int tag, int* ierr);
// void gmshModelMeshGetNodes(size_t** nodeTags, size_t* nodeTags_n, double** coord, size_t* coord_n,
//     double** parametricCoord, size_t* parametricCoord_n, int dim, int tag, int includeBoundary,
//     int returnParametricCoord, int* ierr);
@native(header: "<gmshc.h>", libraries: ["gmsh"], free: "gmshFree")
module gmsh {
    export record Tagged { tag: Int; ierr: Int; }
    export record Nodes { tags: Array<Int>; coord: Array<Scalar>; parametric: Array<Scalar>; ierr: Int; }
    export fn gmshModelOccAddBox(x: Scalar, y: Scalar, z: Scalar, dx: Scalar, dy: Scalar, dz: Scalar,
                                 tag: Int) -> Tagged;
    export fn gmshModelMeshGetNodes(dim: Int, tag: Int, boundary: Int, parametric: Int) -> Nodes;
}
```

- `const double*` or `const int*` followed by a count takes an `Array<Scalar>` or `Array<Int>`.
- A pointer the function writes through (`int* ierr`, `double* x`) is an output. `T**` followed by
  `size_t*` is an array output, and `char**` a Text output; the library allocates them, and `free:` names
  the function that releases them (`free()` if none is given).
- Any other pointer is a handle: an `Int` (0 is NULL), given back to the library later.
- The results are the function's value, if it gives one, then its outputs in order. One result is given as
  it is; several are the fields of a record, in order.
- A wrong count is found when the C code is built (`NATIVE_BUILD_FAILED` names it).

Standard modules are written this way too. `std.solid` makes solids on OpenCascade through Gmsh's C API: a
solid is a value saying how it is made, worked out when it is measured.

```daponte
import std.solid as solid;

const plate = solid.fillet(solid.box(size: [60 mm, 40 mm, 6 mm]), edges: "vertical", radius: 5 mm);
const drilled = solid.cut(plate, solid.translate(solid.cylinder(radius: 4 mm, height: 10 mm), x: 20 mm));
export const v = solid.volume(drilled);                    // 13969.6 mm^3
export const m = solid.mass(drilled, density: 2.7 [g/cm^3]);
```

- Shapes: `box(size:)`, `cylinder(radius:, height:)`, `sphere(radius:)`; outlines `rect`, `circle` and
  `polygon`, made solid by `extrude(sketch, height:)` or `revolve(sketch, angle:)`; then `translate`,
  `union`, `cut`, `intersect`, and `fillet` or `chamfer` on `"all"`, `"vertical"`, `"top"` or `"bottom"` edges.
  They are made as `std.cad` makes them, and give the same volumes.
- Measures: `volume`, `mass(part, density:)`, `area`, `center` and `bounds`.
- `mesh(part, size: 5 mm)` meshes it with tetrahedra (quadratic, or `linear: true`): `.nodes`, `.positions`,
  `.elements` (each a list of node numbers in Gmsh's order; CalculiX's C3D10 swaps the last two), `.node_count`, `.element_count`.
- `write(part, "plate.step")` writes a `.step`, `.stp`, `.brep` or `.stl` file and gives `ok(path)` or
  `err(why)`. OpenCascade's STEP writer prints a summary as it writes.
- It needs Gmsh: `daponte setup gmsh` fetches it from gmsh.info and puts its C header and library in the
  Da Ponte home's `c` folder. Both compilers search that folder for every `@native` module.

## 15e. Extension packages: a domain of your own

A package can add a domain that other packages import like a standard one. Its `daponte.toml` has an `[extension]`
section, and its plugin is a Da Ponte file:

```toml
[extension]
plugin = "plugin/routing.dp"        # written in Da Ponte
namespaces = ["routing"]             # imported as <dependency>.routing
annotation = "mechanics"             # only @mechanics modules may import it ("*": any module)
language = ">=0.5, <1.0"             # the Da Ponte versions it works with
effects = ["geometry", "file-output"]
```

```daponte
module tendon_plugin {
    export @mechanics module routing {             // one exported module per namespace, with that annotation
        export record Route<F: frame> { points: Array<Point<F>>; length: Length; }
        export fn route<F: frame>(through: Array<Point<F>>) -> Route<F> {
            require(len(through) >= 2, "a tendon route needs at least its two ends");
            return Route(points: through, length: sum([distance(through[i], through[i + 1]) for i in 0..len(through) - 1]));
        }
        /// The backend: each file's suffix and text, for `daponte build`.
        export fn lower<F: frame>(route: Route<F>, profile: Text) -> Map<Text, Text> =
            [".tendon.csv": join([text(p.x / 1 mm) + "," + text(p.y / 1 mm) + "," + text(p.z / 1 mm) for p in route.points], "\n") + "\n"];
    }
}
```

- **Using it.** A package that depends on it writes `import tendon.routing as tr;` inside an `@mechanics` module.
- **Activation.** Depending on a package never runs its plugin. `daponte extension activate tendon` allows this exact
  file (by its SHA-256); after any edit it must be activated again. `daponte extension list` shows each plugin's
  effects and whether it is active.
- **Building.** `daponte build` lowers every exported record of a type whose module exports `lower`; the files are
  written all together or not at all.
- A plugin can also be a Python file (`plugin = "plugin/x.py"`), the older form; only the Python compiler runs it.

## 16. What `daponte build` writes

| From | Files |
| --- | --- |
| `@cad` parts | STEP, STL and 3MF (`--format step,stl,3mf`) |
| `@fabricate(process: cnc)` jobs | G-code (`.nc`) and a setup sheet (`.setup.md`) |
| `@fabricate(process: laser)` jobs | SVG and DXF cut files |
| `@fabricate(process: print3d)` jobs | Print files through a slicer; a powder-bed build (`std.lpbf`) as 3MF and a build sheet |
| Robots for simulation | MuJoCo MJCF (`.xml`), URDF, and SDF for Gazebo |
| `std.firmware` | PlatformIO projects for arms, gloves, robot bodies, flight boards and engine ECUs (`pio run -t upload` to flash), and a Python client for the brain |
| ROS 2 and FTC | A ROS 2 package; Java OpModes for the FTC SDK |
| `std.bom` | A bill of materials (CSV and Markdown) |
| `std.visualize`, simulation runs | SVG plots, CSV traces |
| `kin.walk` walks | A recording (`.walk.csv`), 25 frames a second: the body's position and orientation, every joint's angle, place and axis, and every foot, in metres, radians and seconds. A program can draw it: `examples/spider_film/film.dp` ray traces it into a GIF |
| `std.drawing` drawings | An SVG drawing: three views, datums, feature control frames, a hole table |
| `drw.blueprint` / `drw.drawing_set` | A fully dimensioned sheet (views, section A-A, isometric, callouts) as SVG and PDF; a set as one PDF |
| `drw.assembly_drawing` | An assembly ballooned with its parts list, and exploded: two sheets |
| `std.schematic` schematics | A KiCad schematic and project, read back by KiCad before it is written |
| `std.board` boards | A KiCad board and project; with KiCad installed, Gerber and drill files and a zip for a fab house |
| Extension records | The files its plugin's `lower` gives (section 15e) |

A schematic is written with `std.schematic`: parts from KiCad's own libraries, nets by pin (`"U1.VI"`), every
pin in a net or declared unused, and KiCad's netlist of the result checked against it. A circuit board can be laid
out in Da Ponte with `std.board` (parts, tracks, vias and holes, checked for clearance and
for track widths against each net's current), or designed in KiCad and read with `std.pcb` to check it against the
mechanics. A board can take its parts and nets from the schematic (`brd.board(schematic: s, places: [...])`), with KiCad's
real footprints and tracks routed pad to pad; KiCad's parity check confirms the board is the schematic.

A board has two copper layers unless it says otherwise. `layers: 4` (or 6 or 8) adds inner layers named `in1`,
`in2` and so on, which KiCad calls In1.Cu, In2.Cu. A track names its layer (`layer: "in1"`). Through-hole pads and
vias reach every layer. A via can stop part-way: `brd.via("SCL", at: [x, y], from: "in2", to: "bottom")` is a blind
via, and one between two inner layers is buried. A copper pour fills an area with one net:

```
export const tracker = brd.board(name: "tracker", layers: 4, outline: [...], nets: [...],
    parts: [brd.place("U1", brd.soic(pins: 8), at: [22 mm, 15 mm], side: "bottom", nets: [...]), ...],
    tracks: [brd.track("SDA", layer: "in1", points: [...], width: 0.25 mm), ...],
    vias: [brd.via("GND", at: [24.475 mm, 11.3 mm]), ...],
    pours: [brd.pour(net: "GND", layer: "in1")]);
```

A pour covers the board's outline unless you give it its own (`outline: [[x, y], ...]`). It keeps the board's
clearance unless you set `clearance:`, and it joins pads through thermal reliefs unless you write `thermal: false`.
Da Ponte does not compute the fill. It writes the pour as a KiCad zone, and KiCad fills it: `brd.drc` runs
`kicad-cli pcb drc --refill-zones`, and the Gerbers are plotted with the zones refilled. KiCad clips the fill to the
board edge, so an outline may run up to the edge or past it. Da Ponte's own check counts a pad or via of the pour's
net as joined to the pour when it is on the pour's layer and its centre is inside the outline. Items of other nets
are not measured against the pour, since the fill keeps its clearance from them. A piece of the fill cut off from
the rest, or a pad its thermal spokes cannot reach, is something only KiCad's check finds.

`side: "bottom"` puts a part on the bottom (it works in `brd.at(...)` too, for a board drawn from a schematic). The
part is turned by its `rotation` as on the top and then flipped over, so its x is mirrored. That is how KiCad flips a
footprint: its file has the part on B.Cu with its pads on B.Cu, B.Paste and B.Mask. Surface-mount pads of a bottom
part are on the bottom layer for the rule check, and courtyards only collide with parts on the same side.

**Changing a part in SolidWorks.** `daponte build FILE --format solidworks` also writes the file's dimensions into the
SolidWorks part or assembly as global variables: every constant written as a number with a unit of length or angle
(`const width = 30 mm;`, or the nominal of a toleranced one), named as the constant (`module.name` when two modules
use the same name, and `thickness_` for a name SolidWorks keeps for itself). Change them in SolidWorks (Tools >
Equations), save, then run

```
daponte pull build/parts_forearm_solidworks/parts_forearm.SLDPRT
```

to write the new values back into the `.dp` file the part was built from (its "Da Ponte source" property says which;
`--source FILE` names another). Only the numbers change, in each constant's own unit (a value typed in inches comes
back as `12.7 mm`), and the unit, tolerance and comments stay as written. Then `daponte build` makes the part, and the
SolidWorks file, from them. The geometry in SolidWorks does not move when a global variable changes: the source
stays the one design, and SolidWorks gets its new shape from the next build. A global variable set to an expression
(`= "width" * 2`) is reported and left alone; a value worked out from others in Da Ponte has no global variable (change
the numbers it comes from).

**A part from another CAD program as code.** `daponte import part.step` reads a part that SolidWorks, Onshape,
Fusion, NX, CATIA or any other CAD program exported as STEP and writes it as a Da Ponte file beside it (`--out FILE`
for another place, `--force` to replace one). The part is written the way a person would model it: a plate as an
extrusion with hole features, a bracket as bodies joined with slots and pockets cut, a turned part as its profile
revolved (with its bolt holes, cross holes, flats and keyways as cuts), holes from the side or at any angle, flat
cuts on tilted planes, countersinks, and fillets and chamfers as `cad.fillet` and `cad.chamfer`; a part drawn along
X or Y is written on Z and turned back. Every written
file is built again and compared with the STEP file (the volumes, the boxes, and what each has that the other has
not); a part that cannot be written exactly, such as a freeform surface, is written as `cad.import_step("part.step")`
with a comment saying why, so it still joins the design. The written file is the part from then on: change a number
and the part changes.

**A SolidWorks part.** `daponte import part.SLDPRT` opens the part in SolidWorks, which saves its STEP and lists the
part's feature tree. The STEP is imported as above, and each fillet and chamfer in the code takes the name it has
in SolidWorks (`Fillet1`, `Chamfer2`) when its kind and size match a feature in the tree. This needs SolidWorks
installed.

**An Onshape part.** `daponte import https://cad.onshape.com/documents/.../e/...` takes a Part Studio's URL. Onshape
exports its STEP and lists its features, and the fillets and chamfers take their Onshape names (`Fillet 1`) in the
same way. It needs your Onshape API keys. Make a pair in Onshape under My account > Developer > API keys (reading your documents is enough), then set
`ONSHAPE_ACCESS_KEY` and `ONSHAPE_SECRET_KEY`. Other programs still go through their STEP export.

Onshape also gives its feature list, so the import first writes the part from that, feature by feature. Each
feature becomes a line named after its Onshape feature (`Extrude 1` is `extrude_1`), and each depth and dimension is
a named const. It writes sketches, extrudes and revolves (whole turns or part of one), fillets, chamfers (of one
distance, two distances, or a distance and an angle), shells, hole features, and linear and circular patterns and
mirrors of features or parts. A sketch's curves may cross. The import splits them into regions, and an extrude may
take the whole sketch or only the regions you clicked in Onshape. An extrude may also start from a flat face of the
part, start some distance off its sketch, run between two sketch points, or go up to a face. Extrudes can add, cut
or intersect, and may have draft. An extrude may go up to a cap face that a later boolean changed. A sketch may lie
on a tilted plane, and its lines may overlap. It also writes lofts between outlines on parallel planes, sweeps along
a sketched path, Boolean features that join, cut or intersect whole parts, and splines drawn through points. A
surface extruded from sketch curves and then thickened becomes a wall (`cad.extrude` of the path with `left:` and
`right:`). Onshape's offset faces are a close fit, not exact, so such a part is checked to 1e-5 of its volume. A
fillet on edges that a cut just split can fail in Open CASCADE. The import then rounds the whole edges before the
cut and makes the cut again. A derived part
comes in as its own STEP file, which the import saves next to the code and reads with `cad.import_step`. A Part
Studio with several parts gives each part its own const (`bracket_1`, `bracket_2`), and `bracket` is all of them
together.

The code is built and checked against Onshape's STEP before it is written. A few of Onshape's choices do not show in
its feature list, such as which way a part of a turn goes, or which of two overlapping circles' regions you clicked.
The import tries each way and keeps the one that matches the STEP. When the list has a feature this version cannot
write, such as a thin sweep, the part is read
from its shape as above, and the output says which feature stopped it.

The downloadable Da Ponte does all of this too. It writes the same code from the feature list and checks it against
the STEP in the same way.

Run `daponte import` again after the part changes in the CAD program and the change is carried into the file without
losing yours: constants you renamed, comments and lines you added stay, a moved hole takes its new place and a hole
added in the CAD program arrives as code. If you and the CAD program changed the same number, nothing is written
and the clash is listed. The result is built again and compared with the STEP file before it is written.

`daponte sync part.step` does this both ways while you work: save the STEP file from the CAD program and the code
follows; save the code and the part is rebuilt and written as the STEP file for the CAD program to reload. If both
changed since they last agreed, neither is written.

**A whole assembly.** Give `daponte import` an assembly's STEP file and it writes one file per distinct part in a
folder beside it (`robot_parts/`), named as the CAD program named the part, and one file (`robot.dp`) that places
every instance where the CAD file has it, under its name from the CAD tree: four copies of one standoff are one
part placed four times, as `standoff_1` to `standoff_4`. The written assembly is built and each placement compared
with the file's before it is kept. From there it is an assembly like any other: check it for overlaps, add joints,
place a motor on a part's named holes.

**Straight to the machine.** `daponte import part.step --cnc` also writes `part_cnc.dp`, a 3-axis milling job for each
part (std.mill3d plans from the part's own surface, so a part kept as its STEP solid is milled the same). It is a
start: the stock, the tools and the material (6061-T6) are there to change, and `daponte build part_cnc.dp` writes
the G-code and a setup sheet saying what the job cannot reach. A job you have edited is kept when you import again.
In VS Code, right-click a STEP file and choose **Convert CAD File to Da Ponte Code**.

```
daponte import bracket.step
daponte import robot.step --cnc
daponte sync bracket.step
```

In the Da Ponte you download (no Python needed), `daponte import` does all of the above, writing the same source the
Python compiler in the source repository writes, byte for byte: plates, brackets, stepped and pocketed parts with
straight holes, counterbores and countersinks, the same parts with their edges filleted or chamfered, turned parts
drawn along X, Y or Z, holes drilled from the side along X or Y, holes, countersinks and bosses at any angle, flat
cuts on tilted planes, rounds along tilted edges, sloped walls of grooves and pockets, turned parts with flats,
keyways, bolt holes and cross holes, and whole assemblies; `--cnc` writes the same milling jobs; and `daponte import`
run again and `daponte sync` carry changes both ways with your edits kept, as described above.


## 17. Common mistakes

| You wrote | Problem | Write instead |
| --- | --- | --- |
| `100 km/h` | Compound unit without brackets | `100 [km/h]` |
| `[kg/(kW*h)]` | Parentheses inside brackets | `[kg/kW/h]` |
| `220 mm +0.2 -0.1 mm` | Asymmetric tolerance without `tol` | `220 mm + 0.2 mm - 0.1 mm tol` (exactly that shape) |
| `rod < 121 mm` with `rod` toleranced | No single answer | `upper(rod) < 121 mm` |
| `var total = 0` for lengths | `0` is an `Int` | `var total = 0 mm` |
| `const g = 9.81;` | Shadows the unit `g` (grams) | another name: `const gravity = ...` |
| `100 in` for inches | `in` is not a unit | `100 inch` |
| `const ok = ...;` | Hides the `ok(...)` of `Result` (likewise `some`, `err`) | another name: `const fits = ...` |
| `[]` | No element type | give it a type from context, or avoid it |
| `Point<tool> - Point<base>` | Frames differ | transform one into the other first |
| `Link(180 mm, 84 g)` | Positional record fields | `Link(length: 180 mm, mass: 84 g)` |
| `-t` with `t` a temperature | A temperature value cannot be negated | `t - 20 delta_K`, or a literal `-20 degC` |
| `const m = std.motor;` | A module is not a value | `import std.motor as m;` |
| `5 N*m / 2 kg` | A compound unit needs brackets here too | `5 [N*m] / 2 kg` |
| `fn rise(...) -> Temperature = p * r` | A product of temperatures is a difference | `-> TemperatureDifference` |

When the checker reports an error, its code (`TYPE_UNIT_MISMATCH`, `MATCH_NOT_EXHAUSTIVE`, …) can be looked up with
`daponte explain CODE`, and most messages include a `help:` line saying exactly what to write.

## 18. Quick reference

### Operators, loosest binding first

| Level | Operators |
| --- | --- |
| Or | `\|\|` |
| And | `&&` |
| Equality | `==`, `!=` |
| Comparison (never chained) | `<`, `<=`, `>`, `>=` |
| Tolerance | `±` (or `+/-`), `nominal + upper - lower tol` |
| Addition | `+`, `-` |
| Multiplication | `*`, `/`, `%` (floored remainder) |
| Unary | `-`, `!` |
| Power (right-associative) | `^` |
| Postfix | `.member`, `call(...)`, `list[index]` |

### Keywords

`module` `import` `export` `const` `var` `fn` `record` `enum` `as` `return` `if` `else` `for` `while` `break`
`continue` `match` `true` `false` `none` `choose`

Words with a meaning only in place, usable as names elsewhere: `frame` `clock` `quantity` `in` `tol` `to`
`minimizing` `maximizing` `subject` `with` `require`.

### Declarations at a glance

```daponte
module name { ... }                         // a module (one root per file)
export @mechanics module name { ... }       // an annotated, exported module
import std.mechanics as mech;               // an import
frame base;                                 // a coordinate frame
const name: Type = value;                   // a constant (type optional)
fn name(a: Type, b: Type = default) -> Type = e;   // an expression body
fn name<Q: quantity>(xs: Array<Q>) -> Q {   // generic, with a block body
    ...
    return e;
}
record Name { field: Type; other: Type; }   // a record
enum Name { first, second, third }          // an enum
```

### Built-in functions

Built-ins used in this guide: `abs`, `round`, `floor`, `ceil`, `nominal`, `upper`, `lower`, `text`, `point`,
`vector`, `transform`, `rot_x`, `rot_y`, `rot_z`, `distance`. Domain operations live in their `std.` namespaces.
