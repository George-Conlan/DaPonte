"""`daponte docs` (spec 17.4): API documentation from signatures and /// doc comments.

For every source file of a package (the entry file and the files it imports with `self`), one page
lists its exported declarations: the signature as written, the doc comment, types with their units
and frames, the stage (does a function compile to C++ for a device, or stay on the host, and why),
the provenance of constants, record fields and enum variants with their docs, and the capabilities
(annotations) each module needs. The index names the package, its dependencies and targets, and
the Da Ponte and backend versions the docs were generated against.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from . import typesys as T
from . import units


def describe_type(t) -> str:
    """A type with its units: 'Length (SI m, shown in mm)'."""
    if isinstance(t, T.QType) and not t.integer and not (t.dim == units.DIMLESS and t.kind is None):
        u = units.display_unit(t.dim, t.kind)
        si = units.describe_dim(t.dim) if t.dim != units.DIMLESS else "dimensionless"
        return f"{t} ({si}; shown in {u.text})" if u.text else f"{t} ({si})"
    return str(t)


def _src(node) -> str:
    s = node.span
    return s.source.text[s.start:s.end]


def _signature(sym) -> str:
    node = sym.node
    if sym.kind == "fn":
        tps = getattr(node, "tparams", [])
        generic = f"<{', '.join(p.name + ('' if p.bound == 'any' else ': ' + p.bound) for p in tps)}>" if tps else ""
        params = ", ".join(f"{p.name}: {_src(p.type_expr)}" + (f" = {_src(p.default)}" if p.default else "")
                           for p in node.params)
        return f"fn {sym.name}{generic}({params}) -> {_src(node.ret)}"
    if sym.kind == "const":
        text = " ".join(_src(node).split())
        return text if len(text) <= 160 else text[:157] + "..."
    if sym.kind == "record":
        tps = getattr(node, "tparams", [])
        return f"record {sym.name}" + (f"<{', '.join(p.name for p in tps)}>" if tps else "")
    if sym.kind == "enum":
        def variant(v) -> str:
            if not v.fields:
                return v.name
            return f"{v.name}(" + ", ".join(f"{f.name}: {' '.join(_src(f.type_expr).split())}" for f in v.fields) + ")"

        return f"enum {sym.name} {{ {', '.join(variant(v) for v in node.variants)} }}"
    return f"{sym.kind} {sym.name}"


def _stage(ck, sym) -> str:
    from . import ir

    try:
        prog = ir.lower(ck, [sym])
    except Exception as err:  # noqa: BLE001 - documentation must not fail on a lowering bug
        return f"host only ({err})"
    if sym.qualified in prog.skipped:
        return f"host only: {prog.skipped[sym.qualified][0]}"
    return "compiles to C++ for devices (`daponte compile`)"


def page(result, unit) -> str:
    from . import provenance
    from .driver import is_public

    ck = result.checker
    scope = unit.scope
    lines = [f"# {unit.module.name}", ""]
    if getattr(unit.module, "doc", ""):
        lines += [unit.module.doc, ""]
    try:
        rel = Path(unit.source.name).resolve().relative_to(unit.package.root).as_posix()
    except (ValueError, OSError):
        rel = Path(unit.source.name).name
    lines += [f"Source: `{rel}`", ""]

    def walk(sc, path: list[str]):
        caps = [f"@{a}" for a in sc.annotations]
        members = [s for s in sc.members.values() if s.kind in ("const", "fn", "record", "enum", "frame", "clock")
                   and is_public(s) and "." not in s.name]  # a record's computed members are in its own table
        subs = [s for s in sc.members.values() if s.kind == "module" and s.exported and s.module_scope is not None]
        if members:
            title = ".".join(path) if path else unit.module.name
            lines.append(f"## Module `{title}`")
            lines.append("")
            if caps:
                lines.extend([f"Needs: {', '.join(caps)}", ""])
            node_doc = getattr(sc.node, "doc", "")
            if path and node_doc:
                lines.extend([node_doc, ""])
            for s in sorted(members, key=lambda s: (s.node.span.start)):
                lines.extend(entry(s))
        for sub in subs:
            walk(sub.module_scope, path + [sub.name])

    def entry(s) -> list[str]:
        out = [f"### `{s.name}`", "", "```dp", _signature(s), "```", ""]
        doc = getattr(s.node, "doc", "")
        out += [doc, ""] if doc else ["*(no doc comment)*", ""]
        if s.kind == "const" and s.type is not None:
            out.append(f"- Type: {describe_type(s.type)}")
            data = provenance.summary(provenance.sources_of(ck, s))
            out.append(f"- Data: {data or 'authored values only'}")
            out.append("")
        elif s.kind == "fn":
            if s.params:
                out += ["| Parameter | Type |", "|---|---|"]
                out += [f"| `{n}` | {describe_type(t)} |" for n, t, _ in s.params]
                out.append("")
            out.append(f"- Returns: {describe_type(s.ret)}")
            out.append(f"- Stage: {_stage(ck, s)}")
            out.append("")
        elif s.kind == "record":
            out += ["| Field | Type | Doc |", "|---|---|---|"]
            for (fname, ftype), fnode in zip(s.fields or [], s.node.fields):
                out.append(f"| `{fname}` | {describe_type(ftype)} | {getattr(fnode, 'doc', '') or ''} |")
            for m in getattr(s.node, "members", []):  # computed members, read like fields
                msym = s.scope.members.get(f"{s.name}.{m.name}")
                mt = describe_type(msym.ret) if msym is not None and msym.ret is not None else "?"
                out.append(f"| `{m.name}` | {mt} | computed: {getattr(m, 'doc', '') or ''} |")
            out.append("")
        elif s.kind == "enum":
            out += [f"- `{v.name}`" + (f": {v.doc}" if getattr(v, "doc", "") else "") for v in s.node.variants]
            out.append("")
        return out

    walk(scope, [])
    return "\n".join(lines).rstrip() + "\n"


def index(result, pages: list[tuple[str, str]]) -> str:
    from . import __version__

    pkg = result.program.entry.package
    lines = [f"# {pkg.name} {pkg.version}", "", f"A Da Ponte {pkg.kind} (edition {pkg.edition}).", ""]
    if pkg.deps:
        lines += ["## Dependencies", ""] + [f"- `{a}`: {pkg.dep_sources.get(a, '')}"
                                            + (f" (requires {pkg.dep_reqs[a]})" if a in pkg.dep_reqs else "")
                                            for a in sorted(pkg.deps)] + [""]
    if pkg.targets:
        lines += ["## Targets", "", "| Target | Kind | Export |", "|---|---|---|"]
        lines += [f"| `{n}` | {t['kind']} | `{t['export']}` |" for n, t in sorted(pkg.targets.items())] + [""]
    lines += ["## Modules", ""] + [f"- [{title}]({fname})" for fname, title in pages] + [""]
    lines += ["## Generated with", "", f"- Da Ponte {__version__} (spec revision 0.5)"] + [f"- {b}" for b in _backends()]
    return "\n".join(lines) + "\n"


def _backends() -> list[str]:
    out = []
    for mod, label in (("cadquery", "CadQuery"), ("mujoco", "MuJoCo")):
        try:
            m = __import__(mod)
            out.append(f"{label} {getattr(m, '__version__', '?')}")
        except ImportError:
            out.append(f"{label}: not installed (its domains are documented but not validated here)")
    return out


def generate(results: list) -> dict[str, str]:
    """{file name: Markdown} for checked programs of one package: a page per source file, and an index."""
    pages: dict[str, str] = {}
    listing: list[tuple[str, str]] = []
    seen: set[str] = set()
    for result in results:
        pkg = result.program.entry.package
        for u in result.program.units:
            key = str(Path(u.source.name).resolve())
            if u.package is not pkg or key in seen:
                continue
            seen.add(key)
            fname = Path(u.source.name).stem + ".md"
            if fname in pages:  # same file name in two folders
                fname = "_".join(Path(u.source.name).resolve().relative_to(pkg.root).with_suffix("").parts) + ".md"
            pages[fname] = page(result, u)
            listing.append((fname, u.module.name))
    pages["index.md"] = index(results[0], sorted(listing, key=lambda x: x[1]))
    return pages


def to_html(md: str, title: str) -> str:
    """A small, dependency-free Markdown to HTML conversion for the docs pages."""
    body: list[str] = []
    in_code = in_list = in_table = False
    for line in md.splitlines():
        if line.startswith("```"):
            body.append("</code></pre>" if in_code else "<pre><code>")
            in_code = not in_code
            continue
        if in_code:
            body.append(html.escape(line))
            continue
        if in_list and not line.startswith("- "):
            body.append("</ul>")
            in_list = False
        if in_table and not line.startswith("|"):
            body.append("</table>")
            in_table = False
        if line.startswith("#"):
            n = len(line) - len(line.lstrip("#"))
            body.append(f"<h{n}>{_inline(line[n:].strip())}</h{n}>")
        elif line.startswith("- "):
            if not in_list:
                body.append("<ul>")
                in_list = True
            body.append(f"<li>{_inline(line[2:])}</li>")
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= {"-"}:
                continue
            if not in_table:
                body.append("<table>")
                in_table = True
                body.append("<tr>" + "".join(f"<th>{_inline(c)}</th>" for c in cells) + "</tr>")
            else:
                body.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
        elif line.strip():
            body.append(f"<p>{_inline(line)}</p>")
    for flag, close in ((in_list, "</ul>"), (in_table, "</table>")):
        if flag:
            body.append(close)
    style = ("body{font-family:system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;line-height:1.5}"
             "pre{background:#f4f4f4;padding:.6rem;overflow-x:auto}table{border-collapse:collapse}"
             "td,th{border:1px solid #ccc;padding:.25rem .5rem;text-align:left}")
    return (f"<!doctype html>\n<html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
            f"<style>{style}</style></head><body>\n" + "\n".join(body) + "\n</body></html>\n")


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\.md\)", r'<a href="\2.html">\1</a>', text)
    return re.sub(r"\*\(([^)]*)\)\*", r"<em>(\1)</em>", text)
