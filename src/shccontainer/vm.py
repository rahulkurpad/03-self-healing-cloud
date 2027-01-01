"""A persistent root shell inside the local container VM, used for runtime control and fault scripts.

The container runtime runs in a local Linux VM managed by lima (the Finch distribution on macOS). One shell is a
`limactl shell <instance> -- sudo -n bash` child process; commands are written to its stdin and their output is
read up to a marker line carrying the exit status. Nothing here opens a network listener.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

FINCH_ROOT = Path(os.environ.get("SHCX_FINCH_ROOT", "/Applications/Finch"))
LIMACTL = os.environ.get("SHCX_LIMACTL") or str(FINCH_ROOT / "lima" / "bin" / "limactl")
LIMA_HOME = os.environ.get("SHCX_LIMA_HOME") or str(FINCH_ROOT / "lima" / "data")
INSTANCE = os.environ.get("SHCX_LIMA_INSTANCE", "finch")
NS = os.environ.get("SHCX_CTR_NAMESPACE", "finch")
NERDCTL = f"nerdctl -n {NS}"


def available() -> bool:
    return Path(LIMACTL).exists() or shutil.which("limactl") is not None


class VMError(RuntimeError):
    pass


class VMShell:
    def __init__(self):
        env = dict(os.environ, LIMA_HOME=LIMA_HOME)
        self.p = subprocess.Popen([LIMACTL, "shell", INSTANCE, "--", "sudo", "-n", "bash", "--noprofile", "--norc"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                  text=True, bufsize=1)
        self.lock = threading.Lock()
        self.run("true")

    def run(self, cmd: str, check: bool = True) -> tuple:
        """Run one shell command in the VM; return (exit status, combined output)."""
        mark = "__SHCX_" + uuid.uuid4().hex + "__"
        with self.lock:
            if self.p.poll() is not None:
                raise VMError("VM shell exited")
            # The marker goes on a line of its own even when the command's output does not end in a newline.
            self.p.stdin.write(f"{{ {cmd} ; }} </dev/null 2>&1; __rc=$?; echo; echo {mark} $__rc\n")
            self.p.stdin.flush()
            out = []
            while True:
                ln = self.p.stdout.readline()
                if not ln:
                    raise VMError("VM shell closed while running: " + cmd[:120])
                if ln.startswith(mark):
                    rc = int(ln.split()[1])
                    break
                out.append(ln)
        text = "".join(out)
        text = text[:-1] if text.endswith("\n") else text  # the newline echoed before the marker
        if check and rc != 0:
            raise VMError(f"rc={rc} for {cmd[:160]}: {text[-400:]}")
        return rc, text

    def close(self) -> None:
        try:
            if self.p.poll() is None:
                self.p.stdin.write("exit\n")
                self.p.stdin.flush()
                self.p.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            self.p.kill()
            self.p.wait()


def q(s) -> str:
    return shlex.quote(str(s))
