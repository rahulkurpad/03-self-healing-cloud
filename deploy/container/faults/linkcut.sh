#!/bin/sh
# linkcut.sh TOOLS SOURCE add|del DEST_IP
# Cuts one link: packets from SOURCE to DEST_IP are dropped (used between the policy source and the authority).
. "$(dirname "$0")/_lib.sh"
TOOLS=$1; SRC=$2; OP=$3; DST=$4
if [ "$OP" = add ]; then
  in_netns "$SRC" iptables -I OUTPUT -d "$DST" -j DROP
else
  in_netns "$SRC" iptables -D OUTPUT -d "$DST" -j DROP 2>/dev/null || true
fi
