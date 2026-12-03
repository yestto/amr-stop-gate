#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

case "$AMR_GATE_ENFORCE" in
  true|false) ;;
  *) printf '%s\n' 'enforce must be true or false' >&2; exit 2 ;;
esac

job_dir="$(mktemp -d "$RUNNER_TEMP/amr-stop-review.XXXXXX")"
bundle="$job_dir/review"
log="$job_dir/compare.log"
args=(
  compare
  --baseline "$AMR_GATE_BASELINE"
  --candidate "$AMR_GATE_CANDIDATE"
  --baseline-build "$AMR_GATE_BASELINE_BUILD"
  --candidate-build "$AMR_GATE_CANDIDATE_BUILD"
  --policy "$AMR_GATE_POLICY"
  --out "$bundle"
)
if [[ -n "$AMR_GATE_POLICY_SHA256" ]]; then
  args+=(--expect-policy-sha256 "$AMR_GATE_POLICY_SHA256")
fi
if [[ -n "${AMR_GATE_BASELINE_CONTROLLER:-}" ]]; then
  args+=(--baseline-controller "$AMR_GATE_BASELINE_CONTROLLER")
fi
if [[ -n "${AMR_GATE_CANDIDATE_CONTROLLER:-}" ]]; then
  args+=(--candidate-controller "$AMR_GATE_CANDIDATE_CONTROLLER")
fi

set +e
"$AMR_GATE_ENV/bin/amr-stop-gate" "${args[@]}" 2>&1 | tee "$log"
pipeline_status=("${PIPESTATUS[@]}")
set -e
status="${pipeline_status[0]}"
if [[ "${pipeline_status[1]}" != 0 ]]; then
  exit 2
fi

printf 'log-path=%s\nexit-code=%s\n' "$log" "$status" >> "$GITHUB_OUTPUT"
if [[ -f "$bundle/result.json" ]]; then
  printf 'review-path=%s\n' "$bundle" >> "$GITHUB_OUTPUT"
  "$AMR_GATE_ENV/bin/python" - "$bundle/result.json" >> "$GITHUB_OUTPUT" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

payload = Path(sys.argv[1]).read_bytes()
print("decision=" + json.loads(payload)["decision"])
print("result-sha256=" + hashlib.sha256(payload).hexdigest())
PY
else
  printf '%s\n' 'decision=ERROR' >> "$GITHUB_OUTPUT"
  exit 2
fi

if [[ "$AMR_GATE_ENFORCE" == true ]]; then
  exit "$status"
fi
