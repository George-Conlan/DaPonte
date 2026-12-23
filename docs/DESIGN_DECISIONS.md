# Design decisions

Each entry records what was decided, why, what else was considered, and what it costs. Interviewers and reviewers will ask "why did you do it this way?". You should be able to answer every entry here without notes, and rewrite it in your own words where you disagree or understand it differently. Add a new entry whenever a decision is made.

---

### D1. Units and quantity kinds are part of the type system
**Decision.** Every quantity has a physical dimension (length, mass, time…) and, where needed, a *kind* (torque vs energy, angle vs plain number).
**Why.** Unit and kind mix-ups are common, silent and physically dangerous; see benchmark fixtures 01–06, 10 and 11. Catching them before run time is Da Ponte's most basic promise.
**Alternatives.** A units library in an existing language, such as Python's `pint`. It checks at run time, only on the lines that execute, and cannot tell torque from energy because both are N·m.
**Cost.** Users must write units, and some correct code needs explicit conversions such as `radians(angle)`.

### D2. Angle is a kind of dimensionless number, not its own dimension
**Decision.** `30 deg` is dimensionless with kind `angle`. `cos()` requires an angle, and turning an angle into a plain number requires `radians()`.
**Why.** In SI, radians are dimensionless: a radian is arc length divided by radius. Making angle a full dimension breaks real formulas such as arc length = radius × angle. Ignoring angles entirely lets "cos of 30 meaning degrees" through (fixture 02).
**Alternatives.** Angle as an eighth base dimension, as the v0.1 prototype did. It is simpler but breaks those physics identities.
**Cost.** The rules for mixing an angle with a plain number need explaining.

### D3. Tolerances are values, propagated by linearization
**Decision.** `220 mm ± 0.15 mm` is a value. Arithmetic carries each source tolerance's contribution, computed with derivatives at the nominal point. Results are reported as worst-case linear and RSS, with each source's share.
**Why.** Engineers do tolerance stack-ups by hand in spreadsheets, and it is error-prone. Tracking *which* source contributes lets Da Ponte answer "what should I tighten?" (in the example, shoulder play is about 99%).
**Alternatives.** Interval arithmetic (guaranteed bounds, but often far too pessimistic) or Monte Carlo (accurate, but slow and random). Both are listed in spec 6.8 for later.
**Cost.** Linearization is an approximation. Large tolerances on very nonlinear functions can be wrong, so `upper()` and `lower()` are labeled as linear estimates.

### D4. Comparing a toleranced value is an error
**Decision.** `bore < 12.1 mm` is rejected when `bore` has a tolerance. You must write `upper(bore) < 12.1 mm` or `nominal(bore) < 12.1 mm`.
**Why.** "Is 12 ± 0.2 mm less than 12.1 mm?" has no single answer. Forcing the choice is the whole point (fixture 07).
**Cost.** It takes a few more characters to write.

### D5. Domains are annotations on modules, not separate languages
**Decision.** One grammar for everything. `@cad`, `@mechanics` and the rest choose which operations a module may use.
**Why.** One parser, one type system and one set of error messages, and values flow between domains without translation. That shared flow is the product.
**Alternatives.** Separate DSLs per domain, which is how CAD, CAM and robot code work today, and is the problem being solved.
**Cost.** The core language must be general enough for every domain.

### D6. 20 annotations, not 38
**Decision.** Closely related domains were merged, and the distinctions moved into library namespaces or arguments.
**Why.** Each annotation is a separate backend to build. Fewer, broader domains are learnable and buildable; nothing was lost, because the contracts moved into libraries.
**Cost.** Some modules mix concerns, for example kinematics and dynamics both under `@mechanics`.
**Later (2026-12-08).** A 21st annotation, the role `@native` (item 178j), was added by the owner's choice: a module
whose body-less functions are C functions says so on its first line, which is clearer than arguments on `@library`.

### D7. Unsupported features are errors, never silently ignored
**Decision.** Using `@cad` in this build reports `ANNOTATION_NOT_YET_SUPPORTED`; it does not quietly do nothing.
**Why.** A robotics tool that accepts your request and silently skips it produces false confidence, which is worse than an error.

### D8. Records use named fields only
**Decision.** `Link(length: 180 mm, mass: 84 g)`; positional field values are rejected.
**Why.** With units, swapped positional arguments of the same unit, such as two lengths, would still type-check. Names prevent that, and adding a field later cannot silently shift meanings.
**Cost.** It is more verbose.

### D9. Records and functions are "tolerance-transparent"; declared constants are not
**Decision.** A function parameter declared `Length` accepts a toleranced length and keeps the tolerance. A constant declared `Length` rejects one.
**Why.** Functions are reusable math and should not lose information. A declared constant type is an explicit statement by the author, so a mismatch is probably a mistake.

### D10. Reference implementation in Python
**Decision.** The compiler is written in Python, and a later real-time device runtime may use Rust.
**Why.** The CAD (Open CASCADE via CadQuery) and physics (MuJoCo) libraries Da Ponte must connect to have mature Python bindings. Development speed matters most while the language is changing.
**Alternatives.** Rust (fast, but hard to connect to CAD) or C++ (direct library access, but slow to develop and memory-unsafe).
**Cost.** The compiler is slower, and users need Python installed. Revisit when speed or distribution becomes the bottleneck.

### D11. Unit symbols are ordinary names, except right after a number
**Decision (revised).** `m`, `s`, `g`, `A` and other unit symbols can be used as names. An identifier written directly after a number is always a unit: `2 m` is two metres. If a name with that spelling is in scope, Da Ponte warns (`UNIT_SHADOWS_NAME`) and suggests `2 * m`.
**Why it changed.** The first version reserved unit symbols entirely. While building Da Ponte, the authors hit that rule seven times with natural names (`m` for mass, `s` for speed, `g` for an alias, `A` for a transform). A rule that experienced users keep tripping over is a usability bug.
**Why this version is safe.** The unit reading depends only on position (after a number), so the meaning of `180 m` can never change. The warning covers the one surprising case.

---

## Prior art: what is new and what isn't

Be precise about this in any write-up; spec Section 22 has the references.

- **Not new:** units in types (F#, Rust's `uom`, `pint`), robot compilers that generate CAD, electronics and code together (MIT Robot Compiler, UCLA RoCo), CAD to simulation export (onshape-to-robot).
- **Da Ponte's proposed contribution:** one language in which design, manufacturing, simulation and motion share typed values, with **tolerances and provenance as first-class types** and **impact analysis across all of them**. Each technique has precedent; the combination, applied to real robot revisions and *measured*, is the claim to test.
