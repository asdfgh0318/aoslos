#!/bin/sh
# SATNOGS_POST_OBSERVATION_SCRIPT: the Aoslos agent may use the receiver again.
rm -f "${AOSLOS_PAUSE:-$HOME/.config/aoslos/node.pause}"
exit 0
