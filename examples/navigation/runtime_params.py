# SPDX-License-Identifier: Apache-2.0
"""Read active ROS node parameters before the first mission goal."""
import json
from pathlib import Path

import rclpy
from rclpy.parameter import parameter_value_to_python
from rclpy.parameter_client import AsyncParameterClient


def snapshot(nav):
    result = {}
    for name in ("controller_server", "planner_server", "collision_monitor", "velocity_smoother",
                 "local_costmap/local_costmap", "global_costmap/global_costmap", "bt_navigator",
                 "behavior_server", "amcl"):
        client = AsyncParameterClient(nav, "/" + name)
        if not client.wait_for_services(timeout_sec=5):
            raise RuntimeError("Runtime parameter services missing for " + name)

        def read(future):
            rclpy.spin_until_future_complete(nav, future, timeout_sec=5)
            if not future.done() or future.result() is None:
                raise RuntimeError("Parameter snapshot timed out for " + name)
            return future.result()

        names = sorted(read(client.list_parameters([], 0)).result.names)
        descriptions = read(client.describe_parameters(names)).descriptors
        names = [d.name for d in descriptions if d.type]
        values = read(client.get_parameters(names)).values
        if names and not values:
            # rclcpp rejects a batch containing any declared-but-uninitialized parameter.
            # Resolve each name so one unset optional parameter cannot hide the rest.
            result[name] = {}
            for key in names:
                single = read(client.get_parameters([key])).values
                result[name][key] = parameter_value_to_python(single[0]) if single else None
            continue
        if not names or len(values) != len(names):
            raise RuntimeError("Incomplete runtime parameter snapshot for " + name + f" ({len(values)} values, {len(names)} names)")
        result[name] = {key: parameter_value_to_python(v) for key, v in zip(names, values)}
    Path("resolved.json").write_text(json.dumps(result, sort_keys=True, allow_nan=False) + "\n")
