#!/bin/bash
# Rebuild a fresh checkout with the same directory name and independent RAX runtime.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
project_root=$PWD
[[ "${project_root##*/}" == cap_round3 ]]
mkdir -p runtime upstream logs private/profiles runs eval papers manifests
export RAX_RUNTIME_ROOT="$project_root/runtime/rax"
export CONDA_PKGS_DIRS="$project_root/runtime/condapkgs"
export PIP_DISABLE_PIP_VERSION_CHECK=1
unset OPENAI_API_KEY OPENROUTER_API_KEY GEMINI_API_KEY ANTHROPIC_API_KEY
if [[ ! -d upstream/rax/.git ]]; then
    git clone --no-checkout --single-branch --branch dexjoco/native https://github.com/robot-agent-exploration/rax.git upstream/rax
    git -C upstream/rax checkout --detach 4b577aa2ba0039ad01707ede236be9913274180e
fi
test "$(git -C upstream/rax rev-parse HEAD)" = 4b577aa2ba0039ad01707ede236be9913274180e
cmp manifests/dependencies.lock upstream/rax/dependencies.lock
source manifests/dependencies.lock
if [[ ! -e runtime/DexJoCo ]]; then
    git clone --no-checkout "$DEXJOCO_URL" runtime/dex-pin
    git -C runtime/dex-pin checkout --detach "$DEXJOCO_COMMIT"
    ln -s dex-pin runtime/DexJoCo
fi
test "$(git -C runtime/DexJoCo rev-parse HEAD)" = "$DEXJOCO_COMMIT"
if git -C upstream/rax diff --quiet HEAD; then
    git -C upstream/rax apply "$project_root/patches/host-isolation.patch"
fi
git -C upstream/rax diff HEAD | cmp - patches/host-isolation.patch
(cd runtime/DexJoCo && sha256sum --quiet -c ../../manifests/dexjoco.sha256)
npm install --prefix runtime/codex162 --no-audit --no-fund @openai/codex@0.162.1
export PATH="$project_root/runtime/codex162/node_modules/.bin:$PATH"
test "$(codex --version)" = 'codex-cli 0.162.1'
cd upstream/rax
bash scripts/bootstrap_sources.sh
bash scripts/setup_host_env.sh
for cmd in node rg; do
    if [[ ! -e runtime/envs/host/bin/$cmd ]]; then
        ln -s "$(command -v "$cmd")" "runtime/envs/host/bin/$cmd"
    fi
done
export CONDA_EXE="$RAX_RUNTIME_ROOT/miniforge3/bin/conda"
bash scripts/setup_dexjoco_env.sh
bash scripts/doctor.sh
for item in pick_bucket bimanual_unlock_ipad pinch_tongs; do
    if [[ ! -f "runtime/reference-demos/dexjoco/$item/manifest.json" ]]; then
        python3 ../../scripts/prefetch.py "$item"
        runtime/envs/host/bin/python scripts/setup_dexjoco_demos.py --gpu 0 --task "$item"
    fi
    runtime/envs/host/bin/python ../../scripts/validate_demos.py "$item"
done
runtime/envs/host/bin/python scripts/dexjoco_doctor.py --gpu 0 --task pick_bucket --task bimanual_unlock_ipad --task pinch_tongs
