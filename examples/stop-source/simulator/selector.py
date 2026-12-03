# SPDX-License-Identifier: Apache-2.0
"""Simulated final command selector and its native CSV decision log."""
import csv
import hashlib
import json
import sys
import uuid
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

lab = Path(__file__).resolve().parent
config_files = {"monitor": lab / f"{sys.argv[1]}.yaml", **{
    name: lab / name for name in ("world.sdf", "selector.py", "approach.py", "record.sh")}}
hashes = {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in config_files.items()}
config = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
run_id = uuid.uuid4().hex
marker = String(data=f"{run_id}:{config}")
rclpy.init()
node = Node("sim_drive_selector", parameter_overrides=[Parameter("use_sim_time", value=True)])
drive = node.create_publisher(Twist, "/warehouse/drive", 10)
identity = node.create_publisher(String, "/evidence/run_identity", 10)
distance = None
latched = False
sequence = 0


def scan(msg):
    global distance
    distance = msg.ranges[len(msg.ranges) // 2]


def select(command):
    global latched, sequence
    stamp = node.get_clock().now().nanoseconds
    if not stamp or distance is None:
        return
    if command.linear.x > 0 and distance <= 0.92:
        latched = True
    output = Twist() if latched else command
    drive.publish(output)
    identity.publish(marker)
    writer.writerow((run_id, config, sequence, stamp, command.linear.x,
                     "protection" if latched else "software", output.linear.x))
    sequence += 1


with open("/capture/controller.csv", "x", newline="", buffering=1) as stream:
    writer = csv.writer(stream)
    writer.writerow(("run_id", "config_sha256", "sequence", "time_ns", "software_mps", "selected", "applied_mps"))
    node.create_subscription(LaserScan, "/warehouse/scan", scan, qos_profile_sensor_data)
    node.create_subscription(Twist, "/software/drive", select, 10)
    rclpy.spin(node)
