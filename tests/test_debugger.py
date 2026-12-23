"""The step-through debugger (roadmap item 175): `python -m daponte debug` driven over the Debug Adapter Protocol as
VS Code drives it. A breakpoint on a statement inside a function stops there with the function's parameters and the
names declared so far as locals (a record opened up); step over goes to the next statement; continue runs to the end,
where the exported constants' values are written to the console. Run with the compiler written in Da Ponte (`daponte
debug`, item 178) and with Python's evaluator (`daponte debug --python`): both must answer alike."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from daponte.debugger import read_message

ROOT = Path(__file__).resolve().parents[1]

SRC = """module d {
    record Bolt { length: Length; diameter: Length; }
    fn grip(b: Bolt, plate: Length) -> Length {
        const engaged = b.length - plate;
        const turns = engaged / 0.5 mm;
        return engaged;
    }
    export const bolt = Bolt(length: 20 mm, diameter: 3 mm);
    export const left = grip(bolt, 12 mm);
}
"""


class Client:
    def __init__(self, program: Path, python: bool):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
        self.p = subprocess.Popen([sys.executable, "-m", "daponte", "debug"] + (["--python"] if python else []),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.seq = 0
        self.program = program
        self.pending: list = []

    def send(self, command: str, **arguments):
        self.seq += 1
        data = json.dumps({"seq": self.seq, "type": "request", "command": command, "arguments": arguments}).encode()
        self.p.stdin.write(f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
        self.p.stdin.flush()
        return self.seq

    def until(self, pred):
        """Messages up to and including the first that pred accepts."""
        seen = []
        while True:
            msg = read_message(self.p.stdout)
            if msg is None:
                raise AssertionError(f"the debugger stopped talking; it said: {seen}")
            seen.append(msg)
            if pred(msg):
                return msg, seen

    def request(self, command: str, **arguments):
        n = self.send(command, **arguments)
        msg, _ = self.until(lambda m: m.get("type") == "response" and m.get("request_seq") == n)
        assert msg["success"], msg
        return msg["body"]

    def close(self):
        try:
            self.send("disconnect")
        finally:
            self.p.stdin.close()
            self.p.wait(timeout=30)


class Debugger(unittest.TestCase):
    def test_break_step_and_finish(self):
        self.session(python=True)

    def test_break_step_and_finish_natively(self):
        from daponte import native

        try:
            native.compiler()  # built first: until it is, `daponte debug` is served by Python
        except (native.NativeUnavailable, native.NotCompiled) as err:
            self.skipTest(f"the native compiler is not available: {err}")
        self.session(python=False)

    def session(self, python: bool):
        with tempfile.TemporaryDirectory() as tmp:
            prog = Path(tmp) / "d.dp"
            prog.write_text(SRC, encoding="utf-8")
            c = Client(prog, python)
            try:
                c.request("initialize", adapterID="daponte")
                c.request("launch", program=str(prog))
                c.request("setBreakpoints", source={"path": str(prog)}, breakpoints=[{"line": 4}])
                c.request("configurationDone")
                c.until(lambda m: m.get("event") == "stopped")
                frames = c.request("stackTrace", threadId=1)["stackFrames"]
                self.assertEqual(frames[0]["line"], 4)
                self.assertEqual(frames[0]["name"], "grip")
                self.assertEqual(frames[-1]["name"], "left")  # the constant that called it, at the bottom
                scope = c.request("scopes", frameId=frames[0]["id"])["scopes"][0]
                local = {v["name"]: v for v in c.request("variables", variablesReference=scope["variablesReference"])
                         ["variables"]}
                self.assertEqual(set(local), {"b", "plate"})
                self.assertIn("12", local["plate"]["value"])
                fields = c.request("variables", variablesReference=local["b"]["variablesReference"])["variables"]
                self.assertEqual({f["name"] for f in fields}, {"length", "diameter"})
                c.request("next", threadId=1)
                c.until(lambda m: m.get("event") == "stopped")
                frames = c.request("stackTrace", threadId=1)["stackFrames"]
                self.assertEqual(frames[0]["line"], 5)  # the next statement
                scope = c.request("scopes", frameId=frames[0]["id"])["scopes"][0]
                names = {v["name"] for v in c.request("variables", variablesReference=scope["variablesReference"])
                         ["variables"]}
                self.assertIn("engaged", names)
                c.request("continue", threadId=1)
                _, seen = c.until(lambda m: m.get("event") == "terminated")
                console = "".join(m["body"].get("output", "") for m in seen if m.get("event") == "output")
                self.assertIn("left = 8 mm", console)
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
