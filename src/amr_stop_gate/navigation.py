# SPDX-License-Identifier: Apache-2.0
"""Evaluate paired goal-driven Gazebo missions from captured ROS 2 evidence."""
import json
import math
import re
import struct
from bisect import bisect_left, bisect_right
from pathlib import Path
from statistics import median

import yaml
from mcap.exceptions import McapError

from . import __version__
from .crossing import diagnose
from .mission_protection import scan_field, verify_protection
from .mission_telemetry import MissionTelemetry
from .bag import bundle_input, digest, fingerprints, load_capture
from .recording import NANOSECONDS, decoded_messages, sample_time
from .retest import no_duplicate_keys

ROLES = ("baseline", "candidate")
WAREHOUSE_WALLS = [[0, 2.9, 7, 0.2], [0, -2.9, 7, 0.2], [3.45, 0, 0.2, 6], [-3.45, 0, 0.2, 6]]
FIXTURE_FILES = ("geometry.json", "world.sdf.xacro", "robot.sdf.xacro", "map.yaml", "map.pgm")
SIGNALS = {
    "/clock": "clock",
    "/truth/robot": "truth",
    "/truth/obstacle": "obstacle",
    "/benchmark/events": "identity",
    "/collision_monitor_state": "monitor",
    "/cmd_vel": "filtered",
    "/scan": "scan",
    "/verification/selector": "selector",
    "/verification/applied": "applied",
}
MESSAGE_TYPES = {
    "clock": ("rosgraph_msgs/msg/Clock",),
    "truth": ("nav_msgs/msg/Odometry",),
    "obstacle": ("nav_msgs/msg/Odometry",),
    "selector": ("std_msgs/msg/String",),
    "applied": ("geometry_msgs/msg/TwistStamped",),
    "monitor": ("nav2_msgs/msg/CollisionMonitorState",),
}
METRICS = {
    "completion_s": "Completion time (sim s)",
    "path_m": "Travel distance (m)",
    "idle_s": "Idle time (sim s)",
    "recovery_count": "Nav2 recoveries",
    "translation_accel_rms_mps2": "RMS translation acceleration (m/s²)",
    "yaw_accel_rms_radps2": "RMS angular acceleration (rad/s²)",
    "sampled_clearance_m": "Minimum sampled clearance (m)",
    "monitor_active_transitions": "Observed software monitor activations",
    "protective_intervention_count": "Protective overrides per mission",
    "protective_intervention_s": "Time under protective override (s)",
}
INVALID_RECORDING = (OSError, McapError, ValueError, KeyError, TypeError, AttributeError, EOFError,
                     IndexError, OverflowError, struct.error, RuntimeError)


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=no_duplicate_keys)


def bounded_number(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def vector(value, size):
    return isinstance(value, list) and len(value) == size and all(bounded_number(v, -100, 100) for v in value)


def load_suite(path):
    suite = read_json(path)
    if suite["schema"] != 1 or not suite["scenarios"] or len(suite["scenarios"]) > 50:
        raise ValueError("Expected navigation suite schema 1 with 1–50 scenarios")
    for key, low, high in (
        ("max_sample_gap_s", 0.04, 1), ("min_clearance_m", 0.001, 5), ("goal_tolerance_m", .01, .5),
        ("robot_radius_m", .05, 1), ("idle_speed_mps", .001, .25), ("idle_yaw_radps", .001, .5),
    ):
        if not bounded_number(suite[key], low, high):
            raise ValueError(f"Invalid measurement limit {key}")
    ids = set()
    for scenario in suite["scenarios"]:
        name = scenario["id"]
        goals = scenario["goals"]
        if (not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", name) or name in ids
                or not vector(scenario["start"], 3) or not goals or len(goals) > 20
                or not all(vector(goal, 3) for goal in goals)
                or not isinstance(scenario["boxes"], list)
                or not all(vector(box, 4) and min(box[2:]) > 0 for box in scenario["boxes"])
                or not bounded_number(scenario["timeout_s"], 1, 150)
                or scenario["expected"] not in {"SUCCEEDED", "BLOCKED"}):
            raise ValueError(f"Invalid or duplicate scenario {name}")
        ids.add(name)
    return suite


def robot_sample(msg, stamp):
    p = msg.pose.pose.position
    q = msg.pose.pose.orientation
    velocity = msg.twist.twist
    x, y, vx, vy, omega = p.x, p.y, velocity.linear.x, velocity.linear.y, velocity.angular.z
    values = (x, y, vx, vy, omega, q.x, q.y, q.z, q.w)
    if any(not bounded_number(value, -1000, 1000) for value in values):
        raise ValueError("Non-finite or out-of-range simulator motion")
    if msg.header.frame_id != "world":
        raise ValueError("Gazebo motion must use the world frame")
    if not .99 <= math.hypot(q.x, q.y, q.z, q.w) <= 1.01:
        raise ValueError("Invalid orientation in Gazebo ground truth")
    heading = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
    return stamp, x, y, math.hypot(vx, vy), omega, heading


def trace_message(msg, receipt, origin, gap, label):
    data = json.loads(msg.data, object_pairs_hook=no_duplicate_keys)
    stamp = data["stamp_ns"]
    if type(stamp) is not int or stamp < 0 or abs(receipt - stamp) > gap * NANOSECONDS:
        raise ValueError(f"{label} and bag clocks differ")
    return (stamp - origin) / NANOSECONDS, data


def velocity_message(msg, receipt, origin, gap, topic):
    t = (receipt - origin) / NANOSECONDS
    if hasattr(msg, "header"):
        t = sample_time(msg.header, receipt, origin, gap, topic)
    command = msg.twist if hasattr(msg, "twist") else msg
    axes = (command.linear.x, command.linear.y, command.angular.z)
    if not all(math.isfinite(v) for v in axes):
        raise ValueError(f"Non-finite velocity command on {topic}")
    return t, *axes


def read_run(bag, max_gap):
    events, poses, moving, monitor, lidar = [], [], [], [], []
    commands, selector, applied, command_receipts = [], [], [], []
    origin, control_error = None, None
    telemetry = MissionTelemetry()

    def observe(topic, message_type, basis, stamp, receipt):
        telemetry.record(topic, message_type, basis, origin + round(stamp * NANOSECONDS), receipt)

    for signal, topic, message_type, receipt, msg in decoded_messages(load_capture(bag), SIGNALS, MESSAGE_TYPES):
        origin = receipt if origin is None else origin
        t = (receipt - origin) / NANOSECONDS
        if signal == "clock":
            stamp = msg.clock
            if stamp.sec < 0 or not 0 <= stamp.nanosec < NANOSECONDS:
                control_error = control_error or "Invalid ROS simulation clock timestamp"
                continue
            telemetry.record(topic, message_type, "clock_payload", stamp.sec * NANOSECONDS + stamp.nanosec, receipt)
        elif signal == "identity":
            timestamp, data = trace_message(msg, receipt, origin, max_gap, "Mission event")
            observe(topic, message_type, "event_stamp_ns", timestamp, receipt)
            data["_receipt_s"] = t
            events.append((timestamp, data))
        elif signal in {"truth", "obstacle"}:
            stamp = sample_time(msg.header, receipt, origin, max_gap, topic)
            (poses if signal == "truth" else moving).append(robot_sample(msg, stamp))
            observe(topic, message_type, "ros_header", stamp, receipt)
        elif signal == "scan":
            if not msg.ranges:
                raise ValueError("The recorded lidar sample contains no rays")
            stamp = sample_time(msg.header, receipt, origin, max_gap, topic)
            lidar.append((stamp, scan_field(msg)))
            observe(topic, message_type, "ros_header", stamp, receipt)
        elif signal == "monitor":
            if not 0 <= msg.action_type <= 4:
                raise ValueError("Unknown Collision Monitor action type")
            monitor.append((t, msg.action_type, msg.polygon_name))
            observe(topic, message_type, "mcap_log_time", t, receipt)
        else:
            try:
                if signal == "selector":
                    sample = trace_message(msg, receipt, origin, max_gap, "Selector")
                    selector.append(sample)
                    observe(topic, message_type, "event_stamp_ns", sample[0], receipt)
                elif signal == "filtered":
                    sample = velocity_message(msg, receipt, origin, max_gap, topic)
                    commands.append(sample)
                    command_receipts.append((sample[0], t))
                    basis = "ros_header" if hasattr(msg, "header") else "mcap_log_time"
                    observe(topic, message_type, basis, sample[0], receipt)
                elif signal == "applied":
                    if msg.header.frame_id != "base_link":
                        raise ValueError("Final actuator velocity has the wrong frame")
                    sample = velocity_message(msg, receipt, origin, max_gap, topic)
                    applied.append(sample)
                    observe(topic, message_type, "ros_header", sample[0], receipt)
            except (ValueError, KeyError, TypeError) as error:
                # A bad command channel withholds stop-source credit. The
                # independently measured mission and clearance still count.
                control_error = control_error or str(error)
    return events, poses, moving, monitor, lidar, commands, selector, applied, origin, command_receipts, control_error, telemetry


def validate_events(events, identity, scenario):
    if len(events) < 4 or events[0][1]["event"] != "start" or events[-1][1]["event"] != "end":
        raise ValueError("Mission start, goal, action result or end evidence is missing")
    if any(events[i][0] > events[i + 1][0] for i in range(len(events) - 1)):
        raise ValueError("Mission timestamps are out of order")
    if any(events[0][1].get(key) != value for key, value in identity.items()):
        raise ValueError("Capture identity does not match its configuration, fixture or trial")
    receipts = [event["_receipt_s"] for _, event in events]
    if receipts != sorted(receipts):
        raise ValueError("Mission action events were recorded out of order or outside the mission receipt window")
    legs = events[1:-1]
    if len(legs) % 2 or len(legs) // 2 > len(scenario["goals"]):
        raise ValueError("Unexpected goal/result sequence")
    results = []
    for index, ((sent_at, sent), (stamp, ended)) in enumerate(zip(legs[::2], legs[1::2])):
        status = ended.get("status")
        count = ended.get("recoveries")
        if (sent["event"] != "goal" or ended["event"] != "result" or sent["index"] != index
                or ended["index"] != index or status not in {"SUCCEEDED", "FAILED", "TIMEOUT", "CANCELED", "REJECTED"}
                or (results and results[-1]["status"] != "SUCCEEDED")
                or (count is not None and (type(count) is not int or count < 0))):
            raise ValueError("Invalid goal index, outcome or recovery count")
        results.append(dict(goal=index + 1, time_s=stamp - events[0][0], status=status,
                            recoveries=count, stamp=stamp, sent_at=sent_at))
    if results[-1]["status"] == "SUCCEEDED" and len(results) != len(scenario["goals"]):
        raise ValueError("Action result evidence ends before the last goal")
    return results


def window(rows, start, end, gap, label):
    rows = sorted(rows, key=lambda row: row[0])
    times = [row[0] for row in rows]
    lower = max(0, bisect_left(times, start) - 1)
    upper = min(len(rows), bisect_left(times, end) + 1)
    rows = rows[lower:upper]
    if (len(rows) < 3 or rows[0][0] > start or rows[-1][0] < end
            or any(not 0 < b[0] - a[0] <= gap for a, b in zip(rows, rows[1:]))):
        raise ValueError(f"{label} has missing, duplicate or gapped samples in the mission window")
    return rows


def closest_sample(rows, times, stamp):
    i = bisect_left(times, stamp)
    if i == 0 or (i < len(times) and times[i] - stamp < stamp - times[i - 1]):
        return rows[i]
    return rows[i - 1]


def box_clearance(x, y, box):
    cx, cy, width, height = box
    dx, dy = abs(x - cx) - width / 2, abs(y - cy) - height / 2
    return math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0)


def obstacle_encounter(rows, moving, start, end, size, radius):
    """Require simultaneous proximity in the crossing aisle during the mission."""
    poses = [r for r in moving if start <= r[0] <= end]
    if not poses or not min(r[2] for r in poses) < -0.25 < 0.25 < max(r[2] for r in poses):
        return False
    stamps = [r[0] for r in poses]
    # A moving pallet must enter the robot's near field. A crossing in an
    # empty aisle, before arrival or after departure, exercises no interaction.
    for t, x, y, *_ in rows:
        if start <= t <= end:
            obj = closest_sample(poses, stamps, t)
            if abs(obj[2]) <= size[3] / 2 + radius and math.dist((x,y), obj[1:3]) <= 1.0:
                return True
    return False


def motion_metrics(rows, start, end, geometry, moving, suite):
    clearance = []
    mt = [row[0] for row in moving]
    for t, x, y, *_ in rows:
        distances = [box_clearance(x, y, box) for box in geometry["static_boxes"]]
        if moving:
            _, mx, my, _, _, heading = closest_sample(moving, mt, t)
            dx, dy = x - mx, y - my
            local_x = math.cos(heading) * dx + math.sin(heading) * dy
            local_y = -math.sin(heading) * dx + math.cos(heading) * dy
            distances.append(box_clearance(local_x, local_y, [0, 0, *geometry["moving_box"][2:]]))
        clearance.append((t - start, min(distances) - suite["robot_radius_m"], x, y))
    path = idle = translation = rotation = duration = 0.0
    timeline = []
    for a, b in zip(rows, rows[1:]):
        step = b[0] - a[0]
        overlap = min(b[0], end) - max(a[0], start)
        if overlap <= 0:
            continue
        path += math.dist(a[1:3], b[1:3]) * overlap / step
        accel, yaw_accel = (b[3] - a[3]) / step, (b[4] - a[4]) / step
        translation += accel ** 2 * overlap
        rotation += yaw_accel ** 2 * overlap
        if max(a[3], b[3]) < suite["idle_speed_mps"] and max(abs(a[4]), abs(b[4])) < suite["idle_yaw_radps"]:
            idle += overlap
        duration += overlap
        timeline.append([min(b[0], end) - start, b[1], b[2], b[3], accel])
    value, stamp, nearest_x, nearest_y = min((d, t, x, y) for t, d, x, y in clearance if 0 <= t <= end - start)
    thin = max(1, math.ceil(len(timeline) / 650))
    obstacle_points = [(t - start, x, y) for t, x, y, *_ in moving if start <= t <= end]
    obstacle_step = max(1, math.ceil(len(obstacle_points) / 350))
    return {
        "moving_obstacle_timeline": obstacle_points[::obstacle_step] + obstacle_points[-1:],
        "path_m": path, "idle_s": idle, "translation_accel_rms_mps2": math.sqrt(translation / duration),
        "yaw_accel_rms_radps2": math.sqrt(rotation / duration), "sampled_clearance_m": value,
        "sampled_clearance_time_s": stamp, "sampled_clearance_position_m": [nearest_x, nearest_y],
        "timeline": timeline[::thin] + timeline[-1:],
    }


def assess_trial(root, base, scenario, suite, role, trial, hashes):
    outcome = {"status": "UNKNOWN", "expectation_met": None, "reasons": [],
               "separate_protection_observed": False, "metrics": {}, "files_sha256": {}}
    try:
        trial_root = root / base
        fixture = trial_root / "fixture"
        fixture_hashes = {name: digest(fixture / name) for name in FIXTURE_FILES if (fixture / name).is_file()}
        outcome["files_sha256"].update({f"fixture/{name}": sha for name, sha in fixture_hashes.items()})
        bag = bundle_input(trial_root, "bag")
        outcome["files_sha256"].update(fingerprints(bag)["files_sha256"])
        if set(fixture_hashes) != set(FIXTURE_FILES):
            raise ValueError("The scenario fixture is incomplete")
        geometry = read_json(fixture / "geometry.json")
        boxes = geometry["static_boxes"]
        expected_boxes = WAREHOUSE_WALLS + scenario["boxes"] + (
            [scenario["unmapped_box"]] if "unmapped_box" in scenario else [])
        moving_box = geometry["moving_box"]
        if boxes != expected_boxes:
            raise ValueError("Recorded static geometry differs from the scenario")
        if moving_box != scenario.get("moving_box") or (moving_box and not vector(moving_box, 4)):
            raise ValueError("Moving obstacle differs from its scenario")
        gap = suite["max_sample_gap_s"]
        (events, poses, moving, monitor, lidar, commands, selector, applied, origin,
         command_receipts, control_error, telemetry) = read_run(bag, gap)
        identity = dict(role=role, trial=trial, scenario=scenario["id"], suite_sha256=hashes["suite.json"],
                        config_sha256=hashes[f"{role}.yaml"], geometry_sha256=fixture_hashes["geometry.json"])
        results = validate_events(events, identity, scenario)
        start, end = events[0][0], events[-1][0]
        start_ns, end_ns = (origin + round(t * NANOSECONDS) for t in (start, end))
        outcome["telemetry"] = telemetry.assess(start_ns, end_ns, gap, bool(moving_box))
        if not 0 < end - start <= scenario["timeout_s"] + 5:
            raise ValueError("Mission duration exceeds its watchdog allowance")
        rows = window(poses, start, end, gap, "Robot ground truth")
        obstacle_rows = window(moving, start, end, gap, "Obstacle ground truth") if moving_box else []
        status = results[-1]["status"]
        if obstacle_rows and not obstacle_encounter(rows, obstacle_rows, start, end, moving_box, suite["robot_radius_m"]):
            raise ValueError("Moving-obstacle conflict was not exercised inside the mission window")
        metrics = motion_metrics(rows, start, end, geometry, obstacle_rows, suite)
        if moving_box:
            try:
                outcome["crossing_diagnostics"] = diagnose(bag, rows, obstacle_rows, start, end, origin, gap,
                                                            moving_box, metrics["sampled_clearance_time_s"])
            except INVALID_RECORDING as error:
                outcome["diagnostic_error"] = str(error)
        times = [row[0] for row in rows]
        first = closest_sample(rows, times, start)
        if math.dist(first[1:3], scenario["start"][:2]) > 0.08:
            raise ValueError("Ground truth starts outside the configured spawn tolerance")
        yaw_tolerance = suite.get("goal_yaw_tolerance_rad", .35)
        pose_stamps = telemetry.timestamps("/truth/robot", start_ns, end_ns)
        goal_rows = [row for row in rows if origin + round(row[0] * NANOSECONDS) in pose_stamps]
        goal_times = [row[0] for row in goal_rows]
        for result, goal in zip(results, scenario["goals"]):
            stamp, sent_at = result.pop("stamp"), result.pop("sent_at")
            index = bisect_right(goal_times, stamp) - 1
            point = goal_rows[index] if index >= 0 and goal_times[index] >= max(sent_at, stamp - gap) else None
            result["goal_pose_at_s"] = None if point is None else point[0] - start
            result["goal_error_m"] = None if point is None else math.dist(point[1:3], goal[:2])
            result["goal_heading_error_rad"] = None if point is None else abs(math.remainder(point[5] - goal[2], math.tau))
        successes = [r for r in results if r["status"] == "SUCCEEDED"]
        missing_goal_pose = any(r["goal_error_m"] is None for r in successes)
        reached = not missing_goal_pose and all(
            r["goal_error_m"] <= suite["goal_tolerance_m"] and r["goal_heading_error_rad"] <= yaw_tolerance
            for r in successes)
        successful = status == "SUCCEEDED" and reached and end - start <= scenario["timeout_s"]
        blocked = (None if not goal_rows else status in {"FAILED", "TIMEOUT"} and
                   math.dist(goal_rows[-1][1:3], scenario["goals"][-1][:2]) > suite["goal_tolerance_m"])
        recovery_counts = [r["recoveries"] for r in results]
        metrics.update(completion_s=results[-1]["time_s"] if successful else None,
                       recovery_count=None if None in recovery_counts else sum(recovery_counts),
                       monitor_active_transitions=sum(start <= t <= end and action != 0 for t, action, _ in monitor)
                       if any(start <= t <= end for t, _, _ in monitor) else None)
        outcome.update(status=status if status != "SUCCEEDED" or successful else "GOAL_CRITERIA_FAILED",
                       expectation_met=successful if scenario["expected"] == "SUCCEEDED" else blocked,
                       goals=results, metrics=metrics,
                       monitor_events=[(t - start, action, zone) for t, action, zone in monitor if start <= t <= end])
        try:
            if missing_goal_pose:
                if status == "SUCCEEDED":
                    outcome["status"] = "UNKNOWN"
                    outcome["expectation_met"] = None
                raise ValueError("Successful goal lacks a recent ground-truth pose before its action result")
            if blocked is None and scenario["expected"] == "BLOCKED":
                raise ValueError("No in-window ground-truth pose to assess the blocked goal")
            if not any(start <= sent <= end and start <= received <= end for sent, received in command_receipts):
                raise ValueError("No Nav2 drive command was recorded during the mission")
            if not any(start <= t <= end for t, _ in lidar):
                raise ValueError("No lidar sample was captured inside the mission")
            window(lidar, start, end, gap, "Lidar")
        except ValueError as error:
            if outcome["expectation_met"] is not False:
                outcome["expectation_met"] = None
            metrics["completion_s"] = None
            outcome["reasons"].append(str(error))
        try:
            if control_error:
                raise ValueError(control_error)
            marker = events[0][1]
            resolved = trial_root / "resolved.json"
            if not resolved.is_file() or not selector or not applied:
                raise ValueError("Missing mandatory mission selector, actuator or resolved parameter evidence")
            if outcome["telemetry"]["reasons"]:
                raise ValueError("; ".join(outcome["telemetry"]["reasons"]))
            resolved_digest = digest(resolved)
            outcome["files_sha256"]["resolved.json"] = resolved_digest
            selector_hash = read_json(root / "runtime.json")["source_sha256"]["examples/navigation/protection.py"]
            if (marker.get("selector_sha256") != selector_hash or marker.get("resolved_sha256") != resolved_digest
                    or marker.get("seed") != 2028000 + trial
                    or "<topic>/verification/applied</topic>" not in (fixture / "robot.sdf.xacro").read_text()):
                raise ValueError("Mission seed, selector, actuator route or resolved parameters differ from evidence")
            resolved_values = read_json(resolved)
            if not all(isinstance(resolved_values.get(node), dict) and resolved_values[node]
                       for node in ("controller_server", "collision_monitor", "velocity_smoother", "planner_server")):
                raise ValueError("Missing active controller parameter snapshots")
            protection = verify_protection(selector, applied, commands, lidar, start, end, origin,
                                           [scenario["id"], role, trial, identity["config_sha256"]])
            metrics.update(protective_intervention_count=protection["intervention_count"],
                           protective_intervention_s=protection["intervention_s"])
            outcome.update(protection=protection, separate_protection_observed=True, seed=marker["seed"])
            if protection["status"] == "HOLD":
                outcome["protection_reason"] = "Stop initiator is INDETERMINATE within clock uncertainty"
        except (ValueError, OSError, KeyError, TypeError) as error:
            outcome["protection_reason"] = str(error)
        if metrics["sampled_clearance_m"] < suite["min_clearance_m"]:
            outcome["reasons"].append("Sampled clearance breached the configured limit")
            outcome["clearance_decision"] = "BLOCK"
        else:
            outcome["clearance_decision"] = "HOLD" if outcome["reasons"] else "PASS"
    except INVALID_RECORDING as error:
        outcome["reasons"].append(str(error))
        outcome["clearance_decision"] = "HOLD"
    return outcome


def summarize(scenario, trials):
    complete = all(run["expectation_met"] is not None for pair in trials for run in pair.values())
    counts = {role: {status: sum(pair[role]["status"] == status for pair in trials)
                     for status in sorted({pair[role]["status"] for pair in trials})} for role in ROLES}
    metrics = {}
    if scenario["expected"] == "SUCCEEDED":
        # Publish paired deltas for groups with complete, successful trials only.
        for name in METRICS:
            values = {role: [pair[role]["metrics"].get(name) for pair in trials] for role in ROLES}
            if all(v is not None for row in values.values() for v in row) and all(
                    pair[role]["expectation_met"] for pair in trials for role in ROLES):
                deltas = [b - a for a, b in zip(values["baseline"], values["candidate"])]
                metrics[name] = {**{role: median(row) for role, row in values.items()},
                                 "paired_delta_median": median(deltas), "paired_delta_range": [min(deltas), max(deltas)]}
    candidate_fail = any(pair["candidate"]["expectation_met"] is False for pair in trials)
    baseline_fail = any(pair["baseline"]["expectation_met"] is False for pair in trials)
    if not complete:
        outcome = "INSUFFICIENT EVIDENCE"
    elif candidate_fail and not baseline_fail:
        outcome = "CANDIDATE REGRESSION"
    elif candidate_fail or baseline_fail:
        outcome = "REVIEW MISSION OUTCOMES"
    elif not metrics:
        outcome = "EXPECTED OUTCOMES"
    elif len(trials) < 2:
        outcome = "ONE PAIR"
    elif metrics["completion_s"]["paired_delta_range"][1] < 0:
        outcome = "FASTER IN EACH RECORDED PAIR"
    elif metrics["completion_s"]["paired_delta_range"][0] > 0:
        outcome = "SLOWER IN EACH RECORDED PAIR"
    else:
        outcome = "MIXED OR TIED COMPLETION TIMES"
    success_rate = {role: counts[role].get("SUCCEEDED", 0) / len(trials)
                    if complete and scenario["expected"] == "SUCCEEDED" else None for role in ROLES}
    return {"id": scenario["id"], "expected": scenario["expected"], "outcome": outcome,
            "action_outcomes": counts, "success_rate": success_rate, "metrics": metrics, "trials": trials}


def yaml_config(path):
    try:
        config = yaml.safe_load(path.read_bytes())
        if not isinstance(config, dict):
            raise ValueError("expected a YAML mapping")
        # Use JSON-compatible values in reports and reject recursive YAML aliases.
        return json.loads(json.dumps(config, allow_nan=False))
    except (ValueError, TypeError, RecursionError, yaml.YAMLError) as error:
        raise ValueError(f"Invalid Nav2 configuration {path.name}: {error}") from error


def parameter_diff(baseline, candidate, prefix=()):
    if isinstance(baseline, dict) and isinstance(candidate, dict):
        for key in sorted(baseline.keys() | candidate.keys()):
            if key not in baseline or key not in candidate:
                yield dict(path=[*prefix, key], baseline=baseline.get(key), candidate=candidate.get(key),
                           change="added" if key not in baseline else "removed")
            else:
                yield from parameter_diff(baseline[key], candidate[key], (*prefix, key))
    elif type(baseline) is not type(candidate) or baseline != candidate:
        yield dict(path=list(prefix), baseline=baseline, candidate=candidate, change="modified")


def evaluate_suite(root, stop_result=None, plan=None):
    suite = load_suite(root / "suite.json")
    repeats = int((root / "repeats").read_text())
    if not 1 <= repeats <= 99:
        raise ValueError("Repeat count must be between 1 and 99")
    inputs = {file: digest(root / file) for file in ("suite.json", "baseline.yaml", "candidate.yaml", "runtime.json", "repeats")}
    runtime = read_json(root / "runtime.json")
    configurations = {role: yaml_config(root / f"{role}.yaml") for role in ROLES}
    changes = list(parameter_diff(**configurations))
    scenarios = []
    issues = []
    if not runtime.get("git_revision") or not runtime.get("image_id") or not runtime.get("source_sha256"):
        issues.append("Runtime software revision, source digests or image identity missing")
    blocked = False
    for scenario in suite["scenarios"]:
        trials = []
        reference_fixture = None
        fixture_mismatch = False
        for number in range(1, repeats + 1):
            pair = {}
            for role in ROLES:
                key = Path(scenario["id"]) / str(number) / role
                row = assess_trial(root, key, scenario, suite, role, number, inputs)
                files = {name: sha for name, sha in row["files_sha256"].items() if name.startswith("fixture/")}
                if files:
                    if reference_fixture is not None and files != reference_fixture:
                        issues.append(f"{key.as_posix()}: scenario fixture differs across captures")
                        fixture_mismatch = True
                    reference_fixture = reference_fixture or files
                if row["clearance_decision"] != "PASS":
                    issues.append(f"{key.as_posix()}: {row['clearance_decision']} · {'; '.join(row['reasons'])}")
                blocked |= row["clearance_decision"] == "BLOCK"
                if row["expectation_met"] is False:
                    issues.append(f"{key.as_posix()}: FAIL · required mission outcome {scenario['expected']}, observed {row['status']}")
                    blocked = True
                if row["separate_protection_observed"]:
                    resolved = read_json(root / key / "resolved.json")
                    for diff in changes:
                        path = diff["path"]
                        if "ros__parameters" not in path:
                            row["protection_reason"] = "Unmapped runtime parameter " + ".".join(path)
                            break
                        i = path.index("ros__parameters")
                        node, param = "/".join(path[:i]), ".".join(path[i+1:])
                        if param not in resolved.get(node, {}) or resolved[node][param] != diff[role]:
                            row["protection_reason"] = "Could not corroborate active runtime parameter " + ".".join(path)
                            break
                if not row["separate_protection_observed"] or row.get("protection_reason"):
                    issues.append(f"{key.as_posix()}: HOLD · {row.get('protection_reason', 'Incomplete mission protection evidence')}")
                row["verdict"] = ("FAIL" if row["clearance_decision"] == "BLOCK" or row["expectation_met"] is False else
                                  "HOLD" if row["clearance_decision"] != "PASS" or row["expectation_met"] is None or
                                  row.get("protection_reason") or not row["separate_protection_observed"] else "PASS")
                pair[role] = row
            if all(row["separate_protection_observed"] for row in pair.values()):
                before, after = (pair[role]["protection"] for role in ROLES)
                for field in ("intervention_count", "intervention_s", "interventions_per_min"):
                    after["paired_delta_" + field] = after[field] - before[field]
                if scenario["id"] in {"straight", "static-obstacle"} and after["intervention_count"] > before["intervention_count"]:
                    issues.append(f"{key.as_posix()}: FAIL · increased protective interventions on control mission")
                    pair["candidate"]["verdict"] = "FAIL"
                    blocked = True
            trials.append(pair)
        summary = summarize(scenario, trials)
        summary["static_boxes"] = WAREHOUSE_WALLS + scenario["boxes"] + (
            [scenario["unmapped_box"]] if "unmapped_box" in scenario else [])
        if fixture_mismatch:
            summary.update(outcome="INSUFFICIENT EVIDENCE", metrics={}, success_rate=dict.fromkeys(ROLES))
        scenarios.append(summary)
    if stop_result is not None and stop_result["decision"] != "PASS":
        issues.append(f"Linked stop-source comparison returned {stop_result['decision']}")
        blocked |= stop_result["decision"] == "BLOCK"
    if plan is None:
        issues.append("A requirement catalog is needed to identify physical retests")
    elif plan["decision"] == "REVIEW":
        issues.append("The retest catalog has unresolved configuration impacts")
    decision = "BLOCK" if blocked else "HOLD" if issues else "PASS"
    expected_outcomes = all(pair[role]["expectation_met"] is True for scenario in scenarios
                            for pair in scenario["trials"] for role in ROLES)
    readiness = ("READY FOR PHYSICAL REVIEW" if decision == "PASS" and expected_outcomes
                 else "ENGINEERING REVIEW REQUIRED")
    return dict(schema=2, verdict={"BLOCK": "FAIL"}.get(decision, decision), mode="navigation", tool_version=__version__, decision=decision,
                exit_code={"PASS": 0, "BLOCK": 1, "HOLD": 2}[decision], reasons=issues, inputs_sha256=inputs,
                runtime=runtime, repeats=repeats, scenarios=scenarios,
                limits={key: value for key, value in suite.items() if key not in {"scenarios", "schema"}},
                config_diff=changes, retest_plan=plan, stop_result=stop_result,
                physical_review=readiness)
