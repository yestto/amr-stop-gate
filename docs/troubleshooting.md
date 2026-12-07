# Troubleshooting

| Symptom | What to check |
| --- | --- |
| The recorded demo prints `Verified · BLOCK`. | This is the expected candidate result. Open the demo's `index.html`, choose **Compare the two recordings**, then inspect **Candidate stop**. The recorded selector applied the protective stop first. |
| A stopping or navigation review returns HOLD. | Read the reasons in `report.html` or `result.json`. For version 2 stopping reviews, check that the selector CSV belongs to the same run and configuration. For a Nav2 mission, inspect **Telemetry coverage** for missing samples, timestamp disagreement, or data outside the mission window. If the report says the obstacle conflict was unobserved, check whether the crossing occurred during the recorded mission. A release-scope review expects all required scenarios. |
| A moving-obstacle trial returns BLOCK. | Inspect the trial's mission outcome and measured clearance. Keep the run and compare it against the [scenario requirements](../examples/navigation/README.md#follow-a-mission). |
| A rosbag2 directory is rejected. | Supply the directory containing `metadata.yaml` and every declared MCAP part, or a standalone MCAP file. Use native MCAP chunk compression and the required embedded ROS schemas. See the [capture contract](capture-contract.md#inputs). |
| The runner cannot find Docker or the simulator image. | Run `docker context ls` and check the context used for the image build. Set `DOCKER_CONTEXT` and `AMR_SIM_IMAGE` to that context and image tag if they differ from the [example defaults](../examples/navigation/README.md#run-the-example). |
| The tool says the output directory already exists. | Choose a fresh path for `--out` or for the simulator runner's output argument. Keep the original directory as the earlier evidence record. |
| `verify` reports a digest or recomputation error. | Check that the complete bundle was copied, compare the expected SHA-256 with the original trusted value, and check the evaluator version recorded in `result.json`. Preserve the original bundle while investigating. |
| Simulation passed and release approval is pending. | Inspect required physical tests and any approval records with `release-status`. Use the [physical retest workflow](../examples/navigation/README.md#change-impact-and-release-status) to record evidence and request authorized review. |

For help, share the command, evaluator version, operating system, and relevant decision or error. See [support and safe sharing guidance](../SUPPORT.md). Report a suspected false pass through the [security policy](../SECURITY.md).
