# SPDX-License-Identifier: Apache-2.0
"""Correlate a simulated selector with its upstream and downstream ROS channels."""
import math
from bisect import bisect_left, bisect_right

from .evaluate import covered
from .source import first_trigger

ZERO = (0., 0., 0.)
CLOCK_ERROR_S = .05
MAX_DECISION_GAP_S = .16


def scan_field(msg):
    if (msg.header.frame_id != "base_scan" or len(msg.ranges) < 300 or msg.angle_increment <= 0
            or not any(math.isfinite(r) and msg.range_min <= r <= msg.range_max for r in msg.ranges)):
        return None
    for i, r in enumerate(msg.ranges):
        if msg.range_min <= r <= msg.range_max:
            angle = msg.angle_min + i * msg.angle_increment
            if -.32 <= r * math.cos(angle) - .064 <= .60 and abs(r * math.sin(angle)) <= .28:
                return True
    return False


def verify_protection(trace, applied, commands, scans, start, end, origin, identity):
    rows = covered(trace, start, end, MAX_DECISION_GAP_S, "Simulated protective selector")
    outputs = covered(applied, start, end, MAX_DECISION_GAP_S, "Final actuator command")
    if not any(start <= t <= end for t, _ in rows):
        raise ValueError("Simulated protective selector has no decision inside the mission window")
    if [r[0] for r in rows] != [r[0] for r in outputs]:
        raise ValueError("Selector and actuator sample timestamps differ")
    command_times = [r[0] for r in commands]
    if command_times != sorted(command_times):
        raise ValueError("Unordered upstream software commands")
    fields = dict(scans)
    soft_stops = []
    previous = ZERO
    for stamp, *axes in commands:
        value = tuple(axes)
        if value == ZERO and previous != ZERO:
            soft_stops.append(stamp)
        previous = value
    stops = []
    duration = count = 0
    prev_override = False
    timeline = []
    for index, ((t, d), (_, *observed)) in enumerate(zip(rows, outputs)):
        if (d["kind"] != "simulated" or d["identity"] != identity or type(d["seq"]) is not int or d["seq"] < 0
                or (index and d["seq"] != rows[index-1][1]["seq"] + 1)):
            raise ValueError("Selector sequence or configuration identity is inconsistent")
        requested, issued = tuple(d["request"]), tuple(d["applied"])
        if (len(requested) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) for v in requested)
                or tuple(observed) != issued or type(d["occupied"]) is not bool):
            raise ValueError("Controller trace contradicts the recorded actuator command")
        if type(d["scan_ns"]) is not int or d["source"] == "watchdog":
            raise ValueError("Controller watchdog or missing synchronized lidar input")
        scan_t = (d["scan_ns"] - origin) / 1e9
        if not 0 <= t - scan_t <= .450000001 or fields.get(scan_t) is not d["occupied"]:
            raise ValueError("Recorded lidar does not corroborate the selector field")
        if d["request_ns"] is None:
            if requested != ZERO or (command_times and command_times[0] < t - CLOCK_ERROR_S):
                raise ValueError("Missing upstream request timestamp")
        else:
            if type(d["request_ns"]) is not int:
                raise ValueError("Invalid upstream request timestamp")
            recv = (d["request_ns"] - origin) / 1e9
            lo = bisect_left(command_times, recv - CLOCK_ERROR_S - 1e-9)
            hi = bisect_right(command_times, recv + CLOCK_ERROR_S + 1e-9)
            later = commands[hi:bisect_left(command_times,t-CLOCK_ERROR_S-1e-9)]
            if any(tuple(c[1:]) != requested for c in later):
                raise ValueError("Selector ignored a newer recorded software request")
            if (recv > t + 1e-9 or (any(requested) and t - recv > .400000001)
                    or not any(tuple(c[1:]) == requested for c in commands[lo:hi])):
                raise ValueError("Recorded software velocity does not corroborate selector input")
        source = "protection" if d["occupied"] else "software"
        if d["source"] != source or issued != (ZERO if d["occupied"] else requested):
            raise ValueError("Selected source contradicts input or applied velocity")
        if index and start <= t <= end and any(outputs[index-1][1:]) and not any(issued):
            stops.append(index)
        override = d["occupied"] and any(requested)
        next_t = rows[index+1][0] if index+1 < len(rows) else end
        overlap = max(0., min(next_t, end) - max(t, start))
        if override and overlap:
            duration += overlap
            count += int(not prev_override)
        if overlap:
            prev_override = override
            timeline.append([max(start, t)-start, *requested, *issued, int(d["occupied"])])
    attributed = []
    for index in stops:
        t, decision = rows[index]
        last_motion = rows[index - 1][0]
        # Look for software stop edges around the transition from the
        # previous nonzero output. An older stop belongs to another episode.
        candidates = [stamp for stamp in soft_stops
                      if start <= stamp <= end and last_motion - CLOCK_ERROR_S <= stamp <= t + CLOCK_ERROR_S]
        software = min(candidates, key=lambda stamp: abs(stamp - t)) if candidates else None
        guard = t if decision["occupied"] else None
        if guard is None:
            # A later guard can be simultaneous within clock uncertainty.
            # A guard from an earlier, already released episode is unrelated.
            for stamp, following in rows[index + 1:]:
                if stamp > min(end, t + CLOCK_ERROR_S + 1e-9) or any(following["applied"]):
                    break
                if following["occupied"]:
                    guard = stamp
                    break
        initiator = first_trigger(software, guard, CLOCK_ERROR_S)
        attributed.append(dict(time_s=t-start, initiator=initiator,
                               software_s=None if software is None else software-start,
                               protection_s=None if guard is None else guard-start))
    return dict(kind="simulated", intervention_count=count, intervention_s=duration,
                interventions_per_min=count*60/(end-start), stops=attributed, timeline=timeline,
                status="HOLD" if any(r["initiator"] == "INDETERMINATE" for r in attributed) else "PASS")
