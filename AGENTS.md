# Repository guidance

AMR Stop Gate evaluates recorded robot behavior. The Python CLI and local review workspace share the evaluator. The simulator produces the recording, and the evaluator reads it offline.

- `src/amr_stop_gate/` contains the verifier, retest planner, release ledger and workspace API.
- `examples/stop-source/` demonstrates controlled stopping evidence. `examples/navigation/` runs goal-driven Nav2 trials in Gazebo.
- `tests/` contains regression and evidence integrity checks. `web/` contains the React workspace.
- `docs/capture-contract.md` and `docs/architecture.md` define the inputs, outcomes and telemetry.

## Engineering guardrails

- Preserve the distinction between a demonstrated violation, insufficient evidence, and a verified pass. A faster mission cannot override an established safety violation.
- Keep the approved baseline, acceptance thresholds, scenario definition and provenance traceable. Explain any deliberate change to a policy, fixture or result schema.
- Use real recordings for experiment claims. Label unit-test fixtures as synthetic. Keep customer recordings, credentials and local review bundles out of commits.
- Keep simulated protection, observed drive commands and independently measured motion distinct. Treat physical retest status and human approval as separate release conditions.

## Verification

Run commands from the repository root with Python 3.11 or later. See the contributor setup for optional workspace and packaging dependencies.

```bash
python -m unittest discover -s tests -v
```

For evaluator changes, reproduce the affected verdict and verify the saved bundle. Run the web build for workspace changes. Include the exact command, result, and any checks that need hardware or a simulator. [Contribution guide](CONTRIBUTING.md) · [Codex workflow](CODEX.md)
