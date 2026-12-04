# SPDX-License-Identifier: Apache-2.0
"""Send Nav2 goals and publish the mission boundaries and action outcomes to MCAP."""
import hashlib
import json
import math
import os

from runtime_params import snapshot
import sys
from pathlib import Path
from time import monotonic

import rclpy
from geometry_msgs.msg import PoseStamped, Twist
from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
from nav2_simple_commander.robot_navigator import BasicNavigator
from rclpy.parameter import Parameter
from std_msgs.msg import String


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def wait_active(nav, server, timeout_s):
    client = nav.create_client(GetState, f"/{server}/get_state")
    deadline = monotonic() + timeout_s
    try:
        while monotonic() < deadline:
            if not client.wait_for_service(timeout_sec=0.5):
                continue
            request = client.call_async(GetState.Request())
            rclpy.spin_until_future_complete(nav, request, timeout_sec=1.0)
            if request.done() and request.result().current_state.id == State.PRIMARY_STATE_ACTIVE:
                return
            if not request.done():
                client.remove_pending_request(request)
            rclpy.spin_once(nav, timeout_sec=0.15)
        raise RuntimeError(f"Nav2 lifecycle node {server} did not activate")
    finally:
        nav.destroy_client(client)


def main():
    suite, scenario_id, role, trial = sys.argv[1:]
    scenario = next(s for s in json.loads(Path(suite).read_bytes())["scenarios"] if s["id"] == scenario_id)
    rclpy.init()
    nav = BasicNavigator()
    nav.set_parameters([Parameter("use_sim_time", value=True)])
    events = nav.create_publisher(String, "/benchmark/events", 40)
    obstacle = nav.create_publisher(Twist, "/obstacle/cmd_vel", 10)
    motion = scenario.get("motion")

    def now():
        return nav.get_clock().now().nanoseconds

    def event(kind, **payload):
        data = dict(event=kind, stamp_ns=now(), **payload)
        events.publish(String(data=json.dumps(data, sort_keys=True)))
        print(json.dumps(data, sort_keys=True), flush=True)

    def pose(position):
        x, y, yaw = map(float, position)
        msg = PoseStamped()
        msg.header.frame_id = "map"
        msg.header.stamp = nav.get_clock().now().to_msg()
        msg.pose.position.x, msg.pose.position.y = x, y
        msg.pose.orientation.z, msg.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        return msg

    try:
        wait_active(nav, "amcl", 45)
        localization_deadline = monotonic() + 25
        while not nav.initial_pose_received:
            if monotonic() >= localization_deadline:
                raise RuntimeError("AMCL did not acknowledge the configured initial pose")
            nav.setInitialPose(pose(scenario["start"]))
            retry_after = monotonic() + 0.5
            while not nav.initial_pose_received and monotonic() < retry_after:
                rclpy.spin_once(nav, timeout_sec=0.05)
        wait_active(nav, "bt_navigator", 30)
        snapshot(nav)
        ready = monotonic() + 15
        while events.get_subscription_count() == 0 or not now():
            if monotonic() >= ready:
                raise RuntimeError("Mission recorder or simulation clock did not connect")
            rclpy.spin_once(nav, timeout_sec=0.2)
        # Lifecycle service waits can leave a queued /clock update. Establish a
        # fresh simulation-time window before emitting the first evidence event.
        settle = monotonic() + 1.0
        while monotonic() < settle:
            rclpy.spin_once(nav, timeout_sec=0.05)
        start = now()
        event("start", seed=int(os.environ["AMR_GZ_SEED"]), resolved_sha256=sha256("resolved.json"),
              selector_sha256=sha256("/lab/protection.py"), role=role, trial=int(trial), scenario=scenario_id,
              suite_sha256=sha256(suite), config_sha256=sha256("nav2.yaml"), geometry_sha256=sha256("fixture/geometry.json"))
        deadline = start + int(scenario["timeout_s"] * 1e9)

        def move_obstacle():
            elapsed = (now() - start) / 1e9
            velocity = Twist()
            if motion["after_s"] <= elapsed < motion["after_s"] + motion["duration_s"]:
                velocity.linear.y = motion["speed_y_mps"]
            obstacle.publish(velocity)

        timer = nav.create_timer(0.1, move_obstacle) if motion else None
        for index, goal in enumerate(scenario["goals"]):
            recoveries = None
            timed_out = now() >= deadline
            event("goal", index=index)
            nav.feedback = None
            accepted = not timed_out and nav.goToPose(pose(goal))
            if accepted:
                while True:
                    complete = nav.isTaskComplete()
                    feedback = nav.getFeedback()
                    if feedback is not None:
                        recoveries = max(recoveries or 0, feedback.number_of_recoveries)
                    if now() >= deadline and not timed_out:
                        timed_out = True
                        nav.cancelTask()
                    if complete or timed_out:
                        break
            status = "TIMEOUT" if timed_out else nav.getResult().name if accepted else "REJECTED"
            event("result", index=index, status=status, recoveries=recoveries)
            if status != "SUCCEEDED":
                break
        event("end")
        if timer:
            nav.destroy_timer(timer)
            obstacle.publish(Twist())
        for _ in range(5):
            rclpy.spin_once(nav, timeout_sec=0.1)
    finally:
        nav.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
