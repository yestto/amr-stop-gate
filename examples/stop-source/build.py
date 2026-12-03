# SPDX-License-Identifier: Apache-2.0
"""Build the three reviews from the recorded Gazebo cases and native selector exports."""
import argparse
import csv
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from amr_stop_gate.cli import (attach_stopping_review, build_review, prepare_output, publish_output,
                               result_json, verified_review)
from amr_stop_gate.retest import report, retest_plan

HERE = Path(__file__).resolve().parent
ROLES = ("baseline", "candidate")


def build(out):
    prepare_output(out)
    with TemporaryDirectory(dir=out.parent) as temporary:
        root = Path(temporary) / "demo"
        root.mkdir()
        pair = root / "intervention"
        pair.mkdir()
        src = {role: HERE / f"{role}.mcap" for role in ROLES}
        traces = {role: HERE / f"{role}.csv" for role in ROLES}
        builds = {}
        for role in ROLES:
            snapshot = pair / "snapshots" / role
            snapshot.mkdir(parents=True)
            for name in ("world.sdf", "selector.py", "approach.py", "record.sh", "monitor"):
                filename = f"{role}.yaml" if name == "monitor" else name
                shutil.copyfile(HERE / "simulator" / filename, snapshot / name)
            with traces[role].open(newline="") as stream:
                builds[role] = "sha256:" + next(csv.DictReader(stream))["config_sha256"]
        policy = HERE / "policy.json"
        single = root / "software"
        build_review("assess", {"capture": src["baseline"]}, {"capture": builds["baseline"]},
                     policy, single, controllers={"capture": traces["baseline"]})
        compared = pair / "stopping-review"
        build_review("compare", src, builds, policy, compared, controllers=traces)
        missing = root / "missing" / "stopping-review"
        build_review("compare", src, builds, policy, missing, controllers={"baseline": traces["baseline"]})
        for bundle, verdict in ((single, "PASS"), (compared, "BLOCK"), (missing, "HOLD")):
            if verified_review(bundle)["decision"] != verdict:
                raise ValueError(f"Recorded demonstration did not reproduce {verdict} in {bundle.name}")
        target = pair / "retest-plan"
        target.mkdir()
        catalog = target / "catalog.json"
        shutil.copyfile(HERE / "catalog.json", catalog)
        plan = retest_plan(pair / "snapshots/baseline", pair / "snapshots/candidate", catalog)
        attach_stopping_review(plan, compared, target)
        if plan["decision"] != "RETEST" or list(plan["changes"]) != ["monitor"]:
            raise ValueError("The monitor change must select the named physical retest.")
        (target / "plan.json").write_text(result_json(plan), encoding="utf-8")
        (target / "report.html").write_text(report(plan), encoding="utf-8")
        (pair / "review.json").write_text(json.dumps({"title": "Which layer stopped the robot?"}), encoding="utf-8")
        shutil.copyfile(HERE / "index.html", root / "index.html")
        publish_output(root, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.out)
    print(f"Open {args.out.resolve() / 'index.html'}")
