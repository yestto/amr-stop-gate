# SPDX-License-Identifier: Apache-2.0

import json
import math
import re
from pathlib import Path

TEXT = ("requirement_id", "requirement_revision", "scenario",
        "pose_frame", "body_frame", "lidar_frame")
SIGNALS = ("pose", "scan", "requested", "filtered")
MEASURES = (
    "approach_speed_mps", "speed_tolerance_mps", "observation_s", "max_start_x_delta_m",
    "max_pose_gap_s", "max_scan_gap_s", "max_command_gap_s", "max_stamp_lag_s",
    "target_front_x_m", "half_length_m", "half_width_m", "max_lateral_m",
    "max_yaw_rad", "sensor_x_m", "reference_range_m", "range_agreement_m",
    "min_clearance_m", "max_clearance_loss_m", "max_request_delay_s",
    "stop_speed_mps", "stop_dwell_s", "max_front_speed_mps", "clearance_error_m",
)


def load_policy(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    expected = {"schema", "topics", *TEXT, *MEASURES}
    if not isinstance(data, dict) or data.keys() != expected or type(data["schema"]) is not int or data["schema"] != 1:
        raise ValueError("Expected a version 1 policy with exactly the documented fields")
    for key in TEXT:
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"{key} must be a nonempty string")
    topics = data["topics"]
    if not isinstance(topics, dict) or topics.keys() != set(SIGNALS):
        raise ValueError("Provide exactly the four required topic mappings")
    if any(not isinstance(topic, str) or not re.fullmatch(r"(?:/[A-Za-z_][A-Za-z_0-9]*)+", topic)
           for topic in topics.values()) or len(set(topics.values())) != len(SIGNALS):
        raise ValueError("Topic mappings must be distinct, absolute ROS 2 topic names")
    for key in MEASURES:
        value = data[key]
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
        if key not in {"target_front_x_m", "sensor_x_m"} and value < 0:
            raise ValueError(f"{key} must be nonnegative")
        data[key] = float(value)
    for key in ("half_length_m", "half_width_m", "max_pose_gap_s", "max_scan_gap_s",
                "max_command_gap_s", "reference_range_m", "stop_dwell_s"):
        if data[key] == 0:
            raise ValueError(f"{key} must be positive")
    if not (data["stop_speed_mps"] < data["approach_speed_mps"] - data["speed_tolerance_mps"]
            and data["max_front_speed_mps"] >= data["approach_speed_mps"]
            and data["max_request_delay_s"] + data["stop_dwell_s"] < data["observation_s"]
            and data["max_pose_gap_s"] < data["stop_dwell_s"]
            and data["max_yaw_rad"] < math.pi / 4):
        raise ValueError("Inconsistent approach, timing, or straight-aisle limits")
    return data
