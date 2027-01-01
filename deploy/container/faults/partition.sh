#!/bin/sh
# partition.sh TOOLS add|del CTR=IP[,IP...] ...
# Drops every packet a service sends to the listed addresses (the services of the other zone). Rules are applied
# on both sides, so restarting one container (which drops its own rules) does not heal the partition.
. "$(dirname "$0")/_lib.sh"
TOOLS=$1; OP=$2; shift 2
for spec in "$@"; do
  ctr=${spec%%=*}; ips=${spec#*=}
  if [ "$OP" = add ]; then
    in_netns "$ctr" iptables -I OUTPUT -d "$ips" -j DROP
  else
    in_netns "$ctr" iptables -F OUTPUT 2>/dev/null || true
  fi
done
