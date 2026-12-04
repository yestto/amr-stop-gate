# SPDX-License-Identifier: Apache-2.0
"""Fixed candidate evaluation. The search algorithm is intentionally external."""
import json
import math
from pathlib import Path
from statistics import mean

import yaml

from .bag import digest
from .impact import fingerprint
from .navigation import yaml_config

# This adapter exposes navigation scoring weights. Expanding the surface requires code review.
CRITICS = {f"controller_server.ros__parameters.FollowPath.{name}.cost_weight" for name in
           ("PathAlignCritic","PathFollowCritic","PathAngleCritic","GoalCritic","GoalAngleCritic")}


def admissible(name, value, policy):
    if name not in CRITICS or name not in policy["approved_tunables"]:
        raise ValueError("Unapproved tunable: " + name)
    low, high = policy["approved_tunables"][name]
    if type(value) not in (int,float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError("Parameter outside approved bounds: " + name)


def propose(baseline, changes, policy, target):
    config = yaml_config(baseline)
    if not changes:
        raise ValueError("An explicit candidate parameter change is required")
    for name, value in changes.items():
        admissible(name,value,policy)
        node = config
        *parents, leaf = name.split(".")
        for parent in parents:
            node = node[parent]
        if leaf not in node:
            raise ValueError("Baseline lacks the approved parameter")
        node[leaf] = value
    with target.open("x") as stream:
        yaml.safe_dump(config,stream)


def comparable(r):
    return dict(baseline=r["inputs_sha256"]["baseline.yaml"], policy=r["release_policy_sha256"],
                image=r["runtime"]["image_id"], revision=r["runtime"]["git_revision"],
                capture_sources=r["runtime"]["source_sha256"], evaluation_sources=r["evaluation_source_sha256"])


def check_partition(r, policy, group):
    if (r.get("evaluation_scope") != group or sorted(s["id"] for s in r["scenarios"]) != sorted(policy[group])
            or r["repeats"] < 2):
        raise ValueError("Requires an isolated, repeated " + group + " capture")


def dominates(left,right):
    return all(a <= b for a,b in zip(left,right)) and any(a < b for a,b in zip(left,right))


def rank(runs, policy):
    if not runs:
        raise ValueError("A training evidence bundle is required")
    base = comparable(runs[0])
    controls = runs[0]["inputs_sha256"]["suite.json"], runs[0]["repeats"]
    candidates, rejected, seen = [], [], set()
    for r in runs:
        check_partition(r,policy,"training")
        if comparable(r) != base or (r["inputs_sha256"]["suite.json"], r["repeats"]) != controls:
            raise ValueError("Training evidence uses different baseline, scenarios, seeds, environment or policy")
        config = r["inputs_sha256"]["candidate.yaml"]
        if config in seen:
            raise ValueError("Duplicate candidate configuration")
        seen.add(config)
        try:
            if r["verdict"] != "PASS":
                raise ValueError("Disqualified by simulation " + r["verdict"])
            if not r["config_diff"]:
                raise ValueError("No change")
            for diff in r["config_diff"]:
                if diff["change"] != "modified":
                    raise ValueError("Only existing approved tunables can change")
                admissible(".".join(diff["path"]),diff["candidate"],policy)
            summaries = [s["metrics"] for s in r["scenarios"] if s["expected"] == "SUCCEEDED"]
            values = [mean(s[name]["paired_delta_median"] for s in summaries) for name in policy["objectives"]]
            if not all(math.isfinite(v) for v in values) or not dominates(values,[0.]*len(values)):
                raise ValueError("No qualifying Pareto improvement over baseline")
        except (ValueError, KeyError) as error:
            rejected.append(dict(config=config,reason=str(error)))
            continue
        candidates.append(dict(config=config,training_basis=r["basis_sha256"],delta=values))
    fronts = []
    while candidates:
        front = [x for x in candidates if not any(dominates(y["delta"],x["delta"]) for y in candidates)]
        front.sort(key=lambda x: (x["delta"], x["config"]))
        fronts.append(front)
        candidates = [x for x in candidates if x not in front]
    return dict(schema=1, objectives=policy["objectives"], context=base, fronts=fronts,
                selected=fronts[0][0]["config"] if fronts else None, disqualified=rejected,
                training_capture_sha256=controls[0], repeats=controls[1])


def validate_held_out(selection, run, policy):
    check_partition(run,policy,"held_out")
    if (not selection["selected"] or selection["selected"] != run["inputs_sha256"]["candidate.yaml"]
            or comparable(run) != selection["context"] or run["repeats"] != selection["repeats"]):
        raise ValueError("Held-out evidence differs from the frozen winner, repeats or evaluation context")
    verdict = run["verdict"]
    if verdict == "PASS":
        scores = [s["metrics"] for s in run["scenarios"] if s["expected"] == "SUCCEEDED"]
        gains = [mean(s[k]["paired_delta_median"] for s in scores) for k in policy["objectives"]]
        verdict = "VALIDATED" if all(math.isfinite(x) and x <= 0 for x in gains) else "NO QUALIFYING IMPROVEMENT"
    return dict(candidate=selection["selected"], result=verdict, validation_basis=run["basis_sha256"],
                ranking_sha256=fingerprint(selection))


def add_commands(commands):
    for name in ("propose-candidate","rank-candidates","validate-held-out"):
        p=commands.add_parser(name)
        p.add_argument("--policy",type=Path,required=True)
        p.add_argument("--expect-policy-sha256",required=True)
        if name == "propose-candidate":
            for k in ("baseline","changes","out"):
                p.add_argument("--"+k,type=Path,required=True)
        elif name == "rank-candidates":
            p.add_argument("--training",type=Path,required=True,nargs="+")
            p.add_argument("--out",type=Path,required=True)
        else:
            p.add_argument("--ranking",type=Path,required=True)
            p.add_argument("--expect-ranking-sha256",required=True)
            p.add_argument("--review",type=Path,required=True)


def run(args, verify, load_policy):
    actual = digest(args.policy)
    if actual != args.expect_policy_sha256:
        raise ValueError("Approved policy digest mismatch")
    policy = load_policy(args.policy)
    if args.command == "propose-candidate":
        propose(args.baseline,json.loads(args.changes.read_bytes()),policy,args.out)
        return 0
    if args.command == "rank-candidates":
        runs = [verify(p) for p in args.training]
        if any(r.get("release_policy_sha256") != actual for r in runs):
            raise ValueError("Review policy digest differs from approved policy")
        selection = rank(runs,policy)
        with args.out.open("x") as stream:
            json.dump(selection,stream,indent=2,sort_keys=True,allow_nan=False)
        print("Frozen ranking SHA-256",digest(args.out))
        return 0 if selection["selected"] else 2
    if digest(args.ranking) != args.expect_ranking_sha256:
        raise ValueError("Frozen ranking digest mismatch")
    review = verify(args.review)
    if review.get("release_policy_sha256") != actual:
        raise ValueError("Held-out policy digest mismatch")
    result=validate_held_out(json.loads(args.ranking.read_bytes()),review,policy)
    print(json.dumps(result,indent=2))
    return 0 if result["result"] == "VALIDATED" else 1 if result["result"] == "FAIL" else 2
