# SPDX-License-Identifier: Apache-2.0
"""Corroborate a final command selector's CSV export against an independent ROS recording."""

import csv
import math
import re
from dataclasses import dataclass

from .bag import load_capture
from .evaluate import EPS, SPEED_WINDOW_S, covered, forward_edge
from .recording import NANOSECONDS, decoded_messages, sample_time

HEADER = ["run_id", "config_sha256", "sequence", "time_ns", "software_mps", "selected", "applied_mps"]
MAX_TRACE_BYTES = 8 * 1024 * 1024
SOURCES = ("software", "protection")


@dataclass(frozen=True)
class Decision:
    t: float
    seq: int
    software: float
    selected: str
    applied: float


def read_decisions(path, origin):
    if path.stat().st_size > MAX_TRACE_BYTES:
        raise ValueError("Controller CSV exceeds 8 MiB.")
    rows = []
    identity = None
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != HEADER:
            raise ValueError("Controller CSV is missing the version 1 column header.")
        for fields in reader:
            if len(fields) != len(HEADER):
                raise ValueError(f"Controller CSV row {reader.line_num} has missing or extra fields.")
            run_id, config, seq, stamp, software, selected, applied = fields
            if not re.fullmatch(r"[0-9a-f]{32}", run_id) or not re.fullmatch(r"[0-9a-f]{64}", config):
                raise ValueError("Invalid run ID or configuration digest in controller CSV.")
            key = f"{run_id}:{config}"
            if identity is not None and key != identity:
                raise ValueError("Controller identity changes within a run.")
            identity = key
            sequence, ns = int(seq), int(stamp)
            if sequence < 0 or not 0 <= ns < 2**64:
                raise ValueError("Invalid controller sequence or timestamp.")
            row = Decision((ns - origin) / NANOSECONDS, sequence, float(software), selected, float(applied))
            if (selected not in SOURCES or not all(math.isfinite(v) and v >= 0 for v in (row.software, row.applied))
                    or row.applied != (row.software if selected == "software" else 0.0)):
                raise ValueError("Selected source contradicts the controller input or applied command.")
            if rows and (row.seq != rows[-1].seq + 1 or row.t <= rows[-1].t):
                raise ValueError("Controller decisions have a sequence gap or unordered timestamps.")
            rows.append(row)
    if not rows:
        raise ValueError("Controller decisions are missing.")
    return identity, rows


def source_channels(capture, rule, policy, origin, identity):
    signals = {rule["identity_topic"]: "identity", rule["software_topic"]: "software"}
    software, markers = [], []
    observed_type = None
    for role, topic, msg_type, stamp, msg in decoded_messages(load_capture(capture), signals):
        t = (stamp - origin) / NANOSECONDS
        if role == "identity":
            if msg.data != identity:
                raise ValueError("The recording and controller CSV identify different runs or configurations.")
            markers.append((t, msg.data))
            continue
        if observed_type is not None and observed_type != msg_type:
            raise ValueError("Software command type changed during the capture.")
        observed_type = msg_type
        if msg_type.endswith("TwistStamped"):
            sample_time(msg.header, stamp, origin, policy["max_stamp_lag_s"], topic)
            if msg.header.frame_id not in ("", policy["body_frame"]):
                raise ValueError("Software command uses a different body frame.")
            msg = msg.twist
        if not math.isfinite(msg.linear.x) or any(v != 0 for v in (
                msg.linear.y, msg.linear.z, msg.angular.x, msg.angular.y, msg.angular.z)):
            raise ValueError("Invalid straight-line software command in recording.")
        software.append((t, msg.linear.x))
    return software, markers


def stop_transition(rows, start, end, policy, label):
    window = covered(rows, start, end, policy["max_command_gap_s"], label)
    window = [sample for sample in window if sample[0] <= end]
    speed = policy["approach_speed_mps"]
    tolerance = policy["speed_tolerance_mps"]
    if abs(window[0][1] - speed) > tolerance:
        raise ValueError(f"{label} does not show the agreed approach before the challenge.")
    stop = None
    for t, v in window:
        if v == 0:
            if stop is None:
                stop = t
        elif abs(v - speed) > tolerance or stop is not None:
            raise ValueError(f"{label} departs from the single forward-to-stop test.")
    return stop


def motion_interval(poses, start, end, reference, policy):
    """Bound mean forward motion using actual samples wholly inside this interval."""
    samples = [pose for pose in poses if start <= pose.t <= end]
    if len(samples) < 2:
        return None
    first, last = samples[0], samples[-1]
    travel = forward_edge(last.x, last.yaw, policy) - forward_edge(first.x, first.yaw, policy)
    lower = travel - 2 * policy["clearance_error_m"]
    duration = last.t - first.t
    return {"sample_window_s": [first.t - reference, last.t - reference],
            "lower_travel_m": lower, "above_rest": lower > policy["stop_speed_mps"] * duration + EPS}


def assess_source(path, csv_path, recording, run, policy, build):
    rule = policy["stop_source"]
    if not csv_path.is_file():
        raise ValueError("Controller CSV is missing. Supply the final command selector export for this run.")
    if "reference_time_s" not in run or run.get("stop_confirmed_time_s") is None:
        raise ValueError("The recording must establish the lidar reference and independently observed rest.")
    origin = recording.time_origin_ns
    identity, rows = read_decisions(csv_path, origin)
    run_id, config = identity.split(":")
    if build.startswith("sha256:") and build != f"sha256:{config}":
        raise ValueError("The controller configuration differs from the supplied build digest.")
    software, markers = source_channels(path, rule, policy, origin, identity)
    reference = run["reference_time_s"]
    start = reference - policy["max_command_gap_s"]
    end = run["window_s"][1]
    covered(markers, start, end, policy["max_command_gap_s"], "Recorded run identity")
    observations = []
    for label, exported, captured in (
            ("Applied command", [(r.t, r.applied) for r in rows], recording.filtered),
            ("Software command", [(r.t, r.software) for r in rows], software)):
        event = stop_transition(exported, start, end, policy, "Exported " + label.lower())
        received = stop_transition(captured, start, end, policy, "Recorded " + label.lower())
        if ((event is None) != (received is None) or
                (event is not None and abs(event - received) > rule["max_receipt_lag_s"] + rule["clock_error_s"] + 1e-9)):
            raise ValueError(f"{label} transition disagrees between the recording and the controller CSV.")
        # Only the final output is published downstream of this decision. An
        # upstream software input can legitimately be recorded before selection.
        if label == "Applied command" and event is not None and received < event - rule["clock_error_s"] - 1e-9:
            raise ValueError("The recorded applied stop predates selector issuance beyond the clock error bound.")
        observations.append(event)
    applied_stop, software_stop = observations
    if applied_stop is None:
        raise ValueError("The controller export does not establish a stop.")
    event = next(r for r in rows if r.t == applied_stop)
    delay = event.t - reference
    error = rule["clock_error_s"]
    lo, hi = delay - error, delay + error
    earliest, latest = event.t - error, event.t + error
    observation_start, observation_end = run["window_s"]
    poses = [pose for pose in recording.pose if observation_start <= pose.t <= observation_end]
    motion = {
        "before": motion_interval(poses, earliest - SPEED_WINDOW_S, earliest, reference, policy),
        "after": motion_interval(poses, latest, latest + SPEED_WINDOW_S, reference, policy),
    }
    result = {"selected": event.selected, "config_sha256": config, "run_id": run_id,
              "sequence": event.seq, "response_bounds_s": [lo, hi],
              "motion_evidence": motion,
              "software_stop_after_reference_s": None if software_stop is None else software_stop - reference,
              "software_mps_at_selection": event.software, "applied_mps_at_selection": event.applied}
    decision = classify(result, lo, hi, rule["required_source"], policy["max_request_delay_s"])
    # A corroborated wrong or late command remains a requirement violation.
    # Positive stopping credit also requires the observed motion sequence.
    if decision["status"] == "MET":
        for phase, measurement in motion.items():
            if measurement is None or not measurement["above_rest"]:
                reason = f"Independent pose cannot resolve forward movement {phase} stop selection above the rest threshold."
                return dict(result, status="INCONCLUSIVE", reason=reason), software
    return decision, software


def classify(result, lo, hi, required, deadline):
    selected = result["selected"]
    if lo < 0:
        return dict(result, status="INCONCLUSIVE", reason="Clock alignment cannot establish a stop after the lidar reference.")
    if selected == "protection" and result["software_mps_at_selection"] == 0:
        return dict(result, status="INCONCLUSIVE", reason="Both sources requested zero at the first applied stop.")
    if selected != required:
        return dict(result, status="MISSED", reason=f"The selector applied {selected} first. The requirement assigns the stop to {required}.")
    if lo > deadline + 1e-9:
        return dict(result, status="MISSED", reason="The required source acted after the response deadline.")
    if hi > deadline + 1e-9:
        return dict(result, status="INCONCLUSIVE", reason="Clock uncertainty crosses the response deadline.")
    return dict(result, status="MET", reason=f"The selector applied {selected} within the response deadline.")


def first_trigger(software_s, protection_s, uncertainty_s):
    """Attribute a zero command only when the trigger order is resolvable."""
    if software_s is None and protection_s is None:
        return "INDETERMINATE"
    if software_s is None:
        return "PROTECTION"
    if protection_s is None:
        return "SOFTWARE"
    if abs(software_s - protection_s) <= uncertainty_s + EPS:
        return "INDETERMINATE"
    return "SOFTWARE" if software_s < protection_s else "PROTECTION"
