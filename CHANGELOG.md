# Changelog

## Unreleased

- Run paired goal-driven Nav2 missions in Gazebo and record simulated protective-controller decisions, requested commands, final drive commands, and observed motion.
- Report in-window telemetry coverage and reject post-mission goal evidence. Preserve confirmed safety and mission failures when other evidence is incomplete.
- Route parameter changes to scenario and physical retest checks. Keep signed human approval tied to the exact evidence basis.
- Document the wider architecture, project vision, contributor workflow and private security reporting process. Add issue and pull request templates.

## 0.4.0a2

- Check downstream event order and measured forward travel around the stop before giving positive source credit. Show the supporting pose intervals and error-adjusted travel bounds in the report and workspace.

## 0.4.0a1

- Verify which source issued the final stopping command in a straight simulated aisle. Compare a capture-bound controller CSV with the ROS software and final-command topics, account for clock uncertainty, and record the result separately from measured stopping behavior.
- Add recorded Gazebo examples for a software stop, protective override and missing evidence. Support the new inputs in the CLI, local workspace and GitHub Action.

## 0.3.0rc6

- Add a React and TypeScript review workspace backed by a local FastAPI service. Review release decisions, inspect verified stopping evidence and retest plans, compare MCAP captures in the browser, and export the evidence bundle.

## 0.3.0rc5

- Add a synchronized clearance and velocity-command timeline to stopping reports. The offline timeline is recomputed from the MCAP during verification.

## 0.3.0rc4

- Add an offline, synchronized replay of the recorded Gazebo stopping pair alongside a verified stopping review and retest plan.

## 0.3.0rc3

- Plot the observed baseline and candidate clearance at the lidar reference, stop command, and closest sampled position against the configured minimum.

## 0.3.0rc2

- Add `plan-retest` to hash deployment snapshots, identify changed requirement dependencies, and flag missing or unmapped inputs for review.
- Attach a reproducible stopping comparison when its requirement, policy, and build IDs match the review catalog and snapshot digests.

## 0.3.0rc1

- Add `assess` for reproducible reviews of one recording against absolute requirements.
- Read stamped and unstamped velocity commands. Compare timestamps as integer nanoseconds before calculating elapsed time.
- Require a zero forward command to establish a stop request. Count traveled path distance during the sustained-stop check so reversals show up in measured motion.
- Explain comparable clearance loss using the lidar reference, recorded stop command, and closest measured clearance.
- Report missing topic names, recording time origins, and decoded message types. Schema 3 supports comparison and single-capture results. Version 1 policies remain supported.

## 0.2.0

- Accept native rosbag2 MCAP directories alongside standalone MCAP files, including recordings split across multiple parts.
- Cross-check declared message counts against the MCAP contents and preserve every input file and its digest in a review.
- Support an expected policy SHA-256 when comparing and an expected result SHA-256 when verifying.
- Provide a reusable GitHub Action, a documented data contract, and Python source and wheel distributions.
- Bump the result schema to 2. Existing version 1 policies work with the new CLI. Reproduce earlier reports using the tool version shown in their result.

## 0.1.0

- Compare isolated straight-aisle stopping runs from ROS 2 MCAP, with a measured clearance verdict, HTML and JSON output, and an independently recomputable review.
