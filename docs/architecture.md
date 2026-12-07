# AMR Stop Gate architecture

AMR Stop Gate reviews a robot change by linking the exact configuration, the scenario, recorded behavior, the evaluation policy and the reviewer decision. The first deployment target is a read-only release review for a single AMR team. [Full platform architecture and deployment diagram](physical-ai-assurance-architecture.md)

## System boundaries

```mermaid
flowchart LR
    A["Change under review<br/>Baseline, candidate, policy"] --> B["Impact analysis<br/>Select scenarios and physical retests"]
    B --> C["Simulation runner<br/>Docker, Gazebo, ROS 2 Jazzy, Nav2"]
    C --> D["Raw evidence<br/>MCAP, fixtures, resolved parameters"]
    E["Site pilot collector<br/>Hardware clock, drive feedback, safety I/O"] -. planned adapter .-> F["Physical evidence import"]
    D --> G["Offline verifier<br/>Timing, mission outcome, clearance, stop source"]
    G --> H["Replay bundle<br/>Result JSON, HTML, input hashes"]
    H --> I["Release workspace<br/>Reviewer compares runs and open checks"]
    F --> J["Signed release ledger"]
    I --> J
```

| Layer | Implemented | Next verification boundary |
| --- | --- | --- |
| Change intake | Compare Nav2 YAML, select affected scenarios, preserve versions, evaluate both configurations | Compare separately pinned software images for software changes |
| Simulation | Run paired goal-driven missions with fresh processes, matched seeds, and a simulated selector on the drive-command path | Calibrate scenarios and robot footprint against a partner robot and site |
| Collection | Record raw ROS 2 messages in MCAP and snapshot resolved parameters before mission start | Record drive feedback and protection state on the physical robot with a measured clock alignment |
| Evaluation | Inspect integrity, required telemetry coverage, mission goals, sampled clearance and commanded stop source | Bound error between samples and validate attribution against an independent reference |
| Review | Reproduce the result offline, inspect trajectories and telemetry, sign a decision tied to the evidence | Adopt a site-owned acceptance policy, signing keys and physical retest procedure |

The current runtime writes local evidence directories. The workspace reads and verifies them. GitHub Actions runs simulation jobs and uploads their evidence. A future site deployment can store the same bundles in access-controlled storage while keeping the site adapter read-only.

## Where telemetry comes from

```mermaid
flowchart LR
    Nav2["Nav2 + Collision Monitor"] -->|"/cmd_vel"| Selector["Simulated protective selector"]
    Lidar["Gazebo lidar"] -->|"/scan"| Selector
    Selector -->|"/verification/applied"| Drive["Bridge and Gazebo drive"]
    Selector -->|"/verification/selector"| Bag["rosbag2 MCAP"]
    Nav2 --> Bag
    Lidar --> Bag
    Drive -->|"/truth/robot"| Bag
    Clock["/clock and mission markers"] --> Bag
    Bag --> Verifier["Offline evidence evaluation"]
```

The simulated selector independently evaluates a lidar field and chooses the final command proposed to the simulator bridge. It shares the simulation clock and lidar with Nav2. Gazebo ground truth measures actual simulated motion. A physical run needs separately observed drive or wheel feedback and the protection system's own state so a reviewer can corroborate controller decisions through to actuation.

See the [navigation telemetry contract](#navigation-telemetry-contract) for the shape of the report. The [straight-line stopping capture contract](capture-contract.md) covers the separate controlled-stop workflow.

## Navigation telemetry contract

Each run keeps the original MCAP and rosbag2 metadata. The verifier decodes ROS message types and reports the following core streams. Optional diagnostics include local costmaps, paths, the command smoother and software Collision Monitor events.

| Topic | ROS 2 type | Source time and payload |
| --- | --- | --- |
| `/clock` | `rosgraph_msgs/msg/Clock` | Clock payload in nanoseconds |
| `/benchmark/events` | `std_msgs/msg/String` | JSON `stamp_ns`, start marker with identity, goal index, action result and end |
| `/truth/robot`, `/truth/obstacle` | `nav_msgs/msg/Odometry` | Header time, pose in the simulation world, linear speed in m/s and yaw rate in rad/s. Obstacle truth is required on moving-obstacle missions |
| `/scan` | `sensor_msgs/msg/LaserScan` | Header time, lidar frame and distance measurements in metres |
| `/cmd_vel` | `geometry_msgs/msg/Twist` or `TwistStamped` | MCAP log time for an unstamped command, ROS header time when present. Linear and angular velocity request |
| `/verification/selector` | `std_msgs/msg/String` | JSON decision time, sequence, exact configuration identity, selected source, source timestamps, requested and issued commands |
| `/verification/applied` | `geometry_msgs/msg/TwistStamped` | Header time and final command published to the simulator bridge |

The capture runs rosbag2 with `--use-sim-time`. The recorder stamps each bag message using its latest received simulation clock value. The report distinguishes that log time from the source timestamp in the message payload. Source-to-log deltas measure disagreement on the simulation timeline. Hardware transport latency requires independent timestamping. [ROS 2 Jazzy rosbag2](https://github.com/ros2/rosbag2/tree/jazzy#simulation-time) · [MCAP message specification](https://mcap.dev/spec#message-op0x05)

In each trial's `result.json` object, `telemetry.schema` identifies the coverage format. The object contains the profile `gazebo_ros2_simulation`, the absolute mission start and end in simulation nanoseconds, and a channel map. Each channel has its ROS message types, timestamp bases, in-window and excluded counts, first and last offsets, largest observation gap and largest observed source-to-log delta. Integer timestamps preserve nanosecond units. A null metric represents unavailable evidence. The HTML trial view shows the same coverage in milliseconds.

A sample counts toward coverage when its source and log times are both inside the mission window. The evaluator separately checks pose and lidar continuity, clock progression, selector sequence, timestamp correlation, goal position and heading, and clearance. A pose taken after the action result cannot prove the goal was met on time. The coverage badge describes collection quality. Use the trial and release verdicts for acceptance decisions.

## Release and production validation

| Decision | Meaning |
| --- | --- |
| Simulation PASS | The captured scenarios satisfied the configured checks. Physical retests remain pending until signed site evidence is available. |
| Simulation FAIL | Independently supported safety or mission violations block release. |
| HOLD | Missing, inconsistent or ambiguous evidence requires review. |
| Signed release approval | An authorized reviewer approved this evidence basis after simulation PASS and the required signed physical results. |

The current evidence comes from simulator trials. A physical pilot should use one real robot, one representative route, and a documented baseline and candidate. Start with partner-owned recordings and a read-only import. Agree on the robot footprint, load, floor, operator roles, clock error, measurement uncertainty and acceptance criteria before reviewing results. Capture the navigation request, decision at the drive boundary, wheel feedback and protective I/O. Compare automated decisions with an independent engineering review, retain discrepancies, and repeat the physical test under the site owner's procedure. Sign the exact evidence basis after the required checks pass. [First partner pilot](first-pilot.md) · [Physical retest planning](retest-planning.md)
