# SPDX-License-Identifier: Apache-2.0
"""Generate an SDF world and a matching occupancy map from one scenario."""
import json
import sys
from pathlib import Path

import yaml

SIM = Path("/opt/ros/jazzy/share/nav2_minimal_tb3_sim")
BASE_PARAMS = Path("/opt/ros/jazzy/share/nav2_bringup/params/nav2_params.yaml")
WALLS = [[0, 2.9, 7, 0.2], [0, -2.9, 7, 0.2], [3.45, 0, 0.2, 6], [-3.45, 0, 0.2, 6]]


def odometry(topic):
    return f"""<plugin filename="gz-sim-odometry-publisher-system" name="gz::sim::systems::OdometryPublisher">
      <odom_topic>{topic}</odom_topic><odom_publish_frequency>25</odom_publish_frequency>
      <dimensions>2</dimensions><odom_frame>world</odom_frame></plugin>"""


def box(name, bounds, moving=False):
    x, y, width, height = bounds
    geometry = f"<geometry><box><size>{width} {height} 0.6</size></box></geometry>"
    extra = ""
    if moving:
        extra = odometry("/truth/obstacle") + """<plugin filename="gz-sim-velocity-control-system"
            name="gz::sim::systems::VelocityControl"><topic>/obstacle/cmd_vel</topic></plugin>"""
    return f"""<model name="{name}"><static>{str(not moving).lower()}</static>
      <pose>{x} {y} 0.3 0 0 0</pose><link name="body">
      <inertial><mass>40</mass></inertial><collision name="shape">{geometry}</collision>
      <visual name="obstacle">{geometry}<material><diffuse>0.7 0.34 0.15 1</diffuse></material></visual>
      </link>{extra}</model>"""


def generate(scenario):
    boxes = WALLS + scenario["boxes"]
    map_dir = Path("fixture")
    map_dir.mkdir()
    # Raster coordinates are cell centers, top row first.
    pixels = bytearray()
    for row in range(120):
        y = 3 - (row + 0.5) * 0.05
        for col in range(140):
            x = -3.5 + (col + 0.5) * 0.05
            occupied = any(abs(x - cx) <= w / 2 and abs(y - cy) <= h / 2 for cx, cy, w, h in boxes)
            pixels.append(0 if occupied else 254)
    (map_dir / "map.pgm").write_bytes(b"P5\n140 120\n255\n" + pixels)
    (map_dir / "map.yaml").write_text(yaml.safe_dump(
        dict(image="map.pgm", mode="trinary", resolution=0.05, origin=[-3.5, -3, 0],
             negate=0, occupied_thresh=0.65, free_thresh=0.25)))
    models = [box(f"rack_{i}", bounds) for i, bounds in enumerate(boxes)]
    if "unmapped_box" in scenario:
        models += [box("blocked_pallet", scenario["unmapped_box"])]
    if "moving_box" in scenario:
        models += [box("moving_pallet", scenario["moving_box"], moving=True)]
    (map_dir / "world.sdf.xacro").write_text(f"""<?xml version="1.0"?>
<sdf version="1.9" xmlns:xacro="http://www.ros.org/wiki/xacro"><world name="warehouse">
  <xacro:arg name="headless" default="true"/>
  <physics name="physics" type="ignored"><max_step_size>0.005</max_step_size><real_time_factor>1</real_time_factor></physics>
  <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
  <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
  <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
  <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
  <light name="sun" type="directional"><pose>0 0 4 0 0 0</pose><direction>-0.2 0.1 -1</direction></light>
  <model name="floor"><static>true</static><link name="floor">
    <collision name="surface"><geometry><plane><normal>0 0 1</normal><size>20 20</size></plane></geometry></collision>
    <visual name="surface"><geometry><plane><normal>0 0 1</normal><size>20 20</size></plane></geometry></visual>
  </link></model>
  {"".join(models)}
</world></sdf>
""")
    robot = (SIM / "urdf/gz_waffle.sdf.xacro").read_text()
    if robot.count("</model>") != 1:
        raise ValueError("Unexpected TurtleBot SDF layout")
    old = "<topic>$(arg namespace)/cmd_vel</topic>"
    if robot.count(old) != 1:
        raise ValueError("Expected one Gazebo differential-drive command input")
    robot = robot.replace(old, "<topic>/verification/applied</topic>")
    (map_dir / "robot.sdf.xacro").write_text(robot.replace("</model>", odometry("/truth/robot") + "</model>"))
    (map_dir / "geometry.json").write_text(json.dumps({"static_boxes": boxes + (
        [scenario["unmapped_box"]] if "unmapped_box" in scenario else []),
        "moving_box": scenario.get("moving_box")}, sort_keys=True) + "\n")


def main():
    action, *args = sys.argv[1:]
    if action == "configs":
        source = yaml.safe_load(BASE_PARAMS.read_bytes())
        # Disable MPPI visualization overhead for both roles.
        source["controller_server"]["ros__parameters"]["FollowPath"]["visualize"] = False
        out = Path("/capture")
        (out / "baseline.yaml").write_text(yaml.safe_dump(source))
        source["controller_server"]["ros__parameters"]["FollowPath"]["PathAlignCritic"]["cost_weight"] = 8.0
        (out / "candidate.yaml").write_text(yaml.safe_dump(source))
        return
    suite, scenario_id = args
    scenario = next(s for s in json.loads(Path(suite).read_bytes())["scenarios"] if s["id"] == scenario_id)
    generate(scenario)
    print(*scenario["start"])


if __name__ == "__main__":
    main()
