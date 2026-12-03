#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -eo pipefail
source /opt/ros/jazzy/setup.bash
case "$1" in baseline|candidate) ;; *) exit 2 ;; esac
cd /capture
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST LIBGL_ALWAYS_SOFTWARE=1 ROS_LOG_DIR=/capture/ros-logs
children=()
recorder=
cleanup() {
  if [[ -n "$recorder" ]]; then kill -INT "$recorder" 2>/dev/null || true; wait "$recorder" || true; fi
  for process in "${children[@]}"; do kill -TERM -- "-$process" 2>/dev/null || true; done
}
trap cleanup EXIT
setsid xvfb-run -a gz sim -s -r --seed 42 --record-path /capture/playback /lab/world.sdf > gazebo.log 2>&1 &
children+=("$!")
setsid ros2 run ros_gz_bridge parameter_bridge \
  '/world/warehouse/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock' \
  '/warehouse/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan' \
  '/warehouse/drive@geometry_msgs/msg/Twist]gz.msgs.Twist' \
  '/evidence/ground_truth@nav_msgs/msg/Odometry[gz.msgs.Odometry' \
  --ros-args -r /world/warehouse/clock:=/clock > bridge.log 2>&1 &
children+=("$!")
timeout 75 ros2 topic echo /warehouse/scan sensor_msgs/msg/LaserScan --once --qos-reliability best_effort > /dev/null
setsid python3 /lab/selector.py "$1" > selector.log 2>&1 &
children+=("$!")
setsid ros2 run nav2_collision_monitor collision_monitor --ros-args --params-file "/lab/$1.yaml" > monitor.log 2>&1 &
children+=("$!")
timeout 30 bash -c 'until ros2 lifecycle get /collision_monitor 2>/dev/null | grep -q unconfigured; do sleep .3; done'
timeout 20 ros2 lifecycle set /collision_monitor configure
timeout 20 ros2 lifecycle set /collision_monitor activate
ros2 bag record --use-sim-time -s mcap -o run /warehouse/scan /warehouse/drive /software/drive /approach /evidence/ground_truth /evidence/run_identity > recording.log 2>&1 &
recorder=$!
for channel in /warehouse/scan /warehouse/drive /software/drive /evidence/ground_truth /evidence/run_identity; do
  timeout 30 bash -c 'until grep -q "Subscribed to topic.*$1" recording.log; do sleep .2; done' _ "$channel"
done
timeout 90 python3 /lab/approach.py
kill -TERM "$recorder"
wait "$recorder" || true
recorder=
test -s run/run_0.mcap && test -s controller.csv
