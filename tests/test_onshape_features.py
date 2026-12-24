"""Roadmap item 191i: `daponte import <Onshape URL>` writes Onshape's own feature list as Da Ponte code, feature by
feature, and checks the code against the STEP Onshape exports. Checked here without the network: against answers
recorded from two real documents (tests/fixtures/onshape: CNC Table's two Part Studios and the Wheel Module Part
Studio, its derived part's reference to another document taken out), and against feature lists written in the same
form, whose parts CadQuery builds as Onshape would."""

import contextlib
import copy
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import needs_cad

from daponte import onshape_features as of
from daponte.onshape_features import Stop, Studio, Translator, cap_edge, decoded, evaluate, ident

try:
    import cadquery as cq
except ImportError:
    cq = None

FIX = Path(__file__).resolve().parent / "fixtures" / "onshape"
URL = "https://cad.onshape.com/documents/0123456789abcdef01234567/w/89abcdef0123456789abcdef/e/fedcba9876543210fedcba98"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def real(tag):
    cfg = FIX / f"{tag}_configuration.json"
    return Studio(load(f"{tag}_features.json"), load(f"{tag}_sketches.json"),
                  json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else None)


def built(src, name):
    from daponte.cad_import import _built

    return _built(src, name)


# ------------------------------------------------------------------ feature lists written in Onshape's form

TOP = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
FRONT = [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1]  # x: X, y: Z, normal -Y
RIGHT = [0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1]  # x: Y, y: Z, normal +X


def at_z(z_mm):
    m = list(TOP)
    m[11] = z_mm / 1000
    return m


class Sk:
    """A sketch as GET .../sketches gives it (solved, in metres) and its feature."""

    def __init__(self, fid, name, matrix):
        self.fid, self.name, self.matrix = fid, name, matrix
        self.entities, self.constraints = [], []

    def _pt(self, pid, p):
        self.entities.append({"sketchEntityId": pid, "sketchEntityType": "skPoint", "isConstruction": False,
                              "position2d": {"x": p[0] / 1000, "y": p[1] / 1000}})

    def line(self, eid, a, b, construction=False):
        self._pt(eid + ".start", a)
        self._pt(eid + ".end", b)
        self.entities.append({"sketchEntityId": eid, "sketchEntityType": "skLineSegment",
                              "isConstruction": construction, "startPointId": eid + ".start",
                              "endPointId": eid + ".end", "geometry": {}})
        return self

    def rect(self, eid, x0, y0, x1, y1):
        c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for i, side in enumerate(("bottom", "right", "top", "left")):
            self.line(f"{eid}.{side}", c[i], c[(i + 1) % 4])
        return self

    def circle(self, eid, c, r, construction=False):
        self.entities.append({"sketchEntityId": eid, "sketchEntityType": "skCircle", "isConstruction": construction,
                              "geometry": {"clockWise": False, "radius": r / 1000,
                                           "center2d": {"x": c[0] / 1000, "y": c[1] / 1000}}})
        return self

    def arc(self, eid, c, r, a0, a1):
        """Anticlockwise from angle a0 to a1 (radians)."""
        p = lambda a: (c[0] + r * math.cos(a), c[1] + r * math.sin(a))  # noqa: E731
        self._pt(eid + ".start", p(a0))
        self._pt(eid + ".end", p(a1))
        self.entities.append({"sketchEntityId": eid, "sketchEntityType": "skArc", "isConstruction": False,
                              "startPointId": eid + ".start", "endPointId": eid + ".end", "startParameter": a0,
                              "endParameter": a1, "geometry": {"clockWise": False, "radius": r / 1000,
                                                               "center2d": {"x": c[0] / 1000, "y": c[1] / 1000}}})
        return self

    def dimension(self, kind, first, expression):
        self.constraints.append({"btType": "BTMSketchConstraint-2", "constraintType": kind, "parameters": [
            {"btType": "BTMParameterString-149", "parameterId": "localFirst", "value": first},
            {"btType": "BTMParameterQuantity-147", "parameterId": "length", "expression": expression}]})
        return self

    def info(self):
        return {"name": self.name, "featureId": self.fid, "sketchMatrix": self.matrix, "entities": self.entities}

    def feature(self):
        return {"btType": "BTMSketch-151", "featureType": "newSketch", "name": self.name, "featureId": self.fid,
                "parameters": [], "entities": [], "constraints": self.constraints}


def enum(pid, v):
    return {"btType": "BTMParameterEnum-145", "parameterId": pid, "value": v}


def boolean(pid, v):
    return {"btType": "BTMParameterBoolean-144", "parameterId": pid, "value": v}


def qty(pid, e):
    return {"btType": "BTMParameterQuantity-147", "parameterId": pid, "expression": e}


def queries(pid, *qs):
    return {"btType": "BTMParameterQueryList-148", "parameterId": pid,
            "queries": [{"btType": "BTMIndividualQuery-138", "queryString": q} for q in qs]}


def region(sk_fid):
    return {"btType": "BTMParameterQueryList-148", "parameterId": "entities", "queries": [
        {"btType": "BTMIndividualSketchRegionQuery-140", "featureId": sk_fid,
         "queryString": f'query = qSketchRegion(id + "{sk_fid}", true);'}]}


def extrude(fid, name, sk_fid, depth, op="NEW", opposite=False, bound="BLIND", symmetric=False, second=None):
    ps = [enum("bodyType", "SOLID"), enum("operationType", op), region(sk_fid), enum("endBound", bound),
          boolean("oppositeDirection", opposite), qty("depth", depth), boolean("symmetric", symmetric),
          boolean("hasSecondDirection", second is not None), enum("secondDirectionBound", "BLIND"),
          boolean("secondDirectionOppositeDirection", True), qty("secondDirectionDepth", second or "1 in")]
    return {"btType": "BTMFeature-134", "featureType": "extrude", "name": name, "featureId": fid, "parameters": ps}


def _s(text):
    """A string as Onshape's query serialization writes it: the hex length of each dot-separated part, '$', the
    parts."""
    parts = text.split(".")
    return "S" + ".".join(f"{len(p):x}" for p in parts) + "$" + "".join(parts)


def cap_query(sk_fid, entity, ext_fid, start=False):
    """A fillet's or chamfer's query for the edge an extrude's cap makes from one sketch curve, as Onshape writes it
    (the form of the recorded Wheel Module queries)."""
    body = ("%B5$QueryM6S12$disambiguationDataA1M2S12$disambiguationTypeS13$ORIGINAL_DEPENDENCYS9$originalsA1C0M5"
            "Sa$entityTypeBa$EntityTypeS4$EDGESb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
            + _s(sk_fid + ".wireOp") + "S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId" + _s(entity)
            + "R4R5R6R7S7$isStart" + ("T" if start else "F") + "R8CbA1" + _s(ext_fid + ".opExtrude") + "RbS8$CAP_EDGE")
    return f'query=qCompressed(1.0,"{body}",id);'


def axis_query(sk_fid, entity):
    body = ("%B5$QueryM5Sa$entityTypeBa$EntityTypeS4$EDGESb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
            + _s(sk_fid + ".wireOp") + "S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId" + _s(entity))
    return f'query=qCompressed(1.0,"{body}",id);'


def edge_feature(kind, fid, name, size, *qs):
    ps = [queries("entities", *qs)]
    if kind == "fillet":
        ps += [enum("filletType", "EDGE"), enum("crossSection", "CIRCULAR"), qty("radius", size)]
    else:
        ps += [enum("chamferType", "EQUAL_OFFSETS"), qty("width", size)]
    return {"btType": "BTMFeature-134", "featureType": kind, "name": name, "featureId": fid, "parameters": ps}


def studio(sketches, features):
    return Studio({"features": features, "featureStates": {}}, {"sketches": [s.info() for s in sketches]})


def bracket():
    """A plate with a boss added, a pocket cut, a rib extruded both ways from the Front plane, a cross hole cut
    through all from the Right plane, a hole with two directions, a fillet on the boss and a chamfer round the
    bottom: (studio, the same part made by CadQuery)."""
    base = Sk("SB", "Base", TOP).rect("b", -30, -20, 30, 20).dimension("LENGTH", "b.bottom", "60 mm")
    boss = Sk("SO", "Boss sketch", at_z(10)).circle("o", (10, 5), 8).dimension("DIAMETER", "o", "16 mm")
    pocket = Sk("SP", "Pocket sketch", at_z(10)).rect("p", -25, -15, -5, -5)
    rib = Sk("SR", "Rib sketch", FRONT).rect("r", -30, 10, 30, 14)
    cross = Sk("SC", "Cross sketch", RIGHT).circle("c", (0, 5), 2)
    two = Sk("ST", "Two way sketch", RIGHT).circle("t", (12, 5), 1.5)
    feats = [base.feature(), extrude("EB", "Base plate", "SB", "#thickness"),
             boss.feature(), extrude("EO", "Boss", "SO", "15 mm", op="ADD"),
             pocket.feature(), extrude("EP", "Pocket", "SP", "4 mm", op="REMOVE", opposite=True),
             rib.feature(), extrude("ER", "Rib", "SR", "6 mm", op="ADD", symmetric=True),
             cross.feature(), extrude("EC", "Cross hole", "SC", "1 mm", op="REMOVE", bound="THROUGH_ALL"),
             two.feature(), extrude("ET", "Two way hole", "ST", "10 mm", op="REMOVE", second="10 mm"),
             edge_feature("fillet", "FO", "Boss round", "1 mm", cap_query("SO", "o", "EO")),
             edge_feature("chamfer", "CB", "Bottom chamfer", "0.5 mm",
                          *[cap_query("SB", f"b.{s}", "EB", start=True) for s in ("bottom", "right", "top", "left")])]
    var = {"btType": "BTMFeature-134", "featureType": "assignVariable", "name": "Variable 1", "featureId": "V1",
           "parameters": [enum("variableType", "LENGTH"),
                          {"btType": "BTMParameterString-149", "parameterId": "name", "value": "thickness"},
                          qty("lengthValue", "10 mm")]}
    st = studio([base, boss, pocket, rib, cross, two], [var] + feats)
    if cq is None:
        return st, None
    part = cq.Workplane("XY").box(60, 40, 10, centered=(True, True, False))
    part = part.union(cq.Workplane("XY").workplane(offset=10).center(10, 5).circle(8).extrude(15))
    part = part.cut(cq.Workplane("XY").box(20, 10, 4, centered=False).translate((-25, -15, 6)))
    part = part.union(cq.Workplane("XY").box(60, 6, 4, centered=(True, True, False)).translate((0, 0, 10)))
    part = part.cut(cq.Workplane("YZ").center(0, 5).circle(2).extrude(31))
    part = part.cut(cq.Workplane("YZ").workplane(offset=-10).center(12, 5).circle(1.5).extrude(20))
    part = part.edges(cq.selectors.NearestToPointSelector((10, 13, 25))).fillet(1)
    part = part.faces("<Z").edges().chamfer(0.5)
    return st, part


def tube():
    """A full revolve: a rectangle on the Front plane turned about a construction line along Z, with a groove cut
    by a second revolve about the same line."""
    s = Sk("SV", "Profile", FRONT).rect("p", 5, 0, 10, 20).line("axis", (0, 0), (0, 1), construction=True)
    g = Sk("SG", "Groove", FRONT).rect("g", 9, 8, 12, 12).line("ax2", (0, -5), (0, 5), construction=True)

    def rev(fid, name, sk, ax, op):
        return {"btType": "BTMFeature-134", "featureType": "revolve", "name": name, "featureId": fid,
                "parameters": [enum("bodyType", "SOLID"), enum("operationType", op), region(sk),
                               queries("axis", axis_query(sk, ax)), enum("revolveType", "FULL")]}

    st = studio([s, g], [s.feature(), rev("RV", "Revolve 1", "SV", "axis", "NEW"),
                         g.feature(), rev("RG", "Groove cut", "SG", "ax2", "REMOVE")])
    if cq is None:
        return st, None
    part = cq.Workplane("XY").circle(10).circle(5).extrude(20)
    part = part.cut(cq.Workplane("XY").workplane(offset=8).circle(12).circle(9).extrude(4))
    return st, part


def ring_from_wheel():
    """The Wheel Module's own Sketch 1, Extrude 1 (made the first body), Fillet 1, Screw Head Inset and Extrude 4,
    as recorded, without the derived part they stand on; and the part they make, by CadQuery."""
    f = load("wheel_module_features.json")
    keep = ["Sketch 1", "Extrude 1", "Fillet 1", "Screw Head Inset", "Extrude 4"]
    feats = [copy.deepcopy(x) for x in f["features"] if x["name"] in keep]
    for x in feats:
        if x["name"] == "Extrude 1":
            for p in x["parameters"]:
                if p["parameterId"] == "operationType":
                    p["value"] = "NEW"
    st = Studio(dict(f, features=feats), load("wheel_module_sketches.json"))
    if cq is None:
        return st, None
    ring = cq.Workplane("XY").workplane(offset=-19.5).circle(16).circle(7).extrude(8)
    return st, ring.edges(cq.selectors.NearestToPointSelector((0, 16, -19.6))).fillet(2)


def step_of(part, folder, name):
    p = Path(folder) / f"{name}.step"
    cq.exporters.export(part, str(p))
    return p


# ------------------------------------------------------------------------------------------------------ tests


class Expressions(unittest.TestCase):
    def test_lengths_variables_and_formulas(self):
        v = evaluate("12 mm", {}, "length")
        self.assertEqual((v.v, v.text, v.plain), (12.0, "12 mm", True))
        v = evaluate("(3/4) in", {}, "length")
        self.assertAlmostEqual(v.v, 19.05)
        self.assertEqual(v.text, "0.75 inch")
        self.assertEqual(evaluate("55.70881054217416*mm", {}, "length").text, "55.70881054217416 mm")
        variables = {"Length": of.Variable(2438.4, "length", "length")}
        v = evaluate("#Length", variables, "length")
        self.assertEqual((v.v, v.text), (2438.4, "length"))
        v = evaluate("#Length / 2 + 1 in", variables, "length")
        self.assertAlmostEqual(v.v, 1244.6)
        self.assertFalse(v.plain)
        self.assertAlmostEqual(evaluate("45 deg", {}, "angle").v, math.pi / 4)

    def test_what_cannot_be_read_stops(self):
        for bad in ("#nowhere", "12", "2 mm * 3 mm", "sin(30 deg) * 1 mm"):
            with self.assertRaises(Stop):
                evaluate(bad, {}, "length")

    def test_names(self):
        taken = set()
        self.assertEqual(ident("Extrude 1", taken), "extrude_1")
        self.assertEqual(ident("Extrude 1", taken), "extrude_1_2")
        self.assertEqual(ident("2x4", taken), "f_2x4")
        self.assertEqual(ident("for", taken), "for_")
        self.assertEqual(of.feature_name("Fillet 1"), "Fillet_1")


@unittest.skipUnless(FIX.is_dir(), "the recorded Onshape answers are kept privately")
class Queries(unittest.TestCase):
    def test_the_recorded_edge_queries_name_their_cap_edges(self):
        f = load("wheel_module_features.json")
        got = {}
        for x in f["features"]:
            if x["featureType"] in ("fillet", "chamfer"):
                qs = [q for p in x["parameters"] if p["parameterId"] == "entities" for q in p["queries"]]
                got[x["name"]] = [cap_edge(decoded(q["queryString"])) for q in qs]
        self.assertEqual(got["Fillet 1"], [{"sketch": "FKzsphMSRqPgn0n_0", "entity": "wUVJbNNvKOnB",
                                            "extrude": "FWiGPiQmyFx5mNB_0", "start": False, "kind": "CAP_EDGE"}])
        self.assertEqual(sorted(e["entity"] for e in got["Chamfer 1"]),
                         ["37Bbv3hYmHU50.MirrorCS", "8DNRqM8BN1hf", "SLOGMEtk4wJL0.MirrorCS", "sda8LnpIoXQk"])
        self.assertTrue(all(e["extrude"] == "FSj2srUeH36c4L4_1" for e in got["Chamfer 1"]))

    def test_a_compressed_query_is_opened(self):
        f = load("wheel_module_features.json")
        sk = next(x for x in f["features"] if x["name"] == "Sketch 1")
        q = sk["parameters"][0]["queries"][0]["queryString"]
        self.assertTrue(q.startswith('query=qCompressed(1.0,"&'))
        self.assertIn("CAP_FACE", decoded(q))

    def test_other_queries_stop(self):
        with self.assertRaises(Stop):
            cap_edge("%B5$QueryM4Sa$entityTypeBa$EntityTypeS4$FACESb$historyTypeS8$CREATIONSb$operationIdB2$IdA1S3.7$"
                     "TopplaneOpS9$queryTypeS5$DUMMY")


@unittest.skipUnless(FIX.is_dir(), "the recorded Onshape answers are kept privately")
class Sketches(unittest.TestCase):
    def test_the_wheel_sketches_solve_into_loops(self):
        st = real("wheel_module")
        sks = of.sketches_of(st.sketches, st.features)
        by = {s.name: s for s in sks.values()}
        ring = of.regions(by["Sketch 1"])
        self.assertEqual(len(ring), 1)
        self.assertEqual((ring[0].outer.r, [h.r for h in ring[0].holes]), (16.0, [7.0]))
        self.assertEqual(len(of.regions(by["Screw Head Inset"])), 4)  # four hexagons
        with self.assertRaisesRegex(Stop, "do not join in closed loops"):
            of.regions(by["Sketch 2"])  # arcs that end on a circle: its regions are not worked out yet

    def test_an_arc_is_written_through_its_middle(self):
        s = Sk("S", "Slot", TOP)
        s.arc("a", (0, 0), 5, -math.pi / 2, math.pi / 2).line("l1", (0, 5), (-10, 5))
        s.arc("b", (-10, 0), 5, math.pi / 2, 3 * math.pi / 2).line("l2", (-10, -5), (0, -5))
        sk = of.sketches_of({"sketches": [s.info()]}, {"features": []})["S"]
        (reg,) = of.regions(sk)
        arcs = [seg for seg in reg.outer.segments if seg[0] == "arc"]
        self.assertEqual(len(arcs), 2)
        throughs = sorted(tuple(round(c, 6) for c in a[2]) for a in arcs)
        self.assertEqual(throughs, [(-15.0, 0.0), (5.0, 0.0)])


@needs_cad
@unittest.skipUnless(FIX.is_dir(), "the recorded Onshape answers are kept privately")
class RealParts(unittest.TestCase):
    def test_cnc_table_bar_translates_and_rebuilds(self):
        src, c, done = of.translate(real("cnc_table_a"), FIX / "cnc_table_a.step", "bar", "bar")
        self.assertIsNotNone(src, done)
        self.assertIn("translated from Onshape's feature list (2 features)", done)
        self.assertIn("const length = 96 inch;  // Onshape: #Length, configuration input", src)
        self.assertIn("const sketch_1_width = 4 inch;", src)
        self.assertIn("const extrude_1 = cad.extrude(sketch_1, height: length);", src)
        self.assertAlmostEqual(c["volume"], 101.6 * 50.8 * 2438.4, places=1)

    def test_cnc_table_plate_translates_and_rebuilds(self):
        src, c, done = of.translate(real("cnc_table_b"), FIX / "cnc_table_b.step", "plate", "plate")
        self.assertIsNotNone(src, done)
        self.assertIn("const extrude_1_depth = 0.75 inch;", src)
        self.assertIn("cad.rect(width: sketch_1_width, height: sketch_1_width)", src)

    def test_the_wheel_module_stops_at_its_derived_part(self):
        r = Translator(real("wheel_module"), "wheel").run()
        self.assertIsNone(r.source)
        self.assertEqual((r.translated, r.total), (0, 10))
        self.assertEqual(r.stopped, "Derived 1 (a derived part isn't translated yet)")

    def test_without_the_derived_part_it_stops_at_a_face_extrude(self):
        st = real("wheel_module")
        st.features = dict(st.features, features=st.features["features"][1:])
        r = Translator(st, "wheel", build=built).run()
        self.assertEqual(r.stopped, "Extrude 3 (it takes regions picked one by one, or faces, which aren't "
                                    "translated yet)")

    def test_the_wheel_ring_with_its_fillet_rebuilds(self):
        st, part = ring_from_wheel()
        with tempfile.TemporaryDirectory() as d:
            src, c, done = of.translate(st, step_of(part, d, "ring"), "ring", "ring")
        self.assertIsNotNone(src, done)
        self.assertIn("(5 features)", done)
        self.assertIn('const sketch_1_diameter = 32 mm;', src)
        self.assertIn("radius: sketch_1_diameter / 2", src)
        self.assertRegex(src, r'cad\.fillet\(extrude_1, edges: cad\.edges_at\(points: \[\[[^]]*-19\.5 mm\]\]\), '
                              r'radius: fillet_1_radius, name: "Fillet_1"\);  // Onshape: Fillet 1')
        self.assertIn("const extrude_4 = cad.cut(fillet_1, extrude_4_cut);", src)


@needs_cad
@unittest.skipUnless(FIX.is_dir(), "the recorded Onshape answers are kept privately")
class Features(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_add_remove_symmetric_through_all_two_directions_fillet_and_chamfer(self):
        st, part = bracket()
        src, c, done = of.translate(st, step_of(part, self.dir, "bracket"), "bracket", "bracket")
        self.assertIsNotNone(src, done)
        self.assertIn("(15 features)", done)
        self.assertIn("const thickness = 10 mm;  // Onshape: #thickness", src)
        self.assertIn("const base_plate = cad.extrude(base, height: thickness);", src)  # NEW
        self.assertIn("const boss = cad.union(base_plate, boss_body);", src)  # ADD
        self.assertIn('cad.extrude(cad.on(pocket_sketch, plane: "xy", at: 10 mm - pocket_depth), height: pocket_depth)',
                      src)  # REMOVE, the other way from the sketch plane
        self.assertIn("const pocket = cad.cut(boss, pocket_cut);", src)
        self.assertIn('cad.extrude(cad.on(rib_sketch, plane: "xz"), height: rib_depth, symmetric: true)', src)
        self.assertIn("const cross_hole_depth = 31 mm;", src)  # through all, measured
        self.assertIn('cad.on(two_way_sketch, plane: "yz", at: -two_way_hole_second_depth), '
                      "height: two_way_hole_depth + two_way_hole_second_depth", src)
        self.assertIn('name: "Boss_round"', src)
        self.assertIn('cad.chamfer(boss_round, edges: "bottom", size: bottom_chamfer_size, name: "Bottom_chamfer")',
                      src)
        self.assertIn("const boss_sketch_diameter = 16 mm;", src)

    def test_intersect(self):
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        b = Sk("SB", "Disc", TOP).circle("d", (0, 0), 12)
        st = studio([a, b], [a.feature(), extrude("EA", "Block", "SA", "10 mm"),
                             b.feature(), extrude("EB", "Round off", "SB", "10 mm", op="INTERSECT")])
        part = cq.Workplane("XY").rect(20, 20).extrude(10).intersect(cq.Workplane("XY").circle(12).extrude(10))
        src, c, done = of.translate(st, step_of(part, self.dir, "sq"), "sq", "sq")
        self.assertIsNotNone(src, done)
        self.assertIn("const round_off = cad.intersect(block, round_off_body);", src)

    def test_up_to_next_is_written_as_the_depth_it_reaches(self):
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        b = Sk("SB", "Post sketch", at_z(20)).circle("p", (0, 0), 3)
        st = studio([a, b], [a.feature(), extrude("EA", "Block", "SA", "10 mm"),
                             b.feature(), extrude("EB", "Post", "SB", "1 mm", op="ADD", opposite=True,
                                                  bound="UP_TO_NEXT")])
        part = cq.Workplane("XY").rect(20, 20).extrude(10).union(cq.Workplane("XY").circle(3).extrude(20))
        src, c, done = of.translate(st, step_of(part, self.dir, "post"), "post", "post")
        self.assertIsNotNone(src, done)
        self.assertIn("const post_depth = 10 mm;  // Post goes up to next in Onshape", src)

    def test_full_revolves(self):
        st, part = tube()
        src, c, done = of.translate(st, step_of(part, self.dir, "tube"), "tube", "tube")
        self.assertIsNotNone(src, done)
        self.assertIn("const revolve_1 = cad.revolve(profile_profile);", src)
        self.assertIn("const groove_cut = cad.cut(revolve_1, groove_cut_cut);", src)

    def test_a_revolve_about_x_is_turned_onto_it(self):
        s = Sk("SV", "Ring", TOP).rect("p", 0, 12, 20, 14).line("axis", (0, 0), (1, 0), construction=True)
        st = studio([s], [s.feature(), {"btType": "BTMFeature-134", "featureType": "revolve", "name": "Spun",
                                        "featureId": "RV", "parameters": [
                                            enum("operationType", "NEW"), region("SV"),
                                            queries("axis", axis_query("SV", "axis")), enum("revolveType", "FULL")]}])
        part = cq.Workplane("YZ").circle(14).circle(12).extrude(20)
        src, c, done = of.translate(st, step_of(part, self.dir, "spun"), "spun", "spun")
        self.assertIsNotNone(src, done)
        self.assertIn('cad.rotate(cad.revolve(ring_profile), axis: "y", angle: 90 deg)', src)

    def test_an_unsupported_feature_stops_the_translation(self):
        st, _ = bracket()
        st.features["features"].insert(5, {"btType": "BTMFeature-134", "featureType": "loft", "name": "Loft 1",
                                           "featureId": "L1", "parameters": []})
        r = Translator(st, "bracket", build=built).run()
        self.assertEqual(r.stopped, "Loft 1 (a loft isn't translated yet)")
        self.assertEqual(r.translated, 5)

    def test_unsupported_settings_stop(self):
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        for change, why in ((lambda e: e["parameters"].append(boolean("hasDraft", True)), "draft"),
                            (lambda e: e["parameters"].__setitem__(3, enum("endBound", "UP_TO_SURFACE")),
                             "up to surface"),
                            (lambda e: e["parameters"].__setitem__(0, enum("bodyType", "THIN")), "thin")):
            e = extrude("EA", "Block", "SA", "10 mm")
            change(e)
            r = Translator(studio([a], [a.feature(), e]), "x").run()
            self.assertIn(why, r.stopped)

    def test_a_chamfer_of_two_distances_stops(self):
        st = real("wheel_module")
        ch = next(x for x in st.features["features"] if x["name"] == "Chamfer 1")
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        r = Translator(studio([a], [a.feature(), extrude("EA", "Block", "SA", "10 mm"), ch]), "x").run()
        self.assertEqual(r.stopped, "Chamfer 1 (a chamfer with two different distances isn't translated yet)")

    def test_code_that_builds_another_part_is_not_used(self):
        st, _ = tube()
        other = cq.Workplane("XY").circle(10).circle(5).extrude(21)
        src, c, done = of.translate(st, step_of(other, self.dir, "tube"), "tube", "tube")
        self.assertIsNone(src)
        self.assertIn("builds a different part from Onshape's", done)


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@needs_cad
@unittest.skipUnless(FIX.is_dir(), "the recorded Onshape answers are kept privately")
class ThroughTheCli(unittest.TestCase):
    """`daponte import <URL>` with Onshape's recorded answers served in place of the network."""

    def serve(self, features, step, configuration=None):
        calls = []

        def answer(req, timeout=None):
            path = req.full_url.split("/api/v10", 1)[1]
            calls.append((req.get_method(), path))
            if path.endswith("/features"):
                return _Answer(json.dumps(features).encode())
            if "/sketches" in path:
                return _Answer((FIX / "cnc_table_a_sketches.json").read_bytes())
            if path.endswith("/configuration"):
                return _Answer(json.dumps(configuration).encode())
            if path.endswith("/translations"):
                return _Answer(json.dumps({"id": "T1", "requestState": "DONE",
                                           "resultExternalDataIds": ["X1"]}).encode())
            if "/externaldata/" in path:
                return _Answer(step.read_bytes())
            raise AssertionError(path)

        return answer, calls

    def run_import(self, answer, out):
        from daponte.cli import main

        buf, err = io.StringIO(), io.StringIO()
        env = {"ONSHAPE_ACCESS_KEY": "a", "ONSHAPE_SECRET_KEY": "b"}
        with mock.patch("urllib.request.urlopen", answer), mock.patch.dict("os.environ", env), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = main(["import", URL, "--out", str(out)])
        return rc, buf.getvalue() + err.getvalue()

    def test_the_bar_is_written_from_its_features(self):
        answer, calls = self.serve(load("cnc_table_a_features.json"), FIX / "cnc_table_a.step",
                                   load("cnc_table_a_configuration.json"))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "bar.dp"
            rc, said = self.run_import(answer, out)
            self.assertEqual(rc, 0, said)
            text = out.read_text(encoding="utf-8")
        self.assertIn("translated from Onshape's feature list (2 features); the rebuild matches Onshape's STEP", said)
        self.assertIn("const extrude_1 = cad.extrude(sketch_1, height: length);", text)
        self.assertEqual([m for m, _ in calls], ["GET", "GET", "GET", "POST", "GET"])  # features, sketches, config

    def test_a_feature_it_cannot_write_falls_back_to_the_shape(self):
        feats = load("cnc_table_a_features.json")
        feats["features"].append({"btType": "BTMFeature-134", "featureType": "loft", "name": "Loft 1",
                                  "featureId": "L1", "parameters": []})
        answer, _ = self.serve(feats, FIX / "cnc_table_a.step", load("cnc_table_a_configuration.json"))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "bar.dp"
            rc, said = self.run_import(answer, out)
            self.assertEqual(rc, 0, said)
            text = out.read_text(encoding="utf-8")
        self.assertIn("stopped at Loft 1 (a loft isn't translated yet); converted from the shape instead: converted",
                      said)
        self.assertIn("cad.extrude(cad.outline(", text)  # the geometric converter's code


if __name__ == "__main__":
    unittest.main()
