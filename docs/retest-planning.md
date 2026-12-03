# Plan retests from a robot release change

Put the exact deployment inputs for each build in separate snapshot directories. Include relevant software, configuration, fixture, and site records. Record digests of external inputs as manifest files when copying the full artifact is impractical. Keep the directories stable while planning. The planner reads regular files and hashes their contents.

The [example catalog](../examples/retest/catalog.json) maps each requirement to the relative files it depends on and the simulation or physical checks its reviewer wants. A check can declare the exact SHA-256 of the policy it accepts. Keep catalog changes under review and use `--expect-catalog-sha256` when running against a trusted version.

| Decision | Exit | Meaning |
| --- | ---: | --- |
| `UNCHANGED` | 0 | Declared dependency hashes match. The reviewer checks the suitability of previous evidence. |
| `RETEST` | 1 | A declared dependency changed. The plan lists the affected requirements and their checks. |
| `REVIEW` | 2 | A required file is missing, or a changed path has no mapping. The reviewer resolves the gap. |

An excluded file requires an explicit reason in the catalog. Its change is still visible in the plan. An unmapped change puts the overall plan in `REVIEW` even when known changes already require a retest. Invalid arguments, untrusted catalog digests, and unreadable snapshot files also exit 2 and can prevent a plan from being created.

## Attach a stopping comparison

First run the planner and read the snapshot IDs from `plan.json`. The IDs are hashes of the complete path-to-file-hash manifests. Use them to label the baseline and candidate when producing the stopping evidence. In a real capture process, record the digests from the deployment inputs at capture time and keep them with the evidence.

```bash
python -c 'import json; print(json.load(open("reviews/retest/plan.json"))["snapshot_ids"])'

amr-stop-gate compare \
  --baseline examples/gazebo/baseline.mcap --baseline-build "sha256:BASELINE_DIGEST" \
  --candidate examples/gazebo/candidate.mcap --candidate-build "sha256:CANDIDATE_DIGEST" \
  --policy examples/gazebo/policy.json --out reviews/stopping

amr-stop-gate plan-retest \
  --baseline examples/retest/baseline --candidate examples/retest/candidate \
  --catalog examples/retest/catalog.json --stopping-review reviews/stopping \
  --out reviews/retest-with-evidence
```

The planner recomputes the stopping review from the supplied bundle and checks the two build labels, requirement ID, and exact policy digest. It copies the reproduced JSON result and records its digest in the plan. Keep the original stopping bundle to replay the evidence. Build labels are supplied by the caller. Their trust depends on the capture process and review of the deployment records.

The example snapshots represent a braking configuration change used in a previous Gazebo recording. The speed-zone requirement and the physical check are examples of review work. The customer's qualified engineer supplies the actual dependency catalog and decides whether the existing evidence and physical checks support release.
