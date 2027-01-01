#!/bin/sh
# clean.sh TOOLS CTR ...
# Between episodes, for containers that are kept: remove any qdisc and any OUTPUT filter rule from their network
# namespaces (a no-op when no fault was injected there).
. "$(dirname "$0")/_lib.sh"
TOOLS=$1; shift
for ctr in "$@"; do
  in_netns "$ctr" tc qdisc del dev eth0 root 2>/dev/null || true
  in_netns "$ctr" iptables -F OUTPUT 2>/dev/null || true
done
