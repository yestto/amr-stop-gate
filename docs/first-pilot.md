# First partner pilot

Can a release engineer tell which command source acted first on their own robot, reproduce the decision, and identify which physical check a configuration change requires? The first pilot covers one AMR, one fixed obstacle in a straight aisle, and one change affecting the stop. The partner can start with existing lab recordings.

## Before opening the results

The partner names the release reviewer, the owner of the final command selector, and the person authorized to approve physical retests. Together they write down which source must act, the response deadline, the minimum clearance and the permitted loss relative to the baseline. Record the requirement revision and the reason for each limit. The simulation example’s limits are specific to its fixture.

For each run, obtain a ROS 2 MCAP, a read-only export from the final command selector, the configuration identity, and independently measured robot motion. Ask who measured the relative clock error and the position accuracy, and where those bounds are recorded. Document whether another actuator, controller or protective device can intervene after the exported selection. An unobserved intervention limits attribution to the recorded command path. [Input formats and example signals](../examples/stop-source/README.md#capture-contract)

## Blind review

The partner keeps their expected outcomes separate while a second engineer runs the verifier. Choose examples already present in the partner’s records. Use copies of recordings for the missing-evidence exercise.

| Evidence case | What the reviewer should see |
| --- | --- |
| Required software source selected in time, motion corroborated, all stopping limits satisfied | PASS with the selector row, timing interval and measured clearance |
| Another source selected first while software still requested motion | BLOCK on the source requirement, even if the clearance check passes |
| Same second case with the selector export withheld and stopping limits satisfied | HOLD with a reason identifying the missing evidence |

Include the repeated runs the partner has for each configuration. Record the result of each run, the number of runs, and any disagreement. Replaying one saved capture checks reproducibility. Repeating the physical scenario measures run-to-run variation.

## What counts as a successful pilot

- The two engineers independently identify the same first source and disposition for every case with an agreed reference outcome. They can point to the selector sequence, the applied command and the independent motion record. Investigate every disagreement and retain inconclusive cases in the tally.
- A second machine reproduces the reviewed result from the exported bundle with the recorded verifier version. The reviewer can identify the configuration change and the outstanding physical check.
- The partner records how long their usual review and the tool-assisted review took, what evidence was unavailable, and whether they want to use it on their next release.

Keep physical acceptance with the partner’s authorized reviewer. The example physical check `HW-SOURCE-01` stays open until the partner performs and records its own applicable procedure.
