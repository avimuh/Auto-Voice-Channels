#!/bin/bash
# Dev runner. In production use systemd (Restart=always, RestartSec=15, RestartPreventExitStatus=78) or your container runtime.
while :; do
    python3 auto-voice-channels.py
    # 78 = bad token / missing privileged intent / non-resumable close: restarting would only spend IDENTIFYs.
    [ $? -eq 78 ] && exit 78
    sleep 15
done
