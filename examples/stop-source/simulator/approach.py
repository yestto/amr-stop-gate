"""Publish the same approach in both runs and identify the lidar frame."""
import time
import sys

import rclpy
from geometry_msgs.msg import Twist, TransformStamped
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from tf2_ros import StaticTransformBroadcaster

rclpy.init()
node = Node("stopping_approach", parameter_overrides=[Parameter("use_sim_time", value=True)])
publisher = node.create_publisher(Twist, "/approach", 10)
broadcaster = StaticTransformBroadcaster(node)
lidar = []


def register(scan):
    if lidar:
        return
    if not scan.header.frame_id:
        raise RuntimeError("Lidar frame is missing")
    lidar.append(scan.header.frame_id)
    if lidar[0] != "base_link":
        transform = TransformStamped()
        transform.header.frame_id = "base_link"
        transform.child_frame_id = lidar[0]
        transform.transform.translation.x = 0.36
        transform.transform.translation.z = 0.15
        transform.transform.rotation.w = 1.0
        broadcaster.sendTransform(transform)


node.create_subscription(LaserScan, "/warehouse/scan", register, qos_profile_sensor_data)
deadline = time.monotonic() + 50
while not lidar or not node.get_clock().now().nanoseconds or publisher.get_subscription_count() < 2:
    if time.monotonic() > deadline:
        sys.exit("No lidar, simulation clock, or matched monitor and recorder subscriptions")
    rclpy.spin_once(node, timeout_sec=0.05)

# Let the monitor receive the static transform and fresh sensor messages first.
settle = node.get_clock().now().nanoseconds + 500_000_000
while node.get_clock().now().nanoseconds < settle:
    rclpy.spin_once(node, timeout_sec=0.05)
start = node.get_clock().now().nanoseconds
stationary = Twist()
approach = Twist()
approach.linear.x = 0.8
warmup_ns = 500_000_000
approach_ns = 10_000_000_000
last_sent = -1_000_000_000
# Record the filtered stream before the first positive request defines time zero.
while (now := node.get_clock().now().nanoseconds) - start < warmup_ns + approach_ns:
    if now - last_sent >= 50_000_000:
        publisher.publish(stationary if now - start < warmup_ns else approach)
        last_sent = now
    rclpy.spin_once(node, timeout_sec=0.02)
publisher.publish(stationary)
node.destroy_node()
rclpy.shutdown()
