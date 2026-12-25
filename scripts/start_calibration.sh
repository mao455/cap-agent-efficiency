#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
exec runtime/rax/envs/host/bin/python - <<'PY'
import subprocess as sp,sys,os
from pathlib import Path
with open('logs/astra-queue.log','ab') as f:
    p=sp.Popen(['systemd-run','--user','--scope','--collect','--unit=cap3-astra-queue',sys.executable,'-u','scripts/calibration_queue.py'],stdin=sp.DEVNULL,start_new_session=True,close_fds=True,stdout=f,stderr=f)
    try:sys.exit(p.wait(timeout=3))
    except sp.TimeoutExpired:print('cap3-astra-queue.scope',p.pid)
PY
