# Nav2 release verification in Gazebo

Run the same warehouse missions against two Nav2 configurations. Nav2 accepts goals through ROS 2 and plans and drives a simulated TurtleBot. AMR Stop Gate checks mission results, sampled clearance and the source of each commanded stop. It packages MCAP recordings, the evaluation policy and a portable report for release review.

## Run the example

Run from the repository root with Docker Desktop, Python 3.11 or later and the package installed.

```bash
docker --context desktop-linux build -t project-2028-nav2:jazzy examples/navigation
python3 -m pip install .
mkdir -p reviews
python3 examples/navigation/configure.py examples/navigation/baseline.yaml \
  examples/navigation/candidate-changes.json reviews/candidate-vx030.yaml
bash examples/navigation/run-pair.sh reviews/nav2-captures 2 "" \
  examples/navigation/baseline.yaml reviews/candidate-vx030.yaml
amr-stop-gate compare-navigation --captures reviews/nav2-captures \
  --catalog examples/navigation/catalog.json --out reviews/nav2-review
amr-stop-gate verify reviews/nav2-review
open reviews/nav2-review/report.html
```

Use fresh output paths for reruns. A comma-separated selector such as `moving-obstacle,static-obstacle,straight` runs those scenarios. A partial release review holds when required scenarios are missing. With no YAML arguments, the runner demonstrates an MPPI path alignment weight change using the installed Nav2 defaults.

`compare-navigation` returns **0 for PASS**, **1 for FAIL** and **2 for HOLD or INVALID**. The legacy release decision field spells FAIL as BLOCK. A reproduced FAIL still makes `verify` exit 0 because verification checks the integrity and reproducibility of the verdict. The velocity cap example is a diagnostic candidate. Expect the suite to preserve failures found in either role.

## Follow a mission

```text
ROS 2 NavigateToPose goal
  → Nav2 planner and MPPI controller
  → velocity smoother and Nav2 Collision Monitor
  → /cmd_vel
  → simulated selector + independent evaluation of /scan
  → /verification/applied
  → ros_gz_bridge and Gazebo differential drive
```

The selector records its decisions on `/verification/selector`. The verifier checks selector identity, sequence, simulation timestamps, lidar field, upstream requests and stamped final commands. The fixture directs Gazebo's drive plugin to the final command topic. Stops with indistinguishable trigger order are INDETERMINATE and withhold positive evidence. The report distinguishes commanded stops from measured robot motion, and shows the time and frequency of protective overrides. The selector uses simulated lidar and ROS software. Site safety-rated hardware has its own physical retest.

Open a trial’s **Telemetry coverage** section to inspect source timestamps, in-window sample counts and measured gaps. Its original MCAP is available under **MCAP and metadata**. [Navigation telemetry contract](../../docs/architecture.md#navigation-telemetry-contract) The source bag includes the robot and pallet trajectories, lidar, navigation path, costmap, command chain and action outcome. Open MCAP files in a ROS 2 bag viewer to inspect the original streams.

| Scenario | Required mission outcome |
| --- | --- |
| `straight` | Reach the far end of an open aisle |
| `narrow` | Traverse a 1 m aisle |
| `turns` | Reach three oriented goals through alternating aisles |
| `static-obstacle` | Route around a mapped pallet |
| `blocked` | Fail to reach the goal across an unmapped obstruction |
| `moving-obstacle` | Exercise the timed pallet crossing and then reach the goal |
| `pickup-delivery` | Complete two retrieval and delivery cycles |

The runner uses a fixed Gazebo seed per pair, alternates role order and starts a fresh simulator and ROS 2 processes per mission. It binds each recording to the configuration, scenario, active runtime parameters and simulator image. Nav2's internal stochastic sampling and process scheduling can still vary. Paired metrics report the observed range across repeats. Clearance is measured at sampled ground-truth poses using the fixture's circular robot envelope. Energy use requires physical measurement.

An optional `--stopping-review` attaches a controlled stop-source comparison for both exact deployment snapshots. The [controlled stopping example](../stop-source/README.md) documents its experiment and policy binding.

## Change impact and release status

```bash
amr-stop-gate navigation-impact --baseline examples/navigation/baseline.yaml \
  --candidate reviews/candidate-vx030.yaml --policy examples/navigation/release-policy.json
amr-stop-gate release-status --review reviews/nav2-review \
  --ledger reviews/site-ledger --trust /path/to/allowed_signers
```

The policy maps explicit parameter paths to scenarios, affected evidence and site retests. Unknown changes trigger a full simulation suite and engineering review. GitHub Actions selects mapped scenarios for configuration-only changes and runs the full suite for other changes and on a weekly schedule. Job artifacts include the MCAP-based evidence review and simulator logs.

The release report starts with physical validation and approval pending. Use a site-managed OpenSSH allowed signers file that associates authorized reviewers with their public keys. For each physical retest, the site's MCAP must contain a `std_msgs/msg/String` on `/verification/physical_run` at the start and end. Its JSON payload carries `event`, `test`, `config_sha256`, `origin`, `robot_id` and `procedure_revision`. The policy lists required ROS 2 topics and types inside that interval. The engineer applies the site procedure, records the outcome and signs the statement.

```bash
amr-stop-gate physical-record --review reviews/nav2-review --ledger reviews/site-ledger \
  --trust /path/to/allowed_signers --reviewer site-engineer --signing-key /path/to/reviewer_key \
  --test HW-NAV-01 --mcap /path/to/site-recording.mcap --origin physical --outcome PASS \
  --comment "Reviewed results against the recorded site procedure."
amr-stop-gate release-approval --review reviews/nav2-review --ledger reviews/site-ledger \
  --trust /path/to/allowed_signers --reviewer site-engineer --signing-key /path/to/reviewer_key \
  --decision APPROVE --comment "Reviewed the signed physical retests and this simulation evidence."
```

Fixture imports use `--origin fixture` and stay outside physical pass credit. Approval requires simulation PASS and signed passing evidence for every required physical test. The approval digest binds the configuration, resolved parameters, code revisions and source hashes, scenario and policy files, and exact evidence reviewed. Changes require a replacement review. To view signed status in the workspace, pass `--navigation reviews/nav2-review --release-ledger reviews/site-ledger --allowed-signers /path/to/allowed_signers`.

## Candidate evaluation

`propose-candidate` applies bounded, policy-approved navigation weights. `rank-candidates` consumes only verified reviews produced with `compare-navigation --scope training` for the exact training scenarios and at least two repeats. Both commands require an approved policy digest. Any FAIL or HOLD disqualifies the candidate. The ranking can produce no qualifying improvement. Freeze the ranking digest before creating a `--scope held_out` review, then send the fixed winner and that report to `validate-held-out`. Held-out results never enter the training ranking. A search algorithm can use these commands to propose and test bounded changes.

[Nav2 Jazzy Simple Commander](https://api.nav2.org/nav2-jazzy/html/md_nav2_simple_commander_README.html) · [NavigateToPose action](https://api.nav2.org/actions/jazzy/navigatetopose.html)
