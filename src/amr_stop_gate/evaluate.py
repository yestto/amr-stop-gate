# SPDX-License-Identifier: Apache-2.0

import math
from bisect import bisect_left, bisect_right
from dataclasses import astuple

from .recording import Recording

EPS = 1e-8
SPEED_WINDOW_S = 0.10


def covered(rows, start, end, max_gap, label):
    nearby = [row for row in rows if start - max_gap - EPS <= row[0] <= end + max_gap + EPS]
    times = [row[0] for row in nearby]
    if any(right <= left for left, right in zip(times, times[1:])):
        raise ValueError(f"{label} measurements are out of order or duplicated")
    left = bisect_right(times, start + EPS) - 1
    right = bisect_left(times, end - EPS)
    if left < 0 or right >= len(times):
        raise ValueError(f"{label} does not cover the observation window")
    for a, b in zip(times[left:right], times[left + 1:right + 1]):
        if b - a > max_gap + EPS:
            raise ValueError(f"{label} gap of {b - a:.3f} s from {a:.3f} s")
    return nearby[left:right + 1]


def interpolate(times, values, stamp):
    right = bisect_left(times, stamp)
    if right == 0:
        return values[0]
    if right == len(times):
        return values[-1]
    left = right - 1
    return values[left] + (values[right] - values[left]) * (stamp - times[left]) / (times[right] - times[left])


def sustained_stop(times, xs, ys, start, brake, end, stop_speed, dwell):
    traveled = [0.0]
    for x0, y0, x1, y1 in zip(xs, ys, xs[1:], ys[1:]):
        traveled.append(traveled[-1] + math.hypot(x1 - x0, y1 - y0))
    first = max(brake, start + SPEED_WINDOW_S)
    # Windowed path speed is piecewise linear. Its extrema can occur
    # when either end of the window crosses a pose sample.
    stamps = {first, end}
    for stamp in times:
        for boundary in (stamp, stamp + SPEED_WINDOW_S):
            if first < boundary < end:
                stamps.add(boundary)
    quiet_since = None
    for stamp in sorted(stamps):
        distance = (interpolate(times, traveled, stamp)
                    - interpolate(times, traveled, stamp - SPEED_WINDOW_S))
        if distance > stop_speed * SPEED_WINDOW_S + EPS:
            quiet_since = None
        elif quiet_since is None:
            quiet_since = stamp
    if quiet_since is not None and end - quiet_since + EPS >= dwell:
        return min(end, quiet_since + dwell)
    return None


def forward_edge(x, yaw, policy):
    return (x + policy["half_length_m"] * abs(math.cos(yaw))
            + policy["half_width_m"] * abs(math.sin(yaw)))


def assess(recording: Recording, p: dict) -> dict:
    speed = p["approach_speed_mps"]
    tolerance = p["speed_tolerance_mps"]
    start = next((t for t, v in recording.requested if abs(v - speed) <= tolerance), None)
    if start is None:
        return {"status": "INVALID", "reasons": ["The configured upstream approach command is missing."]}
    end = start + p["observation_s"]
    try:
        return assess_window(recording, p, start, end)
    except ValueError as error:
        return {"status": "INVALID", "reasons": [str(error)], "window_s": [start, end]}


def assess_window(recording, p, start, end):
    poses = covered([astuple(pose) for pose in recording.pose], start, end, p["max_pose_gap_s"], "Ground truth")
    scans = covered(recording.scan, start, end, p["max_scan_gap_s"], "Lidar")
    requested = covered(recording.requested, start, end, p["max_command_gap_s"], "Requested command")
    filtered = covered(recording.filtered, start, end, p["max_command_gap_s"], "Filtered command")
    if any(abs(v - p["approach_speed_mps"]) > p["speed_tolerance_mps"] for t, v in requested if t < end - EPS):
        raise ValueError("Upstream command did not maintain the agreed approach speed")
    times, xs, ys, yaws = map(list, zip(*poses))
    if any(abs(y) > p["max_lateral_m"] or abs(yaw) > p["max_yaw_rad"] for y, yaw in zip(ys, yaws)):
        raise ValueError("Robot left the configured straight-aisle envelope")
    front = [forward_edge(x, yaw, p) for x, yaw in zip(xs, yaws)]
    gaps = [b - a for a, b in zip(times, times[1:])]
    error = p["clearance_error_m"]
    max_speed = p["max_front_speed_mps"]
    if any(abs(b - a) > max_speed * dt + 2 * error + EPS for a, b, dt in zip(front, front[1:], gaps)):
        raise ValueError("Ground truth is inconsistent with the configured front-edge speed bound")
    observed = [(t, p["target_front_x_m"] - edge) for t, edge in zip(times, front) if start <= t <= end]
    if not observed:
        raise ValueError("No ground truth samples lie inside the observation window")
    worst_t, sample_min = min(observed, key=lambda item: item[1])
    # Boundary samples may lie just outside the window. They support the lower
    # bound, while only samples inside the window can establish a violation.
    lower = p["target_front_x_m"] - max(front) - max_speed * max(gaps) / 2 - error
    upper = sample_min + error
    result = {
        "window_s": [start, end],
        "start_x_m": interpolate(times, xs, start),
        "minimum_sampled_clearance_m": sample_min,
        "minimum_clearance_time_s": worst_t,
        "clearance_bounds_m": [lower, upper],
    }
    reference = p["reference_range_m"]
    scans = [(t, distance) for t, distance in scans if start <= t <= end]
    if not scans or any(distance is None for _, distance in scans):
        raise ValueError("Forward lidar observations are missing or outside the sensor range")
    if scans[0][1] <= reference:
        raise ValueError("Recording starts inside the lidar challenge")
    trigger = next((t for t, distance in scans if distance <= reference), None)
    if trigger is None:
        estimate = p["target_front_x_m"] - max(xs) - p["sensor_x_m"]
        if estimate <= reference + p["range_agreement_m"]:
            raise ValueError("Lidar did not confirm the reference crossing suggested by ground truth")
        return dict(result, status="NOT_EXERCISED", reasons=["The obstacle never reached the lidar reference."])
    trigger_range = next(distance for t, distance in scans if t == trigger)
    geometric_range = p["target_front_x_m"] - interpolate(times, xs, trigger) - p["sensor_x_m"]
    if abs(geometric_range - trigger_range) > p["range_agreement_m"]:
        raise ValueError(f"Lidar and fixture geometry disagree at {trigger:.3f} s")
    if end - trigger + EPS < p["max_request_delay_s"] + SPEED_WINDOW_S + p["stop_dwell_s"]:
        raise ValueError("Observation window ends before the response deadline and stop dwell can be checked")
    result["reference_time_s"] = trigger
    result["clearance_at_reference_m"] = p["target_front_x_m"] - interpolate(times, front, trigger)

    moving = next((t for t, v in filtered if t >= start - EPS and v > 0.0), None)
    brake = next((t for t, v in filtered if moving is not None and t > moving and t <= end
                  and v == 0.0), None)
    failures = []
    if upper < p["min_clearance_m"]:
        failures.append("Measured clearance fell below the acceptance limit.")
    if brake is None:
        failures.append("No filtered stop command followed approach motion.")
    else:
        result["stop_command_time_s"] = brake
        result["clearance_at_stop_command_m"] = p["target_front_x_m"] - interpolate(times, front, brake)
        result["reference_to_stop_command_s"] = brake - trigger
        result["post_command_forward_travel_m"] = max(
            0.0, max((pose[1] for pose in poses if brake <= pose[0] <= end), default=interpolate(times, xs, brake))
            - interpolate(times, xs, brake)
        )
        if brake - trigger > p["max_request_delay_s"] + EPS:
            failures.append("Filtered stop command arrived after the response deadline.")
        if any(v != 0.0 for t, v in filtered if brake < t <= end):
            failures.append("Filtered velocity resumed while the approach request remained active.")
        stop = sustained_stop(times, xs, ys, start, brake, end, p["stop_speed_mps"], p["stop_dwell_s"])
        if stop is None:
            failures.append("Ground truth did not demonstrate a sustained stop in the observation window.")
        else:
            result["stop_confirmed_time_s"] = stop
    if failures:
        return dict(result, status="FAIL", reasons=failures)
    if lower < p["min_clearance_m"]:
        return dict(result, status="INVALID", reasons=["Sampling and measurement bounds straddle the clearance limit."])
    return dict(result, status="PASS", reasons=[])


def clearance_loss_breakdown(baseline, candidate):
    fields = ("reference_time_s", "stop_command_time_s", "minimum_clearance_time_s",
              "clearance_at_reference_m", "clearance_at_stop_command_m", "minimum_sampled_clearance_m")
    for run in (baseline, candidate):
        if (any(name not in run for name in fields)
                or not run["reference_time_s"] <= run["stop_command_time_s"] <= run["minimum_clearance_time_s"]):
            return None

    b_ref, c_ref = baseline["clearance_at_reference_m"], candidate["clearance_at_reference_m"]
    b_command, c_command = baseline["clearance_at_stop_command_m"], candidate["clearance_at_stop_command_m"]
    b_min, c_min = baseline["minimum_sampled_clearance_m"], candidate["minimum_sampled_clearance_m"]
    return {
        "difference_at_reference": b_ref - c_ref,
        "extra_travel_before_stop_command": (c_ref - c_command) - (b_ref - b_command),
        "extra_travel_after_stop_command": (c_command - c_min) - (b_command - b_min),
        "total_sampled_clearance_loss": b_min - c_min,
    }


def compare(baseline, candidate, p):
    reasons = [f"{role}: {reason}" for role, run in (("Baseline", baseline), ("Candidate", candidate))
               for reason in run["reasons"]]
    statuses = {baseline["status"], candidate["status"]}
    start_b, start_c = baseline.get("start_x_m"), candidate.get("start_x_m")
    if start_b is not None and start_c is not None and abs(start_c - start_b) > p["max_start_x_delta_m"]:
        return "HOLD", 2, ["Starting positions differ more than the policy permits.", *reasons], None
    b, c = baseline.get("clearance_bounds_m"), candidate.get("clearance_bounds_m")
    delta = [c[0] - b[1], c[1] - b[0]] if b is not None and c is not None else None
    if "FAIL" in statuses:
        return "BLOCK", 1, reasons, delta
    if statuses != {"PASS"}:
        return "HOLD", 2, reasons, delta
    limit = -p["max_clearance_loss_m"]
    if delta[1] < limit:
        return "BLOCK", 1, ["Candidate exceeded the allowed clearance loss."], delta
    if delta[0] < limit:
        return "HOLD", 2, ["Clearance loss cannot be resolved against the regression limit."], delta
    return "PASS", 0, [], delta
