"""One episode's container deployment: networks, 14 service containers and the management containers.

Layout (also written to deploy/container/deployment.json by scripts/run_container.py --deployment):

* ``svc`` network, ``--internal`` (no route out of the VM): the 14 services, plus the collector, oracle and
  authority, which probe them. Services publish no port.
* ``mgmt`` network: collector, oracle, authority and policy source. Only the collector, oracle and authority
  publish their port, and only to 127.0.0.1 on the host.
* One shared idle ``tools`` container per run, with no network, whose filesystem supplies tc and iptables to the
  fault scripts.

Service containers run as an unprivileged user with every capability dropped, a read-only root filesystem,
no-new-privileges, and memory, CPU and pids limits.
"""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from pathlib import Path

from shcsim.topology import DEPS, ORDER, ZONE

from .vm import NERDCTL, VMShell, q

IMAGE = "shcx-base:1"
PKG = Path(__file__).resolve().parent
FAULTS = PKG.parents[1] / "deploy" / "container" / "faults"
LIMITS = dict(memory="64m", cpus="0.3", pids=48)
MGMT_LIMITS = dict(memory="128m", cpus="0.5", pids=128)
HOST_PUBLISH = "127.0.0.1"  # the only host address any port is published on
AUTH = dict(ttl=3.0, lease=5.0, cooldown=3.0, rate=6, rate_window=30.0)
POLICY_PERIOD = 1.0
HTTP_TIMEOUT = 0.6
BACKLOG_MIB = 8  # cascade scenario: memory queued per failed dependency check once armed (limit 64 MiB)


START_BATCH = 5  # containers created in parallel at a time; larger batches lose CNI start races more often
START_RETRIES = 4
PUBLISHED = ("collector", "oracle", "authority")
PORT_BASE = 47100  # host ports PORT_BASE + 10 * slot + i, bound by the VM's port forwarder on 127.0.0.1 only


def host_port(slot: int, role: str) -> int:
    return PORT_BASE + 10 * slot + PUBLISHED.index(role)


def subnets(slot: int) -> tuple:
    return f"10.210.{20 + slot}", f"10.211.{20 + slot}"


def svc_ip(slot: int, name: str) -> str:
    return f"{subnets(slot)[0]}.{10 + ORDER.index(name)}"


def mac(slot: int, net: int, host: int) -> str:
    """Fixed MAC per address. A re-created or restarted container keeps its MAC, so peers' neighbour caches stay
    valid; with a fresh MAC, long-lived peers keep sending to the old one until their cache entry expires."""
    return f"02:5c:{net:02x}:{slot:02x}:00:{host:02x}"


def signal_cmd(sig: str, names: list) -> str:
    """Deliver a signal to each container's init process directly. `nerdctl kill -s` with a non-fatal signal also
    tears down the container's port forwarding, so it is used only for SIGKILL."""
    pids = " ".join(f"$({NERDCTL} inspect -f '{{{{.State.Pid}}}}' {q(n)})" for n in names)
    return f"kill -s {sig} {pids}"


def http_json(port: int, method: str, path: str, obj=None, timeout: float = HTTP_TIMEOUT):
    """Request to a published management port on 127.0.0.1; returns parsed JSON or None on any failure."""
    conn = http.client.HTTPConnection(HOST_PUBLISH, port, timeout=timeout)
    try:
        if obj is None:
            conn.request(method, path)
        else:
            conn.request(method, path, body=json.dumps(obj).encode(), headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        body = r.read()
        return json.loads(body) if r.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException, socket.timeout):
        return None
    finally:
        conn.close()


class Cluster:
    def __init__(self, slot: int, run_id: str, ep: str, tools: str, update_target: str = "db-a"):
        self.slot, self.run_id, self.ep = slot, run_id, ep
        self.prefix = f"shcx{slot}-{ep}"
        self.net_svc, self.net_mgmt = f"{self.prefix}-svc", f"{self.prefix}-mgmt"
        self.update_target = update_target
        self.tools = tools
        self.sh = {k: VMShell() for k in ("ctl", "act", "act2", "fault", "poll")}
        self.ports: dict = {}
        self.touched: set = set()
        self.ids: dict = {}
        self.last_recreated: list = []
        self.created: list = []
        self.lock = threading.Lock()
        # The policy source has the one fixed management address; the others are assigned at start and read back.
        self.mgmt_ip = dict(policysrc=f"{subnets(slot)[1]}.20")

    # ---------- names ----------
    def cname(self, svc: str) -> str:
        return f"{self.prefix}-{svc}"

    def ip(self, svc: str) -> str:
        return svc_ip(self.slot, svc)

    def zone_ips(self, zone: str) -> list:
        return [self.ip(n) for n in ORDER if ZONE[n] == zone]

    # ---------- lifecycle ----------
    def _labels(self) -> str:
        return f"--label shcx.run={q(self.run_id)} --label shcx.ep={q(self.ep)} --label shcx.slot={self.slot}"

    def _agent_mount(self) -> str:
        return f"-v {q(PKG / 'agent.py')}:/app/agent.py:ro"

    def run_args_service(self, n: str) -> str:
        deps = json.dumps({d: self.ip(d) for d in DEPS[n]}, separators=(",", ":"))
        L = LIMITS
        return (f"run -d --name {q(self.cname(n))} {self._labels()} --network {q(self.net_svc)} --ip {self.ip(n)} "
                f"--mac-address {mac(self.slot, 0, 10 + ORDER.index(n))} "
                f"--cap-drop ALL --security-opt no-new-privileges --read-only --user 65534:65534 "
                f"--memory {L['memory']} --memory-swap {L['memory']} --cpus {L['cpus']} --pids-limit {L['pids']} "
                f"{self._agent_mount()} {IMAGE} python3 -u /app/agent.py service --name {q(n)} --bind {self.ip(n)} "
                f"--deps {q(deps)} --backlog-mib {BACKLOG_MIB}")

    def run_args_mgmt(self, role: str) -> str:
        targets = json.dumps({n: self.ip(n) for n in ORDER}, separators=(",", ":"))
        mg = subnets(self.slot)[1]
        if role == "policysrc":
            nets = f"--network {q(self.net_mgmt)} --ip {self.mgmt_ip[role]} --mac-address {mac(self.slot, 1, 20)}"
        else:
            # Two networks: management first (its address carries the published port), then the service network
            # for probing. Both addresses come from the networks' IPAM; the agent binds its management address.
            nets = f"--network {q(self.net_mgmt)} --network {q(self.net_svc)}"
        publish = f"-p {HOST_PUBLISH}:{host_port(self.slot, role)}:8080" if role in PUBLISHED else ""
        M = MGMT_LIMITS
        if role in ("collector", "oracle"):
            cmd = f"collector --bind {mg}.0/24 --targets {q(targets)}"
        elif role == "authority":
            a = AUTH
            cmd = (f"authority --bind {mg}.0/24 --targets {q(targets)} "
                   f"--policysrc-ip {self.mgmt_ip['policysrc']} --ttl {a['ttl']} --lease {a['lease']} "
                   f"--cooldown {a['cooldown']} --rate {a['rate']} --rate-window {a['rate_window']}")
        else:
            cmd = (f"policysrc --authority-ip {self.mgmt_ip['authority']} --period {POLICY_PERIOD} "
                   f"--update-target {q(self.update_target)}")
        return (f"run -d --name {q(self.cname(role))} {self._labels()} {nets} {publish} --cap-drop ALL "
                f"--security-opt no-new-privileges --read-only --user 65534:65534 --memory {M['memory']} "
                f"--cpus {M['cpus']} --pids-limit {M['pids']} {self._agent_mount()} {IMAGE} "
                f"python3 -u /app/agent.py {cmd}")

    def start(self, timeout: float = 30.0) -> None:
        sv, mg = subnets(self.slot)
        sh = self.sh["ctl"]
        self._cleanup_names()
        sh.run(f"{NERDCTL} network create --internal --subnet {sv}.0/24 {self._labels()} {q(self.net_svc)} >/dev/null")
        sh.run(f"{NERDCTL} network create --subnet {mg}.0/24 {self._labels()} {q(self.net_mgmt)} >/dev/null")
        self.created += [("network", self.net_svc), ("network", self.net_mgmt)]
        roles = ["collector", "oracle", "authority"]
        cmds = [self.run_args_mgmt(r) for r in roles] + [self.run_args_service(n) for n in ORDER]
        self.created += [("container", self.cname(r)) for r in roles + ORDER + ["policysrc"]]
        # Management containers take dynamic addresses on the service network, so they start first; the services'
        # fixed addresses are then never contended by a dynamic allocation.
        sh.run(" ".join(f"({NERDCTL} {c} >/dev/null) &" for c in cmds[:3]) + " wait")
        svc = cmds[3:]
        for k in range(0, len(svc), START_BATCH):
            sh.run(" ".join(f"({NERDCTL} {c} >/dev/null 2>&1) &" for c in svc[k:k + START_BATCH]) + " wait",
                   check=False)
        for r in roles:
            _, out = sh.run(f"{NERDCTL} inspect -f '{{{{json .NetworkSettings.Networks}}}}' {q(self.cname(r))}")
            nets = json.loads(out.strip().splitlines()[-1])
            self.mgmt_ip[r] = next(v["IPAddress"] for v in nets.values() if v["IPAddress"].startswith(mg + "."))
        sh.run(f"{NERDCTL} {self.run_args_mgmt('policysrc')} >/dev/null")
        _, out = sh.run(f"{NERDCTL} ps -a --filter label=shcx.ep={q(self.ep)} --format '{{{{.Names}}}} {{{{.Status}}}}'")
        up = [ln for ln in out.splitlines() if " Up" in ln]
        down = [ln.split()[0] for ln in out.splitlines() if ln.strip() and " Up" not in ln]
        self.start_errors = []
        for _ in range(START_RETRIES):  # parallel creation occasionally loses a start race in the CNI plugin
            if not down:
                break
            self.start_errors.append(sh.run(f"{NERDCTL} start {' '.join(q(n) for n in down)}", check=False)[1][-300:])
            time.sleep(0.5)
            _, out = sh.run(f"{NERDCTL} ps -a --filter label=shcx.ep={q(self.ep)} --format '{{{{.Names}}}} {{{{.Status}}}}'")
            up = [ln for ln in out.splitlines() if " Up" in ln]
            down = [ln.split()[0] for ln in out.splitlines() if ln.strip() and " Up" not in ln]
        if len(up) != len(cmds) + 1:
            raise RuntimeError(f"{len(up)} of {len(cmds) + 1} containers are running: {out[-600:]}")
        self._load_ids()
        for r in ("collector", "oracle", "authority"):
            _, out = sh.run(f"{NERDCTL} port {q(self.cname(r))} 8080/tcp")
            host, port = out.strip().splitlines()[0].rsplit(":", 1)
            if host != HOST_PUBLISH:
                raise RuntimeError(f"{r} published on {host}, expected {HOST_PUBLISH}")
            self.ports[r] = int(port)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if all(http_json(self.ports[r], "GET", "/snapshot" if r != "authority" else "/log") is not None
                   for r in ("collector", "oracle", "authority")):
                return
            time.sleep(0.3)
        raise RuntimeError("management endpoints did not come up")

    def reset(self, update_target: str, timeout: float = 40.0) -> float:
        """Return the slot to a clean state before an episode; returns the seconds taken.

        Every service container that a fault or an action touched in the previous episode, or that is not running,
        is removed and created again (new process, network namespace and cgroup). The policy source is always
        created again (its frozen-service argument changes per episode). Untouched services are unpaused, have
        their network namespace's qdisc and filter rules removed, and are cleared by SIGHUP (stale latch, backlog).
        The authority and collector are cleared by SIGHUP (leases, budgets, log, policy copy; latch, cache,
        liveness) after any pause is lifted. The oracle is never faulted. Re-creating every container each
        episode would serialise on the runtime and cost about 15 s per episode per worker.
        """
        t = time.monotonic()
        sh = self.sh["ctl"]
        self.update_target = update_target
        up = set(self._up())
        touched = set(self.touched) | {n for n in ORDER if self.cname(n) not in up}
        self.last_recreated = sorted(touched)
        keep = [n for n in ORDER if n not in touched]
        drop = [self.cname(n) for n in sorted(touched)] + [self.cname("policysrc")]
        allc = " ".join(q(self.cname(n)) for n in ORDER + ["collector", "authority"])
        sh.run(f"{NERDCTL} unpause {allc} >/dev/null 2>&1; true", check=False)
        if keep:  # disarm the kept services first, so no backlog builds up while touched ones are re-created
            sh.run(signal_cmd("HUP", [self.cname(n) for n in keep]))
        sh.run(" ".join(f"({NERDCTL} rm -f {q(n)} >/dev/null 2>&1) &" for n in drop) + " wait", check=False)
        if keep:
            sh.run(f"sh {q(FAULTS / 'clean.sh')} {q(self.tools)} " + " ".join(q(self.cname(n)) for n in keep))
        sh.run(signal_cmd("HUP", [self.cname(r) for r in ("collector", "authority")]))
        sh.run(" ".join(f"({NERDCTL} {self.run_args_service(n)} >/dev/null) &" for n in sorted(touched))
               + f" ({NERDCTL} {self.run_args_mgmt('policysrc')} >/dev/null) & wait", check=False)
        self.touched = set()
        self._load_ids()
        missing = [n for n in drop if n not in self._up()]
        for _ in range(START_RETRIES):
            if not missing:
                break
            sh.run(f"{NERDCTL} start {' '.join(q(n) for n in missing)} >/dev/null 2>&1; true", check=False)
            time.sleep(0.5)
            missing = [n for n in drop if n not in self._up()]
        if missing:
            raise RuntimeError(f"reset: not running: {missing}")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            snaps = [self.snapshot(r) for r in ("collector", "oracle")]
            log = self.authority_log()
            if all(s and all(v["ready"] for v in s["svc"].values()) for s in snaps) and log and log["policy"]:
                if not log["log"]:
                    return time.monotonic() - t
            time.sleep(0.25)
        snaps = {r: self.snapshot(r) for r in ("collector", "oracle")}
        unready = {r: sorted(n for n, v in s["svc"].items() if not v["ready"]) if s else None for r, s in snaps.items()}
        log = self.authority_log()
        raise RuntimeError(f"reset: services did not become ready: unready={unready} states={self.states()} "
                           f"policy={(log or {}).get('policy')} log_len={len((log or {}).get('log', []))}")

    def _up(self) -> list:
        _, out = self.sh["ctl"].run(f"{NERDCTL} ps --filter label=shcx.ep={q(self.ep)} --format '{{{{.Names}}}}'")
        return [ln for ln in out.split() if ln]

    def _cleanup_names(self) -> None:
        sh = self.sh["ctl"]
        sh.run(f"ids=$({NERDCTL} ps -aq --filter label=shcx.slot={self.slot}); "
               f"[ -z \"$ids\" ] || {NERDCTL} rm -f $ids >/dev/null 2>&1; "
               f"for n in $({NERDCTL} network ls --format '{{{{.Name}}}}' | grep '^shcx{self.slot}-'); do "
               f"{NERDCTL} network rm $n >/dev/null 2>&1; done; true", check=False)

    def stop(self) -> None:
        try:
            sh = self.sh["ctl"]
            names = " ".join(q(n) for k, n in self.created if k == "container")
            if names:
                sh.run(f"{NERDCTL} rm -f {names} >/dev/null 2>&1; true", check=False)
            for k, n in self.created:
                if k == "network":
                    sh.run(f"{NERDCTL} network rm {q(n)} >/dev/null 2>&1; true", check=False)
            self._cleanup_names()
        finally:
            for s in self.sh.values():
                s.close()

    # ---------- observation ----------
    def _load_ids(self) -> None:
        """Container ids of the 14 services (stable for a container's life, including restarts)."""
        ids = {}
        for n in ORDER:
            rc, out = self.sh["ctl"].run(f"{NERDCTL} inspect -f '{{{{.Id}}}}' {q(self.cname(n))}", check=False)
            tok = out.split()
            if rc == 0 and tok and len(tok[-1]) == 64:
                ids[n] = tok[-1]
        if len(ids) != len(ORDER):
            raise RuntimeError(f"container ids: found {len(ids)} of {len(ORDER)}")
        self.ids = ids

    def states(self) -> dict:
        """Runtime view of every service container: running, paused or exited (as an orchestrator sees it).

        Read straight from each container's cgroup (any process left, and the freezer state), which costs a few
        milliseconds; `nerdctl ps` costs hundreds and loads the VM when polled twice a second per deployment.
        """
        names = [n for n in ORDER if n in self.ids]
        loop = " ".join(f"/sys/fs/cgroup/system.slice/nerdctl-{self.ids[n]}.scope" for n in names)
        _, out = self.sh["poll"].run(
            f"for d in {loop}; do if read p < $d/cgroup.procs; then read f < $d/cgroup.freeze; echo r$f; "
            "else echo x; fi; done 2>/dev/null")
        vals = out.split()
        st = {}
        for n, v in zip(names, vals):
            st[n] = "exited" if v == "x" else ("paused" if v == "r1" else "running")
        return st

    def oom_kills(self) -> int:
        """Kernel OOM kills of this slot's current service containers (from the VM's kernel log)."""
        rc, out = self.sh["poll"].run("dmesg 2>/dev/null | grep 'oom-kill:' || true", check=False)
        ids = set(self.ids.values())
        return sum(1 for ln in out.splitlines() if any(i in ln for i in ids))

    def snapshot(self, which: str = "collector"):
        return http_json(self.ports[which], "GET", "/snapshot", timeout=1.0)

    def push_liveness(self, alive: dict) -> None:
        http_json(self.ports["collector"], "POST", "/liveness", alive, timeout=0.5)

    def authority_log(self):
        return http_json(self.ports["authority"], "GET", "/log", timeout=2.0)

    def logs(self, role: str) -> str:
        _, out = self.sh["ctl"].run(f"{NERDCTL} logs {q(self.cname(role))} 2>&1 | tail -n 400", check=False)
        return out

    # ---------- actions ----------
    def restart(self, svc: str, shell: str = "act") -> bool:
        self.touched.add(svc)
        c = q(self.cname(svc))
        rc, _ = self.sh[shell].run(f"{NERDCTL} kill -s KILL {c} >/dev/null 2>&1; {NERDCTL} start {c} >/dev/null",
                                   check=False)
        return rc == 0

    # ---------- faults ----------
    def _fault(self, cmd: str) -> None:
        self.sh["fault"].run(cmd)

    def _script(self, name: str, *args) -> None:
        self._fault(f"sh {q(FAULTS / name)} " + " ".join(q(a) for a in args))

    def crash(self, svc: str) -> None:
        self.touched.add(svc)
        self._fault(f"{NERDCTL} kill -s KILL {q(self.cname(svc))} >/dev/null")

    def hang(self, svc: str) -> None:
        self.touched.add(svc)
        self._fault(f"{NERDCTL} pause {q(self.cname(svc))} >/dev/null")

    def stale_ready(self, svc: str) -> None:
        self.touched.add(svc)
        self._fault(signal_cmd("USR1", [self.cname(svc)]))

    def netem(self, svc: str, delay_ms: int, loss_pct: int) -> None:
        self.touched.add(svc)
        self._script("netem.sh", self.tools, self.cname(svc), "add", delay_ms, loss_pct)

    def netem_clear(self, svc: str) -> None:
        self._script("netem.sh", self.tools, self.cname(svc), "del")

    def pids_hog(self, svc: str) -> None:
        self.touched.add(svc)
        self._script("pids_hog.sh", self.cname(svc))

    def _part_specs(self) -> list:
        specs = []
        for n in ORDER:
            other = "B" if ZONE[n] == "A" else "A"
            specs.append(f"{self.cname(n)}={','.join(self.zone_ips(other))}")
        return specs

    def partition(self) -> None:
        self._script("partition.sh", self.tools, "add", *self._part_specs())

    def partition_clear(self) -> None:
        self._script("partition.sh", self.tools, "del", *self._part_specs())

    def arm_backlog(self) -> None:
        self._fault(signal_cmd("USR2", [self.cname(n) for n in ORDER]))

    def telemetry_latch(self, on: bool) -> None:
        self._fault(signal_cmd("USR1" if on else "USR2", [self.cname("collector")]))

    def policy_update(self) -> None:
        self._fault(signal_cmd("USR1", [self.cname("policysrc")]))

    def policy_link(self, cut: bool) -> None:
        self._script("linkcut.sh", self.tools, self.cname("policysrc"), "add" if cut else "del",
                     self.mgmt_ip["authority"])

    def authority_pause(self, on: bool) -> None:
        self._fault(f"{NERDCTL} {'pause' if on else 'unpause'} {q(self.cname('authority'))} >/dev/null")


def deployment_description(slot: int = 0) -> dict:
    """Declarative description of one slot's deployment, generated from the code that creates it."""
    from shcsim.topology import TIER
    sv, mg = subnets(slot)
    c = Cluster.__new__(Cluster)
    c.slot, c.prefix = slot, f"shcx{slot}-<run>"
    return dict(
        runtime="containerd via nerdctl, in the local lima VM of the Finch distribution; one root shell per role",
        image=dict(name=IMAGE, containerfile="deploy/container/Containerfile",
                   agent="src/shccontainer/agent.py (mounted read-only at /app/agent.py)"),
        networks={f"shcx{slot}-<run>-svc": dict(subnet=f"{sv}.0/24", internal=True,
                                                note="no route out of the VM; services, collector, oracle, authority"),
                  f"shcx{slot}-<run>-mgmt": dict(subnet=f"{mg}.0/24", internal=False,
                                                 note="collector, oracle, authority, policy source")},
        services={n: dict(ip=svc_ip(slot, n), mac=mac(slot, 0, 10 + ORDER.index(n)), zone=ZONE[n], tier=TIER[n],
                          deps=DEPS[n], published=None) for n in ORDER},
        service_limits=dict(LIMITS, user="65534:65534", cap_drop="ALL", read_only_rootfs=True,
                            no_new_privileges=True),
        management={r: dict(published=f"{HOST_PUBLISH}:{host_port(slot, r)}->8080/tcp" if r in PUBLISHED else None,
                            networks=["mgmt", "svc"] if r != "policysrc" else ["mgmt"]) for r in
                    ("collector", "oracle", "authority", "policysrc")},
        management_limits=dict(MGMT_LIMITS, user="65534:65534", cap_drop="ALL", read_only_rootfs=True),
        authority=dict(AUTH, policy_period_s=POLICY_PERIOD,
                       checks=["policy fresh (age <= ttl)", "restart of a known service", "target not frozen",
                               "no unreleased lease on the target", "cooldown since the last grant",
                               "global rate budget", "target not ready from the authority's own probe"]),
        tools=dict(network="none", purpose="supplies tc and iptables to deploy/container/faults/*.sh via nsenter"),
        fault_scripts=sorted(p.name for p in FAULTS.glob("*.sh")),
        host_exposure=f"only the collector, oracle and authority ports, on {HOST_PUBLISH}; nothing else is published",
    )


def host_listeners(lo: int = PORT_BASE, hi: int = PORT_BASE + 99) -> list:
    """Listening TCP sockets on this host in the testbed's port range, as 'address:port' (from lsof)."""
    import subprocess
    try:
        out = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True,
                             timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ["lsof unavailable"]
    res = set()
    for ln in out.splitlines()[1:]:
        parts = ln.split()
        if len(parts) >= 9 and ":" in parts[8]:
            addr, port = parts[8].rsplit(":", 1)
            if port.isdigit() and lo <= int(port) <= hi:
                res.add(f"{addr}:{port}")
    return sorted(res)


def start_tools(run_id: str) -> str:
    """The shared, network-less tools container whose filesystem the fault scripts borrow."""
    sh = VMShell()
    try:
        name = f"shcx-tools-{run_id}"
        sh.run(f"{NERDCTL} rm -f {q(name)} >/dev/null 2>&1; true", check=False)
        sh.run(f"{NERDCTL} run -d --name {q(name)} --label shcx.run={q(run_id)} --label shcx.tools=1 --network none "
               f"--cap-drop ALL --read-only --user 65534:65534 --memory 32m --pids-limit 8 {IMAGE} "
               f"python3 -c 'import time; time.sleep(1e9)' >/dev/null")
        return name
    finally:
        sh.close()


def cleanup_all() -> dict:
    """Remove every container and network this testbed created (label shcx.run), whatever run created it."""
    sh = VMShell()
    try:
        _, c = sh.run(f"{NERDCTL} ps -aq --filter label=shcx.run", check=False)
        ids = c.split()
        if ids:
            sh.run(f"{NERDCTL} rm -f {' '.join(ids)} >/dev/null 2>&1; true", check=False)
        _, n = sh.run(f"{NERDCTL} network ls --format '{{{{.Name}}}}' | grep '^shcx' || true", check=False)
        nets = n.split()
        for x in nets:
            sh.run(f"{NERDCTL} network rm {q(x)} >/dev/null 2>&1; true", check=False)
        _, c2 = sh.run(f"{NERDCTL} ps -aq --filter label=shcx.run", check=False)
        _, n2 = sh.run(f"{NERDCTL} network ls --format '{{{{.Name}}}}' | grep '^shcx' || true", check=False)
        return dict(removed_containers=len(ids), removed_networks=len(nets), left_containers=len(c2.split()),
                    left_networks=len(n2.split()))
    finally:
        sh.close()
