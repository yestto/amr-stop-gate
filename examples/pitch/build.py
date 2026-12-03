# SPDX-License-Identifier: Apache-2.0

"""Reproduce the Project 2028 stopping demo and its interactive view."""

import argparse
import json
import math
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from amr_stop_gate.bag import digest
from amr_stop_gate.cli import main as gate_main
from amr_stop_gate.policy import load_policy
from amr_stop_gate.recording import read_recording

HERE = Path(__file__).resolve().parent
RETEST = HERE.parent / "retest"
GAZEBO = HERE.parent / "gazebo"
ROLES = ("baseline", "candidate")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def gate(expected, *args):
    code = gate_main(list(map(str, args)))
    if code != expected:
        raise ValueError(f"{args[0]} returned {code}, expected {expected} for this demo")


def replay_data(result, policy, review, snapshots):
    start = -0.55
    last_rest = max(run["stop_confirmed_time_s"] - run["reference_time_s"]
                    for run in result["runs"].values())
    end = round(last_rest + 0.30, 3)
    runs = {}
    for role in ROLES:
        run = result["runs"][role]
        reference = run["reference_time_s"]
        poses = read_recording(review / f"{role}.mcap", policy).pose
        samples = []
        for pose in poses:
            relative = pose.t - reference
            if relative < start - policy["max_pose_gap_s"] or relative > end + policy["max_pose_gap_s"]:
                continue
            front = (pose.x + policy["half_length_m"] * abs(math.cos(pose.yaw))
                     + policy["half_width_m"] * abs(math.sin(pose.yaw)))
            clearance = policy["target_front_x_m"] - front
            samples.append([round(value, 8) for value in (relative, pose.x, pose.y, pose.yaw, clearance)])
        if not samples or samples[0][0] > start or samples[-1][0] < end:
            raise ValueError(f"{role} pose data does not cover the replay interval")
        runs[role] = {
            "pose": samples,
            "field": read_json(snapshots / role / "braking.json")["forward_stop_polygon_m"],
            "command": run["reference_to_stop_command_s"],
            "rest": run["stop_confirmed_time_s"] - reference,
            "clearance": run["minimum_sampled_clearance_m"],
        }
    return {
        "start": start, "end": end, "runs": runs,
        "obstacle": policy["target_front_x_m"],
        "halfLength": policy["half_length_m"], "halfWidth": policy["half_width_m"],
        "referenceRange": policy["reference_range_m"],
        "loss": result["clearance_loss_breakdown_m"]["total_sampled_clearance_loss"],
        "before": result["clearance_loss_breakdown_m"]["extra_travel_before_stop_command"],
        "minimum": policy["min_clearance_m"], "deadline": policy["max_request_delay_s"],
    }


def build(out, scratch):
    catalog = RETEST / "catalog.json"
    policy_file = GAZEBO / "policy.json"
    snapshots = out / "snapshots"
    for role in ROLES:
        shutil.copytree(RETEST / role, snapshots / role)
    planning = ("plan-retest", "--baseline", snapshots / "baseline", "--candidate", snapshots / "candidate",
                "--catalog", catalog)
    preliminary = scratch / "preliminary"
    gate(1, *planning, "--out", preliminary)
    snapshot_ids = read_json(preliminary / "plan.json")["snapshot_ids"]

    review = out / "stopping-review"
    gate(1, "compare", "--policy", policy_file,
         "--baseline", GAZEBO / "baseline.mcap", "--baseline-build", snapshot_ids["baseline"],
         "--candidate", GAZEBO / "candidate.mcap", "--candidate-build", snapshot_ids["candidate"],
         "--out", review)
    gate(0, "verify", review)
    gate(1, *planning, "--stopping-review", review, "--out", out / "retest-plan")
    result = read_json(review / "result.json")
    plan = read_json(out / "retest-plan" / "plan.json")
    attachment = plan["stopping_review"]
    selected = next(item for item in plan["requirements"] if item["id"] == attachment["requirement_id"])
    if (result["decision"] != "BLOCK" or plan["decision"] != "RETEST"
            or attachment["decision"] != result["decision"]
            or attachment["result_sha256"] != digest(review / "result.json")
            or selected["changed_dependencies"] != ["braking.json"]
            or {check["id"] for check in selected["checks"]} != {"SIM-STOP-01", "HW-STOP-01"}
            or [result["runs"][role]["status"] for role in ROLES] != ["PASS", "FAIL"]):
        raise ValueError("The evidence no longer matches the advertised demo")

    data = replay_data(result, load_policy(review / "policy.json"), review, snapshots)
    template = (HERE / "demo.html").read_text(encoding="utf-8")
    embedded = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    (out / "index.html").write_text(template.replace("__REPLAY_DATA__", embedded), encoding="utf-8")
    for name in ("LICENSE", "NOTICE"):
        (out / name).write_bytes((HERE.parents[1] / name).read_bytes())
    (out / "PITCH.md").write_bytes((HERE / "PITCH.md").read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out.resolve()
    try:
        if out.exists() or out.is_relative_to(HERE.parent):
            raise ValueError("Choose a new output directory outside the example inputs")
        out.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out.parent, prefix=".pitch-") as temporary:
            scratch = Path(temporary)
            bundle = scratch / "bundle"
            bundle.mkdir()
            build(bundle, scratch)
            out.mkdir()
            try:
                os.replace(bundle, out)
            except OSError:
                out.rmdir()
                raise
    except (OSError, ValueError, TypeError, KeyError, StopIteration) as error:
        print(f"Demo build failed. {error}", file=sys.stderr)
        return 1
    print(f"Open {out / 'index.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
