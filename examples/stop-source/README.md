# Test the stop source MVP

This experiment asks whether the Nav2 Collision Monitor stop reached the simulated wheels first. The other possible source is a downstream protective override. [The approach driver](simulator/approach.py) supplies the same fixed 0.80 m/s command in both captures. The Collision Monitor filters that input using the simulated lidar, and the final selector sends the applied command to Gazebo. This fixture exercises one stopping component under a controlled input. A goal-driven navigation test exercises Nav2’s planner and controller as well.

Both releases met the example minimum clearance of 25 cm, maximum clearance loss of 15 cm and 0.50 s final-command deadline. Only the baseline met the software-source requirement.

| Recorded case | Closest sampled clearance | First applied stop after lidar reference | Source verdict | Gate |
| --- | ---: | ---: | --- | --- |
| Baseline, full evidence | 79.5 cm | 0.251 s | Software, MET | PASS on single-run assessment |
| Candidate, full evidence | 67.5 cm | 0.401 s | Protection, MISSED | BLOCK against baseline |
| Same candidate, CSV withheld | 67.5 cm | 0.401 s | INCONCLUSIVE | HOLD against baseline |

## Open the three reports

From the project root with Python 3.11 or newer, use a fresh output directory. This replays recorded evidence offline.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[workspace]'
python examples/stop-source/build.py --out reviews/stop-source
open reviews/stop-source/index.html
```

On Linux, open the HTML file in your browser. Choose the protective override, then **Candidate stop** on the timeline. The dashed software trace stays at 0.80 m/s while the solid applied command falls to zero. The independently measured simulated pose shows the robot coming to rest. Open the retest report to see the changed monitor configuration and the named physical check, `HW-SOURCE-01`.

To use the React workspace with the same pair, build the frontend and select port 8767. Choose **New comparison**, upload both example MCAPs and the policy, expand **Controller evidence**, then upload the matching CSVs. Run again with only the baseline CSV to see HOLD. Downloads include the original inputs.

```sh
npm --prefix web ci
npm --prefix web run build
amr-stop-gate-workspace --assets web/dist --workspace reviews/workspace \
  --demo reviews/stop-source/intervention --port 8767
```

## Run your own evidence through the CLI

```sh
case_dir=examples/stop-source
amr-stop-gate compare --baseline "$case_dir/baseline.mcap" --candidate "$case_dir/candidate.mcap" \
  --baseline-controller "$case_dir/baseline.csv" --candidate-controller "$case_dir/candidate.csv" \
  --policy "$case_dir/policy.json" --out reviews/my-source-comparison
amr-stop-gate verify reviews/my-source-comparison
```

The first command exits 1 for the demonstrated BLOCK. Verification exits 0 when it reproduces the saved verdict and HTML. PASS exits 0 and HOLD exits 2 when assessing a requirement. For one recording, use `assess --capture ... --capture-controller ... --policy ... --out ...`. The GitHub Action accepts `baseline-controller` and `candidate-controller` alongside its existing inputs.

## Capture contract

The version 2 policy adds a required first source, the pre-selector software command topic, a recorded run identity topic, the combined relative clock error bound and maximum allowed receipt lag. The base policy maps `filtered` to the **final applied command**. The requirement is for a straight, steady approach with a single stop. The read-only CSV is the final command selector’s decision stream in the recording clock domain. The two source names are `software` and `protection`. The example selector accepts the Nav2 command or overrides it with zero, then logs its selection. It shares the Gazebo lidar with Nav2.

```text
run_id,config_sha256,sequence,time_ns,software_mps,selected,applied_mps
```

Each row records the decision sequence, timestamp in nanoseconds, software velocity, selected input and applied velocity at that decision. A ROS `std_msgs/msg/String` on the configured identity topic periodically emits `run_id:config_sha256`. Both sources must identify the same run and configuration. Software and applied stop transitions must agree with the independent ROS command recordings within the declared clock and receipt bounds. The verifier checks coverage through the observation window. These checks assume that the selector export is authoritative for the final command path and that supplied clock bounds are justified. A checksum identifies the captured bytes. A platform owner must establish the trustworthiness of the recording and adapter.

The final command, source requirement and measured rest are separate observations. Gaps, cross-run traces, contradictory commands, ambiguous simultaneous requests or clock bounds that cross the requirement deadline leave the source claim inconclusive. A demonstrated stopping violation or source violation blocks the applicable review. For a real platform, the integrator defines the requirement and provides a read-only adapter, a common clock with documented error, and independent motion measurements. The physical test remains open.

### Motion evidence for a stop

Positive source credit requires independent pose samples showing forward movement immediately before and after the selected command, followed by measured rest. The verifier uses up to 100 ms on each side, excludes the interval of clock uncertainty and subtracts twice the per-sample clearance error from the observed forward displacement. The resulting lower bound must exceed the configured rest speed times the measured interval on each side. Sparse samples, an already stationary robot, or an effectively instantaneous stop with unresolved travel leave attribution inconclusive. A directly observed wrong or late selection still violates the command requirement.

The applied command is downstream of the selector. Its receipt may precede selector issuance only within the declared clock error. The upstream software command can be recorded before selection. In the workspace, expand **Inspect motion evidence** to see the bounds and download the controller decisions.

## Record a fresh simulated pair

On a Mac with Docker Desktop, use the existing `project-2028-nav2:jazzy` image. If needed, build the simulator image from this directory’s Dockerfile. Set `DOCKER_CONTEXT` to your Docker context on other systems.

```sh
docker --context desktop-linux build -t project-2028-nav2:jazzy examples/stop-source/simulator
bash examples/stop-source/simulator/record-pair.sh reviews/fresh-source-capture
```

Each role produces a native rosbag2 MCAP directory, selector CSV and Gazebo playback log. Pass the two `run` directories and `controller.csv` files to the CLI. For the visual playback on a Mac with Gazebo installed, run the server in one terminal and the GUI in another, using the same partition in both.

```sh
GZ_PARTITION=source-review gz sim -s --playback reviews/fresh-source-capture/candidate/playback
```

```sh
GZ_PARTITION=source-review gz sim -g
```

Select Play. Each recording shows one vehicle. The two capture-time configuration IDs cover the monitor YAML, selector, approach publisher, recording script and world definition. For each role the fixture builder reconstructs that snapshot and checks its digest before attaching the source comparison to the retest plan. The recording launcher pins both containers to one image ID and writes that ID, the platform, and any registry digests to `runtime.json` beside the two captures. Keep this file with the raw trial. The verifier checks the configured evidence streams. It does not authenticate the Docker runtime. Fresh simulation timing and pose measurements can vary. Reproducing a saved review uses its exact inputs.
