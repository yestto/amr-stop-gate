# SPDX-License-Identifier: Apache-2.0
"""Independent simulated lidar field and final differential-drive command selector."""
import hashlib
import json
import math
import sys
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist, TwistStamped
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String


class Selector(Node):
    def __init__(self, identity):
        super().__init__("simulation_protection", parameter_overrides=[Parameter("use_sim_time", value=True)])
        self.identity = identity
        self.sequence = 0
        self.request = [0., 0., 0.]
        self.request_ns = self.scan_ns = None
        self.occupied = False
        self.create_subscription(Twist, "/cmd_vel", self.on_request, 40)
        self.create_subscription(LaserScan, "/scan", self.on_scan, qos_profile_sensor_data)
        self.drive = self.create_publisher(TwistStamped, "/verification/applied", 40)
        self.trace = self.create_publisher(String, "/verification/selector", 40)
        self.create_timer(.05, self.tick)

    def on_request(self, msg):
        self.request_ns = self.get_clock().now().nanoseconds
        self.request = [msg.linear.x, msg.linear.y, msg.angular.z]

    def on_scan(self, scan):
        rays = scan.ranges
        if (scan.header.frame_id != "base_scan" or len(rays) < 300 or scan.angle_increment <= 0
                or not any(math.isfinite(r) and scan.range_min <= r <= scan.range_max for r in rays)):
            self.scan_ns = None
            return
        self.scan_ns = scan.header.stamp.sec * 10**9 + scan.header.stamp.nanosec
        self.occupied = False
        for index, distance in enumerate(rays):
            if scan.range_min <= distance <= scan.range_max:
                angle = scan.angle_min + index * scan.angle_increment
                x = distance * math.cos(angle) - .064
                y = distance * math.sin(angle)
                if -.32 <= x <= .60 and abs(y) <= .28:
                    self.occupied = True
                    break

    def tick(self):
        now = self.get_clock().now()
        ns = now.nanoseconds
        if not ns:
            return
        stale_scan = self.scan_ns is None or not 0 <= ns - self.scan_ns <= 450_000_000
        stale_drive = any(self.request) and (self.request_ns is None or ns - self.request_ns > 400_000_000)
        reason = "watchdog" if stale_scan or stale_drive else "protection" if self.occupied else "software"
        applied = self.request if reason == "software" else [0., 0., 0.]
        cmd = TwistStamped()
        cmd.header.stamp = now.to_msg()
        cmd.header.frame_id = "base_link"
        cmd.twist.linear.x, cmd.twist.linear.y, cmd.twist.angular.z = applied
        self.drive.publish(cmd)
        self.trace.publish(String(data=json.dumps(dict(
            kind="simulated", identity=self.identity, seq=self.sequence, stamp_ns=ns, scan_ns=self.scan_ns,
            request_ns=self.request_ns, occupied=self.occupied, source=reason, request=self.request,
            applied=applied), allow_nan=False)))
        self.sequence += 1


if __name__ == "__main__":
    scenario, role, trial = sys.argv[1:]
    identity = [scenario, role, int(trial), hashlib.sha256(Path("nav2.yaml").read_bytes()).hexdigest()]
    rclpy.init()
    node = Selector(identity)
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
