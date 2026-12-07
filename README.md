# AMR Stop Gate

**A warehouse robot stopped in time. Did the software under review issue the stop, or did a protective controller intervene first?**

AMR Stop Gate helps release engineers answer that question after a navigation software or configuration change. It checks the final controller’s decision against recorded ROS 2 commands and independently measured motion, then identifies which physical test the change calls for.

[![Verify AMR Stop Gate](https://github.com/yestto/amr-stop-gate/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/yestto/amr-stop-gate/actions/workflows/check.yml)

[Run the recorded demo](#reproduce-the-result) · [Review your own robot recordings](#use-it-on-your-stack) · [Documentation](docs/README.md)

Compare goal-driven Nav2 missions in Gazebo, inspect paired performance metrics, and link the results to stop-source verification and physical retests. [Navigation benchmark and commands](examples/navigation/README.md) · [Telemetry contract](docs/architecture.md) · [Full platform architecture](docs/physical-ai-assurance-architecture.md)

## A stop that passed the distance check and blocked the release candidate

We shortened the Nav2 Collision Monitor stop zone and recorded two approaches to the same fixed obstacle in Gazebo. A Python test driver supplies the same **0.80 m/s** approach command in both runs so we can isolate the change to the monitor. The monitor uses lidar to decide whether to forward the command or publish zero. The example policy requires the **software** to issue the first applied stop within **0.50 s** of the lidar reference. It requires at least **25 cm** of clearance and allows up to **15 cm** of clearance loss between builds. Both runs met the timing and clearance limits.

| Recorded measurement | Baseline | Candidate |
| --- | ---: | ---: |
| Closest sampled clearance | 79.5 cm | 67.5 cm |
| Time from lidar reference to first applied stop command | 0.251 s | 0.401 s |
| Software request when the stop was selected | 0.00 m/s | 0.80 m/s |
| Source selected by the final controller | Software | Protection |

**The candidate was blocked on the source requirement.** At decision 116 in its controller export, the Collision Monitor was still forwarding the approach command and the selector applied 0.00 m/s. Withhold that export and the same two recordings yield **HOLD**. The reviewer can still establish stopping distance, but the evidence no longer identifies the first source. [Candidate controller CSV](examples/stop-source/candidate.csv) · [Verified result and input hashes](docs/demo/stop-source-result.json) · [Acceptance policy](examples/stop-source/policy.json)

![The recorded stop-source review shows both runs meeting the stopping limits, the candidate missing the software requirement, and the physical retest still open.](docs/demo/stop-source-review.png)

## Reproduce the result

**Open the finished demo.** From a successful workflow run, download the `stop-source-demo` artifact while signed in to GitHub. Unzip it and open `index.html` in a browser. Choose **Compare the two recordings → Candidate stop**. The dashed candidate trace shows the software request and the solid trace shows the command sent to the simulated drive. [GitHub Actions runs](https://github.com/yestto/amr-stop-gate/actions/workflows/check.yml)

**Rebuild from the recordings.** Use Git and Python 3.11 or newer on macOS or Linux. The first install downloads Python dependencies. Replay and verification then run locally. For a fresh simulation, the supplied Docker launcher runs Gazebo and ROS 2 inside the container.

```sh
git clone https://github.com/yestto/amr-stop-gate.git
cd amr-stop-gate
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/stop-source/build.py --out reviews/stop-source
amr-stop-gate verify reviews/stop-source/intervention/stopping-review
```

The final command prints `Verified · BLOCK` with the review path and exits successfully. Open `reviews/stop-source/index.html` to inspect all three cases. Use a fresh output directory when rebuilding.

| Case in the walkthrough | Expected decision |
| --- | --- |
| Assess the baseline alone | **PASS** — the software issued the stop in time and the measured motion met the policy. |
| Compare the candidate with the baseline | **BLOCK** — the protective controller acted first. |
| Compare the same pair with the candidate export withheld | **HOLD** — the stopping behavior is measurable and the source is unresolved. |

<details>
<summary>View the recorded traces at the candidate stop</summary>

![At 0.401 seconds after the lidar reference, the candidate software requests 0.800 m/s and its final command is 0.000 m/s. The upper plot shows measured clearance.](docs/demo/stop-source-timeline.png)

</details>

## How a change reaches the reviewer

```mermaid
flowchart LR
    approach["Python test driver"] -->|fixed approach command| nav["Nav2 Collision Monitor"]
    nav -->|filtered request| selector["Final command selector"]
    nav -->|software command| bag["ROS 2 MCAP"]
    selector -->|applied command| bag
    gz["Gazebo"] -->|lidar and measured pose| bag
    selector -->|decision CSV| gate["Offline verifier"]
    bag --> gate
    policy["Acceptance policy"] --> gate
    gate -->|verified result| plan["Retest plan"]
    config["Build snapshots and requirement catalog"] --> plan
```

The Python verifier matches the controller export to the MCAP by run ID and configuration digest. It aligns both runs at the lidar reference and accounts for recording gaps, clock uncertainty and pose error. The CLI and local browser workspace use the same verifier. Each review includes the original inputs, a JSON decision and an HTML report. [Capture and result formats](docs/capture-contract.md) · [Verification code](src/amr_stop_gate/source.py) · [Record a fresh Gazebo run](examples/stop-source/README.md#record-a-fresh-simulated-pair)

The planner compares the two configuration snapshots against a reviewer-defined catalog. In this example the changed monitor selects simulation check `SIM-SOURCE-01` and physical check `HW-SOURCE-01`. The simulation evidence is attached and the physical check remains open. [Example catalog](examples/stop-source/catalog.json) · [Retest planning guide](docs/retest-planning.md)

## Use it on your stack

| I want to… | Start here |
| --- | --- |
| Assess one capture or compare two builds with my controller exports | [CLI commands and selector CSV format](examples/stop-source/README.md#run-your-own-evidence-through-the-cli) |
| Upload captures, inspect graphs and download a review locally | [React/TypeScript workspace and FastAPI setup](docs/review-workspace.md) |
| Run the gate in CI and retain the evidence | [GitHub Actions integration and exit codes](docs/github-actions.md) |
| Explore a separate regression where the candidate lost 72 cm of clearance | [Paired Gazebo replay](docs/demo/stopping-replay.gif) · [Rebuild the clearance experiment](examples/pitch/README.md) |

## Scope and validation

The alpha includes a controlled straight-aisle stopping review and goal-driven Nav2 mission benchmarks in Gazebo. The demo protective controller shares the simulated lidar with Nav2. A field review needs an authoritative export from the robot’s final controller, justified clock and position error bounds, and independently measured motion. Physical acceptance and formal sign-off remain with the qualified site team.

**The next milestone is a blind review on a partner’s existing robot recordings.** Two engineers should be able to reproduce the same decision, identify the supporting controller event, and agree on the outstanding physical check. The pilot also measures review time against their current process. [First pilot and acceptance criteria](docs/first-pilot.md)

## Project and community

- [Vision and roadmap](VISION.md) · [Full platform architecture](docs/physical-ai-assurance-architecture.md)
- [Contributing](CONTRIBUTING.md) · [Repository guidance for agents](AGENTS.md) · [Codex workflow](CODEX.md)
- [Support](SUPPORT.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security and potential false passes](SECURITY.md)
- [Changelog](CHANGELOG.md) · [Release preparation](docs/releasing.md) · [Apache-2.0 license](LICENSE) · [Third-party notices](NOTICE)
