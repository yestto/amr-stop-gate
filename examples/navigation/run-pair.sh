#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
lab=$(cd -- "$(dirname -- "$0")" && pwd)
run=${1:?Supply a new output directory}
repeats=${2:-2}
only=${3:-}
if [[ $# -ne 3 && $# -ne 2 && $# -ne 1 && $# -ne 5 ]]; then
  echo "Usage: $0 OUTPUT [REPEATS [SCENARIO_OR_EMPTY [BASELINE_YAML CANDIDATE_YAML]]]" >&2
  exit 2
fi
[[ "$repeats" =~ ^[1-9][0-9]?$ ]]
mkdir -p -- "$(dirname -- "$run")"
mkdir -- "$run"
run=$(cd -- "$run" && pwd)
context=${DOCKER_CONTEXT:-desktop-linux}
image=${AMR_SIM_IMAGE:-project-2028-nav2:jazzy}
runtime=$(docker --context "$context" image inspect --format '{{.Id}}' "$image")
docker --context "$context" image inspect --format \
  '{"image_id":{{json .Id}},"os":{{json .Os}},"architecture":{{json .Architecture}},"repo_digests":{{json .RepoDigests}}}' \
  "$runtime" > "$run/runtime.json"
python3 - "$lab" "$run/runtime.json" <<'PYCODE'
import hashlib
import json
import subprocess
import sys
from pathlib import Path
lab, target = map(Path, sys.argv[1:])
repo = lab.parents[1]
sources = sorted([*lab.glob("*.py"), *lab.glob("*.sh"), *lab.glob("*.json"), *lab.glob("Dockerfile"),
                  *(repo / "src/amr_stop_gate").glob("*.py")])
runtime = json.loads(target.read_bytes())
rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True)
runtime.update(git_revision=rev.stdout.strip() if not rev.returncode else None,
               source_sha256={str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources})
target.write_text(json.dumps(runtime, sort_keys=True) + "\n")
PYCODE
python3 - "$lab/suite.json" "$only" "$run/suite.json" <<'PY'
import json
import sys
from pathlib import Path
source, only, output = sys.argv[1:]
suite = json.loads(Path(source).read_bytes())
selected = set(only.split(",")) if only else {s["id"] for s in suite["scenarios"]}
if selected - {s["id"] for s in suite["scenarios"]}:
    sys.exit(f"Unknown scenario in {only}")
suite["scenarios"] = [s for s in suite["scenarios"] if s["id"] in selected]
if not suite["scenarios"]:
    sys.exit(f"Unknown scenario {only}")
Path(output).write_text(json.dumps(suite, indent=2) + "\n")
PY
printf '%s\n' "$repeats" > "$run/repeats"
if [[ $# == 5 ]]; then
  cp "$4" "$run/baseline.yaml"
  cp "$5" "$run/candidate.yaml"
else
  docker --context "$context" run --init --rm \
    --mount "type=bind,source=$lab,target=/lab,readonly" \
    --mount "type=bind,source=$run,target=/capture" \
    "$runtime" bash -c 'source /opt/ros/jazzy/setup.bash && python3 /lab/fixture.py configs'
fi
scenarios=$(python3 -c 'import json,sys; print("\n".join(s["id"] for s in json.load(open(sys.argv[1]))["scenarios"]))' "$run/suite.json")
failed=0
while read -r scenario; do
  for ((trial=1; trial<=repeats; trial++)); do
    roles=(baseline candidate)
    if ((trial % 2 == 0)); then roles=(candidate baseline); fi
    for role in "${roles[@]}"; do
      echo "Recording $scenario · trial $trial · $role"
      capture="$run/$scenario/$trial/$role"
      mkdir -p "$capture"
      if ! docker --context "$context" run --init --rm \
        --mount "type=bind,source=$lab,target=/lab,readonly" \
        --mount "type=bind,source=$run,target=/inputs,readonly" \
        --mount "type=bind,source=$capture,target=/capture" \
        "$runtime" bash /lab/record.sh "$scenario" "$role" "$trial" > "$capture/container.log" 2>&1; then
        failed=1
        echo "Capture failed. See $capture/container.log" >&2
      fi
    done
  done
done <<< "$scenarios"
exit "$failed"
