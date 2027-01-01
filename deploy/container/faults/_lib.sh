# Shared helpers for the fault scripts. Run as root inside the local container VM, never on the host.
# Network faults run the tools container's tc/iptables inside a target container's network namespace, so service
# containers keep no capabilities (they run with --cap-drop ALL).
set -eu
NERDCTL="nerdctl -n ${SHCX_NS:-finch}"
pid_of() { $NERDCTL inspect -f '{{.State.Pid}}' "$1"; }
in_netns() { ctr=$1; shift; nsenter --net="/proc/$(pid_of "$ctr")/ns/net" --mount="/proc/$(pid_of "$TOOLS")/ns/mnt" -- "$@"; }
