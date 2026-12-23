"""C functions called by the evaluator (roadmap item 178j): a constant, `daponte run` and `daponte eval` call the C
functions of an @native module as a native program does.

The evaluator cannot link C into itself, so each @native module is built once into a shared library: a small C++
file that includes the module's header (or writes prototypes from the Da Ponte types, as the native compiler does)
and gives each C function an exported wrapper, compiled with the module's sources and linked with its libraries.
With a C header (".h", beside the source or "<lib.h>"), the wrapper calls through vy_ffi.hpp, which reads the C function's own
types from the header (array inputs, outputs through pointers, handles), as a native program does. Inputs and
results cross the wrapper as bytes: a Scalar as a double, an Int as an int64_t, a Bool as one byte, a Text as UTF-8
and an array as its numbers, each Text or array after its count.

The library is kept in the Da Ponte home under native/ffi/<key>, the key a hash of that file, vy_ffi.hpp, the header
and sources, and the flags, so a change to any of them builds it again.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from . import typesys as T

ADAPTER = Path(__file__).resolve().parent / "runtime" / "vy_ffi.hpp"
_LOADED: dict = {}  # key -> the loaded library


class BuildFailed(Exception):
    """The module's C code could not be built or loaded; the message says why."""


def _c_type(t) -> str:
    if isinstance(t, T.TextType):
        return "const char*"
    if isinstance(t, T.BoolType):
        return "bool"
    return "int64_t" if t == T.INT else "double"


def _fixed(p: str) -> str:
    return p.replace("\\", "/")


def describe(scope) -> dict:
    """What a module's @native annotation names: its header as written, and its files and folders beside it."""
    from .syntax import ArrayLit, TextLit

    folder = Path(scope.node.span.source.name).resolve().parent
    out = {"header": "", "free": "", "sources": [], "libraries": [], "include": [], "library_paths": [],
           "folder": folder}
    for a in scope.node.annotations:
        if a.name != "native":
            continue
        for arg in a.args:
            if arg.name in ("header", "free") and isinstance(arg.value, TextLit):
                out[arg.name] = arg.value.value
            elif arg.name in ("sources", "libraries", "include", "library_paths") and isinstance(arg.value, ArrayLit):
                out[arg.name] += [i.value for i in arg.value.items if isinstance(i, TextLit)]
    for name in ("sources", "include", "library_paths"):
        out[name] = [_fixed(str((folder / x).resolve())) for x in out[name]]
    return out


def _part(t) -> str:
    """How a value of this type crosses: the Reader and Writer function of vy_ffi.hpp."""
    if isinstance(t, T.ArrayType) and isinstance(t.elem, T.ArrayType):
        return "integer_arrays" if t.elem.elem == T.INT else "real_arrays"
    if isinstance(t, T.ArrayType):
        return "integers" if t.elem == T.INT else "reals"
    if isinstance(t, T.TextType):
        return "text"
    if isinstance(t, T.BoolType):
        return "boolean"
    return "integer" if t == T.INT else "real"


def _results(t) -> list:
    """The types of what a C function gives, in order: a record's fields, or the one value."""
    return [ft for _, ft in t.fields] if isinstance(t, T.RecordType) else [t]


def _wrapper(n: dict, fns: list) -> str:
    """The C++ the library is built from: the module's declarations, and an exported wrapper per C function."""
    h = n["header"]
    system = h.startswith("<") and h.endswith(">")
    lines = ["#include <cstdint>", "#include <cstddef>", "#include <string>"]
    c_header = h.rstrip(">").endswith(".h")
    if system:
        lines += (['extern "C" {', "#include " + h, "}"] if c_header else ["#include " + h])
    elif h:
        local = _fixed(str((n["folder"] / h).resolve()))
        lines += (['extern "C" {', f'#include "{local}"', "}"] if h.endswith(".h") else [f'#include "{local}"'])
    else:
        for s in fns:
            lines.append(f'extern "C" {_c_type(s.ret)} {s.name}({", ".join(_c_type(t) for _, t, _ in s.params)});')
    lines.append(f'#include "{_fixed(str(ADAPTER))}"')
    export = "__declspec(dllexport) " if sys.platform == "win32" else '__attribute__((visibility("default"))) '
    lines.append(f'extern "C" {export}void vy_ffi_release(void* p) {{ std::free(p); }}')
    free = f"(vy_ffi::Free)&::{n['free']}" if n["free"] else "nullptr"
    for s in fns:
        body = ["    vy_ffi::Reader vy_in{in};"]
        body += [f"    auto a{i} = vy_in.{_part(t)}();" for i, (_, t, _) in enumerate(s.params)]
        args = [f"a{i}" for i in range(len(s.params))]
        if c_header:
            body.append(f"    auto vy_r = vy_ffi::call(&::{s.name}, {free}{''.join(', ' + a for a in args)});")
        else:  # called with the Da Ponte types, which also picks a C++ overload (<cmath>'s hypot)
            given = [f"a{i}.c_str()" if isinstance(t, T.TextType) else f"a{i}" for i, (_, t, _) in enumerate(s.params)]
            body.append(f"    auto vy_r = vy_ffi::result_value(::{s.name}({', '.join(given)}));")
        results = _results(s.ret)
        body.append(f"    static_assert(std::tuple_size_v<decltype(vy_r)> == {len(results)}, \"C function {s.name} "
                    f"gives a different number of results than its Da Ponte declaration ({len(results)})\");")
        body.append("    vy_ffi::Writer vy_out;")
        body += [f"    vy_out.{_part(t)}(std::get<{i}>(vy_r));" for i, t in enumerate(results)]
        body.append("    return vy_out.done(n);")
        lines.append(f'extern "C" {export}char* vy_ffi_{s.name}(const char* in, size_t* n) {{')
        lines += body + ["}"]
    return "\n".join(lines) + "\n"


def _library(scope, fns: list):
    n = describe(scope)
    cpp = _wrapper(n, fns)
    from . import clibs

    flags = ([f"-I{d}" for d in n["include"]] + [f"-L{d}" for d in n["library_paths"]] + clibs.flags()
             + [f"-l{x}" for x in n["libraries"]])
    h = hashlib.sha256(cpp.encode() + b"\0" + "\0".join(flags).encode() + b"\0" + ADAPTER.read_bytes())
    for f in n["sources"] + ([str(n["folder"] / n["header"])] if n["header"] and not n["header"].startswith("<") else []):
        p = Path(f)
        h.update(b"\0" + p.name.encode() + b"\0" + (p.read_bytes() if p.is_file() else b""))
    key = h.hexdigest()[:16]
    if key in _LOADED:
        return _LOADED[key]
    from .native import home

    folder = home() / "ffi" / key
    lib = folder / ("vy_ffi.dll" if sys.platform == "win32" else "vy_ffi.so")
    if not lib.is_file():
        gxx = shutil.which("g++")
        if gxx is None:
            raise BuildFailed("no C++ compiler (g++) to build its C code with")
        work = folder.parent / f"{key}.building-{os.getpid()}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        (work / "vy_ffi.cpp").write_text(cpp, encoding="utf-8")
        c_files = [f for f in n["sources"] if f.endswith(".c")]
        as_c = [x for f in c_files for x in ("-x", "c", f)] + (["-x", "none"] if c_files else [])
        cmd = ([gxx, "-shared", "-O2", "-std=c++17", "-o", str(work / lib.name), str(work / "vy_ffi.cpp")]
               + [f for f in n["sources"] if not f.endswith(".c")] + as_c + flags
               + (["-static-libgcc", "-static-libstdc++"] if sys.platform == "win32" else ["-fPIC"]))
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            shutil.rmtree(work, ignore_errors=True)
            said = (r.stderr or r.stdout).splitlines()
            asserted = [x.split("static assertion failed: ", 1)[1] for x in said if "static assertion failed: " in x]
            errors = asserted or [x for x in said if "error" in x or "ld: " in x] or said  # the linker's own lines too
            raise BuildFailed("g++ could not build its C code: " + " / ".join(dict.fromkeys(errors[:3])))
        try:
            os.replace(work, folder)
        except OSError:  # built at the same time elsewhere: that one is kept
            shutil.rmtree(work, ignore_errors=True)
    if sys.platform == "win32":  # the libraries' DLLs, and MinGW's own (libwinpthread)
        gxx = shutil.which("g++")
        for d in n["library_paths"] + [str(n["folder"]), str(clibs.lib())] + ([str(Path(gxx).parent)] if gxx else []):
            if os.path.isdir(d):
                os.add_dll_directory(d)
    try:
        loaded = ctypes.CDLL(str(lib))
    except OSError as e:
        raise BuildFailed(f"its library could not be loaded ({e})") from e
    loaded.vy_ffi_release.argtypes = [ctypes.c_void_p]
    _LOADED[key] = loaded
    return loaded


def _put(t, v, out: bytearray) -> None:
    kind = _part(t)
    if kind == "real":
        out += struct.pack("<d", float(v))
    elif kind == "integer":
        out += struct.pack("<q", int(v))
    elif kind == "boolean":
        out += struct.pack("<B", 1 if v else 0)
    elif kind == "text":
        b = v.encode("utf-8")
        out += struct.pack("<q", len(b)) + b
    else:
        out += struct.pack("<q", len(v)) + struct.pack(f"<{len(v)}{'q' if kind == 'integers' else 'd'}",
                                                        *[(int(x) if kind == "integers" else float(x)) for x in v])


def _take(t, b: bytes, at: int):
    kind = _part(t)
    if kind in ("real", "integer"):
        return struct.unpack_from("<d" if kind == "real" else "<q", b, at)[0], at + 8
    if kind == "boolean":
        return b[at] != 0, at + 1
    count = struct.unpack_from("<q", b, at)[0]
    at += 8
    if kind.endswith("_arrays"):
        out = []
        for _ in range(count):
            one, at = _take(t.elem, b, at)
            out.append(one)
        return out, at
    if kind == "text":
        return b[at:at + count].decode("utf-8", errors="replace"), at + count
    return list(struct.unpack_from(f"<{count}{'q' if kind == 'integers' else 'd'}", b, at)), at + 8 * count


def _process_path():
    """PATH as the process holds it (a C library changes that one, not os.environ)."""
    if sys.platform == "win32":
        buf = ctypes.create_unicode_buffer(1 << 16)
        got = ctypes.windll.kernel32.GetEnvironmentVariableW("PATH", buf, len(buf))
        return buf.value if got else None
    getenv = ctypes.CDLL(None).getenv
    getenv.restype = ctypes.c_char_p
    return getenv(b"PATH")


def _set_process_path(path) -> None:
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetEnvironmentVariableW("PATH", path)
    elif path is not None:
        ctypes.CDLL(None).setenv(b"PATH", path, 1)


def call(fn_sym, args: list) -> list:
    """Call a C function with Python values (a float or int, a bool, a str, a list of numbers); gives its results
    as Python values, in order (a record's fields, or the one value)."""
    scope = fn_sym.scope
    fns = [s for s in scope.members.values() if s.kind == "fn" and getattr(s.node, "body", 1) is None]
    lib = _library(scope, fns)
    try:
        f = getattr(lib, "vy_ffi_" + fn_sym.name)
    except AttributeError as e:
        raise BuildFailed(f"its library has no {fn_sym.name}") from e
    f.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_size_t)]
    f.restype = ctypes.c_void_p
    given = bytearray()
    for (_, t, _), v in zip(fn_sym.params, args):
        _put(t, v, given)
    n = ctypes.c_size_t(0)
    path = _process_path()
    p = f(bytes(given) + b"\0", ctypes.byref(n))
    if _process_path() != path:  # a library that changes the search path (Gmsh shortens it) leaves the evaluator's
        _set_process_path(path)  # own programs, such as g++, where they were
    try:
        b = ctypes.string_at(p, n.value)
    finally:
        lib.vy_ffi_release(p)
    out, at = [], 0
    for t in _results(fn_sym.ret):
        v, at = _take(t, b, at)
        out.append(v)
    return out
