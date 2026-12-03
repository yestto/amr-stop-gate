# Capture and review contract

## Inputs

Each build supplies a standalone `.mcap` file or a native rosbag2 directory with `metadata.yaml` and the MCAP parts declared by `relative_file_paths`, in recording order. Use native MCAP chunk compression for compressed data. The directory reader validates each part's count when declared, as well as the aggregate and per-topic counts. The app accepts CDR payloads with embedded `ros2msg` schemas for independently measured `Odometry`, `LaserScan`, and two velocity topics. A velocity topic carries either `Twist` or `TwistStamped` consistently within a capture. A stamped command can declare the policy's body frame or use the empty frame convention. Provide measured motion independently of the robot's commanded velocity.

Use a stationary face in a straight aisle and an agreed rectangular footprint. Keep the two runs comparable by using the same fixture, starting conditions, approach speed and observation window. Both bags must have a common clock for message and receipt times. Ground truth is the motion reference. The lidar triggers and corroborates the encounter.

| Policy setting | Meaning |
| --- | --- |
| `requirement_id`, `requirement_revision`, `scenario` | Labels identifying the acceptance rule under test and the test setup. |
| `topics`, `pose_frame`, `body_frame`, `lidar_frame` | Four distinct ROS topic mappings and the expected frame names. |
| `approach_speed_mps`, `speed_tolerance_mps`, `observation_s` | Required upstream request and the duration that starts at its first observed sample. |
| `max_start_x_delta_m` | Maximum longitudinal difference between baseline and candidate starts. |
| `target_front_x_m`, `sensor_x_m`, `half_length_m`, `half_width_m`, `max_lateral_m`, `max_yaw_rad` | Fixture, offset, footprint and allowable planar approach envelope. |
| `reference_range_m`, `range_agreement_m` | Forward lidar trigger range and tolerance against fixture geometry. |
| `max_pose_gap_s`, `max_scan_gap_s`, `max_command_gap_s`, `max_stamp_lag_s` | Coverage and clock agreement limits. |
| `min_clearance_m`, `max_clearance_loss_m`, `max_request_delay_s` | Absolute clearance, comparison loss and command timing limits. |
| `stop_speed_mps`, `stop_dwell_s` | Observed stop criterion, using path distance over 100 ms and the required dwell. The stop command criterion is zero forward velocity after a positive drive command. |
| `max_front_speed_mps`, `clearance_error_m` | Externally supported bounds on the footprint's forward edge speed and measurement error. |

Start with the [version 1 example policy](../examples/gazebo/policy.json). The clearance bound covers the specified observation window under the supplied speed and error bounds. It uses the closest sampled clearance and subtracts the measurement error and half the largest bracketing pose gap multiplied by the speed bound. The stop command and measured rest are separate events. Command timing uses MCAP receipt time for both velocity types, including transport and recording delay. Stamped commands are also checked against the receipt clock using `max_stamp_lag_s`. The response interval starts at the first observed lidar sample at or below the reference range. Measured rest uses distance along line segments between successive pose samples, so reversals contribute to speed. Recording resolution and metrology determine how well sampled motion represents the physical run.

## Results and reproducibility

`result.json` schema 3 contains `tool_version`, the policy digest, requirement identifiers, decision, reasons, and review `mode`. The `runs` object contains `baseline` and `candidate` in `compare` mode or `capture` in `assess` mode. Each run includes its caller-provided build label, `status`, and `files_sha256`, keyed by paths relative to the review directory. Raw single-file recordings also expose `sha256`. A decoded run includes `recorded_message_types` and `recording_time_origin_ns`, the whole-second origin stored as a decimal string so large clock values survive JSON parsing. Event and window times are seconds relative to that origin. Missing metrics may be omitted when the evidence failed validation.

When both recordings contain the reference, stop command, and closest sampled clearance in that order, `clearance_loss_breakdown_m` accounts for the difference in closest sampled clearance. It adds the baseline's clearance advantage at the reference, the candidate's extra forward footprint travel before the stop command, and its extra travel after the command up to the closest sample. Positive contributions mean lost clearance. Clearance at the reference and command uses interpolated pose evidence. The breakdown describes where the measured difference accrued. Use the clearance bounds and policy verdict when making a release decision.

Run statuses are `PASS`, `FAIL`, `INVALID`, and `NOT_EXERCISED`. The gate returns `PASS` (0), `BLOCK` (1), or `HOLD` (2). Single-capture assessments apply absolute requirements. Comparisons also apply the clearance-loss and starting-position limits. Invalid command arguments, missing source paths, malformed policies, and mismatched pinned digests also exit 2 and can prevent a review directory from being generated. Verification returns 0 when the stored HTML and JSON reproduce, including after a blocked run. It returns 2 if reproduction fails.

`--expect-policy-sha256` requires a policy digest supplied by a trusted release configuration. `--expect-result-sha256` checks the saved result digest before reevaluating its contents. Store the expected digest independently of the review archive when you want to detect coordinated replacement of a package and its contents. A replayable bundle records the engineering check and review evidence. Approval of a physical installation remains with its qualified reviewers.
