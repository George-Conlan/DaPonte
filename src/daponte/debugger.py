"""`daponte debug`: a step-through debugger for host evaluation (roadmap item 175), speaking the Debug Adapter
Protocol on stdin and stdout, so VS Code (or any DAP client) drives it.

What stops. A breakpoint goes on the line of a constant (it stops before the constant is evaluated) or of a
statement in a function body (before the statement runs). Step over runs to the next stop at the same depth or
shallower, step in to the very next stop, step out to the next stop shallower than here. Evaluation is lazy, as in
`daponte eval`: a constant is evaluated when something needs it, so stepping into a constant that uses another goes
there first.

What it shows. The stack is the chain being evaluated: constants, and the functions they call (a function whose
body is one expression has no statements to stop at, so it shows only when something inside it stops). Each frame's
locals are its parameters and the names declared so far; records and lists open up. When evaluation ends, every
exported constant's value is written to the debug console.

    python -m daponte debug            (stdin and stdout carry the protocol; VS Code starts it)
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from .evaluator import Evaluator


class _Frame:
    def __init__(self, fid: int, name: str, source: str, line: int, env: dict | None):
        self.id, self.name, self.source, self.line, self.env = fid, name, source, line, env


class DebugEvaluator(Evaluator):
    """The evaluator with a hook before each constant and each statement."""

    def __init__(self, ck, session):
        super().__init__(ck)
        self.session = session
        self.frames: list[_Frame] = []
        self._fid = 0

    def _push(self, name, span, env):
        self._fid += 1
        src = str(Path(span.source.name).resolve())
        line = span.source.line_col(span.start)[0]
        self.frames.append(_Frame(self._fid, name, src, line, env))
        return self.frames[-1]

    def const(self, sym):
        if sym in self.values or sym in self.failed:
            return super().const(sym)
        node = sym.node
        frame = self._push(sym.qualified, node.span, {})
        try:
            self.session.hook(self, frame)
            return super().const(sym)
        finally:
            self.frames.pop()

    def _exec(self, stmts: list, env: dict, owner, keep: bool = False) -> None:
        own = not self.frames or self.frames[-1].env is not env
        frame = self._push(owner.qualified if owner is not None else "?", stmts[0].span if stmts else owner.node.span,
                           env) if own else self.frames[-1]
        before = set(env)
        try:
            for st in stmts:
                frame.line = st.span.source.line_col(st.span.start)[0]
                self.session.hook(self, frame)
                super()._exec([st], env, owner, keep=True)
        finally:
            if not keep:
                for name in set(env) - before:
                    env.pop(name, None)
            if own:
                self.frames.pop()


class Session:
    """One debugging session: the protocol on one side, the evaluation thread on the other."""

    def __init__(self, out=None):
        self.out = out or sys.stdout.buffer
        self.seq = 0
        self.breakpoints: dict[str, set[int]] = {}
        self.mode = "run"  # run | over | in | out
        self.ref_depth = 0
        self.resume = threading.Event()
        self.stopped_frames: list = []
        self.refs: dict[int, object] = {}
        self.program = None
        self.thread = None
        self.lock = threading.Lock()

    # ------------------------------------------------------------ the protocol

    def send(self, msg: dict) -> None:
        with self.lock:
            self.seq += 1
            msg["seq"] = self.seq
            data = json.dumps(msg).encode("utf-8")
            self.out.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii") + data)
            self.out.flush()

    def respond(self, req: dict, body: dict | None = None, success: bool = True, message: str = "") -> None:
        self.send({"type": "response", "request_seq": req["seq"], "command": req["command"], "success": success,
                   **({"message": message} if message else {}), "body": body or {}})

    def event(self, name: str, body: dict | None = None) -> None:
        self.send({"type": "event", "event": name, "body": body or {}})

    def handle(self, req: dict) -> bool:
        """One request; False once the client has disconnected."""
        cmd = req.get("command")
        args = req.get("arguments") or {}
        if cmd == "initialize":
            self.respond(req, {"supportsConfigurationDoneRequest": True, "supportsStepBack": False})
            self.event("initialized")
        elif cmd == "launch":
            self.program = args.get("program")
            self.respond(req)
        elif cmd == "setBreakpoints":
            src = str(Path(args["source"]["path"]).resolve())
            lines = [b["line"] for b in args.get("breakpoints", [])]
            self.breakpoints[src] = set(lines)
            self.respond(req, {"breakpoints": [{"verified": True, "line": n} for n in lines]})
        elif cmd == "configurationDone":
            self.respond(req)
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
        elif cmd == "threads":
            self.respond(req, {"threads": [{"id": 1, "name": "evaluation"}]})
        elif cmd == "stackTrace":
            frames = list(reversed(self.stopped_frames))
            self.respond(req, {"stackFrames": [{"id": f.id, "name": f.name, "line": f.line, "column": 1,
                                                "source": {"path": f.source, "name": Path(f.source).name}}
                                               for f in frames], "totalFrames": len(frames)})
        elif cmd == "scopes":
            fr = next((f for f in self.stopped_frames if f.id == args["frameId"]), None)
            ref = self._ref(dict(fr.env) if fr is not None and fr.env is not None else {})
            self.respond(req, {"scopes": [{"name": "Locals", "variablesReference": ref, "expensive": False}]})
        elif cmd == "variables":
            self.respond(req, {"variables": self._variables(self.refs.get(args["variablesReference"]))})
        elif cmd in ("continue", "next", "stepIn", "stepOut"):
            self.mode = {"continue": "run", "next": "over", "stepIn": "in", "stepOut": "out"}[cmd]
            self.ref_depth = len(self.stopped_frames)
            self.respond(req, {"allThreadsContinued": True} if cmd == "continue" else None)
            self.resume.set()
        elif cmd == "disconnect":
            self.respond(req)
            self.mode = "run"
            self.breakpoints.clear()
            self.resume.set()
            return False
        else:
            self.respond(req, success=False, message=f"{cmd} is not supported")
        return True

    # ------------------------------------------------------------ values

    def _ref(self, value) -> int:
        n = len(self.refs) + 1
        self.refs[n] = value
        return n

    def _variables(self, value) -> list:
        from .evaluator import RecordVal, fmt_value

        if isinstance(value, dict):
            items = list(value.items())
        elif isinstance(value, RecordVal):
            items = list(value.fields.items())
        elif isinstance(value, list):
            items = [(f"[{i}]", v) for i, v in enumerate(value)]
        else:
            return []
        out = []
        for name, v in items:
            nested = isinstance(v, (RecordVal, list)) and (not isinstance(v, list) or len(v) > 0)
            try:
                shown = fmt_value(v)
            except Exception:  # noqa: BLE001 - a value the formatter does not know: show its kind
                shown = type(v).__name__
            out.append({"name": str(name), "value": shown, "variablesReference": self._ref(v) if nested else 0})
        return out

    # ------------------------------------------------------------ evaluation

    def hook(self, ev: DebugEvaluator, frame: _Frame) -> None:
        depth = len(ev.frames)
        hit = frame.line in self.breakpoints.get(frame.source, set())
        stop = (hit or self.mode == "in" or (self.mode == "over" and depth <= self.ref_depth)
                or (self.mode == "out" and depth < self.ref_depth))
        if not stop:
            return
        self.stopped_frames = list(ev.frames)
        self.refs.clear()
        self.resume.clear()
        self.event("stopped", {"reason": "breakpoint" if hit else "step", "threadId": 1, "allThreadsStopped": True})
        self.resume.wait()

    def run(self) -> None:
        from .driver import check_file
        from .evaluator import fmt_value

        try:
            result = check_file(self.program)
            for d in result.diags:
                self.event("output", {"category": "stderr", "output": d.render() + "\n"})
            if result.ok:
                ev = DebugEvaluator(result.checker, self)
                here = str(Path(self.program).resolve())
                mine = [s for s in result.checker.symbols if s.kind == "const" and s.exported
                        and str(Path(s.node.span.source.name).resolve()) == here]
                for sym in mine:
                    try:
                        v = ev.const(sym)
                        self.event("output", {"category": "stdout", "output": f"{sym.qualified} = {fmt_value(v)}\n"})
                    except Exception as err:  # noqa: BLE001 - report and go on to the next constant
                        self.event("output", {"category": "stderr", "output": f"{sym.qualified}: {err}\n"})
        except Exception as err:  # noqa: BLE001
            self.event("output", {"category": "stderr", "output": f"daponte debug: {err}\n"})
        self.event("terminated")
        self.event("exited", {"exitCode": 0})


def read_message(stream) -> dict | None:
    """One Content-Length framed message, or None at the end of the stream."""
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


def main() -> int:
    session = Session()
    while True:
        msg = read_message(sys.stdin.buffer)
        if msg is None or (msg.get("type") == "request" and not session.handle(msg)):
            return 0


__all__ = ["Session", "DebugEvaluator", "read_message", "main"]
