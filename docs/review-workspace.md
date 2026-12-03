# Run the review workspace

The React and TypeScript application uses Vite for the build. A local FastAPI service opens verified evidence, calls the same Python verifier as the CLI, and serves the compiled application. It stores each review as an evidence directory with the original inputs, policy, result and HTML report.

![Release review with the blocked candidate, baseline and candidate clearance, and the open physical retest.](demo/review-workspace.png)

## Build and start

Use Python 3.11 or newer and Node.js 22.12 or newer. From the source checkout:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[workspace]'
npm --prefix web ci
npm --prefix web run build
python examples/pitch/build.py --out reviews/demo
amr-stop-gate-workspace \
  --assets web/dist --workspace reviews/workspace --demo reviews/demo
```

Open `http://127.0.0.1:8765` and select **Warehouse stop-zone change**. The sample reproduces a blocked Gazebo comparison. Open **Evidence** for the synchronized plots and **Retest plan** for the simulation and physical checks. **Download review** exports the evidence, policy, and the linked snapshots where available. The generated evidence remains usable through the CLI.

**New comparison** accepts two standalone ROS 2 MCAP recordings up to 128 MiB each and a version 1 or 2 policy. Expand **Controller evidence** to attach the selector CSVs for version 2. The service saves the review locally. Use the CLI for split rosbag2 recordings and to build a retest plan. To open the recorded source comparison in the workspace, follow the [stop source walkthrough](../examples/stop-source/README.md).

The service binds to localhost. This release candidate is a single-user local workspace. The demo acceptance limits and dependency catalog are illustrative, and physical release verification is open.
