#!/bin/sh
# Run one container-testbed command inside the local Finch VM's lifecycle:
#   container_step.sh <command ...>
# If Finch is not installed the step is skipped with a notice (exit 0); REQUIRE_CONTAINER=1 makes that an error.
# If the VM is stopped, this script starts it and stops it again afterwards; a VM that was already running is left
# running. The image shcx-base:1 is built from deploy/container/Containerfile when it is missing. Every container
# and network the testbed creates is removed by the command itself (and again here, on exit).
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
FINCH_ROOT=${SHCX_FINCH_ROOT:-/Applications/Finch}
LIMACTL=${SHCX_LIMACTL:-$FINCH_ROOT/lima/bin/limactl}
export LIMA_HOME=${SHCX_LIMA_HOME:-$FINCH_ROOT/lima/data}
INSTANCE=${SHCX_LIMA_INSTANCE:-finch}
PY=${PY:-$HERE/.venv/bin/python}

skip() {
  echo "container: $1; step skipped." >&2
  if [ -n "${REQUIRE_CONTAINER:-}" ]; then exit 1; fi
  exit 0
}

[ -x "$LIMACTL" ] || skip "Finch not found at $FINCH_ROOT"
command -v finch >/dev/null 2>&1 || skip "finch command not found"
status=$("$LIMACTL" list --format '{{.Status}}' "$INSTANCE" 2>/dev/null || echo missing)
started=0
if [ "$status" != "Running" ]; then
  finch vm start
  started=1
fi
finish() {
  "$PY" "$HERE/scripts/run_container.py" --cleanup || true
  if [ "$started" = 1 ]; then finch vm stop; fi
}
trap finish EXIT
if ! "$LIMACTL" shell "$INSTANCE" -- sudo -n nerdctl -n finch image inspect shcx-base:1 >/dev/null 2>&1; then
  "$LIMACTL" shell "$INSTANCE" -- sudo -n nerdctl -n finch build -t shcx-base:1 -f "$HERE/deploy/container/Containerfile" \
    "$HERE/deploy/container"
fi
"$@"
