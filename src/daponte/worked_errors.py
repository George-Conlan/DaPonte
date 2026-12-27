"""Worked errors (roadmap item 177): for each diagnostic code, a short program that raises it and the same program
fixed, shown by `daponte explain CODE`. Each pair is a module body (wrapped in `module demo { ... }`); a test checks
that the broken one reports exactly its code and the fixed one reports nothing.

    EXAMPLES[code] = (what the fix does, broken body, fixed body)

A code only a project shows (its manifest, its dependencies, its files) has the broken and fixed project instead:
each a dict of files by path (`daponte.toml`, `src/main.dp`, ...), full sources, checked from src/main.dp.

A code about `choose` is checked as a user meets it: after `daponte resolve` has searched and recorded the picks
(the codes in RESOLVED).
"""

from __future__ import annotations


def source(body: str) -> str:
    return "module demo {\n" + "\n".join("    " + line for line in body.split("\n")) + "\n}\n"


EXAMPLES: dict[str, tuple[str, str, str]] = {
    # ---- syntax and names
    "SYNTAX_ERROR": (
        "end each declaration with a semicolon",
        "const gap = 2 mm\nconst width = 40 mm;",
        "const gap = 2 mm;\nconst width = 40 mm;"),
    "UNIT_UNKNOWN": (
        "use a unit Da Ponte knows (mm, not mms)",
        "const gap = 2 mms;",
        "const gap = 2 mm;"),
    "UNIT_WITHOUT_VALUE": (
        "a quantity needs a number in front of its unit",
        "const step = mm;",
        "const step = 1 mm;"),
    "QUANTITY_RAISED": (
        "put the unit and its power in brackets",
        "const plate = 0.004 m^2;",
        "const plate = 0.004 [m^2];"),
    "ANGLE_NEAR_PI": (
        "write the angle exactly, in degrees",
        "const joint_limit = 3.1416 rad;",
        "const joint_limit = 180 deg;"),
    "ANGLE_CONVERTED_BY_HAND": (
        "drop the factor: an Angle already carries its unit",
        "const x = 0.5;\nconst y = 0.2;\nconst heading: Angle = atan(y / x) * 180 / 3.141592653589793;",
        "const x = 0.5;\nconst y = 0.2;\nconst heading: Angle = atan(y / x);"),
    "QUANTITY_EQUALITY_EXACT": (
        "compare within a bound: lengths worked out two ways differ in the last digit",
        "const sum = 100 mm + 200 mm;\nconst same = sum == 300 mm;",
        "const sum = 100 mm + 200 mm;\nconst same = abs(sum - 300 mm) < 1 um;"),
    "UNIT_LETTER_CASE": (
        "write mm with a small m: Mm is a megametre, a million metres",
        "const width = 40 mm;\nconst depth = 12 Mm;",
        "const width = 40 mm;\nconst depth = 12 mm;"),
    "UNIT_SHADOWS_NAME": (
        "write the multiplication out: 2 m means two metres, not two times a constant named m",
        "const m = 3;\nconst x = 2 m;",
        "const m = 3;\nconst x = 2 * m;"),
    "NAME_UNDEFINED": (
        "declare the name before using it (or fix its spelling)",
        "const total = widht + 2 mm;",
        "const width = 40 mm;\nconst total = width + 2 mm;"),
    "MEMBER_UNDEFINED": (
        "use a field the record has",
        "record Bolt { length: Length; }\nconst b = Bolt(length: 20 mm);\nconst d = b.diameter;",
        "record Bolt { length: Length; diameter: Length; }\nconst b = Bolt(length: 20 mm, diameter: 3 mm);\n"
        "const d = b.diameter;"),
    "DUPLICATE_DECLARATION": (
        "give each declaration its own name",
        "const gap = 2 mm;\nconst gap = 3 mm;",
        "const gap = 2 mm;\nconst wide_gap = 3 mm;"),
    "VAR_NOT_ALLOWED": (
        "modules hold constants; a var belongs inside a function",
        "var count = 0;",
        "fn count_to(n: Int) -> Int {\n    var count = 0;\n    for i in 0..n { count = count + 1; }\n"
        "    return count;\n}\nconst count = count_to(3);"),
    "LOCAL_FN_CAPTURES_VAR": (
        "pass the changing value in as a parameter",
        "fn total(xs: Array<Int>) -> Int {\n    var sum = 0;\n    fn add(x: Int) -> Int = sum + x;\n"
        "    for x in xs { sum = add(x); }\n    return sum;\n}",
        "fn total(xs: Array<Int>) -> Int {\n    var sum = 0;\n    fn add(so_far: Int, x: Int) -> Int = so_far + x;\n"
        "    for x in xs { sum = add(sum, x); }\n    return sum;\n}"),
    "LOCAL_FN_GENERIC": (
        "declare a generic function at module level",
        "fn pick(a: Int) -> Int {\n    fn first<T>(x: T, y: T) -> T = x;\n    return first(a, 2);\n}",
        "fn first<T>(x: T, y: T) -> T = x;\nfn pick(a: Int) -> Int = first(a, 2);"),
    "RETURN_MISSING": (
        "return a value on every path",
        "fn sign(x: Int) -> Int {\n    if x > 0 { return 1; }\n    if x < 0 { return -1; }\n}",
        "fn sign(x: Int) -> Int {\n    if x > 0 { return 1; }\n    if x < 0 { return -1; }\n    return 0;\n}"),
    "STATEMENT_UNREACHABLE": (
        "remove what comes after the return",
        "fn half(x: Int) -> Scalar {\n    return x / 2;\n    const unused = x;\n}",
        "fn half(x: Int) -> Scalar {\n    return x / 2;\n}"),
    "LOOP_CONTROL_OUTSIDE_LOOP": (
        "leave the function with return",
        "fn clip(x: Int) -> Int {\n    if x > 10 { break; }\n    return x;\n}",
        "fn clip(x: Int) -> Int {\n    if x > 10 { return 10; }\n    return x;\n}"),
    "FUNCTION_VALUE_UNSUPPORTED": (
        "pass a function with definite types",
        "fn same<T>(x: T) -> T = x;\nfn twice(f: fn(Int) -> Int, x: Int) -> Int = f(f(x));\nconst four = twice(same, 4);",
        "fn same(x: Int) -> Int = x;\nfn twice(f: fn(Int) -> Int, x: Int) -> Int = f(f(x));\nconst four = twice(same, 4);"),
    "ASSIGN_TO_CONST": (
        "declare it with var to change it",
        "fn twice(x: Int) -> Int {\n    const y = x;\n    y = y * 2;\n    return y;\n}",
        "fn twice(x: Int) -> Int {\n    var y = x;\n    y = y * 2;\n    return y;\n}"),
    "CONST_CYCLE": (
        "break the circle: one of the values must be given, not computed from the other",
        "const a = b + 1 mm;\nconst b = a + 1 mm;",
        "const a = 10 mm;\nconst b = a + 1 mm;"),
    "RECORD_RECURSIVE": (
        "a record cannot hold itself; hold a list of its parts instead",
        "record Link { length: Length; next: Link; }",
        "record Link { length: Length; }\nrecord Chain { links: Array<Link>; }"),
    "ENUM_NO_BASE": (
        "an enum that holds itself needs one variant that does not, or no value of it can be built",
        "enum Expr { negate(inner: Expr), binary(left: Expr, right: Expr) }",
        "enum Expr { number(value: Scalar), negate(inner: Expr), binary(left: Expr, right: Expr) }"),
    "NOT_CALLABLE": (
        "only functions are called; a constant is used as it is",
        "const gap = 2 mm;\nconst g = gap(1);",
        "const gap = 2 mm;\nconst g = gap;"),
    # ---- types, units and kinds
    "TYPE_MISMATCH": (
        "give a value of the type the declaration states",
        "const ok: Bool = 3 mm;",
        "const ok: Bool = 3 mm > 2 mm;"),
    "TYPE_UNIT_MISMATCH": (
        "add lengths to lengths: a time cannot be added to a length",
        "const total = 2 mm + 3 s;",
        "const total = 2 mm + 3 mm;"),
    "TYPE_KIND_MISMATCH": (
        "torque and energy share units (N m) but are different things: declare the kind you mean",
        "const t: Torque = energy(2 [N*m]);",
        "const t: Torque = torque(2 [N*m]);"),
    "TYPE_UNKNOWN": (
        "use a type Da Ponte has",
        "const gap: Lenght = 2 mm;",
        "const gap: Length = 2 mm;"),
    "EXPONENT_NOT_CONSTANT": (
        "a power of a quantity must be a written number, so its unit is known",
        "const n = 2;\nconst area = (3 mm) ^ n;",
        "const area = (3 mm) ^ 2;"),
    "ARGUMENT_COUNT": (
        "give the function as many values as it takes",
        "fn double(x: Length) -> Length = 2 * x;\nconst d = double(1 mm, 2 mm);",
        "fn double(x: Length) -> Length = 2 * x;\nconst d = double(1 mm);"),
    "ARGUMENT_MISSING": (
        "give every field a record needs",
        "record Bolt { length: Length; diameter: Length; }\nconst b = Bolt(length: 20 mm);",
        "record Bolt { length: Length; diameter: Length; }\nconst b = Bolt(length: 20 mm, diameter: 3 mm);"),
    "ARGUMENT_UNKNOWN": (
        "name the parameters the function has",
        "fn gap(width: Length = 40 mm) -> Length = width / 10;\nconst g = gap(wide: 30 mm);",
        "fn gap(width: Length = 40 mm) -> Length = width / 10;\nconst g = gap(width: 30 mm);"),
    "ARGUMENT_DUPLICATE": (
        "give each argument once",
        "fn gap(width: Length) -> Length = width / 10;\nconst g = gap(width: 40 mm, width: 30 mm);",
        "fn gap(width: Length) -> Length = width / 10;\nconst g = gap(width: 40 mm);"),
    "ARGUMENT_UNNAMED": (
        "a record's fields are given by name",
        "record Bolt { length: Length; }\nconst b = Bolt(20 mm);",
        "record Bolt { length: Length; }\nconst b = Bolt(length: 20 mm);"),
    "MATCH_NOT_EXHAUSTIVE": (
        "handle every case, or end with _ => for the rest",
        "fn or_zero(o: Option<Length>) -> Length = match o { some(x) => x };",
        "fn or_zero(o: Option<Length>) -> Length = match o { some(x) => x, none => 0 mm };"),
    "MATCH_ARM_UNREACHABLE": (
        "put the specific cases before _, which catches everything after it",
        "fn or_zero(o: Option<Length>) -> Length = match o { _ => 0 mm, some(x) => x };",
        "fn or_zero(o: Option<Length>) -> Length = match o { some(x) => x, _ => 0 mm };"),
    "GENERIC_PARAM_UNUSED": (
        "use the type parameter in a parameter, so a call can tell what it is",
        "fn first_of<T>(n: Int) -> Int = n;",
        "fn same<T>(x: T) -> T = x;"),
    "DOC_COMMENT_DETACHED": (
        "a /// comment documents the declaration right after it; put it there, or make it a // comment",
        "const gap = 2 mm;\n/// Nothing follows this.",
        "/// The clearance each side.\nconst gap = 2 mm;"),
    "LOOP_BOUND_INVALID": (
        "loop over whole numbers: round a measured count first",
        "fn sum_to(n: Scalar) -> Int {\n    var s = 0;\n    for i in 0..n { s = s + i; }\n    return s;\n}",
        "fn sum_to(n: Int) -> Int {\n    var s = 0;\n    for i in 0..n { s = s + i; }\n    return s;\n}"),
    # ---- tolerances
    "TOLERANCE_NESTED": (
        "a value takes one tolerance",
        "const d = (10 mm ± 0.1 mm) ± 0.1 mm;",
        "const d = 10 mm ± 0.2 mm;"),
    "TOLERANCE_INVALID": (
        "a deviation is a size, never negative",
        "const d = 10 mm ± -0.1 mm;",
        "const d = 10 mm ± 0.1 mm;"),
    # ---- modules, annotations and domains
    "PRIVATE_SYMBOL": (
        "export what other modules use",
        "module parts { const gap = 2 mm; }\nconst g = parts.gap;",
        "module parts { export const gap = 2 mm; }\nconst g = parts.gap;"),
    "MODULE_UNKNOWN": (
        "import a standard module that exists",
        "@cad module p { import std.kad as cad; }",
        "@cad module p { import std.cad as cad; }"),
    "DOMAIN_CAPABILITY_REQUIRED": (
        "put CAD in a @cad module",
        "module p { import std.cad as cad; export const b = cad.box([10 mm, 10 mm, 10 mm]); }",
        "@cad module p { import std.cad as cad; export const b = cad.box([10 mm, 10 mm, 10 mm]); }"),
    "ANNOTATION_UNKNOWN": (
        "use an annotation Da Ponte has",
        "@kad module p { }",
        "@cad module p { }"),
    "ANNOTATION_CONFLICT": (
        "one domain to a module: split the CAD and the mechanics",
        "@cad @mechanics module p { }",
        "@cad module p { }\n@mechanics module q { }"),
    # ---- CAD and materials
    "CAD_INVALID": (
        "a part's sizes are positive",
        "@cad module p { import std.cad as cad; export const b = cad.box([10 mm, 0 mm, 10 mm]); }",
        "@cad module p { import std.cad as cad; export const b = cad.box([10 mm, 5 mm, 10 mm]); }"),
    "FEATURE_DUPLICATE": (
        "give each feature its own name",
        "@cad module p {\n    import std.cad as cad;\n    const b = cad.box([40 mm, 20 mm, 5 mm]);\n"
        "    const h = cad.hole(b, x: -10 mm, y: 0 mm, diameter: 3 mm, name: \"m3\");\n"
        "    export const plate = cad.hole(h, x: 10 mm, y: 0 mm, diameter: 3 mm, name: \"m3\");\n}",
        "@cad module p {\n    import std.cad as cad;\n    const b = cad.box([40 mm, 20 mm, 5 mm]);\n"
        "    const h = cad.hole(b, x: -10 mm, y: 0 mm, diameter: 3 mm, name: \"m3_left\");\n"
        "    export const plate = cad.hole(h, x: 10 mm, y: 0 mm, diameter: 3 mm, name: \"m3_right\");\n}"),
    "FEATURE_INVALID": (
        "put the hole inside the part (a box is centred on the origin)",
        "@cad module p {\n    import std.cad as cad;\n    const b = cad.box([40 mm, 20 mm, 5 mm]);\n"
        "    export const plate = cad.hole(b, x: 30 mm, y: 0 mm, diameter: 3 mm, name: \"m3\");\n}",
        "@cad module p {\n    import std.cad as cad;\n    const b = cad.box([40 mm, 20 mm, 5 mm]);\n"
        "    export const plate = cad.hole(b, x: 10 mm, y: 0 mm, diameter: 3 mm, name: \"m3\");\n}"),
    "MATERIAL_UNKNOWN": (
        "name a material in the table, or describe it with mat.material(...)",
        "@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n"
        "    export const b = mat.assign(cad.box([10 mm, 10 mm, 10 mm]), mat.named(\"unobtainium\"));\n}",
        "@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n"
        "    export const b = mat.assign(cad.box([10 mm, 10 mm, 10 mm]), mat.named(\"petg\"));\n}"),
    # ---- frames and geometry
    "FRAME_UNKNOWN": (
        "name a frame that is declared (spelling counts)",
        "frame table;\nconst p: Point<tabel> = point(1 m, 2 m, 0 m, frame: table);",
        "frame table;\nconst p: Point<table> = point(1 m, 2 m, 0 m, frame: table);"),
    "FRAME_TRANSFORM_REQUIRED": (
        "points in different frames meet only through a transform: say where one frame is in the other",
        "frame table;\nframe camera;\nconst a = point(1 m, 0 m, 0 m, frame: table);\n"
        "const b = point(0 m, 1 m, 0 m, frame: camera);\nconst d = distance(a, b);",
        "frame table;\nframe camera;\nconst a = point(1 m, 0 m, 0 m, frame: table);\n"
        "const b = point(0 m, 1 m, 0 m, frame: table);\nconst d = distance(a, b);"),
    "GEOMETRY_INVALID": (
        "a point plus a vector is a point; two points do not add",
        "frame table;\nconst a = point(1 m, 0 m, 0 m, frame: table);\nconst b = a + a;",
        "frame table;\nconst a = point(1 m, 0 m, 0 m, frame: table);\n"
        "const b = a + vector(1 m, 0 m, 0 m, frame: table);"),
    "DIRECTION_ZERO": (
        "a direction needs a length to point along",
        "frame table;\nconst up = direction(0, 0, 0, frame: table);",
        "frame table;\nconst up = direction(0, 0, 1, frame: table);"),
    "QUATERNION_NOT_UNIT": (
        "write a unit quaternion, or say normalize: true",
        "const q = quaternion(w: 2, x: 0, y: 0, z: 0);",
        "const q = quaternion(w: 2, x: 0, y: 0, z: 0, normalize: true);"),
    "EULER_CONVENTION_INVALID": (
        "name the axes and whether they turn with the body",
        "const r = euler(convention: \"xyz\", angles: [10 deg, 0 deg, 0 deg]);",
        "const r = euler(convention: \"zyx-intrinsic\", angles: [10 deg, 0 deg, 0 deg]);"),
    # ---- tolerances and provenance
    "TOLERANCE_DROPPED": (
        "say which end of the tolerance you mean: nominal, upper or lower",
        "const bore = 8 mm ± 0.05 mm;\nconst n: Length = round(bore / 1 mm) * 1 mm;",
        "const bore = 8 mm ± 0.05 mm;\nconst n: Length = round(nominal(bore) / 1 mm) * 1 mm;"),
    "PROVENANCE_SOURCE_MISSING": (
        "say where a catalog value comes from",
        "const torque = catalog(2.5 [N*m]);",
        "const torque = catalog(2.5 [N*m], source: \"maker's datasheet, rev C\");"),
    # ---- numbers and evaluation
    "NUMERIC_DIVISION_BY_ZERO": (
        "divide by something that cannot be zero",
        "const per = 10 mm / 0;",
        "const per = 10 mm / 4;"),
    "REQUIREMENT_FAILED": (
        "call the function with a value it accepts",
        "fn bore(d: Length) -> Length {\n    require(d > 0 mm, \"a bore needs a size\");\n    return d;\n}\n"
        "const b = bore(0 mm);",
        "fn bore(d: Length) -> Length {\n    require(d > 0 mm, \"a bore needs a size\");\n    return d;\n}\n"
        "const b = bore(8 mm);"),
    "UNKNOWN_DIAGNOSTIC_CODE": (
        "name a code Da Ponte has, or leave code: out",
        "fn bore(d: Length) -> Length {\n    require(d > 0 mm, \"a bore needs a size\", code: \"NO_SUCH_CODE\");\n"
        "    return d;\n}",
        "fn bore(d: Length) -> Length {\n    require(d > 0 mm, \"a bore needs a size\");\n    return d;\n}"),
    "NUMERIC_DOMAIN": (
        "keep asin and acos within -1 to 1",
        "const a = asin(1.5);",
        "const a = asin(0.5);"),
    "INT_OVERFLOW": (
        "an Int holds up to 9223372036854775807; use a Scalar for bigger numbers",
        "const big = 99999999999999999999;",
        "const big = 99999999999999999999.0;"),
    "INDEX_OUT_OF_RANGE": (
        "index within the list (it starts at 0), or take get(xs, i), which is an Option",
        "const xs = [1 mm, 2 mm];\nconst third = xs[2];",
        "const xs = [1 mm, 2 mm];\nconst second = xs[1];"),
    "RESULT_UNUSED": (
        "a Result says whether something worked: match it, or keep it in a constant",
        'import std.io as io;\nfn save(t: Text) -> Int {\n    io.write_text("out.txt", t);\n    return 0;\n}',
        'import std.io as io;\nfn save(t: Text) -> Int = match io.write_text("out.txt", t) { ok(n) => n, err(_) => -1 };'),
    "IO_OUTSIDE_PROGRAM": (
        "read files inside a program's functions, run with `daponte run`, not in a constant",
        'import std.io as io;\nconst notes = io.read_text("notes.txt");',
        'import std.io as io;\nfn notes() -> Result<Text, Text> = io.read_text("notes.txt");'),
    "TEXT_INVALID": (
        "code() takes exactly one character; take one out of a longer text with t[i]",
        'const word = "Da Ponte";\nconst n = code(word);',
        'const word = "Da Ponte";\nconst n = code(word[0]);'),
    "EMPTY_LIST": (
        "check the list has something in it, or take first(xs), which is an Option",
        "const xs = [x for x in [1 mm, 2 mm] if x > 1 m];\nconst longest = max(xs);",
        "const xs = [x for x in [1 mm, 2 mm] if x > 1 mm];\nconst longest = max(xs);"),
}


def _arm(joints: str = "", use: str = "") -> str:
    """A two-joint arm in a @mechanics module, for the mechanics examples."""
    joints = joints or ('mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, '
                        'upper: 90 deg),\n        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], '
                        'lower: -120 deg, upper: 120 deg)')
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            f"    export const arm = mech.chain(base: base, joints: [\n        {joints}],\n"
            "        tool: [150 mm, 0 mm, 0 mm]);\n" + (f"    {use}\n" if use else "") + "}")


_GOOD = ('mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 90 deg),\n'
         '        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg)')

EXAMPLES.update({
    "AXIS_INVALID": (
        "a joint turns about x, y or z of its link",
        _arm(_GOOD.replace('axis: "y", offset: [200', 'axis: "w", offset: [200')),
        _arm(_GOOD)),
    "JOINT_DUPLICATE": (
        "give each joint its own name",
        _arm(_GOOD.replace('"elbow"', '"shoulder"')),
        _arm(_GOOD)),
    "JOINT_COUNT_MISMATCH": (
        "give one angle per joint",
        _arm(use="export const tip = mech.fk(arm, [10 deg, 20 deg, 30 deg]);"),
        _arm(use="export const tip = mech.fk(arm, [10 deg, 20 deg]);")),
    "JOINT_LIMIT": (
        "keep each angle within its joint's limits",
        _arm(use="export const tip = mech.fk(arm, [100 deg, 0 deg]);"),
        _arm(use="export const tip = mech.fk(arm, [60 deg, 0 deg]);")),
    "IK_UNREACHABLE": (
        "ask for a point within the arm's reach (here 450 mm from the shoulder at most)",
        _arm(use="export const q = mech.ik(arm, point(1 m, 0 m, 0.1 m, frame: base));"),
        _arm(use="export const q = mech.ik(arm, point(0.3 m, 0 m, 0.1 m, frame: base));")),
})


_CAD = "@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n    "

EXAMPLES.update({
    "MATERIAL_MISSING": (
        "assign a material before asking for a mass",
        _CAD + "export const m = mat.mass(cad.box([10 mm, 10 mm, 10 mm]));\n}",
        _CAD + "export const m = mat.mass(mat.assign(cad.box([10 mm, 10 mm, 10 mm]), mat.named(\"petg\")));\n}"),
    "EDGE_SELECTION_INVALID": (
        "name the edges to round: a side such as \"+z\", an axis such as \"|z\", or all",
        _CAD + "export const b = cad.fillet(cad.box([20 mm, 20 mm, 10 mm]), edges: \"sideways\", radius: 2 mm);\n}",
        _CAD + "export const b = cad.fillet(cad.box([20 mm, 20 mm, 10 mm]), edges: \"|z\", radius: 2 mm);\n}"),
    "PRINT_TOO_LARGE": (
        "make the part fit the printer's bed and height, or split it",
        "@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n"
        "    export const plate = mat.assign(cad.box([300 mm, 100 mm, 5 mm]), mat.named(\"petg\"));\n}\n"
        "@fabricate(process: print3d) module f {\n    import std.print3d as p3;\n"
        "    const mk = p3.printer(name: \"bench\", bed: [250 mm, 210 mm, 220 mm]);\n"
        "    export const job = p3.job(part: p.plate, printer: mk, settings: p3.settings(material: \"PETG\"));\n}",
        "@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n"
        "    export const plate = mat.assign(cad.box([200 mm, 100 mm, 5 mm]), mat.named(\"petg\"));\n}\n"
        "@fabricate(process: print3d) module f {\n    import std.print3d as p3;\n"
        "    const mk = p3.printer(name: \"bench\", bed: [250 mm, 210 mm, 220 mm]);\n"
        "    export const job = p3.job(part: p.plate, printer: mk, settings: p3.settings(material: \"PETG\"));\n}"),
})


EXAMPLES.update({
    "MODULE_NOT_A_VALUE": (
        "name the module's members where they are used",
        "module robot {\n    export module parts {\n        export const reach = 300 mm;\n    }\n    const p = parts;\n    export const arm = p.reach;\n}",
        "module robot {\n    export module parts {\n        export const reach = 300 mm;\n    }\n    export const arm = parts.reach;\n}"),
    "MODULE_NOT_FOUND": (
        "import a file that exists next to this one (self.parts is parts.dp)",
        "import self.nowhere as n;\nconst a = 1;",
        "const a = 1;"),
    "TYPE_INVALID": (
        "a list has one element type",
        "const xs: Array<Length, Mass> = [1 mm];",
        "const xs: Array<Length> = [1 mm];"),
    "GENERIC_MISMATCH": (
        "give a generic function arguments of one type where it asks for one",
        "fn first<T>(a: T, b: T) -> T = a;\nconst m = first(3 mm, 2 kg);",
        "fn first<T>(a: T, b: T) -> T = a;\nconst m = first(3 mm, 2 mm);"),
    "PROVENANCE_MISMATCH": (
        "a constant declared Measured rests on a measurement",
        "const arm: Measured<Length> = 180 mm;",
        "const arm: Measured<Length> = measured(180 mm, source: \"calipers, 2026-11-20\");"),
    "METHOD_NOT_CALLED": (
        "call a method with its brackets",
        "const r = rot_z(30 deg);\nconst back = r.inverse;",
        "const r = rot_z(30 deg);\nconst back = r.inverse();"),
})


_DYN = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n    import std.dynamics as dyn;\n"
        "    export const arm = mech.chain(base: base, joints: [\n"
        "        mech.revolute(\"shoulder\", axis: \"y\", offset: [0 mm, 0 mm, 40 mm], lower: -120 deg, upper: 120 deg, "
        "mass: MASS, com: [90 mm, 0 mm, 0 mm]),\n"
        "        mech.revolute(\"elbow\", axis: \"y\", offset: [180 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg, "
        "mass: MASS, com: [70 mm, 0 mm, 0 mm])],\n        tool: [140 mm, 0 mm, 0 mm]);\n    export const q = [20 deg, 60 deg];\n    USE\n}")


def _dyn(use: str, mass: str = "0.3 kg") -> str:
    return _DYN.replace("MASS", mass).replace("USE", use)


_SENSOR = ("clock board;\n@sensor module s {\n    import std.sensor as sensor;\n"
           "    export const imu = sensor.define(name: \"imu\", range: RANGE, clock: board, rate: 100 Hz, "
           "sigma: 0.01 rad, calibration: \"bench-1\");\n}")

_ENGINE = ("import std.engine as eng;\nconst motor = eng.engine(name: \"single\", bore: 80 mm, stroke: 80 mm, rod: ROD, "
           "reciprocating: 500 g, banks: [0 deg], spacing: 100 mm, cylinders: [eng.cylinder(1, bank: 0, pin: 0 deg)]);")

_WAYPOINTS = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
              "    export const arm = mech.chain(base: base, joints: [\n"
              "        mech.revolute(\"shoulder\", axis: \"z\", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, "
              "upper: 90 deg)], tool: [150 mm, 0 mm, 0 mm]);\n}\n@motion module mo {\n    import std.motion as motion;\n"
              "    export const p = motion.joint_waypoints(robot: m.arm, waypoints: [[0 deg], [10 deg]], times: TIMES);\n}")

EXAMPLES.update({
    "DYNAMICS_INVALID": (
        "give the Jacobian's length scale a positive length",
        _dyn("export const j = dyn.jacobian(arm, q, length_scale: 0 mm);"),
        _dyn("export const j = dyn.jacobian(arm, q, length_scale: 100 mm);")),
    "DYNAMICS_SINGULAR": (
        "give the links mass: forward dynamics divides by it",
        _dyn("export const a = dyn.forward(arm, q, qd: [0 [rad/s], 0 [rad/s]], efforts: [0 [N*m], 0 [N*m]]);", "0 kg"),
        _dyn("export const a = dyn.forward(arm, q, qd: [0 [rad/s], 0 [rad/s]], efforts: [0 [N*m], 0 [N*m]]);")),
    "AERIAL_INVALID": (
        "a propeller has a diameter",
        "import std.aerial as air;\nconst p = air.rotor(diameter: 0 mm, ct: 0.11, cp: 0.045, max_speed: 18000 rpm);",
        "import std.aerial as air;\nconst p = air.rotor(diameter: 254 mm, ct: 0.11, cp: 0.045, max_speed: 18000 rpm);"),
    "ENGINE_INVALID": (
        "a connecting rod is longer than the crank's throw (half the stroke)",
        _ENGINE.replace("ROD", "30 mm"),
        _ENGINE.replace("ROD", "140 mm")),
    "SENSOR_INVALID": (
        "a sensor's range runs from low to high",
        _SENSOR.replace("RANGE", "[10 rad, -10 rad]"),
        _SENSOR.replace("RANGE", "[-10 rad, 10 rad]")),
    "MOTION_WAYPOINTS_INVALID": (
        "give one time per waypoint",
        _WAYPOINTS.replace("TIMES", "[0 s, 1 s, 2 s]"),
        _WAYPOINTS.replace("TIMES", "[0 s, 1 s]")),
    "IMPORT_INVALID": (
        "import a module, by its name",
        "import self;\nconst a = 1;",
        "const a = 1;"),
    "ANNOTATION_ARG_DUPLICATE": (
        "give each annotation argument once",
        "@fabricate(process: cnc, process: cnc) module t { }",
        "@fabricate(process: cnc) module t { }"),
    "ANNOTATION_ARG_UNKNOWN": (
        "use an argument the annotation has",
        "@fabricate(process: cnc, color: red) module t { }",
        "@fabricate(process: cnc) module t { }"),
})


def _ctl(body: str, args: str = "rate: 500 Hz", extra: str = "", input_age: bool = False) -> str:
    """A small @control module, for the real-time examples."""
    age = " age: Time;" if input_age else ""
    return (extra + f"@control({args}) module c {{\n    import std.control as control;\n"
            "    export record State { n: Int; }\n"
            f"    export record Input {{ x: Scalar;{age} }}\n"
            "    export record Step { state: State; y: Scalar; }\n"
            "    export const initial = State(n: 0);\n"
            f"    {body}\n}}")


_TICK = "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: state.n + 1), y: input.x * 2);"
_LOOP = ("fn total(k: Int) -> Int {{ var s = 0; for i in 0..{} {{ s = s + i; }} return s; }}\n    "
         "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: total(state.n)), y: 0);")

EXAMPLES.update({
    "CONTROL_TICK_INVALID": (
        "a controller exports tick(state, input) -> Step",
        _ctl("export fn tick(state: State, input: Input) -> Scalar = input.x;"),
        _ctl(_TICK)),
    "CONTROL_STALE_UNHANDLED": (
        "say what the controller does when its input is too old: an on_stale step",
        _ctl(_TICK, "rate: 500 Hz, max_input_age: 20 ms", input_age=True),
        _ctl(_TICK + "\n    export fn on_stale(state: State) -> Step = Step(state: state, y: 0);",
             "rate: 500 Hz, max_input_age: 20 ms", input_age=True)),
    "CONTROL_INVALID": (
        "write the rate as a literal frequency, so the device knows it",
        _ctl(_TICK, "rate: r", extra="const r = 500 Hz;\n"),
        _ctl(_TICK)),
    "CONTROL_RECURSION": (
        "a tick may not call itself round: unroll it, or loop a fixed number of times",
        _ctl("fn f(k: Int) -> Int = if k <= 0 { 0 } else { f(k - 1) };\n    "
             "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: f(state.n)), y: 0);"),
        _ctl("fn f(k: Int) -> Int = if k <= 0 { 0 } else { k - 1 };\n    "
             "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: f(state.n)), y: 0);")),
    "CONTROL_LOOP_UNBOUNDED": (
        "bound a loop in a tick by a constant, so its time is known",
        _ctl(_LOOP.format("k")),
        _ctl("const N = 8;\n    " + _LOOP.format("N"))),
})


_API = ("@interface module joint_api {\n    export record Feedback { position: Angle; age: Time; }\n"
        "    export fn submit_target(target: Angle) -> Bool;\n    export fn feedback() -> Feedback;\n}\n")
_IMPL = ("@library(implements: joint_api) module sim_joint {\n"
         "    export fn submit_target(target: Angle) -> Bool = target <= 90 deg;\n"
         "    export fn feedback() -> joint_api.Feedback = joint_api.Feedback(position: 10 deg, age: 2 ms);\n}")

EXAMPLES.update({
    "INTERFACE_MEMBER_MISSING": (
        "provide (and export) every operation the interface requires",
        _API + _IMPL.replace("    export fn feedback() -> joint_api.Feedback = joint_api.Feedback(position: 10 deg, "
                             "age: 2 ms);\n", ""),
        _API + _IMPL),
    "INTERFACE_SIGNATURE_MISMATCH": (
        "take the parameters the interface names, with its types",
        _API + _IMPL.replace("submit_target(target: Angle)", "submit_target(goal: Angle)").replace(
            "target <= 90 deg", "goal <= 90 deg"),
        _API + _IMPL),
    "INTERFACE_OPERATION_CALLED": (
        "call an implementation; the interface only describes it",
        _API + _IMPL + "\nmodule use { const t = joint_api.submit_target(target: 1 deg); }",
        _API + _IMPL + "\nmodule use { const t = sim_joint.submit_target(target: 1 deg); }"),
    "FUNCTION_BODY_MISSING": (
        "give the function its body (only an @interface module declares operations without one)",
        "module m { fn f(x: Length) -> Length; }",
        "module m { fn f(x: Length) -> Length = 2 * x; }"),
    "INTERFACE_NOT_AN_INTERFACE": (
        "implements: names an @interface module",
        "module plain { }\n@library(implements: plain) module m { }",
        "@interface module plain { }\n@library(implements: plain) module m { }"),
})


_BAR = ("@cad module parts {\n    import std.cad as cad;\n    import std.assembly as asm;\n    import std.material as mat;\n"
        "    const bar = cad.box(size: [100 mm, 20 mm, 5 mm]);\n"
        "    export const p = cad.hole(bar, x: 30 mm, y: 0 mm, diameter: 6 mm, name: \"bore\");\n    USE\n}")


def _bar(use: str) -> str:
    return _BAR.replace("USE", use)


EXAMPLES.update({
    "FEATURE_REFERENCE_INVALID": (
        "refer to a feature the part has, by its name",
        _bar("const d = p.features.bearing.diameter;"),
        _bar("const d = p.features.bore.diameter;")),
    "FEATURE_NAME_INVALID": (
        "write a feature's name in the source, so it is the same name on every run",
        _bar("const nm = \"bore2\";\n    const q = cad.hole(p, x: -30 mm, y: 0 mm, diameter: 6 mm, name: nm);"),
        _bar("const q = cad.hole(p, x: -30 mm, y: 0 mm, diameter: 6 mm, name: \"bore2\");")),
    "ASSEMBLY_ID_DUPLICATE": (
        "two copies of a part are two instances, each with its own id",
        _bar("const a = asm.place(p, id: \"bar\");\n    const b = asm.place(p, id: \"bar\", at: [0 mm, 30 mm, 0 mm]);\n"
             "    export const rig = asm.assembly([a, b]);"),
        _bar("const a = asm.place(p, id: \"bar_left\");\n"
             "    const b = asm.place(p, id: \"bar_right\", at: [0 mm, 30 mm, 0 mm]);\n"
             "    export const rig = asm.assembly([a, b]);")),
    "ASSEMBLY_ID_UNKNOWN": (
        "a point of a placed part is asked of an instance the assembly has, by the id it was placed with",
        _bar("const a = asm.place(p, id: \"bar\");\n    export const rig = asm.assembly([a]);\n"
             "    export const end = asm.point(rig, of: \"beam\", at: [30 mm, 0 mm, 0 mm]);"),
        _bar("const a = asm.place(p, id: \"bar\");\n    export const rig = asm.assembly([a]);\n"
             "    export const end = asm.point(rig, of: \"bar\", at: [30 mm, 0 mm, 0 mm]);")),
    "INERTIA_INVALID": (
        "no body's inertia breaks the triangle rule: each moment is at most the sum of the other two",
        _bar("export const t = mat.inertia(ixx: 1 [kg*m^2], iyy: 1 [kg*m^2], izz: 3 [kg*m^2]);"),
        _bar("export const t = mat.inertia(ixx: 1 [kg*m^2], iyy: 1 [kg*m^2], izz: 1.5 [kg*m^2]);")),
})


_CLOCKS = "clock board;\nclock laptop;\nconst t0 = timestamp(12.5 s, clock: board);\n"

EXAMPLES.update({
    "CLOCK_MISMATCH": (
        "compare times on one clock: map the other one onto it first",
        _CLOCKS + "const t2 = timestamp(1 s, clock: laptop);\nconst gap = t2 - t0;",
        _CLOCKS + "const t2 = timestamp(13 s, clock: board);\nconst gap = t2 - t0;"),
    "CLOCK_UNKNOWN": (
        "name a clock that is declared",
        _CLOCKS + "const a: Timestamp<nowhere> = t0;",
        _CLOCKS + "const a: Timestamp<board> = t0;"),
    "MEASUREMENT_UNCERTAINTY_INVALID": (
        "say how uncertain a measurement is: sigma (statistical) or bound (guaranteed), one of them",
        _CLOCKS + "const m = measurement(value: 1 deg, at: t0, sensor: \"enc\", calibration: \"c1\");",
        _CLOCKS + "const m = measurement(value: 1 deg, at: t0, sensor: \"enc\", calibration: \"c1\", sigma: 0.2 deg);"),
})


_WRENCH = ("frame base;\nconst w = wrench(force: [0 N, 0 N, -10 N], moment: [0 [N*m], 0 [N*m], 0 [N*m]], "
           "about: point(1 m, 0 m, 0 m, frame: base));\n")
_ORIGIN = "point(0 m, 0 m, 0 m, frame: base)"
_TWO_ARMS = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
             "    export const arm = mech.chain(base: base, joints: [\n"
             "        mech.revolute(name: \"shoulder\", axis: \"y\", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, "
             "upper: 120 deg)\n    ], tool: [0 mm, 0 mm, 150 mm]);\n"
             "    export const other = mech.chain(base: base, joints: [\n"
             "        mech.revolute(name: \"a\", axis: \"y\", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg)\n"
             "    ], tool: [0 mm, 0 mm, 150 mm]);\n"
             "    export const q = mech.ik(arm, point(150 mm, 0 mm, 50 mm, frame: base));\n")
_CAMERA = ("frame cam;\n@sensor module eye {\n    import std.vision as vision;\n"
           "    export const c = vision.camera(name: \"wrist\", width: 640, height: 480, fx: 600, fy: 600, cx: 320, "
           "cy: 240, frame: cam);\n")
_CHECKS = "@test module c {\n    import std.test as t;\n    const x = 10 mm ± 1 mm;\n"

EXAMPLES.update({
    "QUATERNION_INVALID": (
        "a rotation needs a quaternion that is not all zeros",
        "const q = quaternion(0, 0, 0, 0, normalize: true);",
        "const q = quaternion(1, 0, 0, 0, normalize: true);"),
    "REFERENCE_POINT_MISMATCH": (
        "move both wrenches to one point before adding them",
        _WRENCH + f"const s = w + w.moved_to({_ORIGIN});",
        _WRENCH + f"const s = w.moved_to({_ORIGIN}) + w.moved_to({_ORIGIN});"),
    "JOINT_VECTOR_MISMATCH": (
        "give a robot the joint angles solved for that robot",
        _TWO_ARMS + "    const tip = mech.fk(other, q);\n}",
        _TWO_ARMS + "    const tip = mech.fk(arm, q);\n}"),
    "ANNOTATION_ARG_MISSING": (
        "say which process the job is for",
        "@fabricate module p {}",
        "@fabricate(process: cnc) module p {}"),
    "ANNOTATION_ARG_INVALID": (
        "name a process Da Ponte has: cnc, print3d or laser",
        "@fabricate(process: lathe) module p {}",
        "@fabricate(process: cnc) module p {}"),
    "TEST_METHOD_REQUIRED": (
        "a check on a toleranced value says how the tolerances combine",
        _CHECKS + "    const a = t.at_most(x, 12 mm);\n}",
        _CHECKS + "    const a = t.at_most(x, 12 mm, method: \"worst_case_linear\");\n}"),
    "TEST_METHOD_INVALID": (
        "use a tolerance method Da Ponte knows, such as worst_case_linear or rss",
        _CHECKS + "    const a = t.at_most(x, 12 mm, method: \"average\");\n}",
        _CHECKS + "    const a = t.at_most(x, 12 mm, method: \"rss\");\n}"),
    "VISION_PIXEL_OUTSIDE": (
        "ask for a pixel inside the image, 640 by 480 here",
        _CAMERA + "    export const r = vision.ray(c, pixel: [700, 10]);\n}",
        _CAMERA + "    export const r = vision.ray(c, pixel: [600, 10]);\n}"),
    "VISION_BEHIND_CAMERA": (
        "project a point in front of the camera, at positive z in its frame",
        _CAMERA + "    export const q = vision.project(c, point(0 mm, 0 mm, -5 mm, frame: cam));\n}",
        _CAMERA + "    export const q = vision.project(c, point(0 mm, 0 mm, 500 mm, frame: cam));\n}"),
    "VISION_CAMERA_INVALID": (
        "give the image a real size in pixels",
        _CAMERA.replace("width: 640", "width: 0") + "}",
        _CAMERA + "}"),
})


_TASK = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
         "    export const arm = mech.chain(base: base, joints: [\n"
         "        mech.revolute(\"shoulder\", axis: \"z\", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)\n"
         "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n@motion module mo {\n    import std.motion as motion;\n"
         "    export const out = motion.joint_path(m.arm, start: [0 deg], goal: [40 deg], duration: 2 s);\n}\n"
         "@task module job {\n    import std.task as task;\n")


def _rover(footprint: str = "150 mm", use: str = "") -> str:
    return ("frame lab;\nframe other;\n@navigate module rover {\n    import std.map as map;\n    import std.navigate as nav;\n"
            "    export const floor = map.grid(frame: lab, resolution: 50 mm, size: [4 m, 3 m], revision: \"lab-1\");\n"
            "    export const base = nav.base(name: \"rover\", wheel_radius: 40 mm, track: 200 mm, max_speed: 0.4 [m/s],\n"
            f"                                 max_turn: 120 [deg/s], footprint: {footprint}, "
            "localization: \"wheel odometry\");\n" + (f"    {use}\n" if use else "") + "}")


_ROUTE = "export const r = nav.route(floor, base, start: point(0.5 m, 0.5 m, 0 m, frame: {}), goal: point(3.5 m, 0.5 m, 0 m, frame: lab));"
_EST = "@sensor module joint {\n    import std.estimate as est;\n"

EXAMPLES.update({
    "TASK_FAILURE_UNHANDLED": (
        "say what happens when the step fails: on_fail names a step, \"abort\" or \"retry\"",
        _TASK + "    const go = task.step(\"go\", path: mo.out);\n}",
        _TASK + "    const go = task.step(\"go\", path: mo.out, on_fail: \"abort\");\n}"),
    "TASK_INVALID": (
        "a wait is a time from now, so it cannot be negative",
        _TASK + "    const pause = task.step(\"pause\", wait: -1 s, on_fail: \"abort\");\n}",
        _TASK + "    const pause = task.step(\"pause\", wait: 1 s, on_fail: \"abort\");\n}"),
    "NAV_INVALID": (
        "give the base a real footprint",
        _rover("0 mm"),
        _rover()),
    "FRAME_MISMATCH": (
        "give the start and the goal in the map's frame",
        _rover(use=_ROUTE.format("other")),
        _rover(use=_ROUTE.format("lab"))),
    "ESTIMATE_UNOBSERVABLE": (
        "measure something that tells the states apart, here the angle on its own",
        _EST + "    export const m = est.linear_model(states: [\"angle\", \"rate\", \"bias\"],\n"
               "        F: [[1, 0.01, 0], [0, 1, 0], [0, 0, 1]], H: [[1, 0, 1]]);\n}",
        _EST + "    export const m = est.linear_model(states: [\"angle\", \"rate\"], F: [[1, 0.01], [0, 1]], "
               "H: [[1, 0]]);\n}"),
    "TYPE_NOT_YET_SUPPORTED": (
        "use a type this build has: a Text path instead of an ArtifactRef",
        "fn f(x: ArtifactRef) -> Scalar = 1;",
        "fn f(x: Text) -> Scalar = 1;"),
    "NUMERIC_NONFINITE": (
        "keep the square root's argument from going negative",
        "const x = -4;\nconst y = sqrt(x);",
        "const x = 4;\nconst y = sqrt(x);"),
})


_MECH = "@mechanics module m {\n    import std.mechanics as mech;\n"
_ANALYSIS = "@test module checks {\n    import std.analysis as an;\n"
_BEAM = "    export const s = an.beam_stress(length: 200 mm, width: 20 mm, height: {}, load: 10 N);\n}}"
_FOAM = 'const foam = mat.material(name: "foam", density: 0.03 [g/cm^3]{});\n    const s = mat.strength(foam);\n}}'

EXAMPLES.update({
    "ACTUATOR_INVALID": (
        "an efficiency is a fraction, at most 1",
        _MECH + "    export const gear = mech.transmission(ratio: 3, efficiency: 1.2);\n}",
        _MECH + "    export const gear = mech.transmission(ratio: 3, efficiency: 0.8);\n}"),
    "ANALYSIS_INVALID": (
        "give the beam a real cross-section",
        _ANALYSIS + _BEAM.format("0 mm"),
        _ANALYSIS + _BEAM.format("5 mm")),
    "MATERIAL_PROPERTY_MISSING": (
        "give the material the property asked for, with its source",
        _CAD + _FOAM.format(""),
        _CAD + _FOAM.format(', strength: catalog(0.3 MPa, source: "foam datasheet")')),
})


def _laser(part: str = "cad.extrude(cad.rect(50 mm, 50 mm), 3 mm)", sheet: str = "[300 mm, 200 mm]",
           kerf: str = "0.2 mm") -> str:
    return ("@cad module parts {\n    import std.cad as cad;\n"
            f"    export const plate = {part};\n}}\n"
            "@fabricate(process: laser) module cut {\n    import std.laser as laser;\n"
            f"    const k40 = laser.cutter(name: \"k40\", bed: [400 mm, 300 mm], kerf: {kerf});\n"
            f"    const ply = laser.sheet(size: {sheet}, thickness: 3 mm, material: \"birch plywood\");\n"
            "    export const job = laser.job(parts: [parts.plate], sheet: ply, cutter: k40);\n}")


EXAMPLES.update({
    "LASER_THICKNESS_MISMATCH": (
        "cut a part as thick as the sheet",
        _laser(part="cad.extrude(cad.rect(50 mm, 50 mm), 6 mm)"),
        _laser()),
    "LASER_NOT_PLANAR": (
        "a laser cuts straight through, so leave the pocket out (or mill it)",
        _laser(part="cad.pocket(cad.extrude(cad.rect(50 mm, 50 mm), 3 mm), cad.rect(20 mm, 20 mm), "
                    "name: \"dish\", depth: 1 mm)"),
        _laser()),
    "LASER_SETUP_INVALID": (
        "give the cutter a kerf it could really have, a fraction of a millimetre",
        _laser(kerf="5 mm"),
        _laser()),
    "LASER_SHEET_FULL": (
        "use a sheet big enough for the parts",
        _laser(sheet="[40 mm, 40 mm]"),
        _laser()),
})


def _twin_axes(second: str) -> str:
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n    import std.dynamics as dyn;\n"
            "    export const arm = mech.chain(base: base, joints: [\n"
            "        mech.revolute(\"a\", axis: \"z\", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, "
            "mass: 1 kg),\n"
            f"        mech.revolute(\"b\", axis: \"{second}\", offset: [0 mm, 0 mm, 10 mm], lower: -90 deg, upper: 90 deg, "
            "mass: 1 kg)\n    ], tool: [0 mm, 0 mm, 50 mm]);\n"
            "    export const c = dyn.condition(arm, [0 deg, 0 deg], length_scale: 100 mm);\n}")


_PATH = _TASK.split("@task")[0].replace("export const out", "const raw")[:-2]

EXAMPLES.update({
    "ANNOTATION_REMOVED": (
        "write @mechanics, which took over from @kinematics",
        "@kinematics module fk {}",
        "@mechanics module fk {}"),
    "CAPABILITY_UNSUPPORTED": (
        "power budgets are in std.electrical",
        "@electrical module power {\n    import std.power as pw;\n}",
        "@electrical module power {\n    import std.electrical as elec;\n}"),
    "TOLERANCE_PROPAGATION_UNSUPPORTED": (
        "take the remainder of the nominal value, then state the tolerance you want",
        "export const x = (10 mm ± 0.1 mm) % 3 mm;",
        "export const x = 10 mm % 3 mm;"),
    "SINGULAR_CONFIGURATION": (
        "two joints on one axis do the same thing, so turn the second about another axis",
        _twin_axes("z"),
        _twin_axes("y")),
    "MOTION_UNBOUNDED": (
        "retime the path with speed and acceleration limits: straight-line timing jumps in speed at the ends",
        _PATH + "    export const acc = motion.peak_accel(raw);\n}",
        _PATH + "    const timed = motion.retime(raw, max_speed: 90 [deg/s], max_accel: 300 [deg/s^2]);\n"
                "    export const acc = motion.peak_accel(timed);\n}"),
})


_BOM = ("module shop {\n    import std.bom as bom;\n    export const parts = bom.list(name: \"rig\", items: [\n"
        "        bom.item(\"servo\", count: 3, each: 15),\n        bom.item(\"bearing\", count: COUNT, each: 0.5)]);\n}")
_SIGNAL = ("import std.signal as sig;\n"
           "const raw = sig.source(\"glove.raw\", sample: 0 deg, rate: 500 Hz, latency: 4 ms, max_age: 30 ms);\n"
           "fn servo_input(s: Signal<Angle, 100 Hz>) -> Signal<Angle, 100 Hz> = s;\n")
_PRINT = ("@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n"
          "    export const block = mat.assign(cad.box([20 mm, 20 mm, 20 mm]), mat.named(\"petg\"));\n}\n"
          "@fabricate(process: print3d) module f {\n    import std.print3d as p3;\n"
          "    const mk = p3.printer(name: \"bench\", bed: [250 mm, 210 mm, 220 mm]);\n"
          "    export const job = p3.job(part: p.block, printer: mk, "
          "settings: p3.settings(material: \"PETG\", layer: LAYER));\n}")
_HOST_TICK = "    export fn tick(state: State, input: Input) -> Step = Step(state: state, y: helper(input.x));"

EXAMPLES.update({
    "BOM_INVALID": (
        "buy at least one of each item listed",
        _BOM.replace("COUNT", "0"),
        _BOM.replace("COUNT", "8")),
    "SIGNAL_RATE_MISMATCH": (
        "resample the 500 Hz stream to 100 Hz, saying how",
        _SIGNAL + "const cmd = servo_input(raw);",
        _SIGNAL + "const cmd = servo_input(sig.resample(raw, to: 100 Hz, policy: \"decimate\"));"),
    "CONTROL_HOST_CALL": (
        "keep host work, here making a signal source, out of the controller",
        _ctl("import std.signal as sig;\n    fn helper(x: Scalar) -> Scalar "
             "{ const s = sig.source(\"x\", sample: x, rate: 10 Hz); return x; }\n" + _HOST_TICK),
        _ctl("fn helper(x: Scalar) -> Scalar = x;\n" + _HOST_TICK)),
    "PRINT_SETUP_INVALID": (
        "print layers thinner than the 0.4 mm nozzle",
        _PRINT.replace("LAYER", "0.4 mm"),
        _PRINT.replace("LAYER", "0.2 mm")),
})


_PACK = ("import std.battery as bat;\nconst cell = bat.cell(name: \"21700\", chemistry: \"nmc\", capacity: 5 Ah, "
         "nominal: 3.65 V,\n    resistance: 20 mohm, mass: 70 g, max_current: 20 A);\n"
         "const pack = bat.pack(cell, series: 4, parallel: 2);\n")
_PMSM = ("import std.motor as mot;\nconst m = mot.pmsm(name: \"ipm\", pole_pairs: 4, flux: 0.05 Wb, ld: 0.2 mH, "
         "lq: 0.5 mH,\n    resistance: 20 mohm, max_current: 400 A);\n")
_EFF = "const e = mot.efficiency(m, torque: {} [N*m], speed: 3000 rpm, dc_voltage: 400 V);"

EXAMPLES.update({
    "BATTERY_INVALID": (
        "a state of charge is a fraction, from 0 to 1",
        _PACK + "const x = bat.load(pack, power: 50 W, soc: 1.5);",
        _PACK + "const x = bat.load(pack, power: 50 W, soc: 0.8);"),
    "MOTOR_INVALID": (
        "ask for a torque the motor's current limit can make",
        _PMSM + _EFF.format(900),
        _PMSM + _EFF.format(100)),
})


_FOURBAR = ("@mechanics module m {{\n    import std.linkage as lk;\n"
            "    export const fb = lk.fourbar(ground: {}, input: 20 mm, coupler: 70 mm, output: 50 mm);\n}}")
_SCREW = ("@mechanics module m {{\n    import std.gantry as gan;\n"
          "    export const s = gan.screw_axis(travel: 100 mm, lead: 5 mm, diameter: 10 mm, root: {}, "
          "moving_mass: 1 kg);\n}}")

EXAMPLES.update({
    "LINKAGE_INVALID": (
        "make the ground link shorter than the other three together, or the linkage cannot close",
        _FOURBAR.format("200 mm"),
        _FOURBAR.format("60 mm")),
    "GANTRY_INVALID": (
        "the screw's root diameter lies inside its outer diameter",
        _SCREW.format("12 mm"),
        _SCREW.format("8 mm")),
})


def _rig(volts: str = "6 V", amps: str = "5 A", power: bool = True, ground: bool = True, level: str = "3.3 V") -> str:
    """A supply, a board and a servo, wired; each argument breaks one thing."""
    wires = (["elec.wire(from: supply.pins.out, to: servo.pins.vplus)"] if power else []) + [
        "elec.wire(from: board.pins.io, to: servo.pins.signal)",
        "elec.wire(from: supply.pins.gnd, to: board.pins.gnd)"] + (
        ["elec.wire(from: supply.pins.gnd, to: servo.pins.gnd)"] if ground else [])
    return ("@electrical module e {\n    import std.electrical as elec;\n"
            "    const supply = elec.part(name: \"supply\", pins: [\n"
            f"        elec.pin(name: \"out\", kind: \"power_out\", voltage: {volts}, max_current: {amps}),\n"
            "        elec.pin(name: \"gnd\", kind: \"ground\")]);\n"
            "    const board = elec.part(name: \"board\", pins: [\n"
            f"        elec.pin(name: \"io\", kind: \"signal_out\", level: {level}),\n"
            "        elec.pin(name: \"gnd\", kind: \"ground\")]);\n"
            "    const servo = elec.part(name: \"servo\", pins: [\n"
            "        elec.pin(name: \"vplus\", kind: \"power_in\", min: 4.8 V, max: 6.6 V, draw: 2 A),\n"
            "        elec.pin(name: \"signal\", kind: \"signal_in\", max: 6 V, min_high: 2.5 V),\n"
            "        elec.pin(name: \"gnd\", kind: \"ground\")]);\n"
            "    export const c = elec.circuit(parts: [supply, board, servo], wires: [\n        "
            + ",\n        ".join(wires) + "]);\n}")


EXAMPLES.update({
    "ELEC_VOLTAGE_MISMATCH": (
        "feed the servo a voltage inside its 4.8 to 6.6 V range",
        _rig(volts="12 V"),
        _rig()),
    "ELEC_OVERCURRENT": (
        "use a supply that can give the 2 A the servo draws",
        _rig(amps="1 A"),
        _rig()),
    "ELEC_UNPOWERED": (
        "wire the servo's power pin to the supply",
        _rig(power=False),
        _rig()),
    "ELEC_NO_COMMON_GROUND": (
        "join the servo's ground to the others, so its signal has a reference",
        _rig(ground=False),
        _rig()),
    "CAD_OPERATION_FAILED": (
        "round the 10 mm block's edges by less than half its width",
        _CAD + "export const b = cad.fillet(cad.box([10 mm, 10 mm, 10 mm]), edges: \"|z\", radius: 6 mm);\n}",
        _CAD + "export const b = cad.fillet(cad.box([10 mm, 10 mm, 10 mm]), edges: \"|z\", radius: 2 mm);\n}"),
    "ELEC_SIGNAL_TOO_WEAK": (
        "drive the signal at a level the servo reads as high, at least 2.5 V",
        _rig(level="1.8 V"),
        _rig()),
})


_CUPS = ("@mechanics module m {\n    import std.grip as grip;\n"
         "    export const cups = grip.suction(diameter: 40 mm, count: 4, vacuum: VAC, friction: 0.5);\n}")
_WIRE = ("@cad module m {\n    import std.wiring as wiring;\n"
         "    export const signal = wiring.hookup(22, COLOUR);\n}")
_FRC_ARM = ("import std.frc as frc;\nconst kraken = frc.motor(\"kraken_x60\");\n"
            "export const a = frc.arm(kraken, ratio: 50, efficiency: EFF, mass: 5 kg, com: 0.5 m);")
_WING = ("import std.aircraft as ac;\nconst w = ac.surface(name: \"w\", airfoil: ac.naca(\"0012\"), span: SPAN, "
         "root_chord: 1 m, tip_chord: 1 m,\n    at: [0 m, 0 m, 0 m]);")
_CABLE = "import std.hv as hv;\nconst c = hv.size_cable(current: AMPS, length: 4 m, voltage: 400 V, ambient: 40 degC);"
_ORBIT = "import std.space as space;\nconst o = space.orbit(space.body(\"earth\"), ORBIT);"

EXAMPLES.update({
    "GRIPPER_INVALID": (
        "a suction cup's vacuum is below atmospheric pressure, about 101 kPa at most",
        _CUPS.replace("VAC", "120 kPa"),
        _CUPS.replace("VAC", "60 kPa")),
    "WIRING_INVALID": (
        "name a colour wire is sold in",
        _WIRE.replace("COLOUR", "\"teal\""),
        _WIRE.replace("COLOUR", "\"yellow\"")),
    "FRC_INVALID": (
        "a gearbox's efficiency is a fraction, at most 1",
        _FRC_ARM.replace("EFF", "1.2"),
        _FRC_ARM.replace("EFF", "0.9")),
    "AIRCRAFT_INVALID": (
        "give the wing a span",
        _WING.replace("SPAN", "0 m"),
        _WING.replace("SPAN", "2 m")),
    "HV_INVALID": (
        "size a cable for a current one cable can carry",
        _CABLE.replace("AMPS", "3000 A"),
        _CABLE.replace("AMPS", "200 A")),
    "SPACE_INVALID": (
        "give an orbit its radius or its altitude, not both",
        _ORBIT.replace("ORBIT", "radius: 7000 km, altitude: 400 km"),
        _ORBIT.replace("ORBIT", "altitude: 400 km")),
})


_VESSEL = ("import std.product as prod;\nconst bottle = prod.vessel(name: \"b\", radii: [5 mm, 5 mm], heights: [0 mm, 10 mm], "
           "wall: WALL, base: 1 mm);")
_TRACE = "import std.electronics as elx;\nconst t = elx.microstrip(width: WIDTH, height: 0.1 mm, permittivity: 4.3);"
_SAFE = ("@mechanics module m {\n    import std.safety as safe;\n"
         "    export const v = safe.speed_limit(region: \"hand\", robot_mass: MASS);\n}")

EXAMPLES.update({
    "PRODUCT_INVALID": (
        "make the wall thinner than the 5 mm radius",
        _VESSEL.replace("WALL", "6 mm"),
        _VESSEL.replace("WALL", "1.5 mm")),
    "ELECTRONICS_INVALID": (
        "make the trace a fraction of a millimetre wide, as a microstrip is",
        _TRACE.replace("WIDTH", "10 mm"),
        _TRACE.replace("WIDTH", "0.2 mm")),
    "SAFETY_INVALID": (
        "give the robot's moving mass",
        _SAFE.replace("MASS", "0 kg"),
        _SAFE.replace("MASS", "8 kg")),
})


_DELTA = ("@mechanics module m {\n    import std.mechanics as mech;\n    import std.parallel as par;\n"
          "    const servo = mech.motor(continuous: 1 [N*m], peak: 3 [N*m]);\n"
          "    export const d = par.delta(base: BASE, effector: 30 mm, upper: 120 mm, lower: 280 mm,\n"
          "                               limits: [-40 deg, 90 deg], motor: servo);\n}")
_CABLES = ("@mechanics module m {\n    import std.cable as cab;\n"
           "    export const r = cab.robot(anchors: [[0 m, 0 m, 1 m], [1 m, 0 m, 1 m], [1 m, 1 m, 1 m], [0 m, 1 m, 1 m]],\n"
           "                               mass: 1 kg, tension: TENSION);\n}")

EXAMPLES.update({
    "PARALLEL_INVALID": (
        "make the base wider than the moving platform",
        _DELTA.replace("BASE", "20 mm"),
        _DELTA.replace("BASE", "100 mm")),
    "CABLE_INVALID": (
        "give the cables' tension range from low to high",
        _CABLES.replace("TENSION", "[10 N, 1 N]"),
        _CABLES.replace("TENSION", "[1 N, 10 N]")),
})


_RIG = _rig()

EXAMPLES.update({
    "ELEC_SHORT": (
        "never wire a supply's output to ground",
        _RIG.replace("elec.wire(from: supply.pins.gnd, to: board.pins.gnd)",
                     "elec.wire(from: supply.pins.out, to: board.pins.gnd)"),
        _RIG),
    "ELEC_PIN_UNKNOWN": (
        "name a pin the part has: the servo's are vplus, signal and gnd",
        _RIG.replace("to: servo.pins.signal", "to: servo.pins.pwm"),
        _RIG),
    "ELEC_PART_MISSING": (
        "list every part the wires touch in the circuit's parts",
        _RIG.replace("parts: [supply, board, servo]", "parts: [supply, board]"),
        _RIG),
    "ELEC_PIN_INVALID": (
        "give a power output its voltage",
        _RIG.replace("kind: \"power_out\", voltage: 6 V,", "kind: \"power_out\","),
        _RIG),
})


def _delta_ik(at: str) -> str:
    return _DELTA.replace("BASE", "100 mm").replace(
        "motor: servo);\n}", f"motor: servo);\n    export const q = par.delta_ik(d, at: {at});\n}}")


_QUICK = (_PATH + "    export const quick = motion.joint_path(m.arm, start: [0 deg], goal: [40 deg], duration: 2 s, "
          "max_speed: SPEED);\n}")

EXAMPLES.update({
    "PARALLEL_UNREACHABLE": (
        "ask for a point the delta's arms can reach",
        _delta_ik("[0 mm, 0 mm, -900 mm]"),
        _delta_ik("[0 mm, 0 mm, -250 mm]")),
    "PARALLEL_LIMIT": (
        "ask for a point every arm reaches inside its joint limits",
        _delta_ik("[-200 mm, 0 mm, -110 mm]"),
        _delta_ik("[0 mm, 0 mm, -250 mm]")),
    "CABLE_SINGULAR": (
        "hold the platform below the anchors, where the cables can push it up and sideways",
        _CABLES.replace("TENSION", "[1 N, 10 N]").replace(
            "tension: [1 N, 10 N]);\n}", "tension: [1 N, 10 N]);\n    export const t = cab.tensions(r, at: [0.5 m, 0.5 m, 1 m]);\n}"),
        _CABLES.replace("TENSION", "[1 N, 10 N]").replace(
            "tension: [1 N, 10 N]);\n}", "tension: [1 N, 10 N]);\n    export const t = cab.tensions(r, at: [0.5 m, 0.5 m, 0.5 m]);\n}")),
    "MOTION_LIMIT": (
        "allow the speed the move needs: 40 deg in 2 s is 20 deg/s",
        _QUICK.replace("SPEED", "10 [deg/s]"),
        _QUICK.replace("SPEED", "30 [deg/s]")),
})


def _devices(shoulder: str = 'device.bind(joint: "shoulder", actuator: mg996r, channel: 0, zero: 0 deg)',
             policy: str = 'disconnected: "stop", stale: "hold", rejected: "hold", driver_error: "stop"') -> str:
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            "    export const arm = mech.chain(base: base, joints: [\n"
            '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),\n'
            '        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg)\n'
            "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n"
            "@device module bus {\n    import std.driver as drv;\n    import std.device as device;\n"
            '    const mg996r = drv.pwm_servo(name: "MG996R", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg],\n'
            "                                 rate: 50 Hz, max_speed: 300 [deg/s]);\n"
            f"    const shoulder = {shoulder};\n"
            '    const elbow = device.bind(joint: "elbow", actuator: mg996r, channel: 2, zero: 0 deg);\n'
            f"    const faults = device.fault_policy({policy});\n"
            "    export const system = device.system(robot: m.arm, bindings: [shoulder, elbow], faults: faults);\n}")


def _glove(raw: str = "[100, 900]", elbow: str = 'tp.follow("elbow", channel: "index", scale: -1, offset: 0 deg)') -> str:
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            "    export const arm = mech.chain(base: base, joints: [\n"
            '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -50 deg, upper: 50 deg),\n'
            '        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg)\n'
            "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n"
            "@teleop module glove {\n    import std.teleop as tp;\n"
            '    const hand = tp.glove(name: "flex glove", calibration: "glove-1", channels: [\n'
            f'        tp.channel("wrist_yaw", raw: {raw}, value: [-60 deg, 60 deg]),\n'
            '        tp.channel("index", raw: [180, 860], value: [0 deg, 90 deg]),\n'
            '        tp.channel("clutch", raw: [0, 1000], value: [0, 1])]);\n'
            '    export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "clutch", infeasible: "hold",\n'
            '        joints: [tp.follow("shoulder", channel: "wrist_yaw", scale: 1, offset: 0 deg)'
            + (", " + elbow if elbow else "") + "]);\n}")


def _gripper(fingers: str) -> str:
    return ("frame palm;\n@mechanics module hand {\n    import std.mechanics as mech;\n    import std.kinematics as kin;\n"
            "    const motor = mech.motor(continuous: 0.5 [N*m]);\n"
            "    fn jaw(name: Text, y: Length) -> Branch = kin.branch(name, mount: [0 mm, y, 0 mm], joints: [\n"
            '        mech.revolute("j", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -45 deg, upper: 45 deg, motor: motor)],\n'
            "        tool: [50 mm, 0 mm, 0 mm]);\n"
            '    export const gripper = kin.tree(base: palm, branches: [jaw("a", 20 mm), jaw("b", -20 mm)]);\n'
            f"    export const c = kin.grip_check(gripper, [0 deg, 0 deg], fingers: {fingers}, mass: 0.1 kg, friction: 0.5);\n}}")


EXAMPLES.update({
    "DEVICE_BINDING_INVALID": (
        "bind a joint the robot has",
        _devices(shoulder='device.bind(joint: "wrist", actuator: mg996r, channel: 0, zero: 0 deg)'),
        _devices()),
    "DEVICE_CHANNEL_CONFLICT": (
        "give each joint its own channel",
        _devices(shoulder='device.bind(joint: "shoulder", actuator: mg996r, channel: 2, zero: 0 deg)'),
        _devices()),
    "DEVICE_LIMIT_MISMATCH": (
        "zero the servo so the joint's whole range is inside its travel",
        _devices(shoulder='device.bind(joint: "shoulder", actuator: mg996r, channel: 0, zero: 10 deg)'),
        _devices()),
    "DEVICE_FAULT_POLICY_INVALID": (
        "stop when the link is lost: holding a pose blind is not safe",
        _devices(policy='disconnected: "hold", stale: "hold", rejected: "hold", driver_error: "stop"'),
        _devices()),
    "TELEOP_MAPPING_INVALID": (
        "give every joint a glove channel, or fix it where it is",
        _glove(elbow=""),
        _glove()),
    "TELEOP_CALIBRATION_INVALID": (
        "calibrate a channel at two different readings",
        _glove(raw="[500, 500]"),
        _glove()),
    "GRIP_INVALID": (
        "grip with at least two fingers, so they squeeze against each other",
        _gripper('["a"]'),
        _gripper('["a", "b"]')),
})


_GLOVE_SIGNAL = ("import std.signal as sig;\n"
                 "const raw = sig.source(\"glove.raw\", sample: 0 deg, rate: 500 Hz, latency: 4 ms, max_age: 30 ms);\n")
_STAGES = ("const fast = sig.resample(raw, to: 1000 Hz, policy: \"hold_last\");\n"
           "const cmd = sig.stage(fast, name: \"retarget\", latency: 6 ms);\n"
           "const bus = sig.stage(cmd, name: \"servo bus\", latency: 3 ms, output: 0 deg);\n")

EXAMPLES.update({
    "SIGNAL_RATE_NOT_CONSTANT": (
        "write the rate itself: a rate is part of the signal's type",
        _GLOVE_SIGNAL + "const r = 100 Hz;\nconst s = sig.resample(raw, to: r, policy: \"linear\");",
        _GLOVE_SIGNAL + "const s = sig.resample(raw, to: 100 Hz, policy: \"linear\");"),
    "SIGNAL_RESAMPLE_INVALID": (
        "decimate to a rate that divides the source's, 500 Hz to 100 Hz, or interpolate instead",
        _GLOVE_SIGNAL + "const s = sig.resample(raw, to: 300 Hz, policy: \"decimate\");",
        _GLOVE_SIGNAL + "const s = sig.resample(raw, to: 100 Hz, policy: \"decimate\");"),
    "LATENCY_BUDGET_EXCEEDED": (
        "allow the path's real latency, or make one of its stages faster",
        _GLOVE_SIGNAL + _STAGES + "export const b = sig.latency_budget(from: raw, to: bus, deadline: 10 ms);",
        _GLOVE_SIGNAL + _STAGES + "export const b = sig.latency_budget(from: raw, to: bus, deadline: 40 ms);"),
    "LATENCY_PATH_INVALID": (
        "budget from a signal the target is made from",
        _GLOVE_SIGNAL + _STAGES + "const other = sig.source(\"imu\", sample: 0 deg, rate: 500 Hz);\n"
        "const b = sig.latency_budget(from: other, to: bus, deadline: 40 ms);",
        _GLOVE_SIGNAL + _STAGES + "const b = sig.latency_budget(from: raw, to: bus, deadline: 40 ms);"),
})


_COMPONENT = "@component module servo {\n    import std.component as comp;\n"
_BRACKET = (_COMPONENT + "    const arm_length = ARM;\n    export const bracket = comp.define(name: \"bracket\", revision: \"r3\",\n"
            "        params: [comp.param(\"arm_length\", value: arm_length, min: 40 mm, max: 120 mm, "
            "calibrated: [60 mm, 100 mm])]);\n}")

EXAMPLES.update({
    "COMPONENT_VIEW_MISSING": (
        "ask for a view the component declares, or add the view to comp.define",
        _COMPONENT + "    const c = comp.define(name: \"bare\", revision: \"r1\");\n    export const d = c.collision;\n}",
        _COMPONENT + "    const c = comp.define(name: \"bare\", revision: \"r1\");\n    export const d = c.report;\n}"),
    "COMPONENT_PARAMETER_OUT_OF_RANGE": (
        "keep the parameter inside the range it was calibrated over, 60 to 100 mm",
        _BRACKET.replace("ARM", "110 mm"),
        _BRACKET.replace("ARM", "80 mm")),
})


# ---- codes a project shows: its manifest, its files, its dependencies

def _manifest(name: str = "demo", version: str = "0.1.0", entry: str = "src/main.dp", extra: str = "") -> str:
    return (f'[package]\nname = "{name}"\nversion = "{version}"\nedition = "robotics-1"\nentry = "{entry}"\n'
            + extra)


_MAIN = "module main {\n    export const reach = 300 mm;\n}\n"
_LOOP = ("module main {\n    fn count(n: Int) -> Int {\n        var c = 0;\n        for i in 0..n { c = c + 1; }\n"
         "        return c;\n    }\n    export const x = count(500);\n}\n")
_GEOMETRY = "module geometry {\n    export const reach = 300 mm;\n}\n"
_DEP = {"deps/geometry/daponte.toml": _manifest("geometry", "0.4.0", "src/lib.dp"),
        "deps/geometry/src/lib.dp": "module lib {\n    export const reach = 300 mm;\n}\n"}


def _uses_geometry(dependency: str) -> dict:
    return {"daponte.toml": _manifest(extra="\n[dependencies]\ngeometry = " + dependency + "\n"),
            "src/main.dp": "module main {\n    import geometry as g;\n    export const reach = g.reach;\n}\n", **_DEP}


EXAMPLES.update({
    "MANIFEST_INVALID": (
        "use only the manifest's own fields",
        {"daponte.toml": _manifest(extra='colour = "blue"\n'), "src/main.dp": _MAIN},
        {"daponte.toml": _manifest(), "src/main.dp": _MAIN}),
    "PACKAGE_UNKNOWN": (
        "import your own package's files through self",
        {"daponte.toml": _manifest(), "src/main.dp": "module main {\n    import geometry as g;\n}\n",
         "src/geometry.dp": _GEOMETRY},
        {"daponte.toml": _manifest(), "src/main.dp": "module main {\n    import self.geometry as g;\n}\n",
         "src/geometry.dp": _GEOMETRY}),
    "PACKAGE_CYCLE": (
        "break the circle: b need not import a back",
        {"daponte.toml": _manifest(), "src/main.dp": "module main {\n    import self.a as a;\n}\n",
         "src/a.dp": "module a {\n    import self.b as b;\n}\n", "src/b.dp": "module b {\n    import self.a as a;\n}\n"},
        {"daponte.toml": _manifest(), "src/main.dp": "module main {\n    import self.a as a;\n}\n",
         "src/a.dp": "module a {\n    import self.b as b;\n}\n", "src/b.dp": "module b {\n    export const r = 1 mm;\n}\n"}),
    "DEPENDENCY_VERSION_MISMATCH": (
        "ask for the version the dependency is: geometry is 0.4.0",
        _uses_geometry('{ path = "deps/geometry", version = "^1.0" }'),
        _uses_geometry('{ path = "deps/geometry", version = "^0.4" }')),
    "PACKAGE_NOT_FOUND": (
        "point the dependency at the folder it is in",
        _uses_geometry('{ path = "deps/geometri" }'),
        _uses_geometry('{ path = "deps/geometry" }')),
    "PROVENANCE_POLICY_INVALID": (
        "forbid kinds of data that exist, such as synthetic",
        {"daponte.toml": _manifest(extra='[provenance.release]\nforbid = ["made_up"]\n'), "src/main.dp": _MAIN},
        {"daponte.toml": _manifest(extra='[provenance.release]\nforbid = ["synthetic"]\n'), "src/main.dp": _MAIN}),
    "EVAL_BUDGET_EXCEEDED": (
        "raise the loop budget to what the model needs, or loop less",
        {"daponte.toml": _manifest(extra="[limits]\nloop_steps = 100\n"), "src/main.dp": _LOOP},
        {"daponte.toml": _manifest(extra="[limits]\nloop_steps = 1000\n"), "src/main.dp": _LOOP}),
})


def _cart(body: str, steer: str = "30 deg") -> str:
    return ("@mechanics module m {\n    import std.mechanics as mech;\n    import std.ground as gnd;\n"
            "    const motor = mech.motor(continuous: 0.4 [N*m], peak: 1.2 [N*m], max_speed: 3000 rpm);\n"
            "    export const cart = gnd.ackermann(wheelbase: 400 mm, track: 300 mm, wheel: 60 mm, mass: 12 kg,\n"
            f"        cg_height: 120 mm, max_steer: {steer}, motor: motor, ratio: 10, drive: \"rear\");\n"
            f"    {body}\n}}")


def _balancer(body: float = 1.2, rate: str = "200 Hz") -> str:
    return ("@mechanics module m {\n    import std.balance as bal;\n"
            f"    export const bot = bal.wheeled(body: {body} kg, height: 80 mm, wheel: 40 mm, wheels: 0.1 kg,\n"
            "        max_torque: 0.6 [N*m]);\n"
            f"    export const k = bal.lqr(bot, rate: {rate}, position: 200 mm, speed: 0.5 [m/s], tilt: 5 deg,\n"
            "        tilt_rate: 60 [deg/s]);\n}")


def _rotor(disc_at: str) -> str:
    return ('@cad module parts {\n    import std.material as mat;\n    export const steel = mat.named("1018");\n}\n'
            "import std.rotor as rot;\n"
            'const r = rot.rotor(name: "spindle", material: parts.steel,\n'
            "    shafts: [rot.shaft(length: 1000 mm, diameter: 50 mm)],\n"
            f"    discs: [rot.disc(at: {disc_at}, mass: 1 kg, polar: 0.01 [kg*m^2], diametral: 0.005 [kg*m^2])],\n"
            "    bearings: [rot.bearing(at: 0 mm, stiffness: 1e9 [N/m]), rot.bearing(at: 1000 mm, stiffness: 1e9 [N/m])],\n"
            "    elements: 20);")


def _jet(eta: str) -> str:
    return ("import std.jet as jet;\n"
            'const engine = jet.turbojet(name: "RC turbojet", mass_flow: 0.25 [kg/s], pressure_ratio: 3.5,\n'
            f"    turbine_inlet: 1100 K, eta_compressor: {eta}, eta_turbine: {eta});\n"
            "const r = jet.run(engine, mach: 0, altitude: 0 m);")


EXAMPLES.update({
    "GROUND_TOO_TIGHT": (
        "turn no tighter than full lock allows",
        _cart("export const a = gnd.steer_angles(cart, radius: 400 mm);"),
        _cart("export const a = gnd.steer_angles(cart, radius: 1 m);")),
    "GROUND_LINKAGE_LOCKS": (
        "ask the linkage for no more lock than its tie rod can reach",
        _cart("export const c = gnd.ackermann_check(cart, arm: 60 mm, angle: 70 deg, max_error: 1 deg);", "50 deg"),
        _cart("export const c = gnd.ackermann_check(cart, arm: 60 mm, angle: 70 deg, max_error: 1 deg);")),
    "BALANCE_INVALID": (
        "give the body a positive mass",
        _balancer(body=-1),
        _balancer()),
    "BALANCE_UNSTABLE": (
        "run the controller fast enough to catch the robot as it tips",
        _balancer(rate="5 Hz"),
        _balancer()),
    "ROTOR_INVALID": (
        "put the disc on the shaft (it is 1000 mm long)",
        _rotor("2000 mm"),
        _rotor("500 mm")),
    "JET_INVALID": (
        "use a compressor and turbine good enough for the engine to drive itself",
        _jet("0.3"),
        _jet("0.8")),
})


def _mech(imports: str, body: str, frame: str = "") -> str:
    """A body in an @mechanics module, with its std imports (`naval as nav, ...`)."""
    uses = "".join(f"    import std.{i.strip()};\n" for i in imports.split(","))
    return (f"frame {frame};\n" if frame else "") + "@mechanics module m {\n" + uses + "    " + body.replace(
        "\n", "\n    ") + "\n}"


_SEGMENT = "const seg = cont.segment(length: 120 mm, backbone: 1 mm, modulus: 70 GPa, strain: 0.02, tendons: 8 mm);\n"
_ZERO20 = ", ".join(["0 deg"] * 20)
_ZERO6 = ", ".join(["0 deg"] * 6)
_ZERO7 = ", ".join(["0 deg"] * 7)


def _revolutes(n: int) -> str:
    rows = [f'    mech.revolute("j{i + 1}", axis: "{"zy"[i % 2]}", offset: [0 mm, 0 mm, {100 if i else 300} mm], '
            "lower: -170 deg, upper: 170 deg)" for i in range(n)]
    return "export const arm7 = mech.chain(base: base, joints: [\n" + ",\n".join(rows) + "\n], tool: [0 mm, 0 mm, 100 mm]);\n"


EXAMPLES.update({
    "COMPOSITE_INVALID": (
        "say what load the laminate carries",
        "import std.composite as comp;\nconst skin = comp.laminate(comp.carbon(), angles: [0 deg]);\n"
        "const c = comp.check(skin);",
        "import std.composite as comp;\nconst skin = comp.laminate(comp.carbon(), angles: [0 deg]);\n"
        "const c = comp.check(skin, nx: 100 [N/mm]);"),
    "NAVAL_INVALID": (
        "make the wall thinner than the tube's radius",
        _mech("naval as nav", 'export const tube = nav.housing(radius: 5 mm, wall: 6 mm, length: 300 mm, material: "steel");'),
        _mech("naval as nav", 'export const tube = nav.housing(radius: 50 mm, wall: 5 mm, length: 300 mm, material: "steel");')),
    "CONTINUUM_INVALID": (
        "give one bend for each segment: the trunk has two",
        _mech("continuum as cont", _SEGMENT + "export const trunk = cont.robot(segments: [seg, seg]);\n"
              "export const t = cont.tip(trunk, bends: [[20 deg, 0 deg]]);"),
        _mech("continuum as cont", _SEGMENT + "export const trunk = cont.robot(segments: [seg, seg]);\n"
              "export const t = cont.tip(trunk, bends: [[20 deg, 0 deg], [20 deg, 0 deg]]);")),
    "CONTINUUM_LIMIT": (
        "bend the segment no further than its backbone can strain",
        _mech("continuum as cont", _SEGMENT + "export const one = cont.robot(segments: [seg]);\n"
              "export const t = cont.tip(one, bends: [[200 deg, 0 deg]]);"),
        _mech("continuum as cont", _SEGMENT + "export const one = cont.robot(segments: [seg]);\n"
              "export const t = cont.tip(one, bends: [[60 deg, 0 deg]]);")),
    "COMBUSTOR_INVALID": (
        "lose from 2 to 10 % of the inlet pressure across the combustor: less cannot mix the gas",
        _mech("combustor as comb", 'export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, '
              'outlet: 1100 K, loss: 0.01);'),
        _mech("combustor as comb", 'export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, '
              'outlet: 1100 K, loss: 0.05);')),
    "GEAR_INVALID": (
        "give each gear at least 5 teeth",
        _mech("gear", 'export const p = gear.pair(m: 1 mm, pinion: 4, wheel: 30, face: 8 mm, torque: 1 [N*m]);'),
        _mech("gear", 'export const p = gear.pair(m: 1 mm, pinion: 14, wheel: 30, face: 8 mm, torque: 1 [N*m]);')),
    "THERMAL_INVALID": (
        "link two different nodes",
        _mech("thermal", 'export const l = thermal.link("stator", "stator", 2 [W/K]);'),
        _mech("thermal", 'export const l = thermal.link("stator", "housing", 2 [W/K]);')),
    "HEAT_INVALID": (
        "make the core's walls at least 0.15 mm thick: thinner ones do not print gas tight",
        _mech("heat", 'export const core = heat.checkerboard(length: 100 mm, width: 60 mm, height: 60 mm, '
              'channel: 1.5 mm, wall: 0.1 mm);'),
        _mech("heat", 'export const core = heat.checkerboard(length: 100 mm, width: 60 mm, height: 60 mm, '
              'channel: 1.5 mm, wall: 0.3 mm);')),
    "LATTICE_INVALID": (
        "keep the wall under a quarter of the cell, so the channels stay open",
        _mech("lattice", 'export const s = lattice.sheet("gyroid", x: 10 mm, y: 10 mm, z: 10 mm, cell: 5 mm, wall: 2 mm);'),
        _mech("lattice", 'export const s = lattice.sheet("gyroid", x: 10 mm, y: 10 mm, z: 10 mm, cell: 5 mm, wall: 0.5 mm);')),
    "LATTICE_TOO_LARGE": (
        "mesh a coupon of a few cells: the whole core is far more triangles than a printer's software takes as one file",
        _mech("lattice", 'export const s = lattice.sheet("gyroid", x: 300 mm, y: 300 mm, z: 150 mm, cell: 3 mm, wall: 0.3 mm);'),
        _mech("lattice", 'export const s = lattice.sheet("gyroid", x: 15 mm, y: 15 mm, z: 15 mm, cell: 3 mm, wall: 0.3 mm);')),
    "HUMANOID_INVALID": (
        "give one angle for each of the humanoid's 20 joints",
        _mech("humanoid as hum", "export const body = hum.humanoid(base: pelvis, height: 1.6 m, mass: 55 kg);\n"
              "export const c = hum.centroidal(body, [0 deg, 0 deg]);", frame="pelvis"),
        _mech("humanoid as hum", "export const body = hum.humanoid(base: pelvis, height: 1.6 m, mass: 55 kg);\n"
              f"export const c = hum.centroidal(body, [{_ZERO20}]);", frame="pelvis")),
    "ARM_INVALID": (
        "a gearbox's peak torque is at least its rated torque",
        _mech("arm as arm", "export const w = arm.harmonic(ratio: 100, rated: 12 [N*m], peak: 5 [N*m]);"),
        _mech("arm as arm", "export const w = arm.harmonic(ratio: 100, rated: 12 [N*m], peak: 30 [N*m]);")),
    "ARM_NOT_REDUNDANT": (
        "self-motion needs more joints than the task's six: use a seven-joint arm",
        _mech("mechanics as mech, arm as arm", _revolutes(6).replace("arm7", "arm6")
              + f"export const s = arm.self_motion(arm6, [{_ZERO6}]);", frame="base"),
        _mech("mechanics as mech, arm as arm", _revolutes(7) + f"export const s = arm.self_motion(arm7, [{_ZERO7}]);",
              frame="base")),
})


def _drive(extra: str) -> str:
    return _mech("mechanics as mech, kinematics as kin",
                 'export const d = kin.drive(kind: "mecanum", wheel_radius: 50 mm, track: 400 mm, mass: 10 kg'
                 + extra + ",\n    motor: mech.motor(continuous: 0.05 [N*m], peak: 0.12 [N*m], max_speed: 600 rpm), "
                 "ratio: 10);")


def _ftc(motor: str) -> str:
    return _mech("kinematics as kin, ftc as ftc",
                 f'export const drive_motor = ftc.motor("{motor}");\n'
                 'export const chassis = kin.drive(kind: "mecanum", wheel_radius: ftc.wheel("gobilda_mecanum_104"),\n'
                 "    track: 380 mm, wheelbase: 330 mm, mass: 12 kg, motor: drive_motor);")


_CURL = ('mech.revolute("curl", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -45 deg, upper: 45 deg)')
_TURN = ('mech.revolute("turn", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -60 deg, upper: 60 deg)')


def _tree(first: str, second: str) -> str:
    return _mech("mechanics as mech, kinematics as kin",
                 "export const robot = kin.tree(base: body, branches: [\n"
                 f"    {first},\n    {second}]);", frame="body")


_ARM_BRANCH = f'kin.branch("arm", joints: [{_TURN}], tool: [80 mm, 0 mm, 0 mm])'
_FINGER_BRANCH = f'kin.branch("finger", parent: "arm", joints: [{_CURL}], tool: [20 mm, 0 mm, 0 mm])'


def _stewart(z: str) -> str:
    return _mech("parallel as par",
                 "export const rig = par.stewart(base: 150 mm, platform: 100 mm, base_gap: 20 deg, platform_gap: 20 deg,\n"
                 "    legs: [200 mm, 300 mm], joint_max: 40 deg);\n"
                 f"export const f = par.stewart_forces(rig, at: [0 mm, 0 mm, {z}], load: [0 N, 0 N, -60 N]);")


_BELT = _mech("mechanics as mech, gantry as gan",
              "const stepper = mech.motor(continuous: 0.4 [N*m], peak: 0.45 [N*m], max_speed: 1000 rpm);\n"
              "export const x = gan.belt_axis(travel: 600 mm, pulley_teeth: 20, pitch: 2 mm, moving_mass: 1.5 kg,\n"
              "    motor: stepper);\n"
              "export const z = gan.screw_axis(travel: 150 mm, lead: 5 mm, diameter: 12 mm, root: 9.8 mm, length: 250 mm,\n"
              '    supports: "fixed_supported", moving_mass: 3 kg, motor: stepper, rating: 4500 N, vertical: true);\n'
              "export const c = AXIS.critical_speed;")


def _fleet(to: str) -> str:
    return ("frame floor;\n@navigate module w {\n    import std.map as map;\n    import std.navigate as nav;\n"
            "    import std.fleet as fleet;\n"
            '    const hall = map.grid(frame: floor, resolution: 250 mm, size: [40 m, 20 m], revision: "t1");\n'
            '    const base = nav.base(name: "amr", wheel_radius: 75 mm, track: 450 mm, max_speed: 1 [m/s],\n'
            '        max_turn: 90 [deg/s], footprint: 300 mm, localization: "test");\n'
            "    const amr = fleet.robot(base: base, battery: 100 [W*h], drive_power: 100 W, idle_power: 20 W,\n"
            "        charge_power: 200 W);\n"
            '    const dock = fleet.dock("dock", at: point(1 m, 1 m, 0 m, frame: floor));\n'
            '    const a = fleet.station("a", at: point(11 m, 1 m, 0 m, frame: floor));\n'
            '    const b = fleet.station("b", at: point(11 m, 6 m, 0 m, frame: floor));\n'
            '    export const p = fleet.plan(hall, places: [dock, a, b], units: [fleet.unit("r", amr, at: "dock")],\n'
            f'        jobs: [fleet.job("j", from: "a", to: "{to}")]);\n}}')


EXAMPLES.update({
    "DRIVE_MOTION_IMPOSSIBLE": (
        "a mecanum drive needs its wheelbase as well as its track",
        _drive(""),
        _drive(", wheelbase: 300 mm")),
    "FTC_PART_UNKNOWN": (
        "name a catalog part exactly (the 312 rpm Yellow Jacket)",
        _ftc("gobilda_5203_321"),
        _ftc("gobilda_5203_312")),
    "KIN_TREE_INVALID": (
        "declare a branch before the branches mounted on it",
        _tree(_FINGER_BRANCH, _ARM_BRANCH),
        _tree(_ARM_BRANCH, _FINGER_BRANCH)),
    "LINKAGE_CANNOT_ASSEMBLE": (
        "drive the rocker only where the loop closes (here, about 53 to 110 deg)",
        _mech("linkage as lk", "const fb = lk.fourbar(ground: 60 mm, input: 50 mm, coupler: 20 mm, output: 70 mm);\n"
              "export const p = lk.fourbar_at(fb, input: 180 deg);"),
        _mech("linkage as lk", "const fb = lk.fourbar(ground: 60 mm, input: 50 mm, coupler: 20 mm, output: 70 mm);\n"
              "export const p = lk.fourbar_at(fb, input: 80 deg);")),
    "PARALLEL_SINGULAR": (
        "raise the platform: flat legs cannot hold up a weight",
        _stewart("0 mm"),
        _stewart("250 mm")),
    "GANTRY_UNKNOWN": (
        "a belt has no critical speed to ask for; the lead screw does",
        _BELT.replace("AXIS", "x"),
        _BELT.replace("AXIS", "z")),
    "FLEET_INVALID": (
        "send the job to a place the plan declares",
        _fleet("nowhere"),
        _fleet("b")),
})


_TWO_LINK = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
             "    export const arm = mech.chain(base: base, joints: [\n"
             '        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg),\n'
             '        mech.revolute("elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg)\n'
             "    ], tool: [0 mm, 0 mm, 150 mm]);\n}\n")


def _swing(body: str) -> str:
    return (_TWO_LINK + "@motion module mv {\n    import std.motion as motion;\n"
            "    export const swing = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [90 deg, 0 deg],\n"
            "        duration: 2 s, max_speed: 60 [deg/s]);\n    " + body.replace("\n", "\n    ") + "\n}")


def _linked(extra: str) -> str:
    return ("frame base;\n@cad module parts {\n    import std.cad as cad;\n    import std.material as mat;\n"
            '    export const bar = mat.assign(cad.box(size: [100 mm, 20 mm, 10 mm]), mat.named("6061-t6"));\n'
            "    export const p = mat.properties(bar);\n}\n"
            "@mechanics module arm {\n    import std.mechanics as mech;\n"
            "    export const robot = mech.chain(base: base, joints: [\n"
            '        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,\n'
            f"                      link: parts.p{extra})\n"
            "    ], tool: [100 mm, 0 mm, 0 mm]);\n}")


def _sweep(dist: str) -> str:
    return (_TWO_LINK + "@sim module s {\n    import std.scenario as scn;\n"
            f"    export const d = {dist};\n}}")


RESOLVED = {"CHOICE_PLACEMENT", "CHOICE_METHOD_INVALID", "CHOICE_INFEASIBLE", "CHOICE_BUDGET_EXCEEDED",
            "CHOICE_STALE"}


def _forearm(reach: str) -> str:
    return ("const upper = 160 mm;\n"
            f"const reach = {reach};\n"
            "const forearm: Length = choose in 150 mm .. 250 mm minimizing forearm\n"
            "    subject to [upper + forearm >= reach] with (method: grid(step: 10 mm));")


# A broken example whose picks were recorded for an earlier version of it, then the source changed.
EARLIER = {"CHOICE_STALE": _forearm("330 mm")}

EXAMPLES.update({
    "CHOICE_PLACEMENT": (
        "make the choose the constant's whole value, then add to it",
        "const a = 1 m + choose in 1 m .. 2 m;",
        "const extra: Length = choose in 1 m .. 2 m;\nconst a = 1 m + extra;"),
    "CHOICE_METHOD_INVALID": (
        "search with a method Da Ponte knows: grid(step:) or a list",
        "const a: Length = choose in 1 m .. 2 m with (method: random);",
        "const a: Length = choose in 1 m .. 2 m with (method: grid(step: 100 mm));"),
    "CHOICE_INFEASIBLE": (
        "ask for a reach the range can give: 160 mm plus at most 250 mm",
        "const forearm: Length = choose in 150 mm .. 250 mm minimizing forearm\n"
        "    subject to [160 mm + forearm >= 600 mm] with (method: grid(step: 10 mm));",
        "const forearm: Length = choose in 150 mm .. 250 mm minimizing forearm\n"
        "    subject to [160 mm + forearm >= 330 mm] with (method: grid(step: 10 mm));"),
    "CHOICE_BUDGET_EXCEEDED": (
        "search a coarser grid, or raise the budget",
        "const n = choose in 1 .. 100000 with (method: grid(step: 1), budget: 50);",
        "const n = choose in 1 .. 100000 with (method: grid(step: 5000), budget: 50);"),
    "CHOICE_STALE": (
        "the reach changed from 330 mm since the pick was made: run `daponte resolve` again",
        _forearm("360 mm"),
        _forearm("360 mm")),
    "CHOICE_UNRESOLVED": (
        "run `daponte resolve` to pick the value (it is recorded in daponte.choices), or write the value down",
        "const forearm: Length = choose in 150 mm .. 250 mm minimizing forearm\n"
        "    subject to [160 mm + forearm >= 330 mm] with (method: grid(step: 10 mm));",
        "const forearm = 170 mm;"),
    "ARGUMENT_CONFLICT": (
        "the link's properties already give its mass: drop mass:",
        _linked(", mass: 1 kg"),
        _linked("")),
    "MOTION_INVALID": (
        "ignore a body the robot has (pedestal, not pedestl)",
        _swing('const z = motion.keepout(center: point(0 mm, 0 mm, -50 mm, frame: base), size: [1 m, 1 m, 0.1 m],\n'
               '    ignore: ["pedestl"]);\nconst c = motion.clear_of(swing, z);'),
        _swing('const z = motion.keepout(center: point(0 mm, 0 mm, -50 mm, frame: base), size: [1 m, 1 m, 0.1 m],\n'
               '    ignore: ["pedestal"]);\nconst c = motion.clear_of(swing, z);')),
    "KEEPOUT_VIOLATION": (
        "move the box out of the arm's swing (or plan a path around it)",
        _swing("const wall = motion.keepout(center: point(200 mm, 0 mm, 200 mm, frame: base), size: [40 mm, 100 mm, 40 mm]);\n"
               "const checked = motion.verify(swing, zones: [wall]);"),
        _swing("const wall = motion.keepout(center: point(-300 mm, 0 mm, 200 mm, frame: base), size: [40 mm, 100 mm, 40 mm]);\n"
               "const checked = motion.verify(swing, zones: [wall]);")),
    "SCENARIO_INVALID": (
        "give the low end of the range first",
        _sweep("scn.uniform(5 g, 1 g)"),
        _sweep("scn.uniform(1 g, 5 g)")),
})


_MARKER = "[[290, 210], [350, 210], [350, 270], [290, 270]]"  # a 40 mm marker 400 mm in front of the camera


def _marker(meaning: str, use: str = "") -> str:
    return (_CAMERA + f"    export const mk = vision.marker_pose(c, corners: {_MARKER}, size: 40 mm, score: 0.93{meaning});\n"
            + (f"    {use}\n" if use else "") + "}")


_MILL = ('@cad module parts {\n    import std.cad as cad;\n    const bar = cad.box(size: [100 mm, 30 mm, 6 mm]);\n'
         '    export const plate = cad.hole(bar, x: 30 mm, y: 0 mm, diameter: 10 mm + 0.015 mm - 0 mm tol, name: "bore");\n}\n'
         "@fabricate(process: cnc) module mill {\n    import std.cnc as cnc;\n"
         '    const router = cnc.machine(name: "router", travel: [300 mm, 300 mm, 60 mm], max_spindle: 24000 rpm,\n'
         "        max_feed: 3000 [mm/min]);\n"
         '    const stock = cnc.stock(size: STOCK, material: "aluminium");\n'
         "    const em6 = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2);\n"
         "    const dr10 = cnc.drill_bit(number: 3, diameter: 10 mm);\n"
         "    export const job = cnc.job(part: parts.plate, stock: stock, machine: router, steps: [STEP]);\n}")


def _mill(step: str, stock: str = "[110 mm, 40 mm, 6 mm]") -> str:
    return _MILL.replace("STOCK", stock).replace("STEP", step)


_BORE = ("cnc.helical_bore(hole: parts.plate.features.bore, tool: em6, spindle: 18000 rpm, feed: 600 [mm/min],\n"
         "        pitch: 0.5 mm)")
_SWARF = '@cad module parts {\n    import std.cad as cad;\n    fn pt(x: Length, y: Length, turn: Angle) -> Array<Length> = [x * cos(turn) - y * sin(turn), x * sin(turn) + y * cos(turn)];\n    fn section(h: Length, rc: Length, turn: Angle, z: Length) -> Sketch {\n        const e = h - rc;\n        const m = rc * 0.7071067811865476;\n        return cad.on(cad.outline(start: pt(h, -e, turn), segments: [\n            cad.line(to: pt(h, e, turn)), cad.arc(to: pt(e, h, turn), through: pt(e + m, e + m, turn)),\n            cad.line(to: pt(-e, h, turn)), cad.arc(to: pt(-h, e, turn), through: pt(-e - m, e + m, turn)),\n            cad.line(to: pt(-h, -e, turn)), cad.arc(to: pt(-e, -h, turn), through: pt(-e - m, -e - m, turn)),\n            cad.line(to: pt(e, -h, turn)), cad.arc(to: pt(h, -e, turn), through: pt(e + m, -e - m, turn))]), plane: "xy", at: z);\n    }\n    export const post = cad.union(cad.translate(cad.box([20 mm, 20 mm, 3 mm]), z: -1.5 mm),\n        cad.loft([section(6 mm, 2 mm, 0 deg, 0 mm), section(4 mm, 1.5 mm, 20 deg, 8 mm)], ruled: true));\n}\n@fabricate(process: cnc) module mill {\n    import std.mill3d as mill3d;\n    const umc = mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg],\n        max_spindle: 12000 rpm, max_feed: 6000 [mm/min]);\n    const side = mill3d.flat_mill(number: 1, diameter: DIA, reach: 16 mm, holder: 12 mm);\n    export const job = mill3d.job(part: parts.post, stock: mill3d.block(size: [22 mm, 22 mm, 14 mm], material: "6061-t6"),\n        machine: umc, steps: [mill3d.swarf(tool: side, low: 0 mm, high: 8 mm)]);\n}'


_DRILL = "cnc.drill(hole: parts.plate.features.bore, tool: TOOL, spindle: 3000 rpm, feed: 100 [mm/min], peck: 2 mm)"


EXAMPLES.update({
    "VISION_SCORE_MEANING_REQUIRED": (
        "say what the detector's score means",
        _marker(""),
        _marker(', score_meaning: "detector score"')),
    "VISION_SCORE_NOT_PROBABILITY": (
        "use a raw detector score as a score; only a calibrated one is a probability",
        _marker(', score_meaning: "detector score"', "export const p = mk.probability;"),
        _marker(', score_meaning: "calibrated probability"', "export const p = mk.probability;")),
    "ELEC_DIRECTION": (
        "drive the servo's signal from the board's output, not from the supply",
        _rig().replace("from: board.pins.io, to: servo.pins.signal", "from: supply.pins.out, to: servo.pins.signal"),
        _rig()),
    "MACHINING_SETUP_INVALID": (
        "cut the plate from stock at least as big as it (100 by 30 by 6 mm)",
        _mill(_BORE, stock="[90 mm, 40 mm, 6 mm]"),
        _mill(_BORE)),
    "MACHINING_SETUP_INCOMPLETE": (
        "give the cut its spindle speed and feed",
        _mill("cnc.helical_bore(hole: parts.plate.features.bore, tool: em6, pitch: 0.5 mm)"),
        _mill(_BORE)),
    "MACHINING_GOUGE": (
        "flank a wall that twists with a smaller tool: a 6 mm one's side cannot follow the twist within the tolerance",
        _SWARF.replace("DIA", "6 mm"),
        _SWARF.replace("DIA", "3 mm")),
    "MACHINING_TOOL_INVALID": (
        "drill with a drill bit the hole's size, not an end mill",
        _mill(_DRILL.replace("TOOL", "em6")),
        _mill(_DRILL.replace("TOOL", "dr10"))),
})


def _skid(robot: str) -> str:
    return _mech("mechanics as mech, ground as gnd",
                 "const motor = mech.motor(continuous: 0.4 [N*m], peak: 1.2 [N*m], max_speed: 3000 rpm);\n"
                 "export const tank = gnd.tracked(length: 500 mm, width: 80 mm, gauge: 350 mm, sprocket: 50 mm, mass: 25 kg,\n"
                 "    motor: motor, ratio: 30, friction: 0.8, lateral_friction: 0.5);\n"
                 "export const skid = gnd.skid_steer(wheelbase: 300 mm, track: 350 mm, wheel: 75 mm, mass: 15 kg,\n"
                 "    motor: motor, motors: 4, ratio: 20, friction: 0.9, lateral_friction: 0.6);\n"
                 f'export const t = gnd.terrain({robot}, soil: "snow");')


def _legs(use: str) -> str:
    return _mech("mechanics as mech, kinematics as kin, ik as ik",
                 "fn leg(name: Text, y: Length) -> Branch = kin.branch(name, mount: [60 mm, y, 0 mm], tool: [80 mm, 0 mm, 0 mm],\n"
                 '    joints: [mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -45 deg, upper: 45 deg),\n'
                 '             mech.revolute("knee", axis: "y", offset: [30 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg)]);\n'
                 'export const robot = kin.tree(base: base, branches: [leg("a", 40 mm), leg("b", -40 mm)]);\n' + use,
                 frame="base")


def _quad(stance: str) -> str:
    return _mech("mechanics as mech, kinematics as kin",
                 "const servo = mech.motor(continuous: 0.5 [N*m], peak: 1 [N*m]);\n"
                 "fn leg(name: Text, x: Length, y: Length, yaw: Angle) -> Branch = kin.branch(name, mount: [x, y, 0 mm],\n"
                 "    rotate: rot_z(yaw), tool: [0 mm, 0 mm, -80 mm],\n"
                 '    joints: [mech.revolute("femur", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,\n'
                 "                           motor: servo),\n"
                 '             mech.fixed("shin", offset: [60 mm, 0 mm, 0 mm])]);\n'
                 "export const robot = kin.tree(base: base, body_mass: 2 kg, body_com: [0 mm, 0 mm, 0 mm], branches: [\n"
                 '    leg("a", 100 mm, 100 mm, 0 deg), leg("b", 100 mm, -100 mm, 0 deg), leg("c", -100 mm, 100 mm, 180 deg),\n'
                 '    leg("d", -100 mm, -100 mm, 180 deg)]);\n'
                 f"export const torques = kin.stance_torques(robot, [0 deg, 0 deg, 0 deg, 0 deg], stance: {stance});",
                 frame="base")


def _fea(on: str = "+x", material: str = 'mat.named("6061-t6")') -> str:
    return ("@cad module parts {\n    import std.cad as cad;\n    import std.material as mat;\n"
            f"    export const bar = mat.assign(cad.translate(cad.box(size: [100 mm, 10 mm, 10 mm]), x: 50 mm),\n"
            f"        {material});\n}}\n"
            "@test module check {\n    import std.fea as fea;\n"
            '    export const beam = fea.static(part: parts.bar, supports: ["-x"],\n'
            f'        loads: [fea.force(on: "{on}", force: [0 N, 0 N, -100 N])], mesh: 5 mm, levels: 3);\n}}')


_BUDGET = ("@electrical module power {\n    import std.electrical as elec;\n"
           '    export const pack = elec.battery(name: "2S LiPo", voltage: 7.4 V, capacity: 2200 [mA*h], max_current: 20 A);\n'
           '    export const mcu = elec.part(name: "ESP32", pins: [\n'
           '        elec.pin(name: "vin", kind: "power_in", min: 4.5 V, max: 12 V, draw: 0.5 A),\n'
           '        elec.pin(name: "gnd", kind: "ground")]);\n'
           "    export const rig = elec.circuit(parts: [pack, mcu], wires: [\n"
           "        elec.wire(from: pack.pins.out, to: mcu.pins.vin), elec.wire(from: pack.pins.gnd, to: mcu.pins.gnd)]);\n"
           '    const idle = elec.phase("idle", duration: DURATION, active: [mcu]);\n'
           "    export const b = elec.budget(rig, source: pack.pins.out, phases: [idle]);\n}")


_RIGID = ("frame base;\n@cad module parts {\n    import std.material as mat;\n    export const al = mat.named(\"6061-t6\");\n}\n"
          "@mechanics module m {\n    import std.mechanics as mech;\n"
          "    export const arm = mech.chain(base: base, joints: [\n"
          '        mech.revolute("a", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)\n'
          "    ], tool: [100 mm, 0 mm, 0 mm]);\n}\n"
          "@test module checks {\n    import std.analysis as an;\n    const sag = SAG;\n}")


EXAMPLES.update({
    "GROUND_INVALID": (
        "ask about sinking into soil for a tracked robot, whose track model covers it",
        _skid("skid"),
        _skid("tank")),
    "IK_INVALID": (
        "a tree has many tips: say which branch the solver is for",
        _legs("export const foot = ik.solver(robot);"),
        _legs('export const foot = ik.solver(robot, branch: "a");')),
    "KIN_STANCE_INVALID": (
        "stand on at least three feet that are not in a line",
        _quad('["a", "b"]'),
        _quad('["a", "b", "c", "d"]')),
    "FEA_SELECTION_INVALID": (
        "load a face the bar has, such as +x",
        _fea(on="handle"),
        _fea()),
    "FEA_MATERIAL_INCOMPLETE": (
        "use a material with stiffness and Poisson's ratio, such as 6061-T6",
        _fea(material='mat.material(name: "mystery", density: 2 [g/cm^3])'),
        _fea()),
    "POWER_BUDGET_INVALID": (
        "give each phase a duration longer than zero",
        _BUDGET.replace("DURATION", "0 s"),
        _BUDGET.replace("DURATION", "60 s")),
    "ANALYSIS_MODEL_INSUFFICIENT": (
        "a rigid arm cannot bend: ask a beam model, which knows the link's section and material",
        _RIGID.replace("SAG", "an.deflection(m.arm, [0 deg])"),
        _RIGID.replace("SAG", "an.beam_deflection(length: 100 mm, width: 20 mm, height: 5 mm, material: parts.al,\n"
                              "        load: 10 N)")),
})


_BORED = ("@cad module parts {{\n    import std.cad as cad;\n"
          "    const plate = cad.extrude(cad.rect(120 mm, 40 mm), 8 mm);\n"
          '    const bored = cad.hole(plate, x: 30 mm, y: 0 mm, diameter: 8 mm, name: "bore");\n    {}\n}}')


def _harness(family: str = "JST-XH", cable_map: str = "[[1, 1], [2, 2], [3, 3]]") -> str:
    return ("@electrical module power {\n    import std.electrical as elec;\n"
            '    const psu = elec.part(name: "6 V supply", pins: [\n'
            '        elec.pin(name: "out", kind: "power_out", voltage: 6 V, max_current: 10 A),\n'
            '        elec.pin(name: "gnd", kind: "ground")]);\n'
            '    const servo = elec.part(name: "shoulder servo", pins: [\n'
            '        elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: 2.5 A),\n'
            '        elec.pin(name: "gnd", kind: "ground")]);\n'
            "    // board header J1 <- plug P1 == cable == plug P2 -> servo header J2\n"
            '    const j1 = elec.connector(name: "J1", family: "JST-XH", gender: "receptacle", contacts: 3, rating: 3 A);\n'
            f'    const p1 = elec.connector(name: "P1", family: "{family}", gender: "plug", contacts: 3, rating: 3 A);\n'
            '    const p2 = elec.connector(name: "P2", family: "JST-XH", gender: "plug", contacts: 3, rating: 3 A);\n'
            '    const j2 = elec.connector(name: "J2", family: "JST-XH", gender: "receptacle", contacts: 3, rating: 3 A);\n'
            f'    const lead = elec.cable(name: "servo lead", from: p1, to: p2, map: {cable_map}, rating: 3 A);\n'
            "    export const rig = elec.circuit(parts: [psu, servo],\n"
            "        wires: [elec.link(from: psu.pins.out, to: servo.pins.vplus,\n"
            "                          enter: elec.contact(j1, 1), exit: elec.contact(j2, 1)),\n"
            "                elec.wire(from: psu.pins.gnd, to: servo.pins.gnd)],\n"
            "        mates: [elec.mate(j1, p1), elec.mate(p2, j2)],\n"
            "        cables: [lead]);\n}")


def _converters(feedback: str) -> str:
    return ("@electrical module e {\n    import std.electrical as elec;\n"
            '    const pack = elec.battery(name: "pack", voltage: 12 V, capacity: 2 [A*h], max_current: 20 A);\n'
            '    const a = elec.converter(name: "a", input_min: 1 V, input_max: 20 V, output: 5 V, max_current: 9 A);\n'
            '    const b = elec.converter(name: "b", input_min: 1 V, input_max: 20 V, output: 5 V, max_current: 9 A);\n'
            '    const dev = elec.part(name: "dev", pins: [elec.pin(name: "vin", kind: "power_in", min: 4 V, max: 6 V, '
            "draw: 1 A)]);\n"
            "    export const c = elec.circuit(parts: [pack, a, b, dev], wires: [\n"
            f"        elec.wire(from: {feedback}, to: a.pins.vin),\n"
            "        elec.wire(from: a.pins.out, to: b.pins.vin),\n"
            "        elec.wire(from: b.pins.out, to: dev.pins.vin)]);\n}")


EXAMPLES.update({
    "FEATURE_REMOVED": (
        "cut away material clear of the bore, or the bore goes with it",
        _BORED.format("export const c = cad.cut(bored, cad.translate(cad.box(size: [20 mm, 20 mm, 20 mm]), x: 30 mm));"),
        _BORED.format("export const c = cad.cut(bored, cad.translate(cad.box(size: [20 mm, 20 mm, 20 mm]), x: -40 mm));")),
    "FEATURE_SPLIT": (
        "run the slot clear of the bore, so the bore stays one hole",
        _BORED.format('export const s = cad.slot(bored, x: 30 mm, y: 0 mm, length: 30 mm, width: 4 mm, name: "cross");'),
        _BORED.format('export const s = cad.slot(bored, x: -30 mm, y: 0 mm, length: 30 mm, width: 4 mm, name: "cross");')),
    "ELEC_CONNECTOR_MISMATCH": (
        "mate a JST-XH header with a JST-XH plug",
        _harness(family="Dupont"),
        _harness()),
    "ELEC_MAPPING_MISMATCH": (
        "wire the cable straight through, so contact 1 arrives at contact 1",
        _harness(cable_map="[[1, 3], [2, 2], [3, 1]]"),
        _harness()),
    "ELEC_CONVERTER_LOOP": (
        "feed the first converter from the battery, not from the second converter",
        _converters("b.pins.out"),
        _converters("pack.pins.out")),
    "CONTROL_NOT_COMPILABLE": (
        "keep text out of the tick: the device has no strings",
        _ctl("fn label(x: Scalar) -> Text = text(x, digits: 2);\n"
             "    fn twice(x: Scalar) -> Scalar { const t = label(x); return x * 2; }\n"
             "    export fn tick(state: State, input: Input) -> Step = Step(state: state, y: twice(input.x));"),
        _ctl("fn twice(x: Scalar) -> Scalar { return x * 2; }\n"
             "    export fn tick(state: State, input: Input) -> Step = Step(state: state, y: twice(input.x));")),
})


def _project(body: str, **files: str) -> dict:
    """A package whose src/main.dp holds `body`, with other files under src/ (`runs__bench_csv` is runs/bench.csv)."""
    out = {"daponte.toml": _manifest(), "src/main.dp": source(body).replace("module demo", "module main", 1)}
    for key, text in files.items():
        name, ext = key.rsplit("_", 1)
        out["src/" + name.replace("__", "/") + "." + ext] = text
    return out


def _urdf(axis: str = "0 0 1") -> str:
    return ('<robot name="pan">\n  <link name="base"/>\n  <link name="l1"/>\n  <link name="tool0"/>\n'
            '  <joint name="yaw" type="revolute"><parent link="base"/><child link="l1"/><origin xyz="0 0 0.1"/>\n'
            f'    <axis xyz="{axis}"/><limit lower="-3" upper="3"/></joint>\n'
            '  <joint name="flange" type="fixed"><parent link="l1"/><child link="tool0"/><origin xyz="0.2 0 0"/></joint>\n'
            "</robot>\n")


def _from_urdf(file: str = "pan.urdf", tip: str = "tool0") -> str:
    return ("frame world;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            f'    export const robot = mech.from_urdf(file: "{file}", base: world, tip: "{tip}");\n}}')


_BENCH = "# recorded on the bench\nt_s,q_shoulder_rad,q_elbow_rad\n10.0,0,0\n10.5,0.2,0.1\n11.0,0.4,0.2\n"


def _replay(file: str = "runs/bench.csv") -> str:
    return (_TWO_LINK + "@motion module mo {\n    import std.replay as replay;\n"
            f'    export const bench = replay.load(m.arm, file: "{file}");\n}}')


EXAMPLES.update({
    "URDF_INVALID": (
        "end the chain at a link the file has: tool0",
        _project(_from_urdf(tip="nowhere"), pan_urdf=_urdf()),
        _project(_from_urdf(), pan_urdf=_urdf())),
    "URDF_AXIS_FLIPPED": (
        "turn the joint about +z in the URDF, so its angles mean the same in both",
        _project(_from_urdf(), pan_urdf=_urdf("0 0 -1")),
        _project(_from_urdf(), pan_urdf=_urdf())),
    "ASSET_NOT_FOUND": (
        "name the file as it is spelled on disk",
        _project(_from_urdf(file="pan.udrf"), pan_urdf=_urdf()),
        _project(_from_urdf(), pan_urdf=_urdf())),
    "ASSET_OUTSIDE_ROOTS": (
        "keep the recording inside the package and name it from there",
        _project(_replay("../../bench.csv"), runs__bench_csv=_BENCH),
        _project(_replay(), runs__bench_csv=_BENCH)),
    "REPLAY_STREAM_MISSING": (
        "record a column for every joint: the arm has a shoulder and an elbow",
        _project(_replay(), runs__bench_csv=_BENCH.replace("q_elbow_rad", "q_wrist_rad")),
        _project(_replay(), runs__bench_csv=_BENCH)),
    "REPLAY_INVALID": (
        "time in a recording only moves forward",
        _project(_replay(), runs__bench_csv=_BENCH.replace("10.5,", "9.5,")),
        _project(_replay(), runs__bench_csv=_BENCH)),
})


_POSE = "module lib {\n    export record Pose { x: Length; }\n    export const origin = Pose(x: 0 mm);\n}\n"


def _two_versions(use: str) -> dict:
    return {"daponte.toml": _manifest(extra='\n[dependencies]\nold = { path = "deps/geo1" }\nnew = { path = "deps/geo2" }\n'),
            "src/main.dp": f"module main {{\n    import old;\n    import new;\n    {use}\n}}\n",
            "deps/geo1/daponte.toml": _manifest("geo", "0.1.0", "src/lib.dp"), "deps/geo1/src/lib.dp": _POSE,
            "deps/geo2/daponte.toml": _manifest("geo", "0.2.0", "src/lib.dp"), "deps/geo2/src/lib.dp": _POSE}


EXAMPLES.update({
    "PACKAGE_TYPE_INCOMPATIBLE": (
        "two versions' Pose types are different types: build the new one from the old one's fields",
        _two_versions("const p: new.Pose = old.origin;"),
        _two_versions("const p: new.Pose = new.Pose(x: old.origin.x);")),
})


def _glove_fw(board: str = "seeed_xiao_esp32s3", sources: str = '[fw.imu("yaw"), fw.analog(1)]', link: str = "") -> str:
    return ("@teleop module glove {\n    import std.teleop as tp;\n"
            '    export const hand = tp.glove(name: "flex glove", calibration: "bench", channels: [\n'
            '        tp.channel("turn", raw: [-12000, 12000], value: [-120 deg, 120 deg]),\n'
            '        tp.channel("bend", raw: [2600, 1300], value: [0 deg, 90 deg])]);\n}\n'
            "@device module devices {\n    import std.firmware as fw;\n"
            f'    export const glove_fw = fw.glove(name: "glove", board: "{board}", glove: glove.hand, rate: 100 Hz{link},\n'
            f"        sources: {sources});\n}}")


EXAMPLES.update({
    "FIRMWARE_BOARD_UNKNOWN": (
        "build for a board Da Ponte generates firmware for, such as the XIAO ESP32-S3",
        _glove_fw(board="arduino-uno"),
        _glove_fw()),
    "FIRMWARE_PIN_INVALID": (
        "read the sensor on an ADC1 pin: ADC2 is taken while the radio is on",
        _glove_fw(sources='[fw.imu("yaw"), fw.analog(43)]'),
        _glove_fw()),
    "FIRMWARE_SOURCE_INVALID": (
        "give one source for each glove channel, in order: turn, then bend",
        _glove_fw(sources='[fw.imu("yaw")]'),
        _glove_fw()),
    "FIRMWARE_LINK_INVALID": (
        "a link number fits in a byte: 0 to 255",
        _glove_fw(link=", link: 300"),
        _glove_fw(link=", link: 1")),
})


_ROBOT_REVISION = "aacaddff71be"  # the deploy example's robot model, as `daponte deploy` reports it


def _deploy(needs: str = 'deploy.driver("pwm", version: "^1.2")', has: str = "1.3.0", revision: str = _ROBOT_REVISION,
            calibration: str = "bench-1") -> str:
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            "    export const robot = mech.chain(base: base, joints: [\n"
            '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)\n'
            "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n"
            "@control(rate: 500 Hz) module behavior {\n    import std.control as control;\n"
            "    export record State { command: Angle; }\n    export record Input { target: Angle; }\n"
            "    export record Step { state: State; command: Angle; }\n"
            "    export const initial = State(command: 0 deg);\n"
            "    export fn tick(state: State, input: Input) -> Step = Step(state: State(command: input.target),\n"
            "                                                            command: input.target);\n"
            "    export const artifact = control.controller();\n}\n"
            "@device module bus {\n    import std.driver as drv;\n    import std.device as device;\n"
            '    const servo = drv.pwm_servo(name: "MG996R", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg], rate: 50 Hz);\n'
            "    export const system = device.system(robot: m.robot,\n"
            '        bindings: [device.bind(joint: "shoulder", actuator: servo, channel: 0, zero: 0 deg)],\n'
            '        faults: device.fault_policy(disconnected: "stop", stale: "hold", rejected: "hold", driver_error: "stop"));\n}\n'
            "@device module deployment {\n    import std.deploy as deploy;\n"
            '    export const bench = deploy.bundle(name: "arm-bench", controller: behavior.artifact, system: bus.system,\n'
            f'        calibration: "bench-1", drivers: [{needs}]);\n'
            '    export const desk = deploy.target(name: "desk-arm", board: "esp32-devkitc",\n'
            f'        robot_revision: "{revision}", calibration: "{calibration}",\n'
            f'        drivers: [deploy.driver("pwm", version: "{has}")]);\n}}')


EXAMPLES.update({
    "DEPLOY_INVALID": (
        "a target says the exact driver version it has installed",
        _deploy(has="latest"),
        _deploy()),
    "DEPLOY_DRIVER_MISSING": (
        "the servos are PWM: name the pwm driver the bundle needs",
        _deploy(needs='deploy.driver("bus", version: "^1.0")'),
        _deploy()),
})


def _sheet(letter: str) -> str:
    return ("@cad module p {\n    import std.cad as cad;\n    const blank = cad.box([80 mm, 60 mm, 8 mm]);\n"
            '    export const plate = cad.hole(blank, x: 0 mm, y: 10 mm, diameter: 22 mm ± 0.02 mm, name: "bearing");\n}\n'
            "@cad module s {\n    import std.drawing as drw;\n"
            '    const A = drw.datum("A", face: "bottom");\n'
            f'    const B = drw.datum("{letter}", face: "left");\n'
            '    export const sheet = drw.drawing(p.plate, name: "plate", title: "Motor plate", datums: [A, B],\n'
            f'        controls: [drw.position(p.plate.features.bearing, tolerance: 0.05 mm, datums: ["A", "{letter}"])]);\n}}')


EXAMPLES.update({
    "VEHICLE_INVALID": (
        "the times of a drive cycle increase",
        'import std.vehicle as veh;\nconst c = veh.cycle(name: "launch", times: [0 s, 0 s], speeds: [0 [m/s], 1 [m/s]]);',
        'import std.vehicle as veh;\nconst c = veh.cycle(name: "launch", times: [0 s, 5 s], speeds: [0 [m/s], 1 [m/s]]);'),
    "DRAWING_INVALID": (
        "name datums with capitals other than I, O and Q, which read as numbers",
        _sheet("I"),
        _sheet("B")),
})


_SIX_AXIS = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n    import std.medical as med;\n"
             "    export const arm = mech.chain(base: base, joints: [\n"
             '        mech.revolute("j1", axis: "z", offset: [0 mm, 0 mm, 300 mm], lower: -170 deg, upper: 170 deg),\n'
             '        mech.revolute("j2", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg),\n'
             '        mech.revolute("j3", axis: "y", offset: [0 mm, 0 mm, 350 mm], lower: -150 deg, upper: 150 deg),\n'
             '        mech.revolute("j4", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),\n'
             '        mech.revolute("j5", axis: "y", offset: [0 mm, 0 mm, 300 mm], lower: -120 deg, upper: 120 deg),\n'
             '        mech.revolute("j6", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)\n'
             '    ], tool: [0 mm, 0 mm, 150 mm], tool_axis: "z");\n'
             "    export const q = med.through_port(arm, port: point(450 mm, 0 mm, 300 mm, frame: base),\n"
             "        tip: point(450 mm, 0 mm, TIP, frame: base));\n}")


def _component(collision: str) -> str:
    return ("@cad module parts {\n    import std.cad as cad;\n    import std.material as mat;\n"
            '    export const bracket = mat.assign(cad.extrude(cad.rect(60 mm, 20 mm), 5 mm), mat.named("6061-t6"));\n'
            '    const wider = mat.assign(cad.extrude(cad.rect(70 mm, 20 mm), 5 mm), mat.named("6061-t6"));\n'
            "    export const coll = cad.collision(bracket, tolerance: 0.5 mm);\n"
            "    export const coll_wider = cad.collision(wider, tolerance: 0.5 mm);\n}\n"
            "@component module servo {\n    import std.component as comp;\n"
            f'    export const bracket = comp.define(name: "bracket", revision: "r3", design: parts.bracket,\n'
            f"        collision: {collision});\n}}")


EXAMPLES.update({
    "MEDICAL_INVALID": (
        "put the instrument's tip beyond the port, not at it: the shaft runs through the port to the tip",
        _SIX_AXIS.replace("TIP", "300 mm"),
        _SIX_AXIS.replace("TIP", "250 mm")),
    "COMPONENT_INVARIANT_VIOLATED": (
        "make the collision view from the same design the component uses",
        _component("parts.coll_wider"),
        _component("parts.coll")),
})


def _hexapod(phases: str) -> str:
    def leg(name: str, x: int, side: int) -> str:
        return (f'    kin.branch("{name}", mount: [{x} mm, {40 * side} mm, 0 mm], tool: [0 mm, 0 mm, -60 mm], joints: [\n'
                '        mech.revolute("coxa", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -70 deg, upper: 70 deg, mass: 15 g),\n'
                f'        mech.revolute("femur", axis: "x", offset: [0 mm, {30 * side} mm, 0 mm], lower: -90 deg, upper: 90 deg,\n'
                f"                      mass: 20 g, com: [0 mm, {25 * side} mm, 0 mm]),\n"
                f'        mech.revolute("tibia", axis: "x", offset: [0 mm, {50 * side} mm, 0 mm], lower: -120 deg, upper: 120 deg,\n'
                "                      mass: 25 g, com: [0 mm, 0 mm, -30 mm])])")
    legs = ",\n".join(leg(*t) for t in (("lf", 70, 1), ("lm", 0, 1), ("lb", -70, 1),
                                        ("rf", 70, -1), ("rm", 0, -1), ("rb", -70, -1)))
    return _mech("mechanics as mech, kinematics as kin",
                 "export const robot = kin.tree(base: body, body_mass: 400 g, branches: [\n" + legs + "]);\n"
                 "const stand = [" + ", ".join(["0 deg"] * 18) + "];\n"
                 f"export const plan = kin.gait(robot, stand: stand, phases: {phases}, stride: 40 mm, lift: 20 mm, cycle: 1 s);",
                 frame="body")


EXAMPLES.update({
    "BOARD_INVALID": (
        "drill the pad smaller than the pad, so copper is left around the hole",
        '@electrical module m {\n    import std.board as brd;\n'
        '    export const p = brd.pad("1", at: [0 mm, 0 mm], size: [1.7 mm, 1.7 mm], drill: 2 mm);\n}',
        '@electrical module m {\n    import std.board as brd;\n'
        '    export const p = brd.pad("1", at: [0 mm, 0 mm], size: [1.7 mm, 1.7 mm], drill: 1 mm);\n}'),
    "GAIT_INVALID": (
        "swing the legs in at least two groups, so one group stands while the other steps (a tripod here)",
        _hexapod('[["lf", "rm", "lb", "rf", "lm", "rb"]]'),
        _hexapod('[["lf", "rm", "lb"], ["rf", "lm", "rb"]]')),
})


def _spin(target: str) -> str:
    return _mech("mechanics as mech",
                 'const spin = mech.chain(base: base, joints: [mech.revolute(name: "j", axis: "z",\n'
                 "    offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg)], tool: [100 mm, 0 mm, 0 mm]);\n"
                 f"export const q = mech.ik(spin, point({target}, frame: base));", frame="base")


def _inspect(diameter: str) -> str:
    return ("@cad module parts {\n    import std.cad as cad;\n"
            "    export const p = cad.hole(cad.box(size: [60 mm, 30 mm, 8 mm]), x: 0 mm, y: 0 mm,\n"
            f'        diameter: {diameter}, name: "bore");\n}}\n'
            "@measure module qc {\n    import std.measure as meas;\n"
            '    export const r = meas.inspect(parts.p.features.bore, dimension: "diameter",\n'
            '        measured: measured(8.01 mm ± 0.004 mm, source: "bore gauge"), rule: "guard_band");\n}')


EXAMPLES.update({
    "SOLVER_INCONCLUSIVE": (
        "aim for a point the tool can reach: one turning joint sweeps a circle, so nothing above it is reached",
        _spin("0 mm, 0 mm, 100 mm"),
        _spin("0 mm, 100 mm, 0 mm")),
    "INSPECTION_NO_TOLERANCE": (
        "tolerance the bore in the design, so a measurement has limits to be judged against",
        _inspect("8 mm"),
        _inspect("8 mm ± 0.02 mm")),
})


_CAL = ("# bench calibration, measured with a dial gauge rig\nq_shoulder_rad,q_elbow_rad,x_m,y_m,z_m\n"
        "-1.0,0.5,0.244935,-0.235708,0\n-0.5,-1.2,0.160458,-0.240232,0\n0.0,1.0,0.279429,0.132437,0\n"
        "0.4,-0.6,0.329473,0.054677,0\n0.8,1.4,0.045788,0.267257,0\n1.2,-0.2,0.147064,0.315442,0\n")


def _calibrate(elbow_at: str) -> str:
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            "    export const arm = mech.chain(base: base, joints: [\n"
            '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),\n'
            f'        mech.revolute("elbow", axis: "z", offset: [{elbow_at}, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg)\n'
            "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n"
            "@measure module cal {\n    import std.measure as meas;\n"
            '    export const c = meas.fit_offsets(m.arm, data: "cal.csv", joints: ["shoulder", "elbow"]);\n}')


EXAMPLES.update({
    "MEASURE_NOT_IDENTIFIABLE": (
        "model the arm as built: with the elbow on the shoulder's axis the two offsets move the tool alike",
        _project(_calibrate("0 mm"), cal_csv=_CAL),
        _project(_calibrate("200 mm"), cal_csv=_CAL)),
})


_VLOG = ('{"clocks": ["board"], "revisions": {"calibration": "cal-1", "controller": "pid-91ab", "device": "fw-12", '
         '"model": "arm-4f2c"}, "run_id": "bench-7", "schema": "daponte.run-log/1", "streams": ['
         '{"clock": "board", "kind": "measured", "name": "q_shoulder", "unit": "rad"}, '
         '{"clock": "board", "kind": "measured", "name": "q_elbow", "unit": "rad"}]}\n'
         '{"s": "q_shoulder", "seq": 0, "t": 10.0, "v": 0.0}\n{"s": "q_elbow", "seq": 0, "t": 10.0, "v": 0.0}\n'
         '{"s": "q_shoulder", "seq": 1, "t": 10.1, "v": 0.1}\n{"s": "q_elbow", "seq": 1, "t": 10.1, "v": 0.05}\n')

_RECORD = "@record module rec {\n    import std.record as rlog;\n    export const bench = rlog.load(file: \"bench.vlog\");\n}"


EXAMPLES.update({
    "RECORD_INVALID": (
        "log only the streams the header declares (q_shoulder and q_elbow)",
        _project(_RECORD, bench_vlog=_VLOG.replace('{"s": "q_elbow", "seq": 1', '{"s": "q_wrist", "seq": 1')),
        _project(_RECORD, bench_vlog=_VLOG)),
})


_ENC = "t_s,angle_rad\n" + "".join(f"{k / 100:.2f},{0.5 * k / 100:.4f}\n" for k in range(21))  # 0.5 rad/s for 0.2 s


def _kalman(sigma: str) -> str:
    return ("clock board;\n@sensor module joint {\n    import std.sensor as sensor;\n    import std.estimate as est;\n"
            '    const enc = sensor.define(name: "encoder", range: [-10 rad, 10 rad], clock: board, rate: 100 Hz,\n'
            f'        {sigma}calibration: "enc-1");\n'
            '    const e_log = sensor.recording(enc, file: "enc.csv", column: "angle_rad");\n'
            '    export const k = est.kalman(streams: [e_log], model: "constant", process_noise: 0.1 [rad/s]);\n}')


EXAMPLES.update({
    "ESTIMATE_INVALID": (
        "give the sensor its noise (sigma), so the filter knows how much to trust it",
        _project(_kalman(""), enc_csv=_ENC),
        _project(_kalman("sigma: 0.01 rad, "), enc_csv=_ENC)),
})


def _arm_fw(field: str = "lift", actuator: str = "", wiring: str = "pins: [4, 5]", system_robot: str = "m.arm",
            ids: tuple = (0, 1), wrist: str = "") -> str:
    actuator = actuator or ('drv.pwm_servo(name: "270 deg servo", pulse: [500 us, 2500 us], range: [-135 deg, 135 deg],\n'
                            "        rate: 50 Hz)")
    return ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
            "    export const arm = mech.chain(base: base, joints: [\n"
            '        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),\n'
            '        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 0 deg)\n'
            "    ], tool: [200 mm, 0 mm, 0 mm]);\n"
            "    export const wristed = mech.chain(base: base, joints: [\n"
            '        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),\n'
            '        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 0 deg),\n'
            '        mech.revolute("wrist", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)\n'
            "    ], tool: [50 mm, 0 mm, 0 mm]);\n}\n"
            "@teleop module glove {\n    import std.teleop as tp;\n"
            '    export const hand = tp.glove(name: "glove", calibration: "bench", channels: [\n'
            '        tp.channel("turn", raw: [-12000, 12000], value: [-120 deg, 120 deg]),\n'
            '        tp.channel("bend", raw: [2600, 1300], value: [0 deg, 90 deg]),\n'
            '        tp.channel("clutch", raw: [2600, 1300], value: [0, 1])]);\n'
            '    export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "clutch", infeasible: "hold",\n'
            '        joints: [tp.follow("yaw", channel: "turn", scale: 1, offset: 0 deg),\n'
            '                 tp.follow("lift", channel: "bend", scale: -1, offset: 0 deg)]);\n}\n'
            "@control(rate: 100 Hz, max_input_age: 50 ms) module drive {\n    import std.control as control;\n"
            f"    export record Joints {{ yaw: Angle; {field}: Angle; }}\n"
            "    export record State { at: Joints; }\n    export record Input { target: Joints; age: Time; }\n"
            "    export record Step { state: State; command: Joints; stale: Bool; }\n"
            f"    export const initial = State(at: Joints(yaw: 0 deg, {field}: -45 deg));\n"
            "    export fn tick(state: State, input: Input) -> Step =\n"
            "        Step(state: State(at: input.target), command: input.target, stale: false);\n"
            "    export fn on_stale(state: State) -> Step = Step(state: state, command: state.at, stale: true);\n"
            "    export const artifact = control.controller();\n}\n"
            "@device module devices {\n    import std.driver as drv;\n    import std.device as device;\n"
            "    import std.firmware as fw;\n"
            f"    const servo = {actuator};\n"
            f'    const system = device.system(robot: {system_robot}, faults: device.fault_policy(disconnected: "stop",\n'
            '        stale: "hold", rejected: "hold", driver_error: "stop"), bindings: [\n'
            f'        device.bind(joint: "yaw", actuator: servo, channel: {ids[0]}, zero: 0 deg),\n'
            f'        device.bind(joint: "lift", actuator: servo, channel: {ids[1]}, zero: 45 deg){wrist}]);\n'
            '    export const arm_fw = fw.arm(name: "arm", board: "esp32-s3-devkitc-1", controller: drive.artifact,\n'
            f"        mapping: glove.map, system: system, {wiring});\n}}")


def _bus_servo(protocol: str) -> str:
    return (f'drv.bus_servo(name: "STS3032", protocol: "{protocol}", resolution: 4096,\n'
            "        range: [-180 deg, 180 deg], rate: 100 Hz)")


_BUS = dict(wiring="bus: fw.bus(tx: 17, rx: 18)", ids=(1, 2))

EXAMPLES.update({
    "FIRMWARE_CONTROLLER_SHAPE": (
        "name the controller's fields after the joints the servos drive: yaw and lift",
        _arm_fw(field="pitch"),
        _arm_fw()),
    "FIRMWARE_DRIVER_UNSUPPORTED": (
        "use a bus protocol this build writes firmware for, such as feetech_sts",
        _arm_fw(actuator=_bus_servo("herkulex"), **_BUS),
        _arm_fw(actuator=_bus_servo("feetech_sts"), **_BUS)),
    "FIRMWARE_MISMATCH": (
        "drive the same robot the glove map was made for",
        _arm_fw(system_robot="m.wristed", wiring="pins: [4, 5, 6]",
                wrist=',\n        device.bind(joint: "wrist", actuator: servo, channel: 2, zero: 0 deg)'),
        _arm_fw()),
})


_KICAD = ('(kicad_pcb (version 20240108) (generator "daponte-example")\n  (general (thickness 1.6))\n'
          '  (gr_rect (start 0 0) (end 40 30) (layer "Edge.Cuts"))\n'
          '  (footprint "Connector_JST:JST_XH_B3B" (layer "F.Cu") (uuid "bbbb-0001") (at 30 15 90)\n'
          '    (property "Reference" "J1")\n'
          '    (pad "1" thru_hole rect (at 0 0) (size 1.7 1.7) (drill 1) (net 1 "VBUS"))\n'
          '    (pad "2" thru_hole oval (at 0 2.5) (size 1.7 1.7) (drill 1) (net 2 "TX"))\n'
          '    (pad "3" thru_hole oval (at 0 5) (size 1.7 1.7) (drill 1) (net 3 "GND")))\n)\n')


def _snapshot(kicad: str = _KICAD, pads=("1", "2", "3")) -> str:
    """The snapshot `daponte pcb snapshot` writes for the board: its outline, components and the source's digest."""
    import hashlib
    import json
    nets = {"1": "VBUS", "2": "TX", "3": "GND", "4": "TX"}
    return json.dumps({
        "schema": "daponte.board-snapshot/1", "board_id": "ctrl-board", "adapter": "daponte-kicad-sexpr/1",
        "variant": "default",
        "source": {"root": "../board", "files": {"ctrl.kicad_pcb": hashlib.sha256(kicad.encode()).hexdigest()}},
        "frame": {"units": "mm", "handedness": "right", "origin": "board origin", "top": "+z"},
        "thickness": 1.6, "outline": [[0, 0], [40, 0], [40, 30], [0, 30]], "cutouts": [], "mounting": [],
        "components": [{"ref": "J1", "uuid": "bbbb-0001", "x": 30, "y": 15, "rotation": 90, "side": "top",
                        "model": None, "pads": [{"number": p, "net": nets[p]} for p in pads]}],
        "checks": [], "assets": {}}, indent=2) + "\n"


def _board(component: str = "J1", snapshot: str = "", kicad: str = _KICAD, pad: str = "2") -> dict:
    body = ('@electrical module board {\n    import std.pcb as pcb;\n'
            '    export const ctrl = pcb.load_snapshot(file: "snapshot/snapshot.json");\n'
            f'    export const view = pcb.electrical_view(ctrl, ports: [pcb.port("uart_tx", component: "{component}",\n'
            f'        pads: ["{pad}"])], revision: "mapping-1");\n}}')
    return {"daponte.toml": _manifest(), "src/main.dp": source(body).replace("module demo", "module main", 1),
            "src/board/ctrl.kicad_pcb": kicad, "src/snapshot/snapshot.json": snapshot or _snapshot()}


EXAMPLES.update({
    "PCB_FEATURE_REFERENCE_INVALID": (
        "name a component the board has: the connector is J1",
        _board(component="J9"),
        _board()),
    "PCB_PIN_MAPPING_INVALID": (
        "the TX pad was renumbered 4 on the board: map the port to the pad as it is now",
        _board(snapshot=_snapshot(pads=("1", "4", "3"))),
        _board(snapshot=_snapshot(pads=("1", "4", "3")), pad="4")),
    "PCB_SNAPSHOT_STALE": (
        "take the snapshot again after editing the board",
        _board(kicad=_KICAD.replace("(at 30 15 90)", "(at 32 15 90)")),
        _board(kicad=_KICAD.replace("(at 30 15 90)", "(at 32 15 90)"),
               snapshot=_snapshot(_KICAD.replace("(at 30 15 90)", "(at 32 15 90)")))),
    "PCB_SNAPSHOT_INVALID": (
        "read a snapshot in the schema Da Ponte writes",
        _board(snapshot=_snapshot().replace("daponte.board-snapshot/1", "daponte.board-snapshot/9")),
        _board()),
})


_HOLD = ("frame base;\n@mechanics module m {\n    import std.mechanics as mech;\n"
         "    export const arm = mech.chain(base: base, joints: [\n"
         '        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg,\n'
         "                      mass: 0.2 kg, com: [0 mm, 0 mm, 100 mm]),\n"
         '        mech.revolute("elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg,\n'
         "                      mass: 0.1 kg, com: [0 mm, 0 mm, 75 mm])\n"
         "    ], tool: [0 mm, 0 mm, 150 mm]);\n}\n"
         "@sim module s {\n    import std.sim as sim;\n"
         "    export const x = sim.hold(m.arm, [0 deg, 0 deg], duration: DURATION, kp: 10 [N*m/rad]);\n}")


EXAMPLES.update({
    "SIM_INVALID": (
        "simulate for a positive length of time",
        _HOLD.replace("DURATION", "-1 s"),
        _HOLD.replace("DURATION", "1 s")),
})


# Codes only a command raises: each such example is a project, checked by running this `daponte` command in it.
COMMANDS = {code: "deploy src/main.dp --bundle deployment.bench --target deployment.desk --out build/bundle"
            for code in ("DEPLOY_ROBOT_MISMATCH", "DEPLOY_CALIBRATION_MISMATCH", "DEPLOY_DRIVER_INCOMPATIBLE")}

EXAMPLES.update({
    "DEPLOY_ROBOT_MISMATCH": (
        "record on the target the robot revision it was built from, as `daponte deploy` reports it",
        _project(_deploy(revision="r1")),
        _project(_deploy())),
    "DEPLOY_CALIBRATION_MISMATCH": (
        "install the calibration the bundle was made with (bench-1) on the target first",
        _project(_deploy(calibration="bench-0")),
        _project(_deploy())),
    "DEPLOY_DRIVER_INCOMPATIBLE": (
        "install a pwm driver the bundle accepts: ^1.2 takes 1.2 up to, not including, 2.0",
        _project(_deploy(has="2.0.0")),
        _project(_deploy())),
})


def _library(doc: str = "    /// Twice the length.\n", readme: bool = True) -> dict:
    files = {"daponte.toml": _manifest("kit", entry="src/lib.dp", extra='kind = "library"\nlicense = "Apache-2.0"\n'),
             "src/lib.dp": f"/// kit: small helpers for lengths.\nmodule kit {{\n{doc}    export fn double(x: Length) -> Length = x * 2;\n}}\n"}
    if readme:
        files["README.md"] = "# kit\n\nSmall helpers for lengths.\n"
    return files


COMMANDS.update({"PACKAGE_UNDOCUMENTED": "package check .", "PACKAGE_INCOMPLETE": "package check ."})

EXAMPLES.update({
    "PACKAGE_UNDOCUMENTED": (
        "say what each export does in a /// comment above it",
        _library(doc=""),
        _library()),
    "PACKAGE_INCOMPLETE": (
        "a library others will use needs a README saying what it is",
        _library(readme=False),
        _library()),
})


def _targeted(export: str, kind: str = "simulation") -> dict:
    return {"daponte.toml": _manifest(extra=f'\n[targets.model]\nkind = "{kind}"\nexport = "{export}"\n'),
            "src/main.dp": ("module main {\n    frame base;\n    export @mechanics module robot {\n"
                             "        import std.mechanics as mech;\n"
                             "        export const arm = mech.chain(base: base, joints: [\n"
                             '            mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg,\n'
                             "                          upper: 90 deg)\n"
                             "        ], tool: [150 mm, 0 mm, 0 mm]);\n    }\n}\n")}


COMMANDS.update({"TARGET_EXPORT_INVALID": "build . --target model", "TARGET_KIND_MISMATCH": "build . --target model"})

EXAMPLES.update({
    "TARGET_EXPORT_INVALID": (
        "point the target at an exported constant: robot.arm",
        _targeted("robot.armm"),
        _targeted("robot.arm")),
    "TARGET_KIND_MISMATCH": (
        "a robot builds as a simulation target; a cad target needs a Part",
        _targeted("robot.arm", kind="cad"),
        _targeted("robot.arm")),
})


def _release(mass: str) -> dict:
    return {"daponte.toml": _manifest(extra='\n[provenance.release]\nforbid = ["synthetic"]\n'),
            "src/main.dp": ("module main {\n    frame base;\n"
                             f"    export const link_mass = {mass};\n"
                             "    export @mechanics module m {\n        import std.mechanics as mech;\n"
                             "        export const robot = mech.chain(base: base, joints: [\n"
                             '            mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg,\n'
                             "                          upper: 90 deg, mass: link_mass)\n"
                             "        ], tool: [0 mm, 0 mm, 100 mm]);\n    }\n}\n")}


COMMANDS["PROVENANCE_POLICY_VIOLATION"] = "build src/main.dp --out build --release"

EXAMPLES.update({
    "PROVENANCE_POLICY_VIOLATION": (
        "weigh the link: a release build may not rest on a made-up mass",
        _release("synthetic(0.15 kg)"),
        _release('measured(0.15 kg, source: "kitchen scale")')),
})


_TAUGHT_REVISION = "43fa71e2328d"  # the teach example's robot model, as `daponte teach` reports it


def _demonstration(revision: str = _TAUGHT_REVISION, elbow_peak: float = -30.0) -> str:
    """A 5 Hz run log of a demonstration: the shoulder eases 0 to 60 deg in 1 s, pauses, then the elbow moves."""
    import json
    import math
    rows, n = [], 16
    for i in range(n):
        t = i / 5
        u = min(t, 1.0)
        rows.append((t, math.radians(60 * u * u * (3 - 2 * u)), math.radians(elbow_peak * min(max(t - 2, 0), 1))))
    header = {"clocks": ["sim"], "revisions": {"calibration": "cal-1", "controller": "servo-1", "device": "test",
                                               "model": revision},
              "run_id": "demo", "schema": "daponte.run-log/1",
              "streams": [{"clock": "sim", "kind": "commanded", "name": f"target_{j}", "unit": "rad"}
                          for j in ("shoulder", "elbow")]}
    lines = [json.dumps(header, sort_keys=True)]
    for j, k in (("shoulder", 1), ("elbow", 2)):
        lines += [json.dumps({"s": f"target_{j}", "seq": i, "t": r[0], "v": round(r[k], 9)}) for i, r in enumerate(rows)]
    return "\n".join(lines) + "\n"


_TEACH_ARM = ("frame base;\nexport @mechanics module m {\n    import std.mechanics as mech;\n"
              "    export const arm = mech.chain(base: base, joints: [\n"
              '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),\n'
              '        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg)\n'
              "    ], tool: [150 mm, 0 mm, 0 mm]);\n}")


def _teaching(**demo) -> dict:
    return {**_project(_TEACH_ARM), "demo.vlog": _demonstration(**demo)}


COMMANDS.update({code: "teach src/main.dp --input demo.vlog --robot m.arm --into src/taught.dp"
                 for code in ("TEACH_OUTPUT_EXISTS", "TEACH_CHECK_FAILED", "MODEL_REVISION_MISMATCH")})

EXAMPLES.update({
    "TEACH_OUTPUT_EXISTS": (
        "teach into a new file: daponte teach never writes over one",
        {**_teaching(), "src/taught.dp": "// my own edits\n"},
        _teaching()),
    "TEACH_CHECK_FAILED": (
        "demonstrate inside the joint limits: the elbow stops at -80 deg",
        _teaching(elbow_peak=-95.0),
        _teaching()),
    "MODEL_REVISION_MISMATCH": (
        "teach from a recording of this robot's revision (or pass --cross-revision on purpose)",
        _teaching(revision="0123456789ab"),
        _teaching()),
})


_PLUGIN = ('"""spring.rate: the rate of a coil spring from its wire, coil and turns (a sample extension)."""\n\n'
           "from daponte import units\nfrom daponte.evaluator import Q\n\n\n"
           "class rate:\n"
           '    SIGNATURES = {"coil": (("wire", "length", True), ("coil", "length", True), ("turns", "number", True))}\n\n'
           "    @staticmethod\n    def ret_type(ck, fn, bound, e):\n        from daponte import typesys as T\n"
           "        return T.QType(units.dim(M=1, T=-2))\n\n"
           "    @staticmethod\n    def call(ev, fn, e, env, owner):\n"
           "        a = ev._bind_std(rate.SIGNATURES[fn], e, env, owner)\n"
           "        g = 79e9  # shear modulus of spring steel, Pa\n"
           '        k = g * a["wire"].n ** 4 / (8 * a["coil"].n ** 3 * a["turns"].n)\n'
           '        return Q(k, units.dim(M=1, T=-2), None, units.parse("N/mm"))\n\n\n'
           'DOMAINS = {"rate": rate}\n')


def _spring_ext(language: str = ">=0.5, <1.0") -> dict:
    return {
        "daponte.toml": _manifest(extra='\n[dependencies]\nspring = { path = "deps/spring" }\n'),
        "src/main.dp": ("module main {\n    @mechanics module m {\n        import spring.rate as sr;\n"
                         "        export const k = sr.coil(wire: 1 mm, coil: 10 mm, turns: 8);\n    }\n}\n"),
        "deps/spring/daponte.toml": (_manifest("spring", entry="src/spring.dp",
                                             extra='kind = "library"\nlicense = "Apache-2.0"\n')
                                   + '\n[extension]\nplugin = "plugin/spring_rate.py"\nnamespaces = ["rate"]\n'
                                   f'annotation = "mechanics"\nlanguage = "{language}"\neffects = ["geometry"]\n'
                                   'description = "spring.rate: coil spring rates"\n'),
        "deps/spring/src/spring.dp": "/// Coil springs.\n@library module spring {\n}\n",
        "deps/spring/plugin/spring_rate.py": _PLUGIN}


_ACTIVATE_AND_CHECK = "extension activate spring . && check src/main.dp"

COMMANDS.update({
    "EXTENSION_NOT_ACTIVATED": ("check src/main.dp", _ACTIVATE_AND_CHECK),
    "EXTENSION_INCOMPATIBLE": _ACTIVATE_AND_CHECK,
    "EXTENSION_DESCRIPTOR_INVALID": _ACTIVATE_AND_CHECK,
})

EXAMPLES.update({
    "EXTENSION_NOT_ACTIVATED": (
        "read the plugin, then activate it: depending on a package never runs its code by itself",
        _spring_ext(),
        _spring_ext()),
    "EXTENSION_INCOMPATIBLE": (
        "declare the Da Ponte versions the extension really works with",
        _spring_ext(language=">=9.0"),
        _spring_ext()),
    "EXTENSION_DESCRIPTOR_INVALID": (
        "the plugin provides each namespace its manifest declares: rate",
        {**_spring_ext(), "deps/spring/plugin/spring_rate.py": _PLUGIN.replace('DOMAINS = {"rate": rate}',
                                                                               'DOMAINS = {"rates": rate}')},
        _spring_ext()),
})


COMMANDS["EXTENSION_PLUGIN_FAILED"] = "extension activate spring . && eval src/main.dp"

EXAMPLES.update({
    "EXTENSION_PLUGIN_FAILED": (
        "the plugin, not the program, is at fault: here it multiplied by the turns quantity instead of its number",
        {**_spring_ext(), "deps/spring/plugin/spring_rate.py": _PLUGIN.replace('a["turns"].n)', 'a["turns"])')},
        _spring_ext()),
})


_COUNTER = ("module counter #(parameter W = 8) (input clk, input rst, input en, output reg [W-1:0] q);\n"
            "  always @(posedge clk) if (rst) q <= 0; else if (en) q <= q + 1;\nendmodule\n")


def _chip(period: str) -> dict:
    return _project('import std.chip as chip;\n'
                    f'export const c = chip.design(name: "counter", sources: ["counter.v"], top: "counter", period: {period});',
                    counter_v=_COUNTER)


def _unrefreshed(kicad: str) -> dict:
    return {"daponte.toml": _manifest(), "board/ctrl.kicad_pcb": kicad}


COMMANDS["PCB_COVERAGE_INCOMPLETE"] = "pcb refresh board/ctrl.kicad_pcb --out snapshot"

EXAMPLES.update({
    "CHIP_TOOL_FAILED": (
        "give the clock a positive period: 10 ns is 100 MHz",
        _chip("0 ns"),
        _chip("10 ns")),
    "PCB_COVERAGE_INCOMPLETE": (
        "state the board's thickness in the board file, so the snapshot can give it",
        _unrefreshed(_KICAD.replace("  (general (thickness 1.6))\n", "")),
        _unrefreshed(_KICAD)),
})


def _imported(file: str) -> dict:
    return {"daponte.toml": _manifest(),
            "src/bracket.dp": ("module bracket {\n    export @cad module p {\n        import std.cad as cad;\n"
                                "        export const plate = cad.box(size: [40 mm, 20 mm, 5 mm]);\n    }\n}\n"),
            "src/main.dp": ("module main {\n    export @cad module parts {\n        import std.cad as cad;\n"
                             f'        export const plate = cad.import_step("{file}");\n    }}\n}}\n')}


COMMANDS["CAD_IMPORT_FAILED"] = "build src/bracket.dp --out src/vendor && eval src/main.dp"

EXAMPLES.update({
    "CAD_IMPORT_FAILED": (
        "import the STEP file the build wrote; an STL is a mesh, not a solid",
        _imported("vendor/p_plate.stl"),
        _imported("vendor/p_plate.step")),
})


EXAMPLES.update({
    "FEA_SOLVER_FAILED": (
        "refine the mesh at least once: levels counts the meshes solved, to show the answer has converged",
        _fea().replace("levels: 3", "levels: 0"),
        _fea()),
})


_AERO = ("@cad module parts {\n    import std.cad as cad;\n    export const body = cad.box(size: [50 mm, 50 mm, 50 mm]);\n}\n"
         "@test module aero {\n    import std.cfd as cfd;\n"
         "    export const flow = cfd.external(part: parts.body, speed: 20 [m/s], mesh: 6 mm, levels: 1,\n"
         "        iterations: ITERATIONS);\n}")

EXAMPLES.update({
    "CFD_SOLVER_FAILED": (
        "let the flow solver run at least 20 iterations, so it can settle",
        _AERO.replace("ITERATIONS", "10"),
        _AERO.replace("ITERATIONS", "60")),
})


def _two_springs(second: bool) -> dict:
    files = _spring_ext()
    deps = '\n[dependencies]\nspring = { path = "deps/spring" }\n'
    use = "        import spring.rate as sr;\n"
    if second:  # a vendored copy of the same package, under another name
        files.update({k.replace("deps/spring/", "vendor/spring/"): v for k, v in files.items() if k.startswith("deps/")})
        deps += 'old_spring = { path = "vendor/spring" }\n'
        use += "        import old_spring.rate as old;\n"
    files["daponte.toml"] = _manifest(extra=deps)
    files["src/main.dp"] = ("module main {\n    @mechanics module m {\n" + use
                             + "        export const k = sr.coil(wire: 1 mm, coil: 10 mm, turns: 8);\n    }\n}\n")
    return files


COMMANDS["EXTENSION_CONFLICT"] = _ACTIVATE_AND_CHECK

EXAMPLES.update({
    "EXTENSION_CONFLICT": (
        "depend on one copy of the spring package: two copies both provide spring.rate",
        _two_springs(True),
        _two_springs(False)),
})


_WINDER = ('"""spring.wind: coil springs, and a backend that writes the spring winder\'s settings (a sample extension)."""\n\n'
           "from daponte import typesys as T\n\nSPRING = \"spring.Spring\"\n\n\n"
           "class SpringVal:\n"
           "    def __init__(self, wire, coil, turns):\n        self.wire, self.coil, self.turns = wire, coil, turns\n\n"
           "    def daponte_fmt(self):\n        return f\"spring({self.wire * 1000:g} mm wire, {self.coil * 1000:g} mm coil)\"\n\n"
           "    def daponte_key(self):\n        return (self.wire, self.coil, self.turns)\n\n\n"
           "TYPES = {SPRING: {}}\n\n\n"
           "class wind:\n"
           '    SIGNATURES = {"coil": (("wire", "length", True), ("coil", "length", True), ("turns", "number", True))}\n\n'
           "    @staticmethod\n    def ret_type(ck, fn, bound, e):\n        return T.OpaqueType(SPRING)\n\n"
           "    @staticmethod\n    def call(ev, fn, e, env, owner):\n"
           "        a = ev._bind_std(wind.SIGNATURES[fn], e, env, owner)\n"
           '        return SpringVal(a["wire"].n, a["coil"].n, a["turns"].n)\n\n\n'
           'DOMAINS = {"wind": wind}\n\n\n'
           "class _Winder:\n"
           "    @staticmethod\n    def describe():\n"
           '        return {"name": "winder-csv", "version": "0.1.0", "types": [SPRING], "effects": ["file-output"]}\n\n'
           "    @staticmethod\n    def validate(value, profile):\n"
           "        index = value.coil / value.wire  # the winder bends wire into coils 4 to 12 times its diameter\n"
           '        return [] if 4 <= index <= 12 else [f"spring index {index:g} is outside the winder\'s 4 to 12"]\n\n'
           "    @staticmethod\n    def lower(value, profile, context):\n"
           '        return {".winder.csv": f"wire_mm,coil_mm,turns\\n{value.wire * 1000:g},{value.coil * 1000:g},'
           '{value.turns:g}\\n"}\n\n\n'
           "BACKEND = _Winder()\n")


def _wound(coil: str) -> dict:
    files = _spring_ext()
    files["deps/spring/plugin/spring_rate.py"] = _WINDER
    files["deps/spring/daponte.toml"] = (files["deps/spring/daponte.toml"].replace('namespaces = ["rate"]', 'namespaces = ["wind"]')
                                       .replace('effects = ["geometry"]', 'effects = ["file-output"]'))
    files["src/main.dp"] = ("module main {\n    export @mechanics module m {\n        import spring.wind as sw;\n"
                             f"        export const return_spring = sw.coil(wire: 1 mm, coil: {coil}, turns: 8);\n    }}\n}}\n")
    return files


COMMANDS["EXTENSION_BACKEND_FAILED"] = "extension activate spring . && build src/main.dp --out build"

EXAMPLES.update({
    "EXTENSION_BACKEND_FAILED": (
        "wind a spring the winder can make: its coil 4 to 12 times the wire's diameter",
        _wound("20 mm"),
        _wound("10 mm")),
})


EXAMPLES.update({
    "SCHEMATIC_INVALID": (
        "give the resistor a footprint: a schematic symbol alone does not say what lands on the board",
        '@electrical module m {\n    import std.schematic as sch;\n'
        '    export const pullup = sch.part("R9", "Device:R", value: "10k");\n}',
        '@electrical module m {\n    import std.schematic as sch;\n'
        '    export const pullup = sch.part("R9", "Device:R", footprint: "Resistor_SMD:R_0805_2012Metric", value: "10k");\n}'),
})


def show(code: str) -> list[str] | None:
    """The worked example for a code as lines for `daponte explain`, or None when there is none yet."""
    if code not in EXAMPLES:
        return None
    fix, broken, fixed = EXAMPLES[code]

    def block(text):
        if isinstance(text, dict):  # a project: each file under its path
            out = []
            for path, body in text.items():
                out += ["    -- " + path] + ["    " + line for line in body.strip("\n").split("\n")]
            return out
        return ["    " + line for line in text.split("\n")]

    after = ", after `daponte resolve`" if code in RESOLVED else ""
    run = []
    if code in COMMANDS:  # one command for both, or (the command that finds it, the commands that fix it)
        finds, fixes = COMMANDS[code] if isinstance(COMMANDS[code], tuple) else (COMMANDS[code], None)
        run = ["", f"Found by: daponte {finds}"] + ([f"Fixed by: daponte {fixes.replace(' && ', ', then daponte ')}"]
                                                   if fixes else [])
    return ["", "Broken:"] + block(broken) + ["", f"Fixed ({fix}{after}):"] + block(fixed) + run


__all__ = ["COMMANDS", "EXAMPLES", "RESOLVED", "EARLIER", "show", "source"]
