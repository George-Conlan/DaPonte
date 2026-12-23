"""The language server does not outlive its editor: it exits after `exit`, at the end of its input, and when
the process named in `initialize` (the editor) ends, so reloading the editor never leaves servers behind."""

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")


def frame(msg: dict) -> bytes:
    body = json.dumps(msg).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def start() -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="utf-8")
    return subprocess.Popen([sys.executable, "-m", "daponte", "lsp"], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)


def gone(proc: subprocess.Popen, within: float) -> bool:
    try:
        proc.wait(timeout=within)
        return True
    except subprocess.TimeoutExpired:
        proc.kill()
        return False


class Lifetime(unittest.TestCase):
    def test_exit(self):
        p = start()
        p.stdin.write(frame({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
        p.stdin.write(frame({"jsonrpc": "2.0", "id": 2, "method": "shutdown"}))
        p.stdin.write(frame({"jsonrpc": "2.0", "method": "exit"}))
        p.stdin.flush()
        self.assertTrue(gone(p, 20))
        self.assertEqual(p.returncode, 0)

    def test_end_of_input(self):
        p = start()
        p.stdin.close()
        self.assertTrue(gone(p, 20))

    def test_editor_gone(self):
        editor = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        p = start()
        p.stdin.write(frame({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"processId": editor.pid}}))
        p.stdin.flush()
        time.sleep(2)
        self.assertIsNone(p.poll())  # still serving while the editor runs
        editor.kill()
        editor.wait()
        self.assertTrue(gone(p, 20))  # input still open, yet the server is gone
        p.stdin.close()


if __name__ == "__main__":
    unittest.main()
