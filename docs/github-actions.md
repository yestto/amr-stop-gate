# Run the gate in GitHub Actions

Generate the baseline and candidate MCAPs before running the gate. A native ROS 2 directory can be passed directly. Pin the gate action to a reviewed commit and source the policy digest from a protected repository or environment setting.

This example uses an action checked out at the repository root. Consumers use their pinned action reference in place of `./`.

```yaml
- uses: ./
  id: stopping
  with:
    baseline: captures/baseline
    candidate: captures/candidate
    policy: requirements/aisle-stop.json
    baseline-build: ${{ inputs.baseline_revision }}
    candidate-build: ${{ github.sha }}
    policy-sha256: ${{ vars.AMR_STOP_POLICY_SHA256 }}
    enforce: "false"
- name: Attach the result and execution log
  if: ${{ always() && steps.stopping.outputs.log-path != '' }}
  uses: actions/upload-artifact@v7
  with:
    name: stopping-evidence
    path: |
      ${{ steps.stopping.outputs.review-path }}
      ${{ steps.stopping.outputs.log-path }}
    if-no-files-found: error
- name: Enforce the stopping requirement
  if: ${{ always() }}
  env:
    GATE_DECISION: ${{ steps.stopping.outputs.decision }}
  run: test "$GATE_DECISION" = PASS
```

With `enforce: "false"` the action returns a decision so the workflow can save the evidence before enforcing it. Operational errors fail the action. With the default `enforce: "true"`, the action itself fails on any nonpassing verdict. Outputs are `decision`, `exit-code`, `review-path`, `log-path`, and `result-sha256`. A review bundle includes the recordings. Upload it to an artifact store authorized for those captures.
