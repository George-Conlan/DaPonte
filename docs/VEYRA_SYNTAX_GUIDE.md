# Writing Veyra: a syntax guide with examples

Veyra is a programming language for designing and building robots. You describe parts, mechanisms, motors, checks and
controllers in one language. Every number carries its unit, and the compiler checks the units, the coordinate frames
and the engineering rules before anything runs.

This guide teaches the syntax from the ground up. Every example in it has been run through the compiler.

**Contents**

1. [Running Veyra](#1-running-veyra)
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
16. [What `veyra build` writes](#16-what-veyra-build-writes)
17. [Common mistakes](#17-common-mistakes)
18. [Quick reference](#18-quick-reference)

---

## 1. Running Veyra

Veyra source files end in `.vey`. The command-line tool is `veyra`, one program with nothing else to install (see
the README for the installers).

| Command | What it does |
| --- | --- |
| `veyra check file.vey` | Type-check and unit-check the file; report errors with stable codes |
| `veyra eval file.vey` | Check, then evaluate and print every exported constant (`--python`: with the Python evaluator) |
| `veyra test file.vey -v` | Run the file's `@test` modules: each check is pass, fail or unknown |
| `veyra build file.vey` | Write the artifacts: CAD files, G-code, firmware projects, simulation models |
| `veyra compile file.vey` | Compile functions and controllers to C++ |
| `veyra resolve file.vey` | Search the candidates of every `choose` and record the answers |
| `veyra explain CODE` | Explain a diagnostic code, such as `veyra explain TYPE_UNIT_MISMATCH` |
| `veyra setup gmsh` | Set up a C library for `@native` modules (Gmsh, for `std.solid`) |
| `veyra setup lapack` | Set up numpy's LAPACK for the evaluator written in Veyra (std.rotor's eigenproblems) |
| `veyra setup mujoco` | Set up MuJoCo for the evaluator written in Veyra (std.sim and std.scenario) |
| `veyra setup occt` | Set up the headers of the Open CASCADE inside Gmsh for the evaluator written in Veyra (std.cad's boxes and meshes) |
| `veyra fmt file.vey` | Format the file |

The VS Code extension shows errors as you type, with hover information (types, units, tolerances) and
go-to-definition.

## 2. Hello, world

Veyra has no print statement. A program's results are its exported constants, and `veyra eval` prints them.

```veyra
module hello {
    export const greeting = "Hello, world!";
}
```

```text
$ veyra eval hello.vey
greeting = 'Hello, world!'
```

A slightly bigger program: a function that counts the odd numbers in a list.

```veyra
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
$ veyra eval odds.vey
sample    = [3, 8, -5, 12, 7]
odd_count = 3
```

`%` is the *floored* remainder: its result takes the divisor's sign. So `-5 % 2` is `1`, and `x % 2 != 0` is a
correct odd test even for negative numbers.

## 3. Files, modules and comments

A file holds exactly **one root module**. Everything else goes inside it, including more modules.

```veyra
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
  name (`helpers.double`). Code inside a nested module can use the enclosing module's names directly.
- **Statements** end with `;`. Blocks `{ ... }` do not need one after them.
- **Source files are UTF-8.** Brackets of any kind nest at most 1000 deep, and at most 1000 signs (`-`, `!`) stand in
  a row; deeper is a syntax error. A long chain such as `"a" + "b" + ...` has no limit.
- **Comments.** `//` and `#` start line comments. `/* ... */` is a block comment, and block comments nest, so a block of code that already has one in it can be switched off with another: `/* off /* inner */ still off */`.
- **Doc comments.** `///` documents the declaration that follows. The editor shows it on hover, and `veyra docs`
  collects it into reference pages. A `///` that documents nothing is a warning, so a doc is never silently lost.
- **Imports.** `import std.cad as cad;` brings in a standard-library domain. `import self.parts as parts;` brings in
  another file of the same package (`parts.vey`). Dots in a path are folders.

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

```veyra
export const arm = 180 mm;
export const reach = arm + 0.12 m;         // 300 mm: units convert automatically
export const speed = 2 m / 4 s;            // 0.5 m/s
export const turn = -30 deg % 360 deg;     // 330 deg: angles wrap into one turn
```

**Compound units go in square brackets:**

```veyra
export const gravity = 9.81 [m/s^2];
export const torque = 1.5 kg * gravity * 0.1 m;  // 1.4715 N·m, a Torque
export const feed = 600 [mm/min];
export const stiffness = 25 [N/mm];
```

`100 km/h` without brackets is an error. Write `100 [km/h]`. Parentheses are not allowed inside brackets: write
`[kg/kW/h]`, not `[kg/(kW*h)]`. An exponent is a whole number from -12 to 12 (`[m^2]`, `[s^-1]`).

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
  An absolute temperature is scaled on the kelvin scale, the one where scaling has a meaning: `2 * 20 degC` is
  586.3 K, shown as 313.15 degC, and `1 [W/K] * 20 degC` is 293.15 W.

Named quantity types for declarations include `Length`, `Mass`, `Time`, `Angle`, `Force`, `Torque`, `Energy`,
`Power`, `Voltage`, `Current`, `Resistance`, `Frequency`, `LinearSpeed`, `AngularVelocity`, `Acceleration`,
`AngularAcceleration`, `Pressure`, `Area`, `Volume`, `Density`, `VolumeFlow`, `MassFlow`, `Momentum`,
`AngularMomentum`, `MomentOfInertia`, `GravitationalParameter`, `Irradiance`, `ArealDensity` and `Scalar`.

```veyra
export fn average_speed(distance: Length, duration: Time) -> LinearSpeed =
    distance / duration;
```

## 5. Tolerances

Real parts are not exact. A tolerance is part of the value, and it follows the value through arithmetic.

```veyra
export const rod = 120 mm ± 0.1 mm;              // or: 120 mm +/- 0.1 mm
export const two_rods = rod * 2;                 // 240 mm ± 0.2 mm
export const shim = 8 mm + 0.1 mm - 0 mm tol;    // asymmetric: +0.1 mm, -0 mm
```

The asymmetric form is a grammar rule of its own, not ordinary arithmetic: a sum and difference of three quantities
followed by `tol`, `nominal + upper - lower tol`, is one toleranced value (8 mm, up to 0.1 mm over, nothing under).
It must be written exactly that way; to compute with it, put it in a constant or in parentheses first.

`veyra eval` reports a toleranced result three ways: worst case, root-sum-square, and a guaranteed interval. It also
lists which inputs contribute most.

A comparison involving a tolerance has no single answer, so the checker refuses it (`TOLERANCE_DROPPED`); so are
`max()` and `min()` of a toleranced value, and `round()`. Say which end you mean:

```veyra
export const fits = upper(two_rods) < 241 mm;    // also lower(x) and nominal(x)
```

Checks in `@test` modules ask for a method instead (section 12).

## 6. Text, truth values and lists

```veyra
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
- **Working with lists.** `[2 * x for x in xs if x > 1 mm]` builds a new list (also `for i in 0..n`). `sum(xs)`, `min(xs)`, `max(xs)` (or `max(a, b)`), `any(flags)` and `all(flags)` reduce one; `first(xs)` and `get(xs, i)` are Options, so an empty list or an index past the end is a `none` to handle, not a fault.
- **Maps** (`Map<K, V>`) look values up by a Text, Int or enum key: `const density = ["pla": 1.24 [g/cm^3], "petg": 1.27 [g/cm^3]];`. `get(m, key)` is an Option, `has(m, key)` a Bool, `keys(m)` and `values(m)` lists in the order written, `len(m)` the count; `[:]` is an empty map, its types from a declaration: `const m: Map<Text, Length> = [:];`. `put(m, key, value)` gives a map with that entry and `remove(m, key)` one without it; `m` itself is unchanged.

## 7. Constants and functions

### Constants

```veyra
const blade = 0.25 inch;                     // type inferred: Length
export const spacing: Length = 2 * blade;    // or declared
```

Module constants never change, so there are no mutable globals. A constant may use constants declared later; a
cycle between constants is an error.

### Functions

A function with a single expression body uses `=`:

```veyra
export fn clamp(a: Angle, lo: Angle, hi: Angle) -> Angle =
    if a < lo { lo } else if a > hi { hi } else { a };
```

A function with a block body ends with `return`:

```veyra
export fn step_toward(now: Angle, goal: Angle, most: Angle) -> Angle {
    var next = goal;                              // var: may be reassigned
    if goal - now > most { next = now + most; }
    if now - goal > most { next = now - most; }
    return next;
}
```

| Statement | Form |
| --- | --- |
| Local constant | `const x = e;` |
| Local variable | `var x = e;` then `x = e;` |
| Local function | `fn name(a: T) -> R = e;` or with a block body |
| Branch | `if cond { ... } else if cond { ... } else { ... }` |
| Loop over a range | `for i in 0..n { ... }` (0 up to but not including `n`) |
| Loop over a list | `for x in xs { ... }` |
| Precondition | `require(x > 0 mm, "x must be positive");` (stops with an error at the caller) |
| Result | `return e;` (the last statement) |

- **`if` as an expression** needs an `else` and braces around each value: `if a > b { a } else { b }`.
- **Loops always end.** There is no `while`: a robot's controller must finish every tick.
- **`var x = 0` is an `Int`.** Write `var x = 0.0` for a real number, or `var total = 0 mm` for a length.
- **Locals** cannot shadow other locals or be redeclared.
- **A local function** is declared inside a body and used in the rest of it (including by itself, so it may
  recurse). It reads the enclosing function's parameters and the constants declared before it, but not its `var`s,
  whose value would depend on when it is called (`LOCAL_FN_CAPTURES_VAR`); pass those in as arguments. It cannot be
  generic (`LOCAL_FN_GENERIC`): declare a generic function at module level.

  ```veyra
  export fn bolt_circle(count: Int, radius: Length) -> Array<Length> {
      const step = 360 deg / count;
      fn x_of(k: Int) -> Length = radius * cos(k * step);
      return [x_of(k) for k in 0..count];
  }
  ```

**Calls.** Positional arguments come first, then named ones: `cnc.end_mill(number: 1, diameter: 6 mm)`. Arguments
are evaluated once, left to right. A parameter declared `Option<T>` takes a plain value as `some(value)`, so
`f(cap: 10 mm)` and `f(cap: some(10 mm))` mean the same.

**Numeric functions.** `sqrt`, `abs`, `round`, `floor`, `ceil`; `sin`, `cos` and `tan` of an angle; `asin`,
`acos` and `atan` of a plain number, and `atan2(y, x)` of two quantities of one dimension, give angles; `exp`
and `ln` take plain numbers (divide by a unit first: `ln(p / 1 bar)`). An exponent is written as a number
(`x ^ 2`, `r ^ 0.5`), since it decides the result's units; only a plain number may be raised to a computed power
(`(p / k) ^ (1 / n)`). `verdict(ok, "why")` makes a check's pass or fail result; given an `Option<Bool>`, `none`
makes it unknown (a check that cannot be decided, such as a motor's top speed when none is given).

## 8. Records and enums

```veyra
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

  ```veyra
  export record Joint {
      name: Text; lower: Angle; upper: Angle;
      /// The joint's full travel.
      fn range(self) -> Angle = self.upper - self.lower;
  }
  ```
- Enum values are written `Enum.variant` and compared with `==` and `!=`. Records are not compared with `==`;
  compare their fields.

## 9. Option, Result and match

A value that may be missing is an `Option<T>`: `some(x)` or `none`. An operation that may fail returns a
`Result<T, E>`: `ok(x)` or `err(e)`. You look inside with `match`, which must cover every case.

```veyra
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

```veyra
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

  ```veyra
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

```veyra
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

```veyra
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
| `@fabricate(process: cnc \| print3d \| laser)` | Manufacturing jobs | `std.cnc`, `std.print3d`, `std.laser` |
| `@control(rate: ...)` | Controllers that run on a board | `std.control` |
| `@device` | Drivers, wiring of joints to motors, firmware | `std.driver`, `std.device`, `std.firmware` |
| `@task`, `@sensor`, `@navigate`, `@measure`, `@optimize`, `@record`, `@teleop` | Behaviour, sensing, maps, calibration, search, logs, teleoperation | their `std.` namespaces |

### A part (`@cad`)

```veyra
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

Blades, ribs and fins standing on a base are joined with `cad.root_fillet(base: hub, walls: blades, radius: 1.5 mm)`:
a fillet both sides of each wall's root, built along where the wall meets the base and trimmed flush with its ends.
It is exact on a flat base; on a curved hub each round is the rolling ball for the hub's tightest curvature along
that root. Each wall needs two parallel flat sides.

Named features (`name: "mount"`) can be referred to later as `parts.bracket.features.mount`, by a machining step for
example. A reference to a feature that no longer exists is an error. Veyra never silently picks a different face.

### A robot (`@mechanics`)

```veyra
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

```veyra
@test module checks {
    import std.test as t;

    export const clears = t.at_least(tip_to_wall, 150 mm);
    export const near_target = t.near(tip_to_wall, 190 mm, within: 5 mm);
    export const strong_enough = t.at_most(abs(arm.holding[0]), 0.8 [N*m],
                                           method: "worst_case_linear");
}
```

```text
$ veyra test desk_robot.vey -v
PASS    checks.clears: 191.405 mm is at least 150 mm
PASS    checks.near_target: 191.405 mm is within 190 mm ± 5 mm
PASS    checks.strong_enough: 0.101989 N·m is at most 0.8 N·m
3 tests: 3 passed, 0 failed, 0 unknown
```

Every check is **pass**, **fail** or **unknown**, and unknown is never counted as a pass. A finite-element study
whose mesh has not converged, for example, gives unknown. A check on a toleranced value must name its `method`:
`"worst_case_linear"`, `"rss"` or `"interval"`.

### A controller (`@control`)

A controller runs on a board at a fixed rate. Its state is explicit: each tick takes the state and the input, and
returns the next state and a command. This one moves both of the arm's joints toward their targets, at most
1.5 deg per tick each; `fw.body` below needs its command to be a record with one angle per joint.

```veyra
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
- **Faults on the board.** Where the host stops with an error, the board calls `veyra::fault` (define
  `VEYRA_FAULT_HANDLER` to stop the motors) and carries on with 0: an Int overflow, a division by zero, an index out of
  range, and a function of a number outside its domain (`sqrt` or `ln` of a negative, `asin(2)`, `tan(90 deg)`, a
  power or `exp` that is not finite). `sin` and `cos` come from the board's own maths library, so for angles of
  millions of turns they can differ from the host's in the last few digits.
- **Compiling.** `veyra compile` turns the controller into C++. A number computed on the host, such as a gain from
  `bal.lqr(...)`, can be used in the tick through a constant, and is compiled in as its value. The C++ is written by
  the compiler written in Veyra; `--python` uses the Python back end instead (it is also used, by itself, for such a
  host-computed number, until the evaluator is written in Veyra).

### Wiring and firmware (`@device`)

A `@device` module binds each joint to a motor and generates the firmware. Here, a two-joint arm on an Arduino Uno
with stepper motors:

```veyra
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
- **Build output.** `veyra build` writes a PlatformIO project for the board and a Python client for the computer
  that sends it commands.

## 13. Choosing a value with `choose`

`choose` lets the compiler pick a design value from candidates, subject to constraints:

```veyra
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
$ veyra resolve gear.vey
ratio = 4  (list, 5 candidates, 2 feasible; minimizing ratio = 4)
$ veyra eval gear.vey
ratio  = 4
output = 3.2 N·m
```

- **Recording.** `veyra resolve` searches the candidates and records the answer in `veyra.choices` next to the file.
  Until then, using the value is `CHOICE_UNRESOLVED`.
- **Stale answers.** If you later change something the answer depends on, the recorded choice is reported as stale
  rather than silently reused.
- **Ranges.** A range of candidates is written `choose in 1..10`.

## 14. Beyond serial arms

Arms are chains of joints, but Veyra describes other machines in the same way: a delta robot (three arms in
parallel), a mecanum base (wheels that roll sideways), and a legged robot (a tree: one branch per leg).

```veyra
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
| `std.grip`, `std.safety` | Grippers and tool changers; collaborative robots beside people | `@mechanics` |
| `std.cable`, `std.continuum` | Cable robots; bending trunks and snakes | `@mechanics` |
| `std.balance`, `std.humanoid` | Self-balancers; humanoids (whole bodies, balance against a push) | `@mechanics` |
| `std.naval`, `std.medical` | Underwater housings, tethers and boats; surgical ports and exoskeletons | `@mechanics` |
| `std.aerial` | Multirotors | any |
| `std.fleet` | Fleets of mobile robots: charging and scheduling | `@navigate` |
| `std.ftc`, `std.frc` | FIRST Tech Challenge and FIRST Robotics Competition robots | any |
| `std.board`, `std.drawing` | Circuit boards; drawings with GD&T | `@electrical`, `@cad` |
| `std.wiring` | Wires and servo cables routed through the CAD: channels, ties, splices and plugs, WAGO connectors, joints crossed, cut lists, wiring maps | `@cad` |

The `examples/` folder has a checked file for each.

## 15. A controller that remembers: PID

A controller often needs history: an integral of the error, the last measurement. It keeps them in its `State`
record, which each tick receives and returns, so nothing is hidden in globals.

```veyra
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

A design is worked out once; a **program** runs and acts on the world. `veyra run tool.vey a b` calls the file's `main` with `["a", "b"]`, and what `main` returns is the exit code. The program is built by the native compiler the first time and run (`--python` runs it in the Python evaluator). `std.io` reads and writes files and prints, only inside a program:

```veyra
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
  and any missing parents) and `io.remove` (a file; one not there is fine) give a `Result`: a missing file is an `err` you handle. `io.exists(path)` is a Bool; `io.print(line)` and `io.print_error(line)` write a line; `io.utc_now()` is the time now in UTC as
  Text, ISO 8601 to the second (`2026-12-10T18:04:05+00:00`); `io.working_folder()` is the folder the program was started in, as a whole path; `io.program_folder()` is the folder the running program is in (its source's under `--python`), for files shipped beside it; `io.env(name)` is an environment variable as Text, `""` when it is not set.
- The standard input and output as a stream, for a program that talks to another (a language server):
  `io.read_line()` is the next line of the input without its line end, and `io.read_input(count)` that many bytes
  of it as UTF-8 text, each a `Result` that is an `err` at the end of the input; `io.write(text)` writes text as it
  is, with no line end added; `io.watch_process(id)` ends the program (exit 0) when process `id` ends.
- `io.run(program, args: ["-v"], input: "...", limit: 30 s)` runs another program and gives a
  `Result<ProgramRun, Text>`: its `.status`, `.output` and `.errors`, or an `err` when it cannot be started
  or runs past its limit (60 s if none is given), when it is stopped with everything it started. `folder:` runs it in
  that folder (its working folder) instead of the program's own.
- `io.run_attached(program, args: [...])` runs another program on this one's own input, output and errors (what it
  prints appears as it prints it) and gives a `Result<Int, Text>`: its exit status when it ends, or an `err` when it
  cannot be started. It has no time limit; `folder:` works as for `io.run`. A command-line tool uses it to start
  a program the user waits on (Veyra's own `veyra run` does).
- `io.call_library(library, function, input, folders)` calls a function of a shared library built for Veyra (one
  shaped `char* f(const char* in, size_t* n)`, its result released by the library's `vy_ffi_release`) with a text,
  and gives a `Result<Text, Text>`: what the function wrote, or an `err` when the library cannot be loaded or has no
  such function. `folders` are searched for the libraries it loads. The evaluator written in Veyra calls an
  `@native` module's C functions through it; a program rarely needs it.
- A call can stand alone as a statement when you want what it does, not its value: `io.print(line);`. A
  `Result` cannot be dropped that way, because it may say something failed.
- `std.io` in a constant is an error, and so is reaching it while a design is built or tested.
- `veyra compile tool.vey --program` builds the same program into a native executable, which runs much faster
  and behaves the same. It is built by the compiler written in Veyra, which compiled itself. It stops where
  `veyra run` stops, with the same error: a number that is not finite, `sqrt` of a negative, recursion too deep.
  A program ported from code that relies on IEEE numbers (an infinity or a NaN handed on and tested for) can say
  `ieee_floats = 1` under `[limits]` in its `veyra.toml`; the compiler written in Veyra does.

## 15c. Outside tools from a design: `std.tool` and `File`

A library that drives an outside tool (a synthesizer, a mesher, a solver) is written in Veyra with `std.tool`.
Unlike `std.io`, it may be used in a constant: a run depends only on what it is given, so the same inputs give
the same run, and a run is not repeated.

```veyra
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
- `std.chip` is written this way (`src/veyra/stdlib/chip.vey`), and so is `std.elastic`: a `std.solid` part
  (section 15d) meshed and solved by CalculiX, fixed on one face and pushed on another:
  `elastic.static(part, mesh: 4 mm, modulus: 200 GPa, poisson: 0.3, fixed: "x_min", loaded: "x_max",
  force: [0 N, 0 N, -100 N])` gives `.max_displacement`, `.max_stress` (von Mises) and `.load_displacement`.
  A face is the side of the part's bounding box it lies on (`"x_min"` to `"z_max"`).

## 15d. Calling C: `@native`

Veyra calls C and C++ libraries through an `@native` module, which lists the functions it uses with their Veyra
types.

```veyra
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
        io.print(shim.greet("Veyra"));
        return 0;
    }
}
```

- A function with no body in an `@native` module is a C function with that name. Functions with bodies
  beside it are ordinary Veyra.
- What crosses: `Scalar` is a C `double`, `Int` an `int64_t`, `Bool` a `bool`, and `Text` a UTF-8
  `const char*` (a returned one is copied; the library keeps its own). Anything else is
  `NATIVE_TYPE_UNSUPPORTED`.
- `header:` is `"<cmath>"` for a header the compiler has, or a file next to the source: a `.h` file is a C
  header, a `.hpp` file a C++ one. With no header, each C function gets a prototype from its Veyra types.
- `sources:` are compiled with the program (`.c` files as C), `libraries: ["m"]` are linked, and
  `include:` and `library_paths:` are folders for the compiler and linker.
- `veyra compile --program` builds it into a program. A constant and `veyra run` call the same functions:
  the module's C code is built once into a library (a few seconds, the first time) and called with the same
  values. C code that does not build is `NATIVE_BUILD_FAILED`. `veyra compile --python` cannot call C.

With a C header (a `.h` file, beside the source or `"<lib.h>"`), the C function's own types are read from it, so a C function can also take arrays and give more than one result:

```veyra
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

```veyra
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
- It needs Gmsh: `veyra setup gmsh` fetches it from gmsh.info and puts its C header and library in the
  Veyra home's `c` folder. Both compilers search that folder for every `@native` module.

## 15e. Extension packages: a domain of your own

A package can add a domain that other packages import like a standard one. Its `veyra.toml` has an `[extension]`
section, and its plugin is a Veyra file:

```toml
[extension]
plugin = "plugin/routing.vey"        # written in Veyra
namespaces = ["routing"]             # imported as <dependency>.routing
annotation = "mechanics"             # only @mechanics modules may import it ("*": any module)
language = ">=0.5, <1.0"             # the Veyra versions it works with
effects = ["geometry", "file-output"]
```

```veyra
module tendon_plugin {
    export @mechanics module routing {             // one exported module per namespace, with that annotation
        export record Route<F: frame> { points: Array<Point<F>>; length: Length; }
        export fn route<F: frame>(through: Array<Point<F>>) -> Route<F> {
            require(len(through) >= 2, "a tendon route needs at least its two ends");
            return Route(points: through, length: sum([distance(through[i], through[i + 1]) for i in 0..len(through) - 1]));
        }
        /// The backend: each file's suffix and text, for `veyra build`.
        export fn lower<F: frame>(route: Route<F>, profile: Text) -> Map<Text, Text> =
            [".tendon.csv": join([text(p.x / 1 mm) + "," + text(p.y / 1 mm) + "," + text(p.z / 1 mm) for p in route.points], "\n") + "\n"];
    }
}
```

- **Using it.** A package that depends on it writes `import tendon.routing as tr;` inside an `@mechanics` module.
- **Activation.** Depending on a package never runs its plugin. `veyra extension activate tendon` allows this exact
  file (by its SHA-256); after any edit it must be activated again. `veyra extension list` shows each plugin's
  effects and whether it is active.
- **Building.** `veyra build` lowers every exported record of a type whose module exports `lower`; the files are
  written all together or not at all.
- A plugin can also be a Python file (`plugin = "plugin/x.py"`), the older form; only the Python compiler runs it.

## 16. What `veyra build` writes

| From | Files |
| --- | --- |
| `@cad` parts | STEP, STL and 3MF (`--format step,stl,3mf`) |
| `@fabricate(process: cnc)` jobs | G-code (`.nc`) and a setup sheet (`.setup.md`) |
| `@fabricate(process: laser)` jobs | SVG and DXF cut files |
| `@fabricate(process: print3d)` jobs | Print files through a slicer |
| Robots for simulation | MuJoCo MJCF (`.xml`), URDF, and SDF for Gazebo |
| `std.firmware` | PlatformIO projects for arms, gloves, robot bodies, flight boards and engine ECUs (`pio run -t upload` to flash), and a Python client for the brain |
| ROS 2 and FTC | A ROS 2 package; Java OpModes for the FTC SDK |
| `std.bom` | A bill of materials (CSV and Markdown) |
| `std.visualize`, simulation runs | SVG plots, CSV traces |
| `std.drawing` drawings | An SVG drawing: three views, datums, feature control frames, a hole table |
| `drw.blueprint` / `drw.drawing_set` | A fully dimensioned sheet (views, section A-A, isometric, callouts) as SVG and PDF; a set as one PDF |
| `drw.assembly_drawing` | An assembly ballooned with its parts list, and exploded: two sheets |
| `std.schematic` schematics | A KiCad schematic and project, read back by KiCad before it is written |
| `std.board` boards | A KiCad board and project; with KiCad installed, Gerber and drill files and a zip for a fab house |
| Extension records | The files its plugin's `lower` gives (section 15e) |

A schematic is written with `std.schematic`: parts from KiCad's own libraries, nets by pin (`"U1.VI"`), every
pin in a net or declared unused, and KiCad's netlist of the result checked against it. A circuit board can be laid
out in Veyra with `std.board` (parts, tracks, vias and holes, checked for clearance and
for track widths against each net's current), or designed in KiCad and read with `std.pcb` to check it against the
mechanics. A board can take its parts and nets from the schematic (`brd.board(schematic: s, places: [...])`), with KiCad's
real footprints and tracks routed pad to pad; KiCad's parity check confirms the board is the schematic.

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

When the checker reports an error, its code (`TYPE_UNIT_MISMATCH`, `MATCH_NOT_EXHAUSTIVE`, …) can be looked up with
`veyra explain CODE`, and most messages include a `help:` line saying exactly what to write.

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

`module` `import` `export` `const` `var` `fn` `record` `enum` `as` `return` `if` `else` `for` `match` `true` `false`
`none` `choose`

Words with a meaning only in place, usable as names elsewhere: `frame` `clock` `quantity` `in` `tol` `to`
`minimizing` `maximizing` `subject` `with` `require`.

### Declarations at a glance

```veyra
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
