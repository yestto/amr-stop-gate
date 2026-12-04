# SPDX-License-Identifier: Apache-2.0
"""Diagnostics for the warehouse crossing. Times are relative to the mission start."""
import math
from bisect import bisect_left
from collections import defaultdict
from statistics import median

from .bag import load_capture
from .recording import decoded_messages, sample_time


def nearest(rows, stamps, t, tolerance):
    i = bisect_left(stamps, t)
    matches = rows[max(0, i-1):i+1]
    row = min(matches, key=lambda x: abs(x[0]-t)) if matches else None
    return row if row and abs(row[0]-t) <= tolerance else None


def rotate(x, y, a):
    return x*math.cos(a) - y*math.sin(a), x*math.sin(a) + y*math.cos(a)


def diagnose(bag, rows, pallet, start, end, origin, gap, box, closest):
    topics = {"/scan": "scan", "/plan": "plan", "/odom": "odom", "/local_costmap/costmap": "map",
              "/cmd_vel_nav": "raw", "/cmd_vel_smoothed": "smoothed", "/cmd_vel": "software",
              "/verification/applied": "actuator"}
    types = {k: ("geometry_msgs/msg/Twist", "geometry_msgs/msg/TwistStamped")
             for k in ("raw", "smoothed", "actuator")}
    types.update(plan=("nav_msgs/msg/Path",), odom=("nav_msgs/msg/Odometry",), map=("nav_msgs/msg/OccupancyGrid",))
    stamps = defaultdict(list)
    speeds = defaultdict(list)
    detections, occupied = [], []
    worlds, obstacles = [r[0] for r in rows], [r[0] for r in pallet]
    odom = []
    maps = []
    diverted = []
    skew = 0.
    for key, topic, _, receipt, msg in decoded_messages(load_capture(bag), topics, types):
        if hasattr(msg, "header"):
            t = sample_time(msg.header, receipt, origin, gap, topic)
            skew = max(skew, abs(t-(receipt-origin)/1e9))
        else:
            t = (receipt-origin)/1e9
        if not start <= t <= end:
            continue
        stamps[key].append(t)
        robot = nearest(rows, worlds, t, gap)
        obj = nearest(pallet, obstacles, t, gap)
        if key in ("raw", "smoothed", "software", "actuator"):
            cmd = msg.twist if hasattr(msg, "twist") else msg
            speeds[key].append((t, cmd.linear.x))
        elif key == "odom":
            p, q = msg.pose.pose.position, msg.pose.pose.orientation
            odom.append((t, p.x, p.y, math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))))
        elif key == "plan" and msg.header.frame_id == "map":
            at_crossing = [pose.pose.position.y for pose in msg.poses
                           if abs(pose.pose.position.x - box[0]) <= box[2] / 2]
            if at_crossing and all(abs(y) > box[3] / 2 for y in at_crossing):
                diverted.append(t)
        elif key == "map" and msg.header.frame_id == "odom":
            maps.append((t, msg))
        elif key == "scan" and robot and obj and msg.header.frame_id == "base_scan":
            # Associate returns geometrically with the measured oriented pallet.
            for i, r in enumerate(msg.ranges):
                if not msg.range_min <= r <= msg.range_max:
                    continue
                a = msg.angle_min + i*msg.angle_increment
                dx, dy = rotate(r*math.cos(a)-.064, r*math.sin(a), robot[5])
                px, py = rotate(robot[1]+dx-obj[1], robot[2]+dy-obj[2], -obj[5])
                if abs(px) <= box[2]/2+.04 and abs(py) <= box[3]/2+.04:
                    detections.append(t)
                    break
    ot = [r[0] for r in odom]
    for t, msg in maps:
        robot, obj = nearest(rows, worlds, t, gap), nearest(pallet, obstacles, t, gap)
        local = nearest(odom, ot, t, gap)
        if not (robot and obj and local):
            continue
        dx, dy = rotate(obj[1]-robot[1],obj[2]-robot[2],local[3]-robot[5])
        cx, cy = local[1]+dx, local[2]+dy
        info = msg.info
        # Only lethal cells near the measured pallet count. Inflation alone is ambiguous.
        radius = min(box[2:])/2
        for j, value in enumerate(msg.data):
            if value != 100:
                continue
            x = info.origin.position.x + (j % info.width + .5)*info.resolution
            y = info.origin.position.y + (j // info.width + .5)*info.resolution
            if math.hypot(x-cx, y-cy) <= radius+.05:
                occupied.append(t)
                break
    onset = next((p[0] for p in pallet if p[0] >= start and abs(p[2]-box[1]) > .02), None)
    cut = start+closest
    rel = lambda t: t-start if t is not None else None
    reports = {}
    for key in ("raw", "smoothed", "software", "actuator"):
        signal = speeds[key]
        recent = [(t,v) for t,v in signal if cut-1 <= t <= cut]
        fast = next((t for t,v in signal if v >= .20), None)
        brake = next((t for t,v in signal if fast is not None and t > fast and v <= .15), None)
        reports[key] = dict(first_below_015_after_020_s=rel(brake),
                            latest_forward_mps_at_closest=recent[-1][1] if recent else None)
    cadence = {}
    for key, values in stamps.items():
        spans = [b-a for a,b in zip(values, values[1:]) if b>a]
        cadence[key] = dict(count=len(values), median_interval_s=median(spans) if spans else None)
    before = nearest(rows, worlds, cut-.2, gap)
    at = nearest(rows, worlds, cut, gap)
    after = nearest(rows, worlds, cut+.2, gap)
    commands_at_breach = [v for t, v in speeds["actuator"] if cut - .25 <= t <= cut]
    return dict(first_pallet_motion_s=rel(onset), first_associated_scan_s=rel(min(detections,default=None)),
                first_associated_scan_after_motion_s=rel(next((t for t in detections if onset and t>=onset),None)),
                first_associated_lethal_costmap_s=rel(min(occupied,default=None)),
                first_plan_diverted_from_crossing_center_s=rel(min(diverted,default=None)),
                actuator_peak_abs_forward_mps_in_last_025_s=max(map(abs,commands_at_breach),default=None),
                measured_pallet_end_m=list(pallet[-1][1:3]), cadence=cadence,
                command_chain=reports, maximum_header_receipt_skew_s=skew,
                closest_s=closest, speed_before_at_after_closest_mps=[r[3] if r else None for r in (before,at,after)],
                mean_accel_around_closest_mps2=(after[3]-before[3])/(after[0]-before[0])
                if before and after and after[0]>before[0] else None)
