"""One synthetic testbed service: an HTTP readiness endpoint bound to the loopback address only.

The service is ready when every dependency's /ready answers 200 within DEP_TIMEOUT. It serves no data and has
no control endpoint: faults arrive as OS signals (SIGKILL crash, SIGSTOP hang, SIGUSR1 stale readiness) or as a
delay file in the episode's private fault directory.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import signal
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"  # loopback only; never configurable
DEP_TIMEOUT = 0.3
POLL = 0.2


def check(port: int) -> str:
    """Probe one dependency: 'ok', 'timeout' (no answer in time) or '5xx' (refused or not ready)."""
    conn = http.client.HTTPConnection(HOST, port, timeout=DEP_TIMEOUT)
    try:
        conn.request("GET", "/ready")
        return "ok" if conn.getresponse().status == 200 else "5xx"
    except (socket.timeout, TimeoutError):
        return "timeout"
    except OSError:
        return "5xx"
    finally:
        conn.close()


class State:
    def __init__(self, name: str, deps: dict, fault_dir: str):
        self.name, self.deps, self.fault_dir = name, deps, fault_dir
        self.ready = False
        self.edges = {d: "5xx" for d in deps}
        self.stale = False
        self.lock = threading.Lock()

    def refresh_forever(self) -> None:
        while True:
            edges = {d: check(p) for d, p in self.deps.items()}
            with self.lock:
                if not self.stale:
                    self.edges = edges
                    self.ready = all(v == "ok" for v in edges.values())
            time.sleep(POLL)

    def latch_stale(self, *_):
        # Injected stale-readiness fault: the refresher stops updating and the last value it holds is not ready.
        with self.lock:
            self.stale = True
            self.ready = False

    def delay(self) -> float:
        try:
            with open(os.path.join(self.fault_dir, f"{self.name}.delay")) as f:
                return float(f.read().strip() or 0)
        except (OSError, ValueError):
            return 0.0


def make_handler(state: State):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/ready":
                self.send_error(404)
                return
            d = state.delay()
            if d > 0:
                time.sleep(d)
            with state.lock:
                ok, edges = state.ready, dict(state.edges)
            body = json.dumps({"ready": ok, "edges": edges}).encode()
            self.send_response(200 if ok else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    return H


def watch_parent(ppid: int) -> None:
    while True:
        if os.getppid() != ppid:
            os._exit(0)  # the supervisor is gone; never outlive it
        time.sleep(0.5)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--deps", default="{}")
    ap.add_argument("--fault-dir", required=True)
    a = ap.parse_args(argv)
    state = State(a.name, {k: int(v) for k, v in json.loads(a.deps).items()}, a.fault_dir)
    signal.signal(signal.SIGUSR1, state.latch_stale)
    srv = ThreadingHTTPServer((HOST, a.port), make_handler(state))
    srv.daemon_threads = True
    threading.Thread(target=watch_parent, args=(os.getppid(),), daemon=True).start()
    threading.Thread(target=state.refresh_forever, daemon=True).start()
    host, port = srv.server_address[:2]
    assert host == HOST
    sys.stdout.write(f"PORT {port}\n")
    sys.stdout.flush()
    srv.serve_forever(poll_interval=0.1)


if __name__ == "__main__":
    main()
