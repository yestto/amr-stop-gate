#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -eo pipefail
source /opt/ros/jazzy/setup.bash
cd /capture
scenario=$1
role=$2
trial=$3
suite=/inputs/suite.json
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST LIBGL_ALWAYS_SOFTWARE=1 ROS_LOG_DIR=/capture/ros-logs
cp "/inputs/$role.yaml" nav2.yaml
python3 /lab/fixture.py generate "$suite" "$scenario" > start.txt
read -r x y yaw < start.txt
children=()
recorder=
cleanup() {
  if [[ -n "$recorder" ]]; then kill -TERM "$recorder" 2>/dev/null || true; wait "$recorder" || true; fi
  for process in "${children[@]}"; do kill -TERM -- "-$process" 2>/dev/null || true; done
}
trap cleanup EXIT
export AMR_GZ_SEED=$((2028000 + trial))
mkdir -p seed-bin
export AMR_GZ_REAL=$(command -v gz)
cat > seed-bin/gz <<'SH'
#!/bin/bash
if [[ "$1" == sim ]]; then shift; exec "$AMR_GZ_REAL" sim --seed "$AMR_GZ_SEED" "$@"; fi
exec "$AMR_GZ_REAL" "$@"
SH
chmod +x seed-bin/gz
export PATH="/capture/seed-bin:$PATH"
setsid xvfb-run -a -s "-screen 0 1280x720x24" ros2 launch nav2_bringup tb3_simulation_launch.py \
  headless:=True use_rviz:=False world:=/capture/fixture/world.sdf.xacro \
  map:=/capture/fixture/map.yaml params_file:=/capture/nav2.yaml \
  robot_sdf:=/capture/fixture/robot.sdf.xacro x_pose:="$x" y_pose:="$y" yaw:="$yaw" > simulation.log 2>&1 &
children+=("$!")
setsid ros2 run ros_gz_bridge parameter_bridge \
  '/verification/applied@geometry_msgs/msg/TwistStamped]gz.msgs.Twist' \
  '/truth/robot@nav_msgs/msg/Odometry[gz.msgs.Odometry' \
  '/truth/obstacle@nav_msgs/msg/Odometry[gz.msgs.Odometry' \
  '/obstacle/cmd_vel@geometry_msgs/msg/Twist]gz.msgs.Twist' > bridge.log 2>&1 &
children+=("$!")
setsid python3 /lab/protection.py "$scenario" "$role" "$trial" > protection.log 2>&1 &
children+=("$!")
timeout 60 ros2 topic echo /truth/robot nav_msgs/msg/Odometry --once > first-truth.txt
ros2 bag record --use-sim-time -s mcap -o bag \
  /clock /scan /odom /cmd_vel /tf /tf_static /amcl_pose /truth/robot /truth/obstacle \
  /verification/applied /verification/selector /cmd_vel_nav /cmd_vel_smoothed /plan \
  /local_costmap/costmap /local_costmap/costmap_updates /obstacle/cmd_vel /benchmark/events /collision_monitor_state > recording.log 2>&1 &
recorder=$!
for channel in /scan /odom /truth/robot /verification/applied /verification/selector; do
  timeout 25 bash -c 'until grep -q "Subscribed to topic.*$1" recording.log; do sleep .2; done' _ "$channel"
done
timeout 180 python3 /lab/mission.py "$suite" "$scenario" "$role" "$trial" | tee mission.log
kill -TERM "$recorder"
wait "$recorder" || true
recorder=
test -s bag/metadata.yaml
