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
from daponte.cad_import import NotConverted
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


def wrap(body):
    return f'query=qCompressed(1.0,"{body}",id);'


def plane_query(name):
    """Onshape's Top, Front or Right plane, as the recorded Sketch 2 names its plane."""
    return wrap("%B5$QueryM4Sa$entityTypeBa$EntityTypeS4$FACESb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
                + _s(f"{name}.planeOp") + "S9$queryTypeS5$DUMMY")


def recorded_query(feature, param, k=0):
    f = load("wheel_module_features.json")
    x = next(x for x in f["features"] if x["name"] == feature)
    qs = [q for p in x["parameters"] if p["parameterId"] == param for q in p["queries"]]
    return decoded(qs[k]["queryString"])


def pick_query(sk_fid, a, b):
    """A region picked by clicking it, in the form of the recorded Extrude 3's pick: the region next to curve a,
    told from the others by curve b."""
    t = recorded_query("Extrude 3", "entities")
    for old, new in (("F7oZirgLxzlirn8_1.wireOp", sk_fid + ".wireOp"), ("zCTTuReKcnT6", a), ("clRoGDWeG6f7", b)):
        assert _s(old) in t
        t = t.replace(_s(old), _s(new))
    return wrap(t)


def cap_face_query(sk_fid, sides, ext_fid, start=False):
    """The face an extrude's cap made from four sketch curves, in the form of the recorded Sketch 1's plane. The
    last two curves' ids end in .MirrorCS, as the recorded ones do (the form names that part of the id once)."""
    t = recorded_query("Sketch 1", "sketchPlane")
    a, b, c, d = sides
    assert c.endswith(".MirrorCS") and d.endswith(".MirrorCS")
    for old, new in (("F7oZirgLxzlirn8_1.wireOp", sk_fid + ".wireOp"), ("H7Fqu0ZJHsuv", a), ("8DNRqM8BN1hf", b),
                     ("SLOGMEtk4wJL0.MirrorCS", c), ("FSj2srUeH36c4L4_1.opExtrude", ext_fid + ".opExtrude")):
        assert _s(old) in t, old
        t = t.replace(_s(old), _s(new))
    t = t.replace("Sd.-15$37Bbv3hYmHU50", f"S{len(d) - 9:x}.-15${d[:-9]}")
    if start:
        t = t.replace("S7$isStartF", "S7$isStartT")
    return wrap(t)


def point_query(sk_fid, point):
    """One sketch point, in the form of a sketch curve's query (the revolve axis above) with VERTEX for EDGE: this
    form is not from a recorded answer."""
    return wrap("%B5$QueryM5Sa$entityTypeBa$EntityTypeS6$VERTEXSb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
                + _s(sk_fid + ".wireOp") + "S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId" + _s(point))


def swept_query(sk_fid, point, ext_fid):
    """The edge an extrude swept from one sketch point, in the form of the recorded cap edge queries with the
    point for the curve and SWEPT_EDGE for CAP_EDGE: this form is not from a recorded answer."""
    return wrap("%B5$QueryM5S12$disambiguationDataA1M2S12$disambiguationTypeS13$ORIGINAL_DEPENDENCYS9$originalsA1C0M5"
                "Sa$entityTypeBa$EntityTypeS6$VERTEXSb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
                + _s(sk_fid + ".wireOp") + "S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId" + _s(point)
                + "R4R5R6R7R8CbA1" + _s(ext_fid + ".opExtrude") + "RbSa$SWEPT_EDGE")


def side_face_query(sk_fid, curve, ext_fid):
    """The face an extrude swept from one sketch curve, in the form of a recorded public part's up-to-face query
    (SWEPT_FACE)."""
    return wrap("%B5$QueryM5S12$disambiguationDataA1M2S12$disambiguationTypeS13$ORIGINAL_DEPENDENCYS9$originalsA1C0M5"
                "Sa$entityTypeBa$EntityTypeS4$EDGESb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
                + _s(sk_fid + ".wireOp") + "S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId" + _s(curve)
                + "S4$FACER6R7R8CbA1" + _s(ext_fid + ".opExtrude") + "RbSa$SWEPT_FACE")


def body_query(fid, op="opExtrude"):
    """The part a feature made, in the form of the body in the recorded merge scopes (SWEPT_BODY)."""
    return wrap("%B5$QueryM4Sa$entityTypeBa$EntityTypeS4$BODYSb$historyTypeS8$CREATIONSb$operationIdB2$IdA1"
                + _s(f"{fid}.{op}") + "S9$queryTypeSa$SWEPT_BODY")


def feature(kind, fid, name, *ps):
    return {"btType": "BTMFeature-134", "featureType": kind, "name": name, "featureId": fid, "parameters": list(ps)}


def features_list(*fids):
    return {"btType": "BTMParameterFeatureList-1749", "parameterId": "instanceFunction", "featureIds": list(fids)}


def picked(fid, name, *qs, depth="5 mm", op="NEW", opposite=False):
    e = extrude(fid, name, "unused", depth, op=op, opposite=opposite)
    e["parameters"][2] = queries("entities", *qs)
    return e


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

    def test_the_wheel_sketch_whose_arcs_end_on_an_arc_splits_into_regions(self):
        st = real("wheel_module")
        sk = next(s for s in of.sketches_of(st.sketches, st.features).values() if s.name == "Sketch 2")
        arr = of._arrangement(sk)
        self.assertTrue(arr.crossing)
        # the outline with its four notches (four screw holes and the bore as holes), the three pieces each notch
        # arc cuts off the outer arc, the four screw holes, the bore and the ring round it
        self.assertEqual(len(arr.faces), 10)
        self.assertEqual(sorted(len(f.holes) for f in arr.faces), [0] * 8 + [1, 5])
        # the two regions Extrude 2 picks, taken together: the outline with the bore as its one hole, the screw
        # holes, and the notches cut into the outer arc
        ext2 = next(x for x in st.features["features"] if x["name"] == "Extrude 2")
        picks = [of.region_query(q["queryString"]) for p in ext2["parameters"] if p["parameterId"] == "entities"
                 for q in p["queries"]]
        regs, which = of.picked_regions(sk, [strings for _, strings in picks])
        self.assertEqual(len(which), 2)
        (reg,) = regs
        self.assertEqual(len(reg.outer.segments), 8)  # four notch arcs and four pieces of the outer arc
        self.assertTrue(all(seg[0] == "arc" for seg in reg.outer.segments))
        self.assertEqual(sorted(round(h.r, 6) for h in reg.holes), [2.0, 2.0, 2.0, 2.0, 7.0])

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

    def test_a_loft_from_a_circle_to_a_square_rebuilds(self):
        """A public Onshape part: a circle on Top lofted to a square 85 mm up. Onshape meets each corner of the
        square with the point of the circle straight out towards it, so the circle is written as four arcs."""
        src, c, done = of.translate(real("loft6"), FIX / "loft6.step", "funnel", "funnel")
        self.assertIsNotNone(src, done)
        self.assertIn("const sketch_1_split = cad.outline(start: [-31.657127 mm, -8.236001 mm]", src)
        self.assertIn('cad.loft([cad.on(sketch_2, plane: "xy", at: 85 mm), cad.on(sketch_1_split, plane: "xy")])',
                      src)
        self.assertAlmostEqual(c["volume"], 297373.72, places=1)

    def test_a_loft_then_a_shell_rebuilds_face_by_face(self):
        """A circle lofted to an octagon, then shelled open at the octagon's end. Open CASCADE can offset neither
        the loft's walls nor the loft whole, so the shell offsets each face on its own; Onshape's inside faces are
        approximations, so the check is by the faces (within 5 um) and the volume (to 1e-4)."""
        src, c, done = of.translate(real("loft3"), FIX / "loft3.step", "cup", "cup")
        self.assertIsNotNone(src, done)
        self.assertIn('const loft_1 = cad.loft([cad.on(sketch_1_split, plane: "xy"), cad.on(sketch_2, plane: "xy", at: 100 mm)])', src)
        self.assertIn('cad.shell(loft_1, thickness: shell_1_thickness, open: "+z")', src)
        self.assertIn("every face within 5 um of Onshape's STEP", src)
        self.assertLessEqual(c["near"], of.NEAR)

    def test_a_query_repeating_parts_of_earlier_strings_decodes(self):
        """Onshape numbers a dotted string's new parts as they come and does not number a repeated part again: the
        octagon's sides are klofmLy2s92B.pattern.0.N.0."""
        lo = next(x for x in real("loft3").features["features"] if x["featureType"] == "loft")
        arr = next(p for p in lo["parameters"] if p["parameterId"] == "sheetProfilesArray")
        q = arr["items"][1]["parameters"][0]["queries"][0]["queryString"]
        self.assertIn("klofmLy2s92B.pattern.0.7.0", of.query_strings(q))

    def test_a_drafted_extrude_rebuilds(self):
        """A public Onshape part: an extrude with 30 deg of draft, then shelled."""
        src, c, done = of.translate(real("draft1"), FIX / "draft1.step", "tray", "tray")
        self.assertIsNotNone(src, done)
        self.assertIn("const extrude_1_draft = 30 deg;  // the draft of Extrude 1", src)
        self.assertIn("cad.extrude(sketch_1, height: extrude_1_depth, draft: extrude_1_draft, closes: true)", src)
        self.assertAlmostEqual(c["volume"], 19179.2, delta=0.1)

    def test_a_drafted_cut_rebuilds(self):
        """A public Onshape part with three plain cuts and one cut drafted at 45 deg."""
        src, c, done = of.translate(real("draft3"), FIX / "draft3.step", "block", "block")
        self.assertIsNotNone(src, done)
        self.assertIn("translated from Onshape's feature list (8 features)", done)
        self.assertIn("height: extrude_4_depth, draft: extrude_4_draft, closes: true)", src)

    def test_a_boolean_subtract_rebuilds(self):
        """A public Onshape part: a cylinder and a block made as two parts, then the cylinder cut from the block
        by a Boolean feature that names each part by an edge of it."""
        src, c, done = of.translate(real("bool3"), FIX / "bool3.step", "block", "block")
        self.assertIsNotNone(src, done)
        self.assertIn("const boolean_1 = cad.cut(extrude_2, extrude_1);  // Boolean 1: the tools cut from it", src)
        self.assertIn("export const block = boolean_1;", src)

    def test_a_sweep_along_a_sketched_path_rebuilds(self):
        """A public Onshape part: a paperclip, a circle swept along lines and arcs of another sketch. The profile
        stays where it is drawn, as Onshape keeps it, and the path is chained end to end."""
        src, c, done = of.translate(real("sweep2"), FIX / "sweep2.step", "clip", "clip")
        self.assertIsNotNone(src, done)
        self.assertIn("cad.on(cad.path(start: [-9.215131 mm, 24.997133 mm], segments: [", src)
        self.assertIn('const paperclip = cad.sweep(cad.on(profile_sketch, plane: "yz"), along: paperclip_path);', src)

    def test_a_thickened_surface_rebuilds(self):
        """A public Onshape part: a spline and lines extruded as a surface and thickened into a wall, then a second
        thicken cut from it. Onshape's offset surfaces are approximations, so the check is to 1e-5."""
        for tag in ("thick1", "thick2"):
            src, c, done = of.translate(real(tag), FIX / f"{tag}.step", "wall", "wall")
            self.assertIsNotNone(src, done)
            self.assertIn("a surface, made a solid by the thicken that takes it", src)
            self.assertIn("cad.extrude(", src)

    def test_a_thin_scaled_sweep_rebuilds(self):
        """A public Onshape part: a circle swept along a spline to 0.7 of its size, as a 1 mm wall each side.
        Onshape's STEP gives the wall's faces as offsets of a surface with a kink, which Open CASCADE's reader
        drops, so they are read as B-splines; its swept faces are a few micrometres off the exact sweep."""
        src, c, done = of.translate(real("sweep3"), FIX / "sweep3.step", "s", "s")
        self.assertIsNotNone(src, done)
        self.assertIn("const sweep_1_scale = 0.7;  // the scale of Sweep 1 at the path's end", src)
        self.assertIn("along: sweep_1_path, scale: sweep_1_scale, inside: sweep_1_thickness_1, outside: "
                      "sweep_1_thickness_2)", src)
        self.assertAlmostEqual(c["volume"], 5553.89, delta=0.01)

    def test_an_extrude_between_two_points_of_a_master_sketch(self):
        """The wheel module's first extrude starts at one corner of a rectangle in the master sketch it derives
        and goes up to another: each point is read from that studio's sketches, and the distances are written."""
        if not (FIX / "wheel_pod_master_sketches.json").exists():
            self.skipTest("the recorded Onshape answers are private")
        st = Studio(json.loads((FIX / "wheel_pod_features.json").read_text(encoding="utf-8")),
                    json.loads((FIX / "wheel_pod_sketches.json").read_text(encoding="utf-8")), None,
                    {"FxJTVUlU6Zd5IPN_0": None},
                    {"FxJTVUlU6Zd5IPN_0": json.loads((FIX / "wheel_pod_master_sketches.json").read_text(
                        encoding="utf-8"))})
        t = of.Translator(st, "pod", build=None, flips=frozenset())
        r = t.run()
        lines = "\n".join(t.lines)
        self.assertIn("const extrude_1_start_offset = 68 mm;", lines)
        self.assertIn("const extrude_1_depth = 6 mm;", lines)
        self.assertIn('cad.on(sketch_1_outline, plane: "xy", at: extrude_1_start_offset), height: extrude_1_depth)',
                      lines)
        self.assertTrue(r.stopped.startswith("Extrude 8"), r.stopped)

    def test_regions_of_overlapping_circles_are_settled_by_the_rebuild(self):
        """A public Onshape part: two overlapping circles, each extrude picking the regions that make one whole
        circle. Every region touches both circles, so the picks are read each way until the rebuild matches."""
        src, c, done = of.translate(real("bool2"), FIX / "bool2.step", "p", "p")
        self.assertIsNotNone(src, done)
        self.assertIn("const sketch_1 = cad.circle(radius: 39.374537 mm, x: -24.824383 mm);", src)
        self.assertIn("const sketch_1_region = cad.circle(radius: 39.701612 mm, x: 27.241737 mm);", src)

    def test_a_public_bracket_with_overlapping_lines_and_fillets_named_by_faces(self):
        """A public Onshape bracket: its sketch has lines drawn over each other, and its fillet names edges by the
        faces that meet there (swept from a corner, or where two extrudes cross), found on the part as built."""
        src, c, done = of.translate(real("br120"), FIX / "br120.step", "bracket", "bracket")
        self.assertIsNotNone(src, done)
        self.assertIn("cad.fillet(", src)

    def test_a_derived_part_is_read_from_its_own_studio_s_step(self):
        """A derived part at the origin, every part of another studio: that studio's STEP is read with
        cad.import_step, and the rebuild is checked against the studio that derives it (here the same bar)."""
        derived = {"btType": "BTMFeature-134", "featureType": "importDerived", "name": "Derived 1", "featureId": "D1",
                   "parameters": [
                       {"parameterId": "placement", "value": "AT_ORIGIN"},
                       {"parameterId": "partStudio", "configuration": [], "namespace": "e" + "ab" * 12,
                        "partQuery": {"queries": [{"queryString": "query = qUnion([ qEverything(EntityType.BODY)]);"}]}}]}
        st = Studio({"features": [derived]}, {"sketches": []}, None,
                    {"D1": (".daponte/import/bar_derived_1.step", FIX / "cnc_table_a.step")})
        src, c, done = of.translate(st, FIX / "cnc_table_a.step", "bar", "bar")
        self.assertIsNotNone(src, done)
        self.assertIn('const derived_1 = cad.import_step(".daponte/import/bar_derived_1.step");', src)

    def test_a_derived_studio_of_sketches_only_adds_nothing(self):
        derived = {"featureType": "importDerived", "name": "Derived 1", "featureId": "D1", "parameters": []}
        t = Translator(Studio({"features": [derived]}, {"sketches": []}, None, {"D1": None}), "bar")
        t.feature(derived)
        self.assertEqual(t.lines, ["// Derived 1: sketches from a Part Studio of sketches only (no solid)"])
        self.assertEqual(t.bodies, [])

    def test_derived_links_name_the_other_studio(self):
        from daponte.onshape import derived_refs

        a, b, c, d = "1" * 24, "2" * 24, "3" * 24, "4" * 24
        feats = {"features": [
            {"featureType": "importDerived", "featureId": "D1", "name": "Derived 1",
             "parameters": [{"parameterId": "partStudio", "namespace": f"d{a}::v{b}::e{c}::m{d}"}]},
            {"featureType": "importDerived", "featureId": "D2", "name": "Derived 2",
             "parameters": [{"parameterId": "partStudio", "namespace": f"e{c}::m{d}"}]}]}
        self.assertEqual(derived_refs(feats, (d, "w", b)),
                         [("D1", "Derived 1", (a, "v", b, c)), ("D2", "Derived 2", (d, "w", b, c))])

    def test_without_its_studio_s_step_the_wheel_module_stops_at_its_derived_part(self):
        r = Translator(real("wheel_module"), "wheel").run()
        self.assertIsNone(r.source)
        self.assertEqual((r.translated, r.total), (0, 10))
        self.assertEqual(r.stopped, "Derived 1 (the Part Studio it derives from was not exported)")

    def test_without_the_derived_part_every_feature_translates(self):
        st = real("wheel_module")
        st.features = dict(st.features, features=st.features["features"][1:])
        r = Translator(st, "wheel", build=built).run()
        self.assertIsNone(r.stopped)
        self.assertEqual((r.translated, r.total), (9, 9))
        src = "\n".join(r.source)
        self.assertIn("// Extrude 3: a new body (there is nothing yet to add it to)", src)
        self.assertIn("const extrude_2 = cad.union(extrude_3, extrude_2_body);", src)
        self.assertIn("size: chamfer_1_size, size2: chamfer_1_size2, on: \"-z\", name: \"Chamfer_1\"", src)
        self.assertIn("const chamfer_1_size2 = 10 mm;", src)
        self.assertIn("const extrude_4 = cad.cut(fillet_1, extrude_4_cut);", src)

    def test_without_the_derived_part_it_rebuilds_the_part_below_it(self):
        """The derived part (a pulley from another document) stands on z = 0; below it the part is the Wheel
        Module's own features. Onshape's STEP of the studio, cut at z = 0, is the recorded wheel_module_lower.step."""
        from daponte.cad_import import compare, write_source

        st = real("wheel_module")
        st.features = dict(st.features, features=st.features["features"][1:])
        r = Translator(st, "wheel", build=built).run()
        mine = built(write_source(Path("x"), "wheel", "wheel", r.source, ""), "wheel")
        self.assertAlmostEqual(mine.BoundingBox().zmax, 0.0, places=5)
        c = compare(cq.importers.importStep(str(FIX / "wheel_module_lower.step")).val(), mine)
        # the same part to within 0.11 mm^3 of 21566: the chamfer's cones, made by Open CASCADE and by Onshape's
        # Parasolid, are not quite the same surface (both the cut each way finds no difference wider than 0.1 um)
        self.assertLess(abs(c["volume"] - c["rebuilt_volume"]), 1e-5 * c["volume"])
        self.assertEqual((c["extra"], c["missing"]), (0.0, 0.0))
        self.assertLess(c["box"], 1e-5)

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

    def test_a_blind_start_offset_moves_the_extrude_off_its_sketch(self):
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        e = extrude("EA", "Block", "SA", "10 mm")
        e["parameters"] += [boolean("startOffset", True), enum("startOffsetBound", "BLIND"),
                            qty("startOffsetDistance", "3 mm"), boolean("startOffsetOppositeDirection", False)]
        st = studio([a], [a.feature(), e])
        part = cq.Workplane("XY").workplane(offset=3).rect(20, 20).extrude(10)
        src, c, done = of.translate(st, step_of(part, self.dir, "offs"), "offs", "offs")
        self.assertIsNotNone(src, done)
        self.assertIn("block_start_offset", src)

    def test_an_extrude_from_a_tilted_plane(self):
        """A sketch on a plane turned 30 deg about x, extruded both ways (opposite, and with a second direction):
        written with cad.on's origin, x and normal, and rebuilt against the part."""
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        tilt = [1, 0, 0, 0, 0, c, -s, 0, 0, s, c, 0.002, 0, 0, 0, 1]  # x, y, normal as columns; origin z 2 mm
        a = Sk("SA", "Tilted", tilt).rect("s", -10, -5, 10, 5)
        for opposite in (False, True):
            st = studio([a], [a.feature(), extrude("EA", "Slab", "SA", "4 mm", opposite=opposite)])
            wp = cq.Workplane(cq.Plane(origin=(0, 0, 2), xDir=(1, 0, 0), normal=(0, -s, c)))
            part = wp.rect(20, 10).extrude(-4 if opposite else 4)
            src, _c, done = of.translate(st, step_of(part, self.dir, f"tilt{int(opposite)}"), "t", "t")
            self.assertIsNotNone(src, done)
            self.assertIn("x: [1, 0, 0], normal: [0, -0.5, 0.866025", src)

    def test_a_loft_to_a_tilted_sketch(self):
        """A square on the top plane lofted to a circle on a plane tilted 20 deg about x, 30 mm up."""
        c, s = math.cos(math.radians(20)), math.sin(math.radians(20))
        a = Sk("SA", "Base", TOP).rect("s", -10, -10, 10, 10)
        b = Sk("SB", "Top", [1, 0, 0, 0, 0, c, -s, 0, 0, s, c, 0.03, 0, 0, 0, 1]).circle("c", (0, 0), 6)
        item = lambda fid: {"btType": "BTMArrayParameterItem-1843", "parameters": [region(fid)]}  # noqa: E731
        lo = {"btType": "BTMFeature-134", "featureType": "loft", "name": "Loft 1", "featureId": "L1", "parameters": [
            enum("bodyType", "SOLID"), enum("operationType", "NEW"),
            {"btType": "BTMParameterArray-2025", "parameterId": "sheetProfilesArray", "items": [item("SA"), item("SB")]}]}
        st = studio([a, b], [a.feature(), b.feature(), lo])
        top = cq.Workplane(cq.Plane(origin=(0, 0, 30), xDir=(1, 0, 0), normal=(0, -s, c))).circle(6)
        part = cq.Solid.makeLoft([cq.Workplane("XY").rect(20, 20).wires().val(), top.wires().val()], True)
        src, _c, done = of.translate(st, step_of(cq.Workplane().newObject([part]), self.dir, "tl"), "t", "t")
        self.assertIsNotNone(src, done)
        self.assertIn("origin: [0 mm, 0 mm, 30 mm], x: [1, 0, 0], normal: [0, -0.34202", src)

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
        st.features["features"].insert(5, {"btType": "BTMFeature-134", "featureType": "wrap", "name": "Wrap 1",
                                           "featureId": "L1", "parameters": []})
        r = Translator(st, "bracket", build=built).run()
        self.assertEqual(r.stopped, "Wrap 1 (a wrap isn't translated yet)")
        self.assertEqual(r.translated, 5)

    def test_unsupported_settings_stop(self):
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        for change, why in ((lambda e: e["parameters"].append(boolean("hasDraft", True)), "draft"),
                            (lambda e: e["parameters"].__setitem__(3, enum("endBound", "UP_TO_BODY")),
                             "up to body"),
                            (lambda e: e["parameters"].__setitem__(0, enum("bodyType", "THIN")), "thin")):
            e = extrude("EA", "Block", "SA", "10 mm")
            change(e)
            r = Translator(studio([a], [a.feature(), e]), "x").run()
            self.assertIn(why, r.stopped)

    def test_a_chamfer_on_edges_of_another_feature_stops(self):
        st = real("wheel_module")
        ch = next(x for x in st.features["features"] if x["name"] == "Chamfer 1")
        a = Sk("SA", "Square", TOP).rect("s", -10, -10, 10, 10)
        r = Translator(studio([a], [a.feature(), extrude("EA", "Block", "SA", "10 mm"), ch]), "x").run()
        self.assertEqual(r.stopped, "Chamfer 1 (its edges come from a feature that was not translated as an extrude)")

    def test_code_that_builds_another_part_is_not_used(self):
        st, _ = tube()
        other = cq.Workplane("XY").circle(10).circle(5).extrude(21)
        src, c, done = of.translate(st, step_of(other, self.dir, "tube"), "tube", "tube")
        self.assertIsNone(src)
        self.assertIn("builds a different part from Onshape's", done)


@needs_cad
@unittest.skipUnless(FIX.is_dir(), "the recorded Onshape answers are kept privately")
class RoundTwo(unittest.TestCase):
    """Round two of 191i: regions of curves that cross, faces, uneven chamfers, partial revolves, shells,
    patterns, mirrors, hole features and studios of several parts. Each feature list is written in Onshape's form
    and checked against the same part made by CadQuery."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, st, part, name="p"):
        src, c, done = of.translate(st, step_of(part, self.dir, name), name, name)
        self.assertIsNotNone(src, done)
        return src

    def block(self, w=20, h=20, t=10):
        a = Sk("SA", "Base", TOP)
        a.line("b1", (-w / 2, -h / 2), (w / 2, -h / 2)).line("b2", (w / 2, -h / 2), (w / 2, h / 2))
        a.line("b3.MirrorCS", (w / 2, h / 2), (-w / 2, h / 2)).line("b4.MirrorCS", (-w / 2, h / 2), (-w / 2, -h / 2))
        return a, extrude("EA", "Block", "SA", f"{t} mm")

    # --- regions
    def test_a_whole_sketch_of_curves_that_cross_is_their_union(self):
        a = Sk("SA", "Keyhole", TOP).rect("s", -10, -10, 10, 10).circle("c", (10, 0), 6)
        st = studio([a], [a.feature(), extrude("EA", "Plate", "SA", "5 mm")])
        part = cq.Workplane("XY").rect(20, 20).extrude(5).union(cq.Workplane("XY").center(10, 0).circle(6).extrude(5))
        src = self.check(st, part)
        self.assertIn("const keyhole = cad.outline(", src)  # one outline round both

    def test_a_picked_region_of_curves_that_cross(self):
        a = Sk("SA", "Keyhole", TOP).rect("s", -10, -10, 10, 10).circle("c", (10, 0), 6)
        st = studio([a], [a.feature(), picked("EA", "Plate", pick_query("SA", "s.left", "c"))])
        part = cq.Workplane("XY").rect(20, 20).extrude(5).cut(cq.Workplane("XY").center(10, 0).circle(6).extrude(5))
        src = self.check(st, part)
        self.assertIn("cad.arc(", src)

    def test_a_pick_that_names_two_regions_is_settled_by_the_rebuild(self):
        """The right side and the circle bound two regions (the circle's half inside the square, and the half
        outside): each is tried, and the one that rebuilds Onshape's part is kept."""
        a = Sk("SA", "Keyhole", TOP).rect("s", -10, -10, 10, 10).circle("c", (10, 0), 6)
        st = studio([a], [a.feature(), picked("EA", "Plate", pick_query("SA", "s.right", "c"))])
        outside = cq.Workplane("XY").center(10, 0).circle(6).extrude(5).cut(cq.Workplane("XY").rect(20, 20).extrude(5))
        self.check(st, outside)
        inside = cq.Workplane("XY").center(10, 0).circle(6).extrude(5).intersect(
            cq.Workplane("XY").rect(20, 20).extrude(5))
        self.check(st, inside)

    def test_a_line_across_a_circle_makes_two_half_discs(self):
        a = Sk("SA", "Split", TOP).circle("c", (0, 0), 10).line("l", (-12, 0), (12, 0))
        sk = of.sketches_of({"sketches": [a.info()]}, {"features": []})["SA"]
        self.assertEqual(len(of._arrangement(sk).faces), 2)
        st = studio([a], [a.feature(), picked("EA", "Half", pick_query("SA", "c", "l"), depth="4 mm")])
        # both halves are next to the circle and the line: the one Onshape made is found by the rebuild
        self.check(st, cq.Workplane("XY").circle(10).extrude(4).intersect(
            cq.Workplane("XY").center(0, 10).rect(30, 20).extrude(4)))
        self.check(st, cq.Workplane("XY").circle(10).extrude(4).intersect(
            cq.Workplane("XY").center(0, -10).rect(30, 20).extrude(4)))

    # --- a face
    def test_an_extrude_from_a_cap_face(self):
        a, ea = self.block()
        up = picked("EF", "Raise", cap_face_query("SA", ["b1", "b2", "b3.MirrorCS", "b4.MirrorCS"], "EA"),
                    depth="5 mm", op="ADD")
        st = studio([a], [a.feature(), ea, up])
        src = self.check(st, cq.Workplane("XY").box(20, 20, 15, centered=(True, True, False)))
        self.assertIn("// Raise face: Raise extrudes a face of the part, on a plane at z = 10 mm", src)
        self.assertIn("const raise = cad.union(block, raise_body);", src)

    def test_an_extrude_up_to_a_cap_face(self):
        a, ea = self.block()
        b = Sk("SB", "Post sketch", at_z(25)).circle("p", (0, 0), 3)
        post = extrude("EB", "Post", "SB", "1 mm", op="ADD", opposite=True, bound="UP_TO_FACE")
        post["parameters"].append(queries("endBoundEntityFace",
                                          cap_face_query("SA", ["b1", "b2", "b3.MirrorCS", "b4.MirrorCS"], "EA")))
        st = studio([a, b], [a.feature(), ea, b.feature(), post])
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).union(
            cq.Workplane("XY").workplane(offset=10).circle(3).extrude(15))
        src = self.check(st, part)
        self.assertIn("const post_depth = 15 mm;  // Post goes up to a face in Onshape", src)

    def test_an_extrude_up_to_a_side_face(self):
        a, ea = self.block()
        m = list(RIGHT)
        m[3] = 0.025
        b = Sk("SB", "Arm sketch", m).circle("p", (0, 5), 3)
        arm = extrude("EB", "Arm", "SB", "1 mm", op="ADD", opposite=True, bound="UP_TO_FACE")
        arm["parameters"].append(queries("endBoundEntityFace", side_face_query("SA", "b2", "EA")))
        st = studio([a, b], [a.feature(), ea, b.feature(), arm])
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).union(
            cq.Workplane("YZ").workplane(offset=10).center(0, 5).circle(3).extrude(15))
        src = self.check(st, part)
        self.assertIn("const arm_depth = 15 mm;  // Arm goes up to a face in Onshape", src)

    def test_an_extrude_up_to_a_face_with_an_offset(self):
        a, ea = self.block()
        b = Sk("SB", "Post sketch", at_z(25)).circle("p", (0, 0), 3)
        post = extrude("EB", "Post", "SB", "1 mm", op="NEW", opposite=True, bound="UP_TO_FACE")
        post["parameters"] += [queries("endBoundEntityFace",
                                       cap_face_query("SA", ["b1", "b2", "b3.MirrorCS", "b4.MirrorCS"], "EA")),
                               boolean("hasOffset", True), qty("offsetDistance", "2 mm"),
                               boolean("offsetOppositeDirection", False)]
        st = studio([a, b], [a.feature(), ea, b.feature(), post])
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).union(
            cq.Workplane("XY").workplane(offset=12).circle(3).extrude(13))
        self.check(st, part)

    # --- chamfers
    def uneven(self, ct, **sizes):
        a, ea = self.block()
        ps = [queries("entities", cap_query("SA", "b2", "EA")), enum("chamferType", ct)]
        ps += [qty(k, v) for k, v in sizes.items()]
        return studio([a], [a.feature(), ea, feature("chamfer", "CH", "Chamfer 1", *ps)])

    @staticmethod
    def cut_edge(across, down):
        """The block with its top edge at x = 10 cut back `across` on the top and `down` the side."""
        tri = cq.Workplane("XZ").polyline([(10, 10), (10 - across, 10), (10, 10 - down)]).close().extrude(-21)
        return cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).cut(tri.translate((0, -10.5, 0)))

    def test_a_chamfer_of_two_distances(self):
        src = self.check(self.uneven("TWO_OFFSETS", width1="2 mm", width2="4 mm"), self.cut_edge(2, 4))
        self.assertIn('size: chamfer_1_size, size2: chamfer_1_size2, on: "+z"', src)

    def test_a_chamfer_of_two_distances_the_other_way_is_found_by_the_check(self):
        src = self.check(self.uneven("TWO_OFFSETS", width1="2 mm", width2="4 mm"), self.cut_edge(4, 2))
        self.assertIn('size: chamfer_1_size2, size2: chamfer_1_size, on: "+z"', src)  # 4 mm on the top

    def test_a_chamfer_of_a_distance_and_an_angle(self):
        src = self.check(self.uneven("OFFSET_ANGLE", width="2 mm", angle="30 deg"),
                         self.cut_edge(2, 2 * math.tan(math.radians(30))))
        self.assertIn('size: chamfer_1_size, angle: chamfer_1_angle, on: "+z"', src)

    def test_a_fillet_on_the_edges_an_extrude_swept_from_corners(self):
        a, ea = self.block()
        corners = ["b1.start", "b2.start", "b3.MirrorCS.start", "b4.MirrorCS.start"]
        fl = edge_feature("fillet", "FL", "Corners", "3 mm", *[swept_query("SA", c, "EA") for c in corners])
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).edges("|Z").fillet(3)
        src = self.check(studio([a], [a.feature(), ea, fl]), part)
        self.assertIn('const corners = cad.fillet(block, edges: "vertical", radius: corners_radius, name: "Corners");',
                      src)

    def test_a_fillet_on_one_swept_edge(self):
        a, ea = self.block()
        fl = edge_feature("fillet", "FL", "Corner", "3 mm", swept_query("SA", "b2.start", "EA"))
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False))
        part = part.edges(cq.selectors.NearestToPointSelector((10, -10, 5))).fillet(3)
        src = self.check(studio([a], [a.feature(), ea, fl]), part)
        self.assertIn("cad.edges_at(points: [[10 mm, -10 mm, ", src)

    # --- revolves
    def revolve(self, kind, **ang):
        s = Sk("SV", "Profile", FRONT).rect("p", 5, 0, 10, 20).line("axis", (0, 0), (0, 1), construction=True)
        ps = [enum("operationType", "NEW"), region("SV"), queries("axis", axis_query("SV", "axis")),
              enum("revolveType", kind)] + [qty(k, v) for k, v in ang.items()]
        return studio([s], [s.feature(), feature("revolve", "RV", "Revolve 1", *ps)])

    @staticmethod
    def arc_ring(a0, a1):
        ring = cq.Workplane("XZ").polyline([(5, 0), (10, 0), (10, 20), (5, 20)]).close().revolve(
            a1 - a0, (0, 0, 0), (0, 1, 0))
        return ring.rotate((0, 0, 0), (0, 0, 1), a0)

    def test_a_revolve_of_part_of_a_turn(self):
        src = self.check(self.revolve("ONE_DIRECTION", angle="90 deg"), self.arc_ring(0, 90))
        self.assertIn("cad.revolve(profile_profile, angle: revolve_1_angle)", src)

    def test_a_revolve_the_other_way_round_is_found_by_the_check(self):
        self.check(self.revolve("ONE_DIRECTION", angle="90 deg"), self.arc_ring(-90, 0))

    def test_symmetric_and_two_way_revolves(self):
        self.check(self.revolve("SYMMETRIC", angle="90 deg"), self.arc_ring(-45, 45), "sym")
        src = self.check(self.revolve("TWO_DIRECTIONS", angle="60 deg", angleBack="30 deg"), self.arc_ring(-30, 60),
                         "two")
        self.assertIn("angle: revolve_1_angle + revolve_1_angle_back", src)

    # --- faces and edges a boolean changed
    def test_an_extrude_up_to_a_cap_face_a_boolean_changed(self):
        """The block's top is merged with a boss, so Onshape names it by the cap it came from (derivedFrom): the
        post goes down to that cap's plane."""
        a, ea = self.block()
        b = Sk("SB", "Boss sketch", at_z(10)).rect("o", -3, -3, 3, 3)
        c = Sk("SC", "Post sketch", at_z(25)).circle("p", (6, 6), 2)
        post = extrude("EC", "Post", "SC", "1 mm", op="ADD", opposite=True, bound="UP_TO_FACE")
        post["parameters"].append(queries("endBoundEntityFace", wrap(
            "%B5$QueryM2Sb$derivedFromA2C0M5Sa$entityTypeBa$EntityTypeS4$FACESb$historyTypeS8$CREATIONS7$isStartF"
            "Sb$operationIdB2$IdA1" + _s("EA.opExtrude") + "S9$queryTypeS8$CAP_FACEC0M3Sb$operationIdB2$IdA1"
            + _s("EB.boolean.opBoolean") + "S9$queryTypeS5$MERGE")))
        st = studio([a, b, c], [a.feature(), ea, b.feature(), extrude("EB", "Boss", "SB", "5 mm", op="ADD"),
                                c.feature(), post])
        src = self.check(st, cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).union(
            cq.Workplane("XY").workplane(offset=10).rect(6, 6).extrude(5)).union(
            cq.Workplane("XY").workplane(offset=10).center(6, 6).circle(2).extrude(15)))
        self.assertIn("const post_depth = 15 mm;  // Post goes up to a face in Onshape", src)

    def test_a_fillet_on_edges_a_cut_split_is_made_before_the_cut(self):
        """A slot cut across the block's corner splits its vertical edge in two. The kernel cannot round the
        pieces, so the edge is rounded before the cut and the cut is made again after it."""
        a, ea = self.block(20, 20, 20)
        s = Sk("SS", "Slot sketch", FRONT).rect("s", 8, 8, 14, 12)
        cut = extrude("ES", "Slot", "SS", "30 mm", op="REMOVE", symmetric=True)
        fl = edge_feature("fillet", "FL", "Corner", "3 mm", swept_query("SA", "b2.start", "EA"))
        st = studio([a, s], [a.feature(), ea, s.feature(), cut, fl])
        part = cq.Workplane("XY").box(20, 20, 20, centered=(True, True, False))
        part = part.edges(cq.selectors.NearestToPointSelector((10, -10, 10))).fillet(3)
        part = part.cut(cq.Workplane("XY").box(6, 30, 4, centered=False).translate((8, -15, 8)))
        src = self.check(st, part)
        self.assertIn('const corner_before_cut = cad.fillet(block, edges: cad.edges_at(points: [[10 mm, -10 mm, ', src)
        self.assertIn("const corner = cad.cut(corner_before_cut, slot_cut);", src)

    # --- surfaces and thicken
    @staticmethod
    def surface(fid, name, sk, curves, depth):
        """A surface extruded from sketch curves, a blind distance, as the recorded thick1 writes one."""
        return feature("extrude", fid, name, enum("bodyType", "SURFACE"), enum("operationType", "NEW"),
                       queries("surfaceEntities", *[axis_query(sk, c) for c in curves]), enum("endBound", "BLIND"),
                       boolean("oppositeDirection", False), qty("depth", depth))

    @staticmethod
    def thicken(fid, name, of_fid, t1, op="NEW", t2="0 mm", opposite=False):
        return feature("thicken", fid, name, enum("operationType", op), queries("entities", body_query(of_fid)),
                       boolean("midplane", False), qty("thickness1", t1), boolean("oppositeDirection", opposite),
                       qty("thickness2", t2))

    def test_a_thickened_surface_is_a_wall_along_its_path(self):
        """Two lines extruded as a surface, then thickened 2 mm: a wall along the path the lines make. Which
        side the wall grows on is Onshape's normal, which the check finds."""
        a = Sk("SA", "Path", TOP).line("l1", (0, 0), (20, 0)).line("l2", (20, 0), (20, 15))
        st = studio([a], [a.feature(), self.surface("ES", "Surface", "SA", ["l1", "l2"], "10 mm"),
                          self.thicken("TH", "Thicken 1", "ES", "2 mm")])
        box = lambda x0, y0, x1, y1: cq.Workplane("XY").box(x1 - x0, y1 - y0, 10, centered=False).translate(  # noqa: E731
            (x0, y0, 0))
        src = self.check(st, box(0, 0, 20, 2).union(box(18, 0, 20, 15)), "inner")
        self.assertIn("// Surface: a surface, made a solid by the thicken that takes it", src)
        self.assertRegex(src, r"cad\.extrude\(surface_path, height: surface_depth, (left|right): thicken_1_thickness\)")
        self.check(st, box(0, -2, 22, 0).union(box(20, -2, 22, 15)), "out")

    def test_a_thickened_surface_cut_from_a_block_splits_it(self):
        """A wall cut through a block leaves two pieces of one part; each is checked against its own solid of
        Onshape's STEP."""
        a, ea = self.block()
        b = Sk("SB", "Cut line", TOP).line("l", (0, -12), (0, 12))
        st = studio([a, b], [a.feature(), ea, b.feature(), self.surface("ES", "Surface", "SB", ["l"], "10 mm"),
                             self.thicken("TH", "Slot", "ES", "1 mm", op="REMOVE", t2="1 mm")])
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).cut(
            cq.Workplane("XY").box(2, 30, 10, centered=(True, True, False)))
        src = self.check(st, cq.Workplane().newObject(part.val().Solids()))
        self.assertIn("cad.extrude(surface_path, height: surface_depth, left: ", src)
        self.assertIn("const slot = cad.cut(block, slot_cut);", src)

    # --- shell
    def test_a_shell_open_at_the_top(self):
        a, ea = self.block()
        sh = feature("shell", "SH", "Shell 1", queries("entities", cap_face_query(
            "SA", ["b1", "b2", "b3.MirrorCS", "b4.MirrorCS"], "EA")), qty("thickness", "2 mm"))
        st = studio([a], [a.feature(), ea, sh])
        part = cq.Workplane("XY").box(20, 20, 10, centered=(True, True, False)).faces(">Z").shell(-2)
        src = self.check(st, cq.Workplane().newObject(part.val().Solids()))
        self.assertIn('const shell_1 = cad.shell(block, thickness: shell_1_thickness, open: "+z");', src)

    # --- patterns and mirrors
    def drilled(self):
        """A 40 x 20 x 10 block with a 4 mm hole cut down through it at x = -15."""
        a, ea = self.block(40, 20, 10)
        h = Sk("SH", "Hole sketch", at_z(10)).circle("h", (-15, 0), 2)
        return [a, h], [a.feature(), ea, h.feature(), extrude("EH", "Hole", "SH", "10 mm", op="REMOVE",
                                                              opposite=True)]

    def test_a_linear_pattern_of_a_cut(self):
        sks, feats = self.drilled()
        pat = feature("linearPattern", "LP", "Linear pattern 1", enum("patternType", "FEATURE"),
                      features_list("EH"), queries("directionOne", plane_query("Right")), qty("distance", "10 mm"),
                      qty("instanceCount", "4"), boolean("oppositeDirection", False))
        part = cq.Workplane("XY").box(40, 20, 10, centered=(True, True, False))
        part = part.faces(">Z").workplane().pushPoints([(x, 0) for x in (-15, -5, 5, 15)]).hole(4)
        src = self.check(studio(sks, feats + [pat]), part)
        self.assertIn("cad.linear(hole_cut, count: 4, step: [linear_pattern_1_distance, 0 mm, 0 mm])", src)
        self.assertIn("const linear_pattern_1 = cad.cut(hole, linear_pattern_1_cut);", src)

    def test_a_grid_pattern(self):
        sks, feats = self.drilled()
        pat = feature("linearPattern", "LP", "Grid", enum("patternType", "FEATURE"), features_list("EH"),
                      queries("directionOne", plane_query("Right")), qty("distance", "10 mm"),
                      qty("instanceCount", "3"), boolean("hasSecondDir", True),
                      queries("directionTwo", plane_query("Front")), qty("distanceTwo", "6 mm"),
                      qty("instanceCountTwo", "2"), boolean("oppositeDirectionTwo", True))
        part = cq.Workplane("XY").box(40, 20, 10, centered=(True, True, False))
        part = part.faces(">Z").workplane().pushPoints([(x, y) for x in (-15, -5, 5) for y in (0, 6)]).hole(4)
        self.check(studio(sks, feats + [pat]), part)

    def test_a_circular_pattern_about_a_sketch_line(self):
        a = Sk("SA", "Disc", TOP).circle("d", (0, 0), 20).line("ax", (0, 0), (0, 0), construction=True)
        b = Sk("SB", "Side view", FRONT).line("axis", (0, 0), (0, 10), construction=True)
        h = Sk("SH", "Hole sketch", at_z(5)).circle("h", (12, 0), 2)
        pat = feature("circularPattern", "CP", "Circular pattern 1", enum("patternType", "FEATURE"),
                      features_list("EH"), queries("axis", axis_query("SB", "axis")), qty("angle", "360 deg"),
                      qty("instanceCount", "6"), boolean("equalSpace", True))
        st = studio([a, b, h], [a.feature(), extrude("EA", "Disc", "SA", "5 mm"), b.feature(), h.feature(),
                                extrude("EH", "Hole", "SH", "5 mm", op="REMOVE", opposite=True), pat])
        part = cq.Workplane("XY").circle(20).extrude(5).faces(">Z").workplane().polarArray(12, 0, 360, 6).hole(4)
        src = self.check(st, part)
        self.assertIn('const circular_pattern_1_cut = cad.circular(hole_cut, count: 6, axis: "z");', src)
        self.assertNotIn("circular_pattern_1_angle", src)

    def test_a_circular_pattern_over_part_of_a_turn_about_an_edge(self):
        a, ea = self.block(40, 40, 5)
        h = Sk("SH", "Hole sketch", at_z(5)).circle("h", (15, 5), 1.5)
        pat = feature("circularPattern", "CP", "Fan", enum("patternType", "FEATURE"), features_list("EH"),
                      queries("axis", cap_query("SA", "b2", "EA")), qty("angle", "30 deg"),
                      qty("instanceCount", "3"), boolean("equalSpace", False))
        st = studio([a, h], [a.feature(), ea, h.feature(),
                             extrude("EH", "Hole", "SH", "5 mm", op="REMOVE", opposite=True), pat])
        # the axis is the block's top edge at x = 20 (along Y), so the copies swing down into the block's side
        tool = cq.Workplane("XY").center(15, 5).circle(1.5).extrude(5)
        part = cq.Workplane("XY").box(40, 40, 5, centered=(True, True, False)).cut(tool)
        for k in (1, 2):
            for sg in (1,):
                part = part.cut(tool.rotate((20, 0, 5), (20, 1, 5), sg * 30 * k))
        src = self.check(st, part)
        self.assertIn('about: [20 mm, 0 mm, 5 mm]', src)

    def test_a_mirror_of_a_boss_about_the_right_plane(self):
        a, ea = self.block(40, 20, 10)
        bs = Sk("SO", "Boss sketch", at_z(10)).circle("o", (12, 0), 4)
        mir = feature("mirror", "MI", "Mirror 1", enum("patternType", "FEATURE"), features_list("EO"),
                      queries("mirrorPlane", plane_query("Right")))
        st = studio([a, bs], [a.feature(), ea, bs.feature(), extrude("EO", "Boss", "SO", "5 mm", op="ADD"), mir])
        part = cq.Workplane("XY").box(40, 20, 10, centered=(True, True, False))
        for x in (12, -12):
            part = part.union(cq.Workplane("XY").workplane(offset=10).center(x, 0).circle(4).extrude(5))
        src = self.check(st, part)
        self.assertIn('cad.mirror(boss_body, plane: "yz", keep: false)', src)

    def test_a_mirror_of_the_part_about_its_top_face(self):
        a, ea = self.block()
        mir = feature("mirror", "MI", "Mirror 1", enum("patternType", "PART"), enum("operationType", "ADD"),
                      queries("entities", body_query("EA")), queries("mirrorPlane", cap_face_query(
                          "SA", ["b1", "b2", "b3.MirrorCS", "b4.MirrorCS"], "EA")))
        st = studio([a], [a.feature(), ea, mir])
        src = self.check(st, cq.Workplane("XY").box(20, 20, 20, centered=(True, True, False)))
        self.assertIn('cad.translate(cad.mirror(block, plane: "xy", keep: false), z: 20 mm)', src)

    # --- holes
    def test_hole_features(self):
        a, ea = self.block(60, 20, 10)
        pts = Sk("SP", "Hole points", at_z(10))
        for pid, p in (("p1", (-20, 0)), ("p2", (-5, 0)), ("p3", (5, 0)), ("p4", (20, 0))):
            pts._pt(pid, p)
        through = feature("hole", "H1", "Hole 1", enum("style", "SIMPLE"), enum("endStyle", "THROUGH"),
                          qty("holeDiameter", "5 mm"), queries("locations", point_query("SP", "p1")))
        bore = feature("hole", "H2", "Counterbore", enum("style", "C_BORE"), enum("endStyle", "BLIND"),
                       qty("holeDiameter", "3 mm"), qty("holeDepth", "6 mm"), qty("tipAngle", "118 deg"),
                       qty("cBoreDiameter", "6 mm"), qty("cBoreDepth", "2 mm"),
                       queries("locations", point_query("SP", "p2"), point_query("SP", "p3")))
        sink = feature("hole", "H3", "Countersink", enum("style", "C_SINK"), enum("endStyle", "THROUGH"),
                       qty("holeDiameter", "4 mm"), qty("cSinkDiameter", "8 mm"), qty("cSinkAngle", "90 deg"),
                       queries("locations", point_query("SP", "p4")))
        st = studio([a, pts], [a.feature(), ea, pts.feature(), through, bore, sink])
        part = cq.Workplane("XY").box(60, 20, 10, centered=(True, True, False))
        part = part.faces(">Z").workplane().center(-20, 0).hole(5)
        tip = 1.5 / math.tan(math.radians(59))
        for x in (-5, 5):
            tool = cq.Solid.makeCylinder(1.5, 6, cq.Vector(x, 0, 4)).fuse(
                cq.Solid.makeCone(0, 1.5, tip, cq.Vector(x, 0, 4 - tip)))
            tool = tool.fuse(cq.Solid.makeCylinder(3, 2, cq.Vector(x, 0, 8)))
            part = part.cut(cq.Workplane().newObject([tool]))
        part = part.cut(cq.Workplane().newObject([cq.Solid.makeCylinder(2, 10, cq.Vector(20, 0, 0)).fuse(
            cq.Solid.makeCone(2, 4, 2, cq.Vector(20, 0, 8)))]))
        src = self.check(st, part)
        self.assertIn('const hole_1 = cad.hole(block, x: -20 mm, y: 0 mm, diameter: hole_1_diameter, name: "Hole_1");',
                      src)
        self.assertIn("cad.holes(hole_1, at: [[-5 mm, 0 mm], [5 mm, 0 mm]], diameter: counterbore_diameter, "
                      "depth: counterbore_depth, counterbore: counterbore_counterbore, counterbore_depth: "
                      "counterbore_counterbore_depth, name: \"Counterbore\")", src)
        self.assertIn("countersink: countersink_countersink", src)

    def test_hole_features_on_a_tilted_face(self):
        """A block whose top slopes (a side profile on the Front plane, extruded both ways) drilled square into the
        slope from a sketch on its plane: two through holes from one feature, and a blind counterbored one. Each is
        written as cad.hole from its point along the plane's normal."""
        side = Sk("SA", "Side", FRONT)
        corners = [(-20, 0), (20, 0), (20, 10), (-20, 30)]
        for i, eid in enumerate(("bottom", "right", "slope", "left")):
            side.line(eid, corners[i], corners[(i + 1) % 4])
        body = extrude("EA", "Wedge", "SA", "20 mm", symmetric=True)
        r5 = math.sqrt(5)
        x, y, n = (2 / r5, 0, -1 / r5), (0, 1, 0), (1 / r5, 0, 2 / r5)  # down the slope, across it, out of it
        tilt = [x[0], y[0], n[0], 0, x[1], y[1], n[1], 0, x[2], y[2], n[2], 0.02, 0, 0, 0, 1]
        pts = Sk("SP", "Slope points", tilt)
        for pid, p in (("p1", (0, -5)), ("p2", (0, 5)), ("p3", (-10, 0))):
            pts._pt(pid, p)
        through = feature("hole", "H1", "Vent", enum("style", "SIMPLE"), enum("endStyle", "THROUGH"),
                          qty("holeDiameter", "4 mm"), queries("locations", point_query("SP", "p1"),
                                                               point_query("SP", "p2")))
        bore = feature("hole", "H2", "Seat", enum("style", "C_BORE"), enum("endStyle", "BLIND"),
                       qty("holeDiameter", "3 mm"), qty("holeDepth", "6 mm"), qty("tipAngle", "118 deg"),
                       qty("cBoreDiameter", "6 mm"), qty("cBoreDepth", "2 mm"),
                       queries("locations", point_query("SP", "p3")))
        st = studio([side, pts], [side.feature(), body, pts.feature(), through, bore])
        part = cq.Workplane("XZ").polyline(corners).close().extrude(10, both=True)
        world = lambda p: tuple(20 * (i == 2) + p[0] * x[i] + p[1] * y[i] for i in range(3))  # noqa: E731
        tip = 1.5 / math.tan(math.radians(59))
        for p in ((0, -5), (0, 5)):
            loc = cq.Location(cq.Plane(origin=world(p), xDir=x, normal=n))
            part = part.cut(cq.Workplane().newObject([cq.Solid.makeCylinder(2, 60, cq.Vector(0, 0, -59)).moved(loc)]))
        tool = cq.Solid.makeCylinder(1.5, 7, cq.Vector(0, 0, -6)).fuse(cq.Solid.makeCone(0, 1.5, tip, cq.Vector(0, 0, -6 - tip)))
        tool = tool.fuse(cq.Solid.makeCylinder(3, 3, cq.Vector(0, 0, -2)))
        loc = cq.Location(cq.Plane(origin=world((-10, 0)), xDir=x, normal=n))
        part = part.cut(cq.Workplane().newObject([tool.moved(loc)]))
        src = self.check(st, part)
        along = "along: [-0.4472135955, 0, -0.894427191]"
        self.assertIn(f'const vent = cad.hole(wedge, x: 0 mm, y: -5 mm, z: 20 mm, {along}, diameter: vent_diameter, '
                      f'name: "Vent_1");', src)
        self.assertIn(f'const vent_2 = cad.hole(vent, x: 0 mm, y: 5 mm, z: 20 mm, {along}, diameter: vent_diameter, '
                      f'name: "Vent_2");', src)
        self.assertIn('const seat = cad.hole(vent_2, x: -8.944272 mm, y: 0 mm, z: 24.472136 mm, ' + along, src)
        self.assertIn('counterbore_depth: seat_counterbore_depth, name: "Seat");  // Onshape: Seat, drilled square '
                      'into its tilted sketch plane', src)

    # --- B-spline sketch curves (an offset spline: the sketch answer gives no shape, the feature list keeps one)
    POLES = [(40, 0), (55, 10), (50, 25), (25, 45), (0, 30)]
    KNOTS = (0, 0, 0, 0, 0.5, 1, 1, 1, 1)

    def spline_sketch(self, t0, t1, shift=0.0):
        """A plate bounded by two lines and the piece t0..t1 of a cubic B-spline the feature list keeps; its ends in
        the solved sketch are moved by shift (mm), as when the sketch is solved again after the spline was drawn."""
        from daponte.sketch_regions import bspline_at

        bs = (3, self.KNOTS, ())
        a, b = (bspline_at(self.POLES, bs, t) for t in (t0, t1))
        a, b = (a[0] + shift, a[1]), (b[0] + shift, b[1])
        sk = Sk("SA", "Plate", TOP)
        sk.line("bottom", (0, 0), a).line("left", b, (0, 0))
        sk._pt("w.start", a)
        sk._pt("w.end", b)
        sk.entities.append({"sketchEntityId": "w", "sketchEntityType": "skSplineSegment", "isConstruction": False})
        f = sk.feature()
        f["entities"] = [{"btType": "BTMSketchCurveSegment-155", "entityId": "w", "isConstruction": False,
                          "startPointId": "w.start", "endPointId": "w.end", "startParam": t0, "endParam": t1,
                          "geometry": {"btType": "BTCurveGeometrySpline-118", "degree": 3, "dimension": 2,
                                       "isPeriodic": False, "isRational": False, "controlPointCount": len(self.POLES),
                                       "controlPoints": [c / 1000 for p in self.POLES for c in p],
                                       "knots": list(self.KNOTS)}}]
        return sk, f, (a, b)

    def test_a_b_spline_the_feature_list_keeps_is_drawn_trimmed(self):
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.Geom import Geom_BSplineCurve
        from OCP.gp import gp_Pnt
        from OCP.TColgp import TColgp_Array1OfPnt
        from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal

        poles = TColgp_Array1OfPnt(1, len(self.POLES))
        for i, p in enumerate(self.POLES):
            poles.SetValue(i + 1, gp_Pnt(p[0], p[1], 0))
        knots, mults = TColStd_Array1OfReal(1, 3), TColStd_Array1OfInteger(1, 3)
        for i, (k, m) in enumerate(((0, 4), (0.5, 1), (1, 4))):
            knots.SetValue(i + 1, k)
            mults.SetValue(i + 1, m)
        full = Geom_BSplineCurve(poles, knots, mults, 3)
        for t0, t1 in ((0.0, 1.0), (0.2, 0.85)):
            with self.subTest(piece=(t0, t1)):
                sk, f, (a, b) = self.spline_sketch(t0, t1)
                st = studio([sk], [f, extrude("EA", "Slab", "SA", "4 mm")])
                v = lambda p: cq.Vector(p[0], p[1], 0)  # noqa: E731
                edges = [cq.Edge.makeLine(v((0, 0)), v(a)), cq.Edge(BRepBuilderAPI_MakeEdge(full, t0, t1).Edge()),
                         cq.Edge.makeLine(v(b), v((0, 0)))]
                face = cq.Face.makeFromWires(cq.Wire.assembleEdges(edges))
                part = cq.Workplane("XY").newObject([cq.Solid.extrudeLinear(face, cq.Vector(0, 0, 4))])
                src = self.check(st, part, f"s{int(t0 * 10)}")
                self.assertIn("cad.bspline(to: [", src)
                self.assertIn("poles: [[", src)
                if t0 == 0.0:  # evenly spaced knots, the default, are left out
                    self.assertIn("poles: [[55 mm, 10 mm], [50 mm, 25 mm], [25 mm, 45 mm]])", src)
                else:
                    self.assertIn("knots: [", src)
                self.assertNotIn("degree:", src)  # 3 is the default

    def test_a_b_spline_its_sketch_moved_off_stops(self):
        sk, f, _ = self.spline_sketch(0.0, 1.0, shift=2.0)
        r = Translator(studio([sk], [f, extrude("EA", "Slab", "SA", "4 mm")]), "p", build=built).run()
        self.assertIn("Plate was solved again since its spline w was drawn", r.stopped)

    def test_a_hole_below_the_top_stops(self):
        a, ea = self.block()
        pts = Sk("SP", "Hole points", at_z(5))
        pts._pt("p1", (0, 0))
        h = feature("hole", "H1", "Hole 1", qty("holeDiameter", "5 mm"), queries("locations", point_query("SP", "p1")))
        r = Translator(studio([a, pts], [a.feature(), ea, pts.feature(), h]), "p", build=built).run()
        self.assertIn("does not start on the part's outermost face", r.stopped)

    # --- several parts
    def test_a_studio_of_two_parts(self):
        a = Sk("SA", "Left", TOP).rect("l", -30, -5, -10, 5)
        b = Sk("SB", "Right", TOP).rect("r", 10, -5, 30, 5)
        c = Sk("SC", "Pin", TOP).circle("c", (20, 0), 2)
        st = studio([a, b, c], [a.feature(), extrude("EA", "Left block", "SA", "10 mm"), b.feature(),
                                extrude("EB", "Right block", "SB", "6 mm", op="ADD"), c.feature(),
                                extrude("EC", "Pin hole", "SC", "6 mm", op="REMOVE")])
        left = cq.Solid.makeBox(20, 10, 10, cq.Vector(-30, -5, 0))
        right = cq.Solid.makeBox(20, 10, 6, cq.Vector(10, -5, 0)).cut(cq.Solid.makeCylinder(2, 6, cq.Vector(20, 0, 0)))
        part = cq.Workplane().newObject([cq.Compound.makeCompound([left, right])])
        src = self.check(st, part)
        self.assertIn("// Right block: a new part (it meets no part)", src)
        self.assertIn("const pin_hole = cad.cut(right_block, pin_hole_cut);", src)
        self.assertIn("export const p_1 = left_block;", src)
        self.assertIn("export const p_2 = pin_hole;", src)

    def test_a_pattern_of_a_part_makes_new_parts(self):
        a, ea = self.block(10, 10, 5)
        pat = feature("linearPattern", "LP", "Copies", enum("patternType", "PART"), enum("operationType", "NEW"),
                      queries("entities", body_query("EA")), queries("directionOne", plane_query("Right")),
                      qty("distance", "20 mm"), qty("instanceCount", "3"))
        st = studio([a], [a.feature(), ea, pat])
        part = cq.Workplane().newObject([cq.Compound.makeCompound(
            [cq.Solid.makeBox(10, 10, 5, cq.Vector(x - 5, -5, 0)) for x in (0, 20, 40)])])
        src = self.check(st, part)
        self.assertIn("export const p_3 = copies_2;", src)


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
        feats["features"].append({"btType": "BTMFeature-134", "featureType": "wrap", "name": "Wrap 1",
                                  "featureId": "L1", "parameters": []})
        answer, _ = self.serve(feats, FIX / "cnc_table_a.step", load("cnc_table_a_configuration.json"))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "bar.dp"
            rc, said = self.run_import(answer, out)
            self.assertEqual(rc, 0, said)
            text = out.read_text(encoding="utf-8")
        self.assertIn("stopped at Wrap 1 (a wrap isn't translated yet); converted from the shape instead: converted",
                      said)
        self.assertIn("cad.extrude(cad.outline(", text)  # the geometric converter's code


if __name__ == "__main__":
    unittest.main()
