# SPDX-License-Identifier: Apache-2.0
"""Engineer-declared navigation parameter coverage and physical validation scope."""
import hashlib
import json

from .navigation import parameter_diff, read_json, yaml_config


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def load_policy(path):
    p = read_json(path)
    scenarios = set(p["scenarios"])
    train, held = set(p["training"]), set(p["held_out"])
    if (p["schema"] != 1 or not train or not held or train & held or train | held != scenarios
            or set(p["scenario_sha256"]) != scenarios or not p["objectives"]
            or len(scenarios) != len(p["scenarios"]) or not p["physical"]):
        raise ValueError("Invalid scenario partitions or missing physical validation policy")
    for name, rule in p["parameters"].items():
        if (not name or not rule["requirements"] or not rule["scenarios"] or not rule["retests"]
                or set(rule["scenarios"]) - scenarios or set(rule["retests"]) - p["physical"].keys()):
            raise ValueError("Invalid parameter mapping for " + name)
    return p


def impact(diff, policy):
    mappings, unmapped = {}, []
    selected, tests = set(), set()
    for change in diff:
        key = ".".join(change["path"])
        if key not in policy["parameters"]:
            unmapped.append(key)
            continue
        mapping = policy["parameters"][key]
        mappings[key] = mapping
        selected.update(mapping["scenarios"])
        tests.update(mapping["retests"])
    if unmapped or not diff:
        selected.update(policy["scenarios"])
        tests.update(policy["physical"])
    return dict(mapped=mappings, unmapped=unmapped, needs_engineering_review=bool(unmapped),
                selected_scenarios=sorted(selected), evidence_to_reassess=sorted(selected),
                physical_retests={k: dict(policy["physical"][k], status="PENDING", reason=list(mappings) + unmapped
                                           or ["Baseline validation"]) for k in sorted(tests)})


def plan_files(baseline, candidate, policy):
    return impact(list(parameter_diff(yaml_config(baseline), yaml_config(candidate))), load_policy(policy))
