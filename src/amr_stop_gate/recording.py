# SPDX-License-Identifier: Apache-2.0

import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from mcap.reader import NonSeekingReader
from mcap_ros2.decoder import DecoderFactory

from .bag import Capture, load_capture

NANOSECONDS = 1_000_000_000
MESSAGE_TYPES = {
    "identity": ("std_msgs/msg/String",),
    "software": ("geometry_msgs/msg/Twist", "geometry_msgs/msg/TwistStamped"),
    "pose": ("nav_msgs/msg/Odometry",),
    "scan": ("sensor_msgs/msg/LaserScan",),
    "requested": ("geometry_msgs/msg/Twist", "geometry_msgs/msg/TwistStamped"),
    "filtered": ("geometry_msgs/msg/Twist", "geometry_msgs/msg/TwistStamped"),
}


@dataclass(frozen=True)
class Pose:
    t: float
    x: float
    y: float
    yaw: float


@dataclass
class Recording:
    pose: list[Pose] = field(default_factory=list)
    scan: list[tuple[float, float | None]] = field(default_factory=list)
    requested: list[tuple[float, float]] = field(default_factory=list)
    filtered: list[tuple[float, float]] = field(default_factory=list)
    time_origin_ns: int = 0
    message_types: dict[str, str] = field(default_factory=dict)


def decoded_messages(capture: Capture, signals, extra_message_types=None):
    types = MESSAGE_TYPES | (extra_message_types or {})
    counts = Counter()
    for part in capture.parts:
        part_count = 0
        decoders = DecoderFactory()
        with part.open("rb") as stream:
            reader = NonSeekingReader(stream, validate_crcs=True)
            for schema, channel, raw in reader.iter_messages(log_time_order=False):
                topic = channel.topic
                counts[topic] += 1
                part_count += 1
                if topic not in signals:
                    continue
                signal = signals[topic]
                if schema is None or schema.name not in types[signal]:
                    allowed = " or ".join(types[signal])
                    raise ValueError(f"Expected {allowed} on {topic} in {part.name}")
                decoder = decoders.decoder_for(channel.message_encoding, schema)
                if decoder is None:
                    raise ValueError(f"Expected embedded ros2msg and CDR on {topic} in {part.name}")
                yield signal, topic, schema.name, raw.log_time, decoder(raw.data)
        if capture.counts_by_part and part_count != capture.counts_by_part[part.name]:
            raise ValueError(f"{part.name} contains {part_count} messages. Metadata declares {capture.counts_by_part[part.name]}.")
    if capture.total is not None and sum(counts.values()) != capture.total:
        raise ValueError(f"MCAP contains {sum(counts.values())} messages. Metadata declares {capture.total}.")
    if capture.counts_by_topic is not None and counts != Counter(capture.counts_by_topic):
        diff = sorted(topic for topic in counts.keys() | capture.counts_by_topic.keys()
                      if counts[topic] != capture.counts_by_topic.get(topic, 0))
        raise ValueError(f"MCAP topic counts differ from metadata for {', '.join(diff)}")


def sample_time(header, receipt_ns, origin_ns, max_lag_s, topic):
    stamp = header.stamp
    if stamp.sec < 0 or not 0 <= stamp.nanosec < NANOSECONDS:
        raise ValueError(f"Invalid ROS timestamp on {topic}")
    sample_ns = stamp.sec * NANOSECONDS + stamp.nanosec
    elapsed_s = (sample_ns - origin_ns) / NANOSECONDS
    if abs(receipt_ns - sample_ns) > max_lag_s * NANOSECONDS:
        raise ValueError(f"{topic} header and bag clocks diverge at {elapsed_s:.3f} s from recording origin")
    return elapsed_s


def read_recording(path: Path, policy: dict) -> Recording:
    signals = {topic: signal for signal, topic in policy["topics"].items()}
    recording = Recording()
    for signal, topic, msg_type, receipt_ns, msg in decoded_messages(load_capture(path), signals):
        if not recording.message_types:
            # Subtract clocks as integers before converting to seconds. Unix
            # timestamps as floats lose precision near the sample-gap limits.
            recording.time_origin_ns = receipt_ns // NANOSECONDS * NANOSECONDS
        if recording.message_types.setdefault(signal, msg_type) != msg_type:
            raise ValueError(f"ROS 2 message type changes on {topic} within the recording")
        origin_ns = recording.time_origin_ns
        receipt = (receipt_ns - origin_ns) / NANOSECONDS
        if signal in ("requested", "filtered"):
            if msg_type == "geometry_msgs/msg/TwistStamped":
                sample_time(msg.header, receipt_ns, origin_ns, policy["max_stamp_lag_s"], topic)
                if msg.header.frame_id not in ("", policy["body_frame"]):
                    raise ValueError(f"{topic} stamped velocity frame differs from the body frame")
                msg = msg.twist
            velocity = (msg.linear.x, msg.linear.y, msg.linear.z,
                        msg.angular.x, msg.angular.y, msg.angular.z)
            if not all(math.isfinite(v) for v in velocity) or any(abs(v) > 1e-6 for v in velocity[1:]):
                raise ValueError(f"{topic} contains invalid or non-straight commands")
            getattr(recording, signal).append((receipt, msg.linear.x))
            continue

        expected_frame = policy["pose_frame" if signal == "pose" else "lidar_frame"]
        if msg.header.frame_id != expected_frame:
            raise ValueError(f"{topic} frame differs from {expected_frame}")
        sample = sample_time(msg.header, receipt_ns, origin_ns, policy["max_stamp_lag_s"], topic)
        if signal == "pose":
            pose, q = msg.pose.pose, msg.pose.pose.orientation
            if msg.child_frame_id != policy["body_frame"]:
                raise ValueError(f"{topic} body frame differs from the policy")
            if not math.isclose(math.hypot(q.w, q.x, q.y, q.z), 1.0, abs_tol=0.01):
                raise ValueError(f"Invalid pose orientation at {sample:.3f} s")
            if not all(math.isfinite(v) for v in (pose.position.x, pose.position.y)):
                raise ValueError(f"Invalid world position at {sample:.3f} s")
            yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y**2 + q.z**2))
            recording.pose.append(Pose(sample, pose.position.x, pose.position.y, yaw))
            continue
        if not (msg.ranges and math.isfinite(msg.angle_min)
                and math.isfinite(msg.angle_increment) and msg.angle_increment > 0
                and 0 <= msg.range_min < msg.range_max < math.inf):
            raise ValueError(f"Invalid lidar geometry at {sample:.3f} s")
        beam = round(-msg.angle_min / msg.angle_increment)
        if not 0 <= beam < len(msg.ranges) or abs(msg.angle_min + beam * msg.angle_increment) > 0.01:
            raise ValueError(f"Lidar has no forward beam within 0.01 rad at {sample:.3f} s")
        distance = msg.ranges[beam]
        valid = msg.range_min <= distance <= msg.range_max and math.isfinite(distance)
        recording.scan.append((sample, distance if valid else None))
    missing = [topic for topic, signal in signals.items() if signal not in recording.message_types]
    if missing:
        raise ValueError(f"Missing required ROS 2 topics: {', '.join(sorted(missing))}")
    return recording
