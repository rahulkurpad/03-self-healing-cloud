#!/bin/sh
# netem.sh TOOLS TARGET add DELAY_MS LOSS_PCT | netem.sh TOOLS TARGET del
# Latency and loss on the target's own interface. A restart gives the container a fresh network namespace, so a
# restart removes the fault (the testbed's ground truth treats it as restart-clearable).
. "$(dirname "$0")/_lib.sh"
TOOLS=$1; TARGET=$2; OP=$3
if [ "$OP" = add ]; then
  in_netns "$TARGET" tc qdisc replace dev eth0 root netem delay "${4}ms" loss "${5}%"
else
  in_netns "$TARGET" tc qdisc del dev eth0 root 2>/dev/null || true
fi
