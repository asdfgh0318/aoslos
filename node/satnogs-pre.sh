#!/bin/sh
# SATNOGS_PRE_OBSERVATION_SCRIPT: take the receiver back from the Aoslos agent. Must never block an observation.
P="${AOSLOS_PAUSE:-$HOME/.config/aoslos/node.pause}"
mkdir -p "$(dirname "$P")" && : > "$P"
i=0
while pgrep -x rtl_sdr >/dev/null 2>&1 && [ $i -lt 30 ]; do sleep 0.1; i=$((i + 1)); done
pkill -x rtl_sdr 2>/dev/null
exit 0
