"""Hidden-line projection in a separate process, so a projection that never finishes cannot hang a build.

Open CASCADE's exact hidden-line removal (HLRBRep_Algo) gives the cleanest drawing lines, but on a few shapes (a
lofted, filleted finger phalanx seen from above) it loops forever, and a call into it cannot be interrupted. So
`blueprint.project` sends the solid (as BRep text) to this worker, a long-lived `python -m daponte.hlr_worker`, and
waits a bounded time; a worker that does not answer is killed, and that one view is drawn with the polygonal
algorithm (HLRBRep_PolyAlgo) on a fine mesh instead, which always finishes.

Protocol on the worker's stdin and stdout: each message is a 4-byte big-endian length and a pickle. A request is
(brep_bytes, view_name); the reply is ("ok", (visible, hidden)) or ("error", text).
"""

from __future__ import annotations

import io
import os
import pickle
import queue
import struct
import subprocess
import sys
import threading
from pathlib import Path

TIMEOUT_S = 90.0  # an ordinary view takes well under 10 s


def _read(stream):
    head = stream.read(4)
    if len(head) < 4:
        return None
    n = struct.unpack(">I", head)[0]
    return pickle.loads(stream.read(n))


def _write(stream, obj) -> None:
    body = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(struct.pack(">I", len(body)) + body)
    stream.flush()


class Worker:
    def __init__(self) -> None:
        env = dict(os.environ)
        src = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        self.proc = subprocess.Popen([sys.executable, "-m", "daponte.hlr_worker"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.replies: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        while True:
            try:
                msg = _read(self.proc.stdout)
            except Exception:  # noqa: BLE001 - a dead worker ends the pump
                msg = None
            self.replies.put(msg)
            if msg is None:
                return

    def ask(self, brep: bytes, view: str, timeout: float):
        _write(self.proc.stdin, (brep, view))
        return self.replies.get(timeout=timeout)  # raises queue.Empty on timeout

    def kill(self) -> None:
        try:
            self.proc.kill()
            self.proc.wait(5)
        except Exception:  # noqa: BLE001
            pass
        for pipe in (self.proc.stdin, self.proc.stdout):
            try:
                pipe.close()
            except Exception:  # noqa: BLE001
                pass


_worker: Worker | None = None


def project(solid, view: str, timeout: float = TIMEOUT_S):
    """(visible, hidden) polylines from the exact algorithm in the worker, or None if it failed or took too long
    (the worker is then replaced)."""
    global _worker
    buf = io.BytesIO()
    solid.exportBrep(buf)
    try:
        if _worker is None or _worker.proc.poll() is not None:
            _worker = Worker()
        reply = _worker.ask(buf.getvalue(), view, timeout)
    except (queue.Empty, OSError, BrokenPipeError):
        if _worker is not None:
            _worker.kill()
        _worker = None
        return None
    if not reply or reply[0] != "ok":
        if reply is None and _worker is not None:
            _worker.kill()
            _worker = None
        return None
    return reply[1]


_pool: list = []  # idle workers of the project_many under way


def project_many(jobs: list, timeout: float = TIMEOUT_S) -> list:
    """Several projections at once, each in its own worker process: [(solid, view)] -> [(visible, hidden) or None].
    A drawing's views are independent, so they run side by side; a worker that fails or takes too long is killed
    and its view comes back None (drawn by the polygonal algorithm instead), the others unaffected. The workers
    are closed when the projections are done."""
    import threading

    workers = min(len(jobs), max(1, (os.cpu_count() or 2) // 2), 6)
    out: list = [None] * len(jobs)
    lock = threading.Lock()
    todo = list(range(len(jobs)))

    def take() -> Worker:
        with lock:
            while _pool:
                w = _pool.pop()
                if w.proc.poll() is None:
                    return w
        return Worker()

    def give(w: Worker) -> None:
        with lock:
            _pool.append(w)

    def run() -> None:
        while True:
            with lock:
                if not todo:
                    return
                k = todo.pop(0)
            solid, view = jobs[k]
            buf = io.BytesIO()
            solid.exportBrep(buf)
            w = take()
            try:
                reply = w.ask(buf.getvalue(), view, timeout)
            except (queue.Empty, OSError, BrokenPipeError):
                w.kill()
                continue
            if reply is None:
                w.kill()
                continue
            give(w)
            if reply[0] == "ok":
                out[k] = reply[1]

    threads = [threading.Thread(target=run, daemon=True) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    while _pool:  # each worker holds a third of a gigabyte: they are for this drawing only
        _pool.pop().kill()
    return out


def main() -> int:
    # the protocol owns the real stdout; anything else printed (by Python or by Open CASCADE) goes to stderr
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    inp = sys.stdin.buffer
    import cadquery as cq

    from .blueprint import project_exact

    while True:
        msg = _read(inp)
        if msg is None:
            return 0
        brep, view = msg
        try:
            shape = cq.Shape.importBrep(io.BytesIO(brep))
            _write(out, ("ok", project_exact(shape, view)))
        except Exception as err:  # noqa: BLE001 - report, keep serving
            _write(out, ("error", f"{type(err).__name__}: {err}"))


if __name__ == "__main__":
    sys.exit(main())
