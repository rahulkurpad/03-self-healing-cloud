"""Supervisor for the 14 testbed services: spawn, probe, restart, and inject real faults."""
from __future__ import annotations

import http.client
import json
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shcsim.topology import DEPS, ORDER

from .service import HOST

PROBE_TIMEOUT = 0.3
SPAWN_TIMEOUT = 5.0
SRC = str(Path(__file__).resolve().parents[1])


def probe(port: int) -> tuple:
    """GET /ready once: (ready, edges); edges is {} when no answer arrived in time."""
    conn = http.client.HTTPConnection(HOST, port, timeout=PROBE_TIMEOUT)
    try:
        conn.request("GET", "/ready")
        r = conn.getresponse()
        body = r.read()
        try:
            edges = json.loads(body).get("edges", {})
        except ValueError:
            edges = {}
        return r.status == 200, edges
    except OSError:
        return False, {}
    finally:
        conn.close()


class Cluster:
    def __init__(self, workdir: Path):
        self.dir = Path(workdir)
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.ports: dict = {}
        self.procs: dict = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=len(ORDER))  # controller scrapes
        self.opool = ThreadPoolExecutor(max_workers=len(ORDER))  # independent ground-truth prober
        self.env = dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1")

    # ---------- lifecycle ----------
    def _spawn(self, name: str, port: int) -> bool:
        deps = {d: self.ports[d] for d in DEPS[name]}
        p = subprocess.Popen([sys.executable, "-m", "shctestbed.service", "--name", name, "--port", str(port),
                              "--deps", json.dumps(deps), "--fault-dir", str(self.dir)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             env=self.env, cwd=str(self.dir))
        with self.lock:
            self.procs[name] = p
        r, _, _ = select.select([p.stdout], [], [], SPAWN_TIMEOUT)
        line = p.stdout.readline().decode().strip() if r else ""
        if not line.startswith("PORT "):
            self._kill(name)
            return False
        self.ports[name] = int(line.split()[1])
        return True

    def start(self) -> None:
        for n in ORDER:  # dependencies precede dependents, so their ports are known
            if not self._spawn(n, 0):
                raise RuntimeError(f"service {n} did not start")

    def wait_ready(self, timeout: float = 20.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if all(r for r, _ in self.probe_all().values()):
                return True
            time.sleep(0.2)
        return False

    def _kill(self, name: str) -> None:
        with self.lock:
            p = self.procs.get(name)
        if p is None:
            return
        if p.poll() is None:
            p.send_signal(signal.SIGKILL)  # also ends a SIGSTOPped process
        p.wait()
        if p.stdout:
            p.stdout.close()

    def restart(self, name: str) -> bool:
        self._kill(name)
        return self._spawn(name, self.ports[name])

    def stop(self) -> None:
        for n in ORDER:
            self._kill(n)
        self.pool.shutdown(wait=True)
        self.opool.shutdown(wait=True)
        for f in self.dir.glob("*.delay"):
            f.unlink()

    def pids(self) -> dict:
        with self.lock:
            return {n: p.pid for n, p in self.procs.items()}

    # ---------- observation ----------
    def alive(self, name: str) -> bool:
        """Process state as a supervisor sees it: running (including stopped) or exited."""
        with self.lock:
            p = self.procs[name]
        return p.poll() is None

    def probe_all(self, oracle: bool = False) -> dict:
        pool = self.opool if oracle else self.pool
        futs = {n: pool.submit(probe, self.ports[n]) for n in ORDER}
        return {n: f.result() for n, f in futs.items()}

    # ---------- faults ----------
    def crash(self, name: str) -> None:
        with self.lock:
            p = self.procs[name]
        p.send_signal(signal.SIGKILL)
        p.wait()

    def hang(self, name: str) -> None:
        with self.lock:
            p = self.procs[name]
        p.send_signal(signal.SIGSTOP)

    def stale(self, name: str) -> None:
        with self.lock:
            p = self.procs[name]
        p.send_signal(signal.SIGUSR1)

    def set_delay(self, name: str, seconds: float) -> None:
        tmp = self.dir / f"{name}.delay.tmp"
        tmp.write_text(f"{seconds}")
        tmp.replace(self.dir / f"{name}.delay")

    def clear_delay(self, name: str) -> None:
        try:
            (self.dir / f"{name}.delay").unlink()
        except FileNotFoundError:
            pass


def listening_hosts(pid: int) -> list:
    """Local addresses a process listens on, from lsof (used by the tests to check the loopback bind)."""
    out = subprocess.run(["lsof", "-a", "-nP", "-p", str(pid), "-iTCP", "-sTCP:LISTEN"], capture_output=True,
                         text=True).stdout
    hosts = []
    for ln in out.splitlines()[1:]:
        addr = ln.split()[8]
        hosts.append(addr.rsplit(":", 1)[0])
    return hosts


def port_open(port: int) -> bool:
    s = socket.socket()
    s.settimeout(0.2)
    try:
        return s.connect_ex((HOST, port)) == 0
    finally:
        s.close()
