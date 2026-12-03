# Run the review workspace

The React and TypeScript application uses Vite for the build. A local FastAPI service opens verified evidence, calls the same Python verifier as the CLI, and serves the compiled application. It stores each review as an evidence directory with the original inputs, policy, result and HTML report.

![Release review showing a candidate protective intervention and the open physical retest.](demo/stop-source-review.png)

## Build and start

Use Python 3.11 or newer and Node.js 22.12 or newer. Run the following from the project root. If you already built `reviews/stop-source` from the main README, reuse it and skip the `build.py` command below.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[workspace]'
npm --prefix web ci
npm --prefix web run build
python examples/stop-source/build.py --out reviews/stop-source
amr-stop-gate-workspace \
  --assets web/dist --workspace reviews/workspace --demo reviews/stop-source/intervention
```

Open `http://127.0.0.1:8765` and select **Which layer stopped the robot?** Open **Evidence → Candidate stop** for the synchronized plots or **Retest plan** for the simulation and physical checks. **Download review** exports the evidence, policy, and the linked snapshots where available. The generated evidence remains usable through the CLI.

**New comparison** accepts two standalone ROS 2 MCAP recordings up to 128 MiB each and a version 1 or 2 policy. Expand **Controller evidence** to attach the selector CSVs for version 2. The service saves the review locally. Use the CLI for split rosbag2 recordings and to build a retest plan. To open the recorded source comparison in the workspace, follow the [stop source walkthrough](../examples/stop-source/README.md).

The service binds to localhost. This alpha provides a single-user local workspace. The demo acceptance limits and dependency catalog are illustrative, and physical release verification is open.
