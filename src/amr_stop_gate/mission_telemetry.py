# SPDX-License-Identifier: Apache-2.0
"""Versioned telemetry coverage for a goal-driven simulation capture."""
from collections import defaultdict

from .recording import NANOSECONDS


class MissionTelemetry:
    def __init__(self):
        self.samples = defaultdict(list)

    def record(self, topic, message_type, basis, source_ns, recorded_ns):
        self.samples[topic].append((message_type, basis, source_ns, recorded_ns))

    def timestamps(self, topic, start, end):
        return {row[2] for row in self.samples.get(topic, ())
                if start <= row[2] <= end and start <= row[3] <= end}

    @staticmethod
    def summarize(rows, start, end, required):
        inside = [row for row in rows if start <= row[2] <= end and start <= row[3] <= end]
        times = sorted({row[2] for row in inside})
        intervals = zip([start, *times], [*times, end])
        return {
            "required": required,
            "message_types": sorted({row[0] for row in rows}),
            "timestamp_bases": sorted({row[1] for row in rows}),
            "samples_in_window": len(inside),
            "samples_excluded": len(rows) - len(inside),
            "first_offset_ns": times[0] - start if times else None,
            "last_offset_ns": times[-1] - start if times else None,
            "max_observation_gap_ns": max((b - a for a, b in intervals), default=None) if times else None,
            "max_source_to_log_delta_ns": max(
                (abs(source - logged) for _, basis, source, logged in inside if basis != "mcap_log_time"),
                default=None),
        }

    def assess(self, start, end, gap_s, moving):
        required = {"/clock", "/benchmark/events", "/truth/robot", "/scan", "/cmd_vel",
                    "/verification/selector", "/verification/applied"}
        if moving:
            required.add("/truth/obstacle")
        channels = {topic: self.summarize(self.samples.get(topic, []), start, end, topic in required)
                    for topic in sorted(required | self.samples.keys())}
        reasons = [f"{topic} has no usable samples inside the mission window"
                   for topic in sorted(required) if not channels[topic]["samples_in_window"]]
        reasons.extend(f"{topic} changed message type or timestamp basis during capture"
                       for topic, row in channels.items()
                       if len(row["message_types"]) > 1 or len(row["timestamp_bases"]) > 1)
        clock = self.samples.get("/clock", [])
        limit = round(gap_s * NANOSECONDS)
        if clock:
            ticks = [row[2] for row in clock]
            if any(b < a for a, b in zip(ticks, ticks[1:])):
                reasons.append("/clock moved backwards during capture")
            if any(abs(source - logged) > limit for _, _, source, logged in clock
                   if start <= source <= end or start <= logged <= end):
                reasons.append("/clock payload and MCAP log time diverged")
            stats = channels["/clock"]
            if stats["samples_in_window"] and (
                    stats["first_offset_ns"] == stats["last_offset_ns"]
                    or stats["max_observation_gap_ns"] > limit):
                reasons.append("/clock does not show continuous progression in the mission window")
        return dict(schema=1, profile="gazebo_ros2_simulation",
                    window={"start_ns": start, "end_ns": end}, channels=channels,
                    status="HOLD" if reasons else "PASS", reasons=reasons)
