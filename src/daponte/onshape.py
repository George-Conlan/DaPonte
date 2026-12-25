"""Onshape, through its REST API: `daponte import https://cad.onshape.com/documents/...` (roadmap item 191g).

Onshape exports the Part Studio as STEP and lists its feature tree, and each fillet and chamfer the import writes
takes the name it has in Onshape, as for a SolidWorks part. Nothing is installed: it is plain HTTPS to Onshape with
your API keys, read from ONSHAPE_ACCESS_KEY and ONSHAPE_SECRET_KEY. Make a pair in Onshape under My account > Developer >
API keys. The keys are sent to Onshape only, and never printed.

The import first writes the part from Onshape's own feature list (onshape_features.py, item 191i), and reads it
from the STEP's shape only when that stops or does not rebuild the part. It costs four or five requests and the
export's polls, each counted against the account's API limit.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .solidworks import Tree, named_from_tree as _named

API = "https://cad.onshape.com/api/v10"

# The Onshape feature types (featureType) that are fillets and chamfers on a part's edges
FILLET_TYPES = ("fillet",)
CHAMFER_TYPES = ("chamfer",)
# The parameter that holds a feature's size, in the order looked for
_SIZE_PARAMS = {"fillet": ("radius",), "chamfer": ("width", "width1", "distance", "width2")}

# Length units in Onshape expressions, in mm
_UNITS = {"mm": 1.0, "millimeter": 1.0, "millimeters": 1.0, "cm": 10.0, "centimeter": 10.0, "centimeters": 10.0,
          "m": 1000.0, "meter": 1000.0, "meters": 1000.0, "in": 25.4, "inch": 25.4, "inches": 25.4,
          "ft": 304.8, "foot": 304.8, "feet": 304.8, "yd": 914.4, "yard": 914.4, "yards": 914.4,
          "um": 0.001, "micron": 0.001, "microns": 0.001}


class OnshapeError(Exception):
    """Onshape could not do what was asked: no keys, a bad URL, or an error from the API."""


def is_url(s: str) -> bool:
    return bool(re.match(r"https?://[^/]*onshape\.com/documents/", s or ""))


def parse_url(url: str) -> tuple:
    """(document id, "w" or "v" or "m", its id, element id) from a Part Studio URL."""
    m = re.match(r"https?://([^/]+)/documents/([0-9a-fA-F]+)/([wvm])/([0-9a-fA-F]+)/e/([0-9a-fA-F]+)", url or "")
    if not m:
        raise OnshapeError(f"{url} is not an Onshape Part Studio URL (it should look like "
                           "https://cad.onshape.com/documents/DOC/w/WORKSPACE/e/ELEMENT)")
    return m.group(2), m.group(3), m.group(4), m.group(5)


def _base(url: str) -> str:
    m = re.match(r"(https?://[^/]+)/", url or "")
    return (m.group(1) + "/api/v10") if m else API


def mm(expression: str):
    """A length expression as Onshape writes it ("4 mm", "0.25 in", "1m") in mm, or None when it is not a plain
    number and unit (a variable or a formula)."""
    m = re.fullmatch(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z]*)\s*", expression or "")
    if not m:
        return None
    unit = m.group(2).lower() or "mm"
    return float(m.group(1)) * _UNITS[unit] if unit in _UNITS else None


def _msg(obj: dict) -> dict:
    """Onshape's older JSON wraps each object's fields in "message"; the newer puts them beside "btType"."""
    return obj.get("message", obj) if isinstance(obj, dict) else {}


def tree_of(features_json: dict, step: Path) -> Tree:
    """The Tree of a Part Studio's GET .../features answer: each feature's name, featureType and size in mm."""
    feats = []
    for f in features_json.get("features", []):
        f = _msg(f)
        kind = str(f.get("featureType", ""))
        params = {}
        for p in f.get("parameters", []):
            p = _msg(p)
            if "parameterId" in p:
                params[p["parameterId"]] = p
        sizes = []
        for pid in _SIZE_PARAMS.get(kind, ()):
            if pid in params:
                v = mm(str(params[pid].get("expression", "")))
                if v is not None:
                    sizes.append(v)
        feats.append((str(f.get("name", "")), kind, sizes))
    return Tree(step, feats)


def named_from_tree(text: str, tree: Tree) -> tuple:
    """As solidworks.named_from_tree, with Onshape's fillet and chamfer types. A feature name must be a plain name
    in Da Ponte, so "Fillet 1" is written Fillet_1."""
    from .onshape_features import feature_name

    plain = Tree(tree.step, [(feature_name(n), k, s) for n, k, s in tree.features])
    return _named(text, plain, FILLET_TYPES, CHAMFER_TYPES)


class Client:
    """The few Onshape REST calls the import needs, with HTTP Basic auth from the API keys."""

    def __init__(self, base: str = API, access: str | None = None, secret: str | None = None):
        access = access if access is not None else os.environ.get("ONSHAPE_ACCESS_KEY", "")
        secret = secret if secret is not None else os.environ.get("ONSHAPE_SECRET_KEY", "")
        if not access or not secret:
            raise OnshapeError("Onshape needs API keys: make a pair in Onshape under My account > Developer > API keys, then set "
                               "ONSHAPE_ACCESS_KEY and ONSHAPE_SECRET_KEY")
        self.base = base.rstrip("/")
        self._auth = "Basic " + base64.b64encode(f"{access}:{secret}".encode()).decode()

    def _call(self, method: str, path: str, body=None, accept: str = "application/json") -> bytes:
        url = path if path.startswith("http") else self.base + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", self._auth)
        req.add_header("Accept", accept)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as err:
            why = {401: "the API keys were refused (check ONSHAPE_ACCESS_KEY and ONSHAPE_SECRET_KEY)",
                   403: "these API keys may not open this document",
                   404: "Onshape has no such document or element"}.get(err.code, f"HTTP {err.code}")
            raise OnshapeError(f"Onshape: {why}") from None
        except urllib.error.URLError as err:
            raise OnshapeError(f"could not reach Onshape: {err.reason}") from None

    def json(self, method: str, path: str, body=None) -> dict:
        return json.loads(self._call(method, path, body).decode("utf-8"))

    def features(self, did, wvm, wvmid, eid) -> dict:
        return self.json("GET", f"/partstudios/d/{did}/{wvm}/{wvmid}/e/{eid}/features")

    def sketches(self, did, wvm, wvmid, eid) -> dict:
        """Each sketch's solved curves, in its own plane, and the plane (roadmap item 191i)."""
        return self.json("GET", f"/partstudios/d/{did}/{wvm}/{wvmid}/e/{eid}/sketches?includeGeometry=true")

    def configuration(self, did, wvm, wvmid, eid) -> dict:
        """The Part Studio's configuration inputs and their defaults."""
        return self.json("GET", f"/elements/d/{did}/{wvm}/{wvmid}/e/{eid}/configuration")

    def step(self, did, wvm, wvmid, eid, target: Path, wait: float = 300.0, every: float = 2.0) -> Path:
        """Have Onshape translate the Part Studio to STEP, wait for it, and save it at `target`."""
        t = self.json("POST", f"/partstudios/d/{did}/{wvm}/{wvmid}/e/{eid}/translations",
                      {"formatName": "STEP", "storeInDocument": False, "includeExportIds": False})
        end = time.monotonic() + wait
        while t.get("requestState") not in ("DONE", "FAILED"):
            if time.monotonic() > end:
                raise OnshapeError(f"Onshape's STEP export did not finish in {wait:.0f} s")
            time.sleep(every)
            every = min(every * 1.5, 10.0)  # each request counts against the account's yearly API limit
            t = self.json("GET", f"/translations/{t['id']}")
        if t.get("requestState") != "DONE" or not t.get("resultExternalDataIds"):
            raise OnshapeError(f"Onshape could not export the Part Studio as STEP: {t.get('failureReason', '')}")
        data = self._call("GET", f"/documents/d/{did}/externaldata/{t['resultExternalDataIds'][0]}",
                          accept="application/octet-stream")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target


def feature_tree(url: str, step_path: Path, client: Client | None = None) -> Tree:
    """The Part Studio at `url`: its STEP saved at `step_path` (Onshape writes it) and its feature tree."""
    did, wvm, wvmid, eid = parse_url(url)
    client = client or Client(_base(url))
    tree = tree_of(client.features(did, wvm, wvmid, eid), Path(step_path))
    client.step(did, wvm, wvmid, eid, Path(step_path))
    return tree


def needs_configuration(features_json: dict) -> bool:
    """Whether an expression uses a #variable that no variable feature in the list sets: a configuration input."""
    own = set()
    used = set()
    for f in features_json.get("features", []):
        f = _msg(f)
        for p in f.get("parameters", []):
            p = _msg(p)
            if f.get("featureType") == "assignVariable" and p.get("parameterId") == "name":
                own.add(str(p.get("value", "")))
            used |= set(re.findall(r"#([A-Za-z_]\w*)", str(p.get("expression", ""))))
        for c in f.get("constraints", []):
            for p in _msg(c).get("parameters", []):
                used |= set(re.findall(r"#([A-Za-z_]\w*)", str(_msg(p).get("expression", ""))))
    return bool(used - own)


def studio(url: str, step_path: Path, client: Client | None = None):
    """The Part Studio at `url` for `daponte import`: its feature tree, and what the feature translator reads (its
    features, solved sketches and, when the features use one, its configuration), with its STEP saved at
    `step_path`. Three or four requests, then the STEP export's, and for each derived part one or two more."""
    from .onshape_features import Studio

    did, wvm, wvmid, eid = parse_url(url)
    client = client or Client(_base(url))
    feats = client.features(did, wvm, wvmid, eid)
    tree = tree_of(feats, Path(step_path))
    sketches = client.sketches(did, wvm, wvmid, eid)
    config = client.configuration(did, wvm, wvmid, eid) if needs_configuration(feats) else None
    client.step(did, wvm, wvmid, eid, Path(step_path))
    derived, derived_sketches = {}, {}
    for fid, name, ref in derived_refs(feats, (did, wvm, wvmid)):  # each derived part's studio, exported next to it
        target = Path(step_path).with_name(f"{Path(step_path).stem}_{_slug(name)}.step")
        try:
            if not client.json("GET", "/parts/d/{}/{}/{}/e/{}".format(*ref)):
                derived[fid] = None  # a studio of sketches only (a master sketch): it adds no solid, but a
                derived_sketches[fid] = client.sketches(*ref)  # feature may be bounded by one of its points
                continue
            client.step(*ref, target)
        except OnshapeError:
            continue  # the translator stops there and says so; the part is still read from the STEP
        try:  # the code sits two folders above the STEPs (.daponte/import): it names them from there
            shown = target.relative_to(Path(step_path).parent.parent.parent).as_posix()
        except ValueError:
            shown = target.as_posix()
        derived[fid] = (shown, target)
    return tree, Studio(feats, sketches, config, derived, derived_sketches)


def derived_refs(features_json: dict, here: tuple | None = None) -> list:
    """(feature id, name, (document, w/v/m, its id, element)) of each derived part the features take from another
    Part Studio. Onshape writes the reference as d<document>::v<version>::e<element>::m<microversion>, or as
    e<element>::m<microversion> for a Part Studio of the same document (`here`: its document, w/v/m and id)."""
    out = []
    for f in features_json.get("features", []):
        if f.get("featureType") != "importDerived" or f.get("suppressed"):
            continue
        for p in f.get("parameters", []):
            if p.get("parameterId") != "partStudio":
                continue
            ns = p.get("namespace") or ""
            m = re.fullmatch(r"d([0-9a-f]{24})::v([0-9a-f]{24})::e([0-9a-f]{24})(?:::m[0-9a-f]{24})?", ns)
            if m:
                out.append((f.get("featureId"), f.get("name", "derived"), (m.group(1), "v", m.group(2), m.group(3))))
                continue
            m = re.fullmatch(r"e([0-9a-f]{24})(?:::m[0-9a-f]{24})?", ns)
            if m and here:
                out.append((f.get("featureId"), f.get("name", "derived"), (*here, m.group(1))))
    return out


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "derived"


__all__ = ["CHAMFER_TYPES", "Client", "FILLET_TYPES", "OnshapeError", "derived_refs", "feature_tree", "is_url", "mm",
           "named_from_tree", "needs_configuration", "parse_url", "studio", "tree_of"]
