"""`daponte lsp`: a Language Server Protocol server over stdio (spec 17.3).

Capabilities:
- diagnostics on open, change and save (checking, then evaluating so numeric errors show too);
- hover: a name's type with units, tolerance, provenance and doc; an annotation's catalog status
  (supported, needs a backend, or planned for a milestone);
- go to definition, across files and packages;
- completion: members after `module.` / `std namespace.` / `record value.` / `Enum.`, otherwise the
  names in scope, keywords and builtins.

The last analysis that checked is kept per document, so hover and completion keep working while
the text is being edited into something that does not parse yet.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from .lexer import KEYWORDS

SEVERITY = {"ERROR": 1, "WARNING": 2, "NOTE": 3}
KIND = {"module": 9, "fn": 3, "const": 21, "record": 22, "enum": 13, "frame": 21, "clock": 21, "import": 9,
        "variant": 20, "field": 5, "keyword": 14, "builtin": 3}


def uri_to_path(uri: str) -> Path:
    p = urlparse(uri)
    return Path(url2pathname(unquote(p.path))) if p.scheme == "file" else Path(uri)


def path_to_uri(path: str) -> str:
    return Path(path).resolve().as_uri()


@dataclass
class Doc:
    uri: str
    text: str
    result: object = None  # last CheckResult that produced a checker


class Server:
    def __init__(self) -> None:
        self.docs: dict[str, Doc] = {}
        self.out: list[dict] = []  # messages to send (tests read this directly)
        self.shutdown = False
        self.watch = False  # serve() sets it: exit when the editor that started us is gone

    # ------------------------------------------------------------ protocol plumbing

    def handle(self, msg: dict) -> list[dict]:
        self.out = []
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        try:
            result = self.dispatch(method, params)
        except Exception as err:  # noqa: BLE001 - one bad request must not kill the server
            if mid is not None:
                self.out.append({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(err)}})
            return self.out
        if mid is not None and method is not None:
            self.out.append({"jsonrpc": "2.0", "id": mid, "result": result})
        return self.out

    def dispatch(self, method, params):
        if method == "initialize":
            if self.watch and isinstance(params, dict) and params.get("processId"):
                watch_parent(int(params["processId"]))
            return {"capabilities": {"textDocumentSync": 1, "hoverProvider": True, "definitionProvider": True,
                                     "completionProvider": {"triggerCharacters": ["."]},
                                     "referencesProvider": True, "codeLensProvider": {"resolveProvider": False}},
                    "serverInfo": {"name": "daponte"}}
        if method == "shutdown":
            self.shutdown = True
            return None
        if method in ("textDocument/didOpen", "textDocument/didChange", "textDocument/didSave"):
            td = params["textDocument"]
            doc = self.docs.setdefault(td["uri"], Doc(td["uri"], ""))
            if "text" in td:
                doc.text = td["text"]
            for change in params.get("contentChanges", []):
                doc.text = change["text"]  # full sync
            if params.get("text") is not None:
                doc.text = params["text"]
            self.analyse(doc)
            return None
        if method == "textDocument/didClose":
            self.docs.pop(params["textDocument"]["uri"], None)
            return None
        if method == "textDocument/hover":
            return self.hover(params)
        if method == "textDocument/definition":
            return self.definition(params)
        if method == "textDocument/completion":
            return self.completion(params)
        if method == "textDocument/references":
            return self.references(params)
        if method == "textDocument/codeLens":
            return self.code_lens(params)
        if method == "daponte/impact":
            return self.impact(params)
        return None

    # ------------------------------------------------------------ analysis

    def analyse(self, doc: Doc) -> None:
        from .driver import check_text, evaluate

        path = uri_to_path(doc.uri)
        try:
            result = check_text(doc.text, str(path), path if path.parent.exists() else None)
            if result.ok:
                evaluate(result)
        except Exception as err:  # noqa: BLE001
            self.publish(doc.uri, [{"range": _rng(0, 0, 0, 1), "severity": 1, "source": "daponte",
                                    "message": f"internal error while checking: {err}"}])
            return
        if result.checker is not None:
            doc.result = result
        diags = []
        here = str(path.resolve()) if path.parent.exists() else None
        for d in result.diags:
            dfile = d.span.source.name if d.span is not None else None
            same = d.span is None or here is None or _same_file(dfile, here)
            msg = d.message + (f"\nhelp: {d.help}" if d.help else "") + "".join(f"\nnote: {n}" for n in d.notes)
            if same and d.span is not None:
                rng = _span_range(d.span)
            else:
                rng = _rng(0, 0, 0, 1)
                if d.span is not None:
                    msg = f"in imported {Path(dfile).name}:{d.span.source.line_col(d.span.start)[0]}: {msg}"
            diags.append({"range": rng, "severity": SEVERITY.get(d.severity.name, 1), "code": d.code,
                          "source": "daponte", "message": msg})
        self.publish(doc.uri, diags)

    def publish(self, uri: str, diags: list) -> None:
        self.out.append({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                         "params": {"uri": uri, "diagnostics": diags}})

    # ------------------------------------------------------------ features

    def _at(self, params):
        doc = self.docs.get(params["textDocument"]["uri"])
        if doc is None or doc.result is None:
            return None, None, None
        pos = params["position"]
        src = doc.result.source
        offset = _offset(src.text, pos["line"], pos["character"])
        return doc, src, offset

    def hover(self, params):
        doc, src, offset = self._at(params)
        if doc is None:
            return None
        text = src.text
        ann = _annotation_at(text, offset)
        if ann:
            return _md(_annotation_info(ann))
        node = _node_at(doc.result.module, offset)
        if node is None:
            return None
        ck = doc.result.checker
        sym = ck.resolved.get(id(node))
        lines = []
        if sym is not None:
            lines += _symbol_info(ck, sym)
        else:
            t = ck.node_types.get(id(node))
            if t is None:
                return None
            from .docs import describe_type
            lines.append(f"```dp\n{getattr(node, 'ident', getattr(node, 'attr', ''))}: {describe_type(t)}\n```")
        return {"contents": {"kind": "markdown", "value": "\n\n".join(lines)}, "range": _span_range(node.span)}

    def definition(self, params):
        doc, src, offset = self._at(params)
        if doc is None:
            return None
        node = _node_at(doc.result.module, offset)
        if node is None:
            return None
        sym = doc.result.checker.resolved.get(id(node))
        if sym is None or not hasattr(sym.node, "name_span"):
            return None
        span = sym.node.name_span
        name = span.source.name
        if not Path(name).exists():
            return None
        return {"uri": path_to_uri(name), "range": _span_range(span)}

    def _symbol_at(self, params):
        doc, src, offset = self._at(params)
        if doc is None:
            return None, None
        ck = doc.result.checker
        node = _node_at(doc.result.module, offset)
        sym = ck.resolved.get(id(node)) if node is not None else None
        if sym is None:  # on a declaration's own name
            for s in ck.symbols:
                span = getattr(s.node, "name_span", None)
                if (span is not None and s.kind in ("const", "fn") and _same_file(span.source.name, str(Path(src.name).resolve()))
                        and span.start <= offset <= span.end):
                    sym = s
                    break
        return doc, sym

    def references(self, params):
        """Everything that depends on the symbol (spec 17.3: references to affected features)."""
        from .impact import dependents

        doc, sym = self._symbol_at(params)
        if sym is None or sym.kind not in ("const", "fn"):
            return []
        syms = dependents(doc.result.checker, sym)
        if params.get("context", {}).get("includeDeclaration"):
            syms = [sym] + syms
        return [loc for loc in (_location(s) for s in syms) if loc is not None]

    def code_lens(self, params):
        """Above each constant and function in this file: how many parts, robots and jobs depend on it."""
        from .impact import artifacts_affected, dependents

        doc = self.docs.get(params["textDocument"]["uri"])
        if doc is None or doc.result is None:
            return []
        ck = doc.result.checker
        here = str(uri_to_path(doc.uri).resolve())
        lenses = []
        for s in ck.symbols:
            span = getattr(s.node, "name_span", None)
            if s.kind not in ("const", "fn") or span is None or not _same_file(span.source.name, here):
                continue
            deps = dependents(ck, s)
            if not deps:
                continue
            arts = artifacts_affected(ck, s)
            arts = {k: [n for n in v if n != s.qualified] for k, v in arts.items()}
            words = [f"{len(v)} {k if len(v) != 1 else k[:-1]}" for k, v in arts.items() if v]
            title = f"affects {', '.join(words)} · " if words else ""
            title += f"{len(deps)} dependent{'s' if len(deps) != 1 else ''}"
            lenses.append({"range": _span_range(span),
                           "command": {"title": title, "command": "daponte.showImpact",
                                       "arguments": [doc.uri, s.qualified]}})
        return lenses

    def impact(self, params):
        """`daponte/impact` {textDocument, name or position, to?}: the JSON impact report."""
        from .impact import impact, to_json

        doc = self.docs.get(params["textDocument"]["uri"])
        if doc is None or doc.result is None or not doc.result.ok:
            raise ValueError("fix the errors in this file before asking for impact")
        name = params.get("name")
        if name is None:
            _, sym = self._symbol_at(params)
            if sym is None:
                raise ValueError("put the cursor on a constant or function")
            name = sym.qualified
        report = impact(doc.result, name, params.get("to"))
        if params.get("to") is not None and report.after is None:
            raise ValueError("the proposed value does not check or evaluate")
        return to_json(report, doc.result.checker)

    def completion(self, params):
        doc = self.docs.get(params["textDocument"]["uri"])
        if doc is None:
            return []
        pos = params["position"]
        offset = _offset(doc.text, pos["line"], pos["character"])
        before = doc.text[:offset]
        items: list[dict] = []
        if doc.result is None:
            return [_item(k, "keyword") for k in sorted(KEYWORDS)]
        ck = doc.result.checker
        import re
        m = re.search(r"([A-Za-z_][A-Za-z0-9_.]*)\.([A-Za-z_0-9]*)$", before)
        if m:
            return self._members(ck, doc, m.group(1), offset)
        scope = _scope_at(ck, doc.result.module, offset) or ck.root
        seen = set()
        s = scope
        while s is not None:
            for name, sym in s.members.items():
                if name not in seen:
                    seen.add(name)
                    items.append(_item(name, sym.kind, _detail(sym)))
            s = s.parent
        from .checker import BUILTINS
        items += [_item(b, "builtin") for b in sorted(BUILTINS)]
        items += [_item(k, "keyword") for k in sorted(KEYWORDS)]
        return items

    def _members(self, ck, doc, path: str, offset: int) -> list[dict]:
        from .checker import STD_MODULES
        scope = _scope_at(ck, doc.result.module, offset) or ck.root
        parts = path.split(".")
        sym = ck._lookup(parts[0], scope)
        if sym is None:
            return []
        for part in parts[1:]:
            target = ck._import_scope(sym) if sym.kind == "import" else sym.module_scope
            if target is None:
                return []
            sym = target.members.get(part)
            if sym is None:
                return []
        if sym.kind == "import" and sym.std:
            sigs = STD_MODULES[sym.std][1]
            return [_item(fn, "fn", f"{sym.std}.{fn}(" + ", ".join(p for p, _, _ in sig) + ")")
                    for fn, sig in sorted(sigs.items())]
        if sym.kind in ("module", "import"):
            target = ck._import_scope(sym) if sym.kind == "import" else sym.module_scope
            if target is None:
                return []
            within = scope.is_within(target)
            return [_item(n, s.kind, _detail(s)) for n, s in sorted(target.members.items()) if s.exported or within]
        if sym.kind == "enum":
            return [_item(v.name, "variant", f"{sym.name}.{v.name}") for v in sym.node.variants]
        if sym.kind == "const":
            from . import typesys as T
            if isinstance(sym.type, T.RecordType):
                return [_item(n, "field", str(t)) for n, t in sym.type.fields]
            if isinstance(sym.type, T.JointVectorType):
                return [_item(n, "field", "Angle") for n in sym.type.names]
        return []


# ---------------------------------------------------------------- helpers


def _location(sym) -> dict | None:
    span = getattr(sym.node, "name_span", None)
    if span is None or not Path(span.source.name).exists():
        return None
    return {"uri": path_to_uri(span.source.name), "range": _span_range(span)}


def _same_file(a: str | None, b: str) -> bool:
    try:
        return a is not None and Path(a).resolve() == Path(b)
    except OSError:
        return False


def _rng(l0, c0, l1, c1) -> dict:
    return {"start": {"line": l0, "character": c0}, "end": {"line": l1, "character": c1}}


def _span_range(span) -> dict:
    l0, c0 = _place(span.source, span.start)
    l1, c1 = _place(span.source, span.end)
    return _rng(l0, c0, l1, c1)


def _place(src, offset: int) -> tuple[int, int]:
    """A place as an editor counts it: the line from 0, and the column in UTF-16 units (a character past U+FFFF,
    such as an emoji, is two)."""
    line, col = src.line_col(offset)
    return line - 1, _wide(src.text[offset - (col - 1):offset], col - 1)


def _wide(before: str, col: int) -> int:
    return col + sum(1 for ch in before if ord(ch) > 0xFFFF)


def _offset(text: str, line: int, character: int) -> int:
    """The offset of an editor's position: a line from 0 and a column in UTF-16 units."""
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    if line >= len(starts):
        return len(text)
    i, units = starts[line], 0
    while i < len(text) and units < character and text[i] != "\n":
        units += 2 if ord(text[i]) > 0xFFFF else 1
        i += 1
    return i


def _md(text: str) -> dict:
    return {"contents": {"kind": "markdown", "value": text}}


def _item(label: str, kind: str, detail: str = "") -> dict:
    out = {"label": label, "kind": KIND.get(kind, 1)}
    if detail:
        out["detail"] = detail
    return out


def _detail(sym) -> str:
    if sym.kind == "fn":
        from .docs import _signature
        try:
            return _signature(sym)
        except Exception:  # noqa: BLE001
            return "fn"
    if sym.type is not None:
        return str(sym.type)
    return sym.kind


def _symbol_info(ck, sym) -> list[str]:
    from . import provenance
    from . import tolerance as tol  # noqa: F401
    from .docs import _signature, describe_type

    out = []
    try:
        out.append(f"```dp\n{_signature(sym)}\n```")
    except Exception:  # noqa: BLE001
        out.append(f"```dp\n{sym.kind} {sym.name}\n```")
    if getattr(sym.node, "doc", ""):
        out.append(sym.node.doc)
    if sym.kind == "const" and sym.type is not None:
        out.append(f"Type: {describe_type(sym.type)}")
        from . import typesys as T
        if isinstance(sym.type, T.QType) and sym.type.tol:
            out.append("Toleranced: `daponte eval` shows worst case, RSS and interval bands")
        data = provenance.summary(provenance.sources_of(ck, sym))
        out.append(f"Data: {data or 'authored values only'}")
    src = sym.node.span.source
    out.append(f"Declared in {Path(src.name).name}:{src.line_col(sym.node.span.start)[0]} as `{sym.qualified}`")
    return out


def _annotation_at(text: str, offset: int) -> str | None:
    """The annotation name under the cursor, for text like `@mechanics`."""
    start = offset
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
        start -= 1
    end = offset
    while end < len(text) and (text[end].isalnum() or text[end] == "_"):
        end += 1
    if start > 0 and text[start - 1] == "@":
        return text[start:end]
    return None


def _annotation_info(name: str) -> str:
    from . import annotations as ann

    spec = ann.CATALOG.get(name)
    if spec is None:
        return f"`@{name}` is not in the annotation catalog"
    if ann.is_supported(name):
        status = "supported in this build"
    elif name in ann.NEEDS_BACKEND:
        status = f"needs a backend that is not installed: `{ann.NEEDS_BACKEND[name]}`"
    else:
        status = f"planned for {spec.milestone}, not available in this build"
    return f"**@{name}**: {spec.owns}\n\nStatus: {status}\n\nStandard modules: " + ", ".join(
        f"`{n}`" for n in spec.namespaces)


def _node_at(module, offset: int):
    """The innermost Name or Member node whose span contains offset."""
    from .syntax import Member, Name

    best = None

    def visit(node):
        nonlocal best
        if isinstance(node, list):
            for x in node:
                visit(x)
            return
        span = getattr(node, "span", None)
        if span is None or not hasattr(node, "__dataclass_fields__"):
            return
        if not (span.start <= offset <= span.end):
            return
        if isinstance(node, Name) or (isinstance(node, Member) and node.attr_span.start <= offset <= node.attr_span.end):
            if best is None or (span.end - span.start) <= (best.span.end - best.span.start):
                best = node
        for f in node.__dataclass_fields__:
            v = getattr(node, f)
            if isinstance(v, (list,)) or hasattr(v, "__dataclass_fields__"):
                visit(v)

    visit(module)
    return best


def _scope_at(ck, module, offset: int):
    """The innermost module scope whose module text contains offset."""
    best = None
    for scope in ck._all_scopes():
        node = scope.node
        if node is None or node.span.source.text is not module.span.source.text:
            continue
        if node.span.start <= offset <= node.span.end:
            if best is None or node.span.start >= best.node.span.start:
                best = scope
    return best


# ---------------------------------------------------------------- stdio transport


def read_message(stream) -> dict | None:
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.decode("ascii").strip()
        if not line:
            break
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1])
    if length is None:
        return None
    return json.loads(stream.read(length).decode("utf-8"))


def write_message(stream, msg: dict) -> None:
    body = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
    stream.flush()


def alive(pid: int) -> bool:
    """Whether process `pid` is still running."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        handle = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(handle, ctypes.byref(code))
        k.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch_parent(pid: int, every: float = 3.0) -> None:
    """Exit when the editor process `pid` ends (LSP `processId`), so a server whose editor was reloaded
    or killed does not stay behind holding memory."""
    def run():
        while alive(pid):
            time.sleep(every)
        os._exit(0)
    threading.Thread(target=run, daemon=True).start()


def serve(inp=None, out=None) -> int:
    real = inp is None
    inp = inp or sys.stdin.buffer
    out = out or sys.stdout.buffer
    server = Server()
    server.watch = real
    while True:
        msg = read_message(inp)
        if msg is None or msg.get("method") == "exit":
            code = 0 if server.shutdown or msg is None else 1
            if real:
                sys.stdout.flush()
                os._exit(code)  # no thread or library left behind may keep the process alive
            return code
        for reply in server.handle(msg):
            write_message(out, reply)
