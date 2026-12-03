# AMR Stop Gate

AMR Stop Gate connects a warehouse robot release change to the checks it affects and the stopping evidence a reviewer can reproduce. It hashes the baseline and candidate deployment snapshots, matches changes to a requirement catalog, and flags changes that need a reviewer. Its ROS 2 MCAP evaluator measures where the robot came to rest and how much clearance it used before and after the recorded stop command.

| Evaluate | Report | Reproduce |
| --- | --- | --- |
| MCAP file or native rosbag2 directory, including split captures | CI exit status, machine-readable JSON and evidence-linked HTML | Bundled recordings, policy and an optional trusted SHA-256 digest |

See [retest planning](docs/retest-planning.md), the [capture and review contract](docs/capture-contract.md), and the [GitHub Actions integration](docs/github-actions.md).

## Watch the paired runs

The [offline walkthrough](examples/pitch/README.md) shows the two recorded runs on the same time and distance scales. It includes the stopping review and the checks the configuration change selected.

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

The example **blocks** the candidate with exit code 1. Both builds drove toward the same stationary obstruction. The candidate used a shorter stop zone and the recorded stop command arrived later. Open `reviews/first-run/report.html` to inspect the measured clearance and event timestamps. The directory also contains the JSON result, the policy, and byte-for-byte copies of the MCAP inputs. Use a new output path for every run. Open either MCAP in a ROS 2 bag viewer such as Lichtblick to inspect the original topic messages. See the [recording provenance](examples/gazebo/README.md) for the four-topic export used in the example.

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
