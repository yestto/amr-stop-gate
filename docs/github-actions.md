# Run the gate in GitHub Actions

Generate the baseline and candidate MCAPs before running the gate. A native ROS 2 directory can be passed directly. Pin the gate action to a reviewed commit and source the policy digest from a protected repository or environment setting.

This example uses an action checked out at the repository root. Consumers use their pinned action reference in place of `./`.

For a version 2 stop-source policy, supply the native selector CSV paths as `baseline-controller` and `candidate-controller` in the same `with` block. A missing export leaves the source claim inconclusive. A separate demonstrated violation can still block the run. [Recorded example and policy](../examples/stop-source/README.md)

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

For a completed review, the gate reports exit code 0 for PASS, 1 for BLOCK and 2 for HOLD. The CLI can also exit 2 on input or execution errors before a report exists. The action exposes its execution log so the workflow can distinguish those errors from a completed review.
