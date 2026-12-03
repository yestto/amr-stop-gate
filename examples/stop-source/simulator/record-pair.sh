#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
lab=$(cd -- "$(dirname -- "$0")" && pwd)
run=${1:?Supply a new output directory}
mkdir -p -- "$(dirname -- "$run")"
mkdir -- "$run"
run=$(cd -- "$run" && pwd)
context=${DOCKER_CONTEXT:-desktop-linux}
runtime=$(docker --context "$context" image inspect --format '{{.Id}}' "${AMR_SIM_IMAGE:-project-2028-nav2:jazzy}")
docker --context "$context" image inspect --format \
  '{"image_id":{{json .Id}},"os":{{json .Os}},"architecture":{{json .Architecture}},"repo_digests":{{json .RepoDigests}}}' \
  "$runtime" > "$run/runtime.json"
for role in baseline candidate; do
  mkdir "$run/$role"
  docker --context "$context" run --init --rm \
    --mount "type=bind,source=$lab,target=/lab,readonly" \
    --mount "type=bind,source=$run/$role,target=/capture" \
    "$runtime" bash /lab/record.sh "$role"
done
