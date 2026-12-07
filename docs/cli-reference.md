# Command reference

After [installation](../README.md#reproduce-the-result), run `amr-stop-gate --version` to identify the evaluator and `amr-stop-gate COMMAND --help` for the options installed with that version.

| Command | Inputs and result |
| --- | --- |
| `assess` | Evaluate one controlled stopping capture. Supply `--capture`, `--policy`, and a fresh `--out`. Supply `--capture-controller` for version 2 stop-source evidence. |
| `compare` | Compare controlled stopping captures with `--baseline`, `--candidate`, `--policy`, and `--out`. Use `--baseline-controller` and `--candidate-controller` for version 2 stop-source evidence. |
| `compare-navigation` | Evaluate paired Nav2 missions using `--captures` from the scenario runner and a fresh `--out`. The [release workflow](../examples/navigation/README.md) shows the catalog and release context. |
| `verify` | Recompute a stopping or navigation review from the original inputs stored in the bundle. Pass the bundle directory. Use `--expect-result-sha256` to check an independently trusted digest. |
| `plan-retest` | Compare deployment snapshots using `--baseline`, `--candidate`, and a requirement `--catalog`. Write the review to `--out`. See [retest planning](retest-planning.md) for attaching a stopping review. |
| `navigation-impact` | Compare Nav2 parameter files using `--baseline`, `--candidate`, and `--policy`. The change-impact plan is printed as JSON. |
| `release-status` | Read release evidence and approval state using `--review`, `--ledger`, and `--trust`. The JSON includes simulation, physical test, and approval status. |
| `physical-record`, `release-approval` | Sign a physical test record or a reviewer decision for a specific release evidence bundle. Follow the [release status walkthrough](../examples/navigation/README.md#change-impact-and-release-status). |
| `propose-candidate`, `rank-candidates`, `validate-held-out` | Apply bounded Nav2 changes, rank eligible training reviews, and test the frozen selection on held-out scenarios. Follow the [candidate evaluation workflow](../examples/navigation/README.md#candidate-evaluation). |

## Exit codes for automation

| Command | Exit 0 | Exit 1 | Exit 2 |
| --- | --- | --- | --- |
| `assess`, `compare`, `compare-navigation` | PASS | Confirmed failure. The report decision is BLOCK. | HOLD with a report, or INVALID with an error on stderr. |
| `verify` | The stored result reproduces, including a review with BLOCK or HOLD. | — | Verification error. |
| `plan-retest` | UNCHANGED | RETEST | REVIEW with a plan, or INVALID with an error on stderr. |
| `release-status` | Status was read and emitted. Read the JSON `approval` field for the decision. | — | Invalid inputs or evidence. |

For a CI release gate, use the evaluation command's exit code to enforce the simulation verdict. Use `verify` separately to check reproducibility. Simulation PASS leaves physical validation and authorized reviewer approval open when required by the release policy. See the [CI workflow guide](github-actions.md).

## Review outputs

Open `report.html` in the output directory for the human-readable decision. Keep the entire directory alongside it, including `result.json` and the copied captures, policies, and other evaluation inputs. Verification uses the bundle. The [capture contract](capture-contract.md#results-and-reproducibility) documents the stopping result schema.
