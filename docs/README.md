# AMR Stop Gate documentation

Start with the [recorded stop-source walkthrough](../README.md#reproduce-the-result). It recreates three decisions from the supplied Gazebo recordings and shows how to inspect the final controller’s decision. Run the [Nav2 benchmark](../examples/navigation/README.md#run-the-example) when you want to record fresh goal-driven missions.

| If you want to… | Read |
| --- | --- |
| Check which Python, Node.js, or ROS setup to use | [Compatibility](#compatibility) |
| Review recordings from your robot | [Capture and policy contract](capture-contract.md) and [navigation telemetry contract](architecture.md#navigation-telemetry-contract) |
| Run the CLI and interpret its exit status | [Command reference](cli-reference.md) |
| Inspect the report and timelines in a browser | [Local review workspace](review-workspace.md) |
| Select retests for a release change | [Retest planning](retest-planning.md) and [Nav2 change impact](../examples/navigation/README.md#change-impact-and-release-status) |
| Add the gate to CI | [GitHub Actions integration](github-actions.md) |
| Diagnose a capture, simulator, or verification failure | [Troubleshooting](troubleshooting.md) |
| Understand the implementation and validation boundary | [Architecture](architecture.md) and [first partner pilot](first-pilot.md) |
| Contribute or report a problem | [Contributing](../CONTRIBUTING.md), [support](../SUPPORT.md), and [security reporting](../SECURITY.md) |

## Compatibility

| Workflow | Requirements | Verification in this repository |
| --- | --- | --- |
| Offline CLI and recorded demo | Python 3.11 or newer. The evaluator reads MCAP directly, so ROS 2, Gazebo, and Docker are optional for replay. | The [CI matrix](../.github/workflows/check.yml) runs the Python tests on Ubuntu with 3.11 and 3.13 and on macOS with 3.13. |
| Local review workspace | Python 3.11 or newer and Node.js 22.12 or newer to build the UI. | The [workspace CI job](../.github/workflows/check.yml) uses Ubuntu, Python 3.12, and Node.js 24. See the [workspace setup](review-workspace.md). |
| Fresh Nav2 simulation | Docker and the supplied image recipe with ROS 2 Jazzy, Nav2, and Gazebo. | The [navigation workflow](../.github/workflows/navigation.yml) runs the [example image](../examples/navigation/Dockerfile) on Ubuntu. The [local launcher](../examples/navigation/run-pair.sh) defaults to Docker Desktop's `desktop-linux` context. |
| Robot recordings | Standalone MCAP or a native rosbag2 directory with MCAP storage. The required ROS signals depend on the workflow. | Start with the [capture contract](capture-contract.md) for controlled stopping and the [navigation contract](architecture.md#navigation-telemetry-contract) for paired missions. |

The CI versions describe the tested configurations. Review the [changelog](../CHANGELOG.md) when upgrading. Keep the original evidence bundle and the evaluator version used to generate it so a reviewer can reproduce the original decision.
