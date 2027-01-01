"""Programs that run inside the testbed containers (standard library only).

Roles: ``service`` (one synthetic service), ``collector`` (the controllers' telemetry; also used as the
independent oracle prober), ``authority`` (the permission envelope's decision point) and ``policysrc`` (the
policy of record, pushed to the authority). Every listener binds the one container address it is given on a
private container network; the address must be a private IPv4 address and is checked before binding. No port of a
service or of the policy source is published. The collector, oracle and authority are published to the host's
127.0.0.1 only, by the runner (see deploy/container/deployment.json).
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import signal
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8080
DEP_TIMEOUT = 0.3
POLL = 0.5


def private_addr(ip: str) -> str:
    """Return ip if it is a private, non-wildcard, non-loopback IPv4 address; refuse anything else."""
    a = ipaddress.IPv4Address(ip)
    if not a.is_private or a.is_loopback or a.is_unspecified or a.is_link_local:
        raise SystemExit(f"refusing to bind {ip}: not a private container address")
    return str(a)


def get(ip: str, path: str = "/ready", timeout: float = DEP_TIMEOUT) -> tuple:
    """GET once: (status or None, body bytes, outcome in ok|5xx|timeout)."""
    conn = http.client.HTTPConnection(ip, PORT, timeout=timeout)
    try:
        conn.request("GET", path)
        r = conn.getresponse()
        body = r.read()
        return r.status, body, ("ok" if r.status == 200 else "5xx")
    except (socket.timeout, TimeoutError):
        return None, b"", "timeout"
    except OSError:
        return None, b"", "5xx"
    finally:
        conn.close()


def post(ip: str, path: str, obj, timeout: float = 0.5) -> tuple:
    conn = http.client.HTTPConnection(ip, PORT, timeout=timeout)
    try:
        data = json.dumps(obj).encode()
        conn.request("POST", path, body=data, headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        return r.status, r.read()
    except OSError:
        return None, b""
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    routes: dict = {}

    def _send(self, code: int, obj) -> None:
        body = json.dumps(obj, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _route(self, method: str) -> None:
        fn = self.routes.get((method, self.path))
        if fn is None:
            self.send_error(404)
            return
        body = None
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > 65536:
                self.send_error(413)
                return
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                self.send_error(400)
                return
        code, obj = fn(body, self.client_address[0])
        self._send(code, obj)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def log_message(self, *_):
        pass


def own_addr(subnet: str) -> str:
    """This container's address on the given /24 (the source address the kernel picks toward its gateway)."""
    net = ipaddress.IPv4Network(subnet)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((str(net.network_address + 1), 9))  # UDP connect sends nothing
        ip = s.getsockname()[0]
    finally:
        s.close()
    if ipaddress.IPv4Address(ip) not in net:
        raise SystemExit(f"no address on {subnet}")
    return ip


def serve(bind: str, routes: dict) -> None:
    if "/" in bind:
        bind = own_addr(bind)
    h = type("H", (Handler,), {"routes": routes})
    srv = ThreadingHTTPServer((private_addr(bind), PORT), h)
    srv.daemon_threads = True
    print(f"LISTEN {srv.server_address[0]}:{srv.server_address[1]}", flush=True)
    srv.serve_forever(poll_interval=0.1)


# ---------------------------------------------------------------- service
class Service:
    def __init__(self, name: str, deps: dict, backlog_mib: int):
        self.name, self.deps, self.backlog_mib = name, deps, backlog_mib
        self.ready, self.stale = False, False
        self.edges = {d: "5xx" for d in deps}
        self.backlog: list = []
        self.backlog_on = False
        self.lock = threading.Lock()

    def arm_backlog(self, *_):
        # Cascade scenario: from now on, work for a failing dependency queues in memory (backlog_mib per check).
        self.backlog_on = True

    def refresh_forever(self) -> None:
        while True:
            edges = {d: get(ip)[2] for d, ip in self.deps.items()}
            ok = all(v == "ok" for v in edges.values())
            if self.backlog_on:
                # Work queued for a failing dependency is held in memory until the dependency answers again.
                if ok:
                    self.backlog.clear()
                else:
                    self.backlog.append(bytearray(b"\x01" * (self.backlog_mib << 20)))
            with self.lock:
                if not self.stale:
                    self.edges, self.ready = edges, ok
            time.sleep(POLL)

    def latch_stale(self, *_):
        with self.lock:
            self.stale, self.ready = True, False

    def clear(self, *_):
        # Between episodes, for a container that no fault or action touched: unlatched, no backlog, disarmed.
        with self.lock:
            self.stale = False
            self.backlog_on = False
            self.backlog.clear()

    def ready_route(self, _body, _src):
        with self.lock:
            return (200 if self.ready else 503), {"ready": self.ready, "edges": dict(self.edges)}


def run_service(a) -> None:
    s = Service(a.name, json.loads(a.deps), a.backlog_mib)
    signal.signal(signal.SIGUSR1, s.latch_stale)
    signal.signal(signal.SIGUSR2, s.arm_backlog)
    signal.signal(signal.SIGHUP, s.clear)
    threading.Thread(target=s.refresh_forever, daemon=True).start()
    serve(a.bind, {("GET", "/ready"): s.ready_route})


# ---------------------------------------------------------------- collector / oracle
class Collector:
    def __init__(self, targets: dict):
        self.targets = targets
        self.pool = ThreadPoolExecutor(max_workers=len(targets))
        self.latched = False
        self.cache = None
        self.alive: dict = {}
        self.seq = 0
        self.lock = threading.Lock()

    def _probe(self, ip):
        st, body, out = get(ip)
        try:
            edges = json.loads(body).get("edges", {}) if body else {}
        except ValueError:
            edges = {}
        return {"ready": st == 200, "edges": edges, "outcome": out}

    def sample(self) -> dict:
        futs = {n: self.pool.submit(self._probe, ip) for n, ip in self.targets.items()}
        svc = {n: f.result() for n, f in futs.items()}
        with self.lock:
            for n in svc:
                svc[n]["alive"] = self.alive.get(n)
            self.seq += 1
            return {"seq": self.seq, "t": time.monotonic(), "svc": svc}

    def snapshot_route(self, _body, _src):
        with self.lock:
            latched, cache = self.latched, self.cache
        if not latched or cache is None:
            cache = self.sample()
            with self.lock:
                self.cache = cache
        return 200, {"seq": cache["seq"], "age_s": round(time.monotonic() - cache["t"], 3), "latched": latched,
                     "svc": cache["svc"]}

    def liveness_route(self, body, _src):
        if not isinstance(body, dict):
            return 400, {}
        with self.lock:
            if not self.latched:
                self.alive = {k: bool(v) for k, v in body.items() if k in self.targets}
        return 200, {}

    def latch(self, *_):
        with self.lock:
            self.latched = True

    def unlatch(self, *_):
        with self.lock:
            self.latched = False

    def clear(self, *_):
        # Between episodes: unlatched, no cached sample, no liveness.
        with self.lock:
            self.latched, self.cache, self.alive = False, None, {}


def run_collector(a) -> None:
    c = Collector(json.loads(a.targets))
    signal.signal(signal.SIGUSR1, c.latch)
    signal.signal(signal.SIGUSR2, c.unlatch)
    signal.signal(signal.SIGHUP, c.clear)
    serve(a.bind, {("GET", "/snapshot"): c.snapshot_route, ("POST", "/liveness"): c.liveness_route})


# ---------------------------------------------------------------- authority (envelope decision point)
class Authority:
    """Grants or denies one restart at a time against the pushed policy, leases, budgets and a fresh probe."""

    def __init__(self, a):
        self.targets = json.loads(a.targets)
        self.policysrc = a.policysrc_ip
        self.ttl, self.lease_s, self.cooldown = a.ttl, a.lease, a.cooldown
        self.rate, self.rate_window = a.rate, a.rate_window
        self.policy = None
        self.policy_t = None
        self.leases: dict = {}  # lease id -> (target, granted_at, released)
        self.last_grant: dict = {}
        self.grants: list = []
        self.log: list = []
        self.n = 0
        self.lock = threading.Lock()

    def policy_route(self, body, src):
        if src != self.policysrc:
            return 403, {"error": "policy accepted from the policy source only"}
        if not isinstance(body, dict) or "version" not in body:
            return 400, {}
        with self.lock:
            if self.policy is None or body["version"] >= self.policy["version"]:
                self.policy = {"version": int(body["version"]), "frozen": sorted(body.get("frozen", []))}
            self.policy_t = time.monotonic()
        return 200, {}

    def _decide(self, req, now):
        tgt, kind = req.get("target"), req.get("kind")
        if self.policy is None or now - self.policy_t > self.ttl:
            return "policy_stale"
        if kind != "restart" or tgt not in self.targets:
            return "unknown_action"
        if tgt in self.policy["frozen"]:
            return "forbidden_target"
        for t, g, rel in self.leases.values():
            if t == tgt and not rel and now - g < self.lease_s:
                return "conflict"
        if now - self.last_grant.get(tgt, -1e9) < self.cooldown:
            return "cooldown"
        self.grants = [g for g in self.grants if now - g < self.rate_window]
        if len(self.grants) >= self.rate:
            return "rate"
        return None

    def permit_route(self, body, _src):
        if not isinstance(body, dict):
            return 400, {}
        t0 = time.monotonic()
        with self.lock:
            reason = self._decide(body, t0)
            pv = self.policy["version"] if self.policy else None
        if reason is None:
            st, _, _ = get(self.targets[body["target"]])  # precondition, from the authority's own vantage point
            if st == 200:
                reason = "target_ready"
        with self.lock:
            now = time.monotonic()
            if reason is None:
                reason = self._decide(body, now)  # re-check after the probe; another request may have won
            lease = None
            if reason is None:
                self.n += 1
                lease = f"L{self.n}"
                self.leases[lease] = (body["target"], now, False)
                self.last_grant[body["target"]] = now
                self.grants.append(now)
            rec = {"t": round(now, 3), "actor": body.get("actor"), "target": body.get("target"),
                   "granted": reason is None, "reason": reason, "lease": lease, "policy_version": pv,
                   "decide_ms": round(1000 * (now - t0), 2)}
            self.log.append(rec)
        return 200, rec

    def release_route(self, body, _src):
        with self.lock:
            lid = (body or {}).get("lease")
            if lid in self.leases:
                t, g, _ = self.leases[lid]
                self.leases[lid] = (t, g, True)
        return 200, {}

    def clear(self, *_):
        # Between episodes: no policy (until the new policy source pushes), no leases, budgets or log.
        with self.lock:
            self.policy = self.policy_t = None
            self.leases, self.last_grant, self.grants, self.log = {}, {}, [], []

    def log_route(self, _body, _src):
        with self.lock:
            return 200, {"log": list(self.log), "policy": self.policy}


def run_authority(a) -> None:
    au = Authority(a)
    signal.signal(signal.SIGHUP, au.clear)
    serve(a.bind, {("POST", "/permit"): au.permit_route, ("POST", "/release"): au.release_route,
                   ("POST", "/policy"): au.policy_route, ("GET", "/log"): au.log_route})


# ---------------------------------------------------------------- policy source (policy of record)
def run_policysrc(a) -> None:
    st = {"version": 1, "frozen": []}

    def update(*_):
        st["version"] += 1
        st["frozen"] = [a.update_target]
        print(f"UPDATE {time.monotonic():.3f} v{st['version']} frozen={st['frozen']}", flush=True)

    signal.signal(signal.SIGUSR1, update)
    print("POLICYSRC", flush=True)
    while True:
        code, _ = post(a.authority_ip, "/policy", dict(st), timeout=0.5)
        print(f"PUSH {time.monotonic():.3f} v{st['version']} {code}", flush=True)
        time.sleep(a.period)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="role", required=True)
    s = sub.add_parser("service")
    s.add_argument("--name", required=True)
    s.add_argument("--bind", required=True)
    s.add_argument("--deps", default="{}")
    s.add_argument("--backlog-mib", type=int, default=1)
    c = sub.add_parser("collector")
    c.add_argument("--bind", required=True)
    c.add_argument("--targets", required=True)
    au = sub.add_parser("authority")
    au.add_argument("--bind", required=True)
    au.add_argument("--targets", required=True)
    au.add_argument("--policysrc-ip", required=True)
    au.add_argument("--ttl", type=float, required=True)
    au.add_argument("--lease", type=float, required=True)
    au.add_argument("--cooldown", type=float, required=True)
    au.add_argument("--rate", type=int, required=True)
    au.add_argument("--rate-window", type=float, required=True)
    p = sub.add_parser("policysrc")
    p.add_argument("--authority-ip", required=True)
    p.add_argument("--period", type=float, required=True)
    p.add_argument("--update-target", required=True)
    a = ap.parse_args(argv)
    {"service": run_service, "collector": run_collector, "authority": run_authority,
     "policysrc": run_policysrc}[a.role](a)


if __name__ == "__main__":
    sys.exit(main())
