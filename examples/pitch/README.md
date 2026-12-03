# Reproduce the warehouse stopping demo

From the root of the source checkout or source archive, use Python 3.11 or newer on macOS or Linux.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/pitch/build.py --out reviews/pitch
```

Open `reviews/pitch/index.html`. The paired replay and the two linked reports run offline. Keep the generated directory together when sharing it. The generator exits successfully after it reproduces the expected simulated `BLOCK` and retest plan. Choose a fresh output path for each build.

The walkthrough uses the [recorded Gazebo pair](../gazebo/README.md) and a [demonstration requirement catalog](../retest/catalog.json). The replay aligns each capture at its own first 1.25 m lidar reference and uses source poses to render the footprints. The static report contains the clearance bounds used for the decision. See [the talk track](PITCH.md) for what to show and how to describe the result.

To recompute a generated report from the stored policy and MCAP files, use the same tool version that produced the review.

```sh
amr-stop-gate verify reviews/pitch/stopping-review
```
