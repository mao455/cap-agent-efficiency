#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export RAX_RUNTIME_ROOT="$PWD/runtime/rax"
for task in "$@"; do
  case "$task" in
    hammer_nail|click_mouse|bimanual_hanoi|bimanual_assembly) ;;
    *) exit 2 ;;
  esac
  if [[ ! -e "$RAX_RUNTIME_ROOT/reference-demos/dexjoco/$task/manifest.json" ]]; then
    python3 scripts/prefetch.py "$task"
    (cd upstream/rax && runtime/envs/host/bin/python scripts/setup_dexjoco_demos.py --gpu 0 --task "$task")
  fi
  runtime/rax/envs/host/bin/python scripts/validate_demos.py "$task" > "manifests/${task}_demos.json"
  (cd upstream/rax && runtime/envs/host/bin/python scripts/dexjoco_doctor.py --gpu 0 --task "$task")
done
