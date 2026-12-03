# AMR Stop Gate pitch and demo

## 30-second pitch

When a warehouse robot gets a software or configuration update, its release engineer needs to know which safety checks to rerun and what evidence supports the decision. AMR Stop Gate connects the changed files to a reviewer-owned requirement catalog. In our Gazebo demo, shortening one Nav2 stop zone took the closest sampled clearance from about 79 cm to 7.5 cm. The tool blocked that candidate under the demo policy, reproduced the result from ROS 2 recordings, and surfaced the physical check that remains open.

## What to show

1. Open `index.html` from the demo bundle. Show the **1.05 m** baseline stop zone and the **0.34 m** candidate zone. Both runs requested **0.80 m/s** toward the same fixed obstacle. Click **Lidar reference**, then **Play**. The runs share a distance scale and each starts its replay clock at the same lidar reference range.
2. Click **Baseline stop command**, then **Candidate stop command**. The commands arrived **0.251 s** and **1.152 s** after that reference. Click **Both at rest**. The closest sampled gaps were **79.5 cm** and **7.5 cm**. Each robot traveled about **21 cm** after the stop command. In this pair, the clearance difference arose before that command.
3. Open **Stopping timeline and evidence**. The top plot shows clearance from ground-truth pose. The lower plot shows the requested and filtered commands. Jump to **Candidate stop** to compare the two at **1.152 s**, after the **0.50 s** deadline. Then open **Retest plan and snapshot hashes**. Find `SIM-STOP-01` and `HW-STOP-01`, the checks selected for the changed braking file. The simulation evidence is attached and the physical trial remains open.

## Ask for one real case

Start with the release or validation lead at an AMR maker or warehouse integrator. Ask them to bring one recent stopping-related update, the acceptance policy their team used, and a pair of recordings they can share. Offer to run it locally with them. Measure how long their usual review takes, whether the package reproduces the conclusion, and whether the reviewer can identify the required physical retest from the evidence. Use those results to decide whether to pursue a paid pilot.

## What the evidence supports

- The demo covers straight travel toward one stationary object with Nav2 Collision Monitor in Gazebo. The clearance metric comes from Gazebo ground-truth pose. ROS 2 MCAP holds the requested velocity, filtered velocity, lidar and pose. The offline evaluator uses deterministic checks.
- The retest catalog and deployment snapshots are illustrative. The capture was run before these demo snapshots were assembled. In a pilot, record the exact deployment digest at capture time and use the customer's accepted requirements and measurements.
- Cite the simulation as an engineering demonstration. Physical commissioning and release approval remain with the responsible team. The exact tool version appears in the machine-readable review.

## Recheck the evidence in the bundle

From the extracted demo directory, install the tool version shown in `stopping-review/result.json` and run the commands below. The second command writes to a fresh directory and returns exit code 1 for `RETEST`.

```sh
amr-stop-gate verify stopping-review
amr-stop-gate plan-retest \
  --baseline snapshots/baseline --candidate snapshots/candidate \
  --catalog retest-plan/catalog.json --stopping-review stopping-review \
  --out reproduced-retest
```
