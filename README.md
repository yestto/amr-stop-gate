# AMR Stop Gate

AMR Stop Gate tells warehouse robot release engineers which checks a configuration change affects and gives them stopping evidence they can reproduce from ROS 2 MCAP recordings.

The review workspace brings the release decision, stopping timeline, and retest plan into one browser application. It also runs new MCAP comparisons through the Python verifier. [Workspace preview](docs/demo/review-workspace.png) · [Setup instructions](docs/review-workspace.md)

## One configuration change, two recorded runs

### Which layer stopped the robot?

In a second recorded ROS 2 and Gazebo experiment, both releases meet the 25 cm clearance minimum and the 0.50 s final-command deadline. The candidate still requests 0.80 m/s when a simulated protective override stops it. A version 2 policy checks the named stop source using both the MCAP and the final command selector’s export. Withholding the candidate export changes the source verdict to inconclusive. The walkthrough includes three reproducible reports and the physical retest selected for the monitor change. [Run the stop source MVP](examples/stop-source/README.md)

![The candidate meets the stopping bounds while its software keeps requesting motion. The review shows which source issued the stop and the measured clock bounds.](docs/demo/stop-source-review.png)

For a first partner trial, use existing robot recordings, agree on the expected decisions before running the tool, and have a second engineer reproduce the result. [First pilot and acceptance criteria](docs/first-pilot.md)

### Stopping clearance regression

Both Gazebo runs used the same **0.80 m/s** approach command toward a fixed obstacle. The candidate shortened the Nav2 Collision Monitor stop zone. The replay aligns both recordings at the same lidar range so you can see when each robot got its stop command.

![Side-by-side replay from recorded Gazebo poses. The baseline stops well short of the obstacle while the candidate crosses the minimum-clearance line.](docs/demo/stopping-replay.gif)

| Measured in simulation | Baseline | Candidate | Demo limit |
| --- | ---: | ---: | ---: |
| Closest sampled clearance | 79.5 cm | 7.5 cm | At least 25 cm |
| Lidar reference to stop command | 0.251 s | 1.152 s | At most 0.500 s |

**Gate result · BLOCK.** The candidate lost 72.0 cm of sampled clearance, driven by extra travel before its stop command. The retest plan links the changed braking file to `SIM-STOP-01` and `HW-STOP-01`. Physical verification is still open. [Clearance chart](docs/demo/clearance-chart.png) · [Stopping result and input hashes](docs/demo/stopping-result.json) · [Retest plan](docs/demo/retest-plan.json)

<details>
<summary>See the synchronized clearance and velocity-command graphs</summary>

![Stopping timeline with ground-truth clearance and requested and filtered velocity commands.](docs/demo/stopping-timeline.png)

</details>

Inspect the inputs, build the interactive replay locally, or download the full walkthrough as the `offline-demo` artifact from a successful GitHub Actions run. [Baseline MCAP](examples/gazebo/baseline.mcap) · [Candidate MCAP](examples/gazebo/candidate.mcap) · [Demo policy](examples/gazebo/policy.json) · [Reproduction steps](examples/pitch/README.md) · [GitHub Actions](https://github.com/yestto/amr-stop-gate/actions/workflows/check.yml)

See [retest planning](docs/retest-planning.md), the [capture and review contract](docs/capture-contract.md), and the [GitHub Actions integration](docs/github-actions.md).

## See which checks a change affects

```bash
amr-stop-gate plan-retest \
  --baseline examples/retest/baseline --candidate examples/retest/candidate \
  --catalog examples/retest/catalog.json --out reviews/retest
```

Open `reviews/retest/report.html`. The example changes the braking configuration and selects both the simulated stopping check and the physical retest. The speed-zone files match. The report includes a hash for every snapshot file and flags changes that the catalog cannot account for. See [retest planning](docs/retest-planning.md) to link the verified Gazebo result to this plan.

## Run the recorded Gazebo example

Use Python 3.11 or newer on macOS or Linux. The included recordings came from ROS 2 Jazzy, Gazebo Harmonic and Nav2 Collision Monitor. You can evaluate them without running those tools.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
amr-stop-gate compare \
  --policy examples/gazebo/policy.json \
  --baseline examples/gazebo/baseline.mcap --baseline-build field-1.05m \
  --candidate examples/gazebo/candidate.mcap --candidate-build field-0.34m \
  --out reviews/first-run
amr-stop-gate verify reviews/first-run
```

The example **blocks** the candidate with exit code 1. Both builds drove toward the same stationary obstruction. The candidate used a shorter stop zone and the recorded stop command arrived later. Open `reviews/first-run/report.html` to inspect the synchronized clearance and velocity-command graphs, with one cursor for both runs. The directory also contains the JSON result, the policy, and byte-for-byte copies of the MCAP inputs. Use a new output path for every run. Open either MCAP in a ROS 2 bag viewer such as Lichtblick to inspect the original topic messages. See the [recording provenance](examples/gazebo/README.md) for the four-topic export used in the example.

| Compare exit code | Decision | Meaning |
| --- | --- | --- |
| 0 | PASS | Both captures meet the requirement and the clearance comparison stays within the allowed loss. |
| 1 | BLOCK | At least one capture shows a definite failure, or the candidate exceeds the allowed clearance loss. |
| 2 | HOLD or input error | Required evidence is incomplete, ambiguous, or malformed, or the challenge was never exercised. |

`verify` exits 0 when the saved HTML and JSON reproduce, including for a blocked review. Use the same tool version to reproduce a bundle. Build IDs are labels supplied by the caller. Share the policy and source hashes through your release process if a recipient needs to authenticate the inputs.

## Assess a single recording

When a lab shares one capture, assess it against the policy's absolute limits. The included baseline works as a quick example.

```bash
amr-stop-gate assess \
  --capture examples/gazebo/baseline.mcap --capture-build field-1.05m \
  --policy examples/gazebo/policy.json --out reviews/single-run
amr-stop-gate verify reviews/single-run
```

For a physical trial, use the lab's own acceptance criteria, independently measured pose, and documented measurement accuracy and clock alignment. Use `compare` when you have a matched baseline and candidate and want to apply the clearance-loss limit.

## Compare your own change

1. Record a ROS 2 MCAP or native rosbag2 directory per build with embedded `ros2msg` schemas. Use the same simulator fixture, robot geometry, start conditions, approach request and observation duration for both runs. For a directory, keep its `metadata.yaml` and all MCAP parts together.
2. Copy the example policy. Set your requirement reference, topic names, frames, geometry and review thresholds. Record the build or configuration IDs when running `compare`.
3. Run the gate in CI and retain the review directory in an artifact store authorized for your captures. Review the run status and evidence timestamps when deciding what to retest on hardware.

| Signal | ROS 2 type | Use |
| --- | --- | --- |
| `requested` | `geometry_msgs/msg/Twist` or `geometry_msgs/msg/TwistStamped` | Defines the start of the test and establishes that the upstream command continued to request motion. |
| `filtered` | `geometry_msgs/msg/Twist` or `geometry_msgs/msg/TwistStamped` | Records the zero-velocity command that requested a stop. |
| `pose` | `nav_msgs/msg/Odometry` | Supplies an independently measured pose, such as simulator ground truth in the fixture frame. |
| `scan` | `sensor_msgs/msg/LaserScan` | Supplies a forward range return at the configured approach reference. |

This check assumes a rectangular footprint, motion along world +X and a fixed obstacle face perpendicular to +X. The lidar is aligned forward. Pose and scan use their header stamps. Velocity commands use MCAP receipt time, with a clock agreement check for stamped commands. Event times are expressed relative to the recording's reported clock origin. The start is the first agreed upstream speed sample. Keep requesting that speed through the full observation window. The stationary obstacle must produce a valid forward range return. Use an independent pose source and choose a gap allowance and error bound appropriate to your setup.

The policy's `target_front_x_m`, `sensor_x_m`, footprint dimensions, and lateral and yaw limits describe the fixture in meters and radians. `max_start_x_delta_m` limits the longitudinal starting-position difference between runs. `reference_range_m` and `range_agreement_m` define and corroborate the lidar trigger. Gap and clock limits control evidence coverage. `max_front_speed_mps` is an externally justified upper bound on the absolute speed of the forward footprint edge. `clearance_error_m` bounds error in each clearance estimate. The lower clearance bound subtracts half of the maximum sample gap times this speed bound and the measurement error. The upper bound comes from the closest observed sample plus its error. An unresolved bound puts the review on hold. Sustained rest uses distance traveled along the sampled path over 100 ms and the configured stop speed and dwell. Thresholds in the example are engineering demonstration criteria. A qualified reviewer determines physical verification and release approval.

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

Use [CONTRIBUTING.md](CONTRIBUTING.md) for changes and [SECURITY.md](SECURITY.md) for vulnerability or false-pass reports.

Original code, tests, documentation, policies, and simulation telemetry are provided under Apache-2.0. The example recordings retain their embedded third-party ROS 2 definitions. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
