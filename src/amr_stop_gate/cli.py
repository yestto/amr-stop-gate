# SPDX-License-Identifier: Apache-2.0

import argparse
import csv
import hashlib
import html
import json
import re
import shutil
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from mcap.exceptions import McapError

from . import __version__
from .bag import bundle_input, digest, fingerprints, snapshot
from .charts import STYLES, clearance_chart, stopping_timeline, timeline_samples
from .evaluate import assess, clearance_loss_breakdown, compare
from . import release, optimization
from .impact import fingerprint, impact, load_policy as load_release_policy, plan_files
from .navigation import read_json, FIXTURE_FILES, ROLES, evaluate_suite, load_suite
from .navigation_report import navigation_report
from .policy import load_policy
from .recording import read_recording
from .retest import report as retest_report
from .retest import retest_plan
from .source import assess_source, MAX_TRACE_BYTES

REVIEW_INPUTS = {"compare": ("baseline", "candidate"), "assess": ("capture",)}
METRICS = (
    ("Robot start position along aisle (m)", "start_x_m"),
    ("Closest sampled clearance (m)", "minimum_sampled_clearance_m"),
    ("Estimated clearance bounds (m)", "clearance_bounds_m"),
    ("Clearance at lidar reference (m)", "clearance_at_reference_m"),
    ("Clearance at stop command (m)", "clearance_at_stop_command_m"),
    ("Lidar reference to stop command (s)", "reference_to_stop_command_s"),
    ("Forward travel after stop command (m)", "post_command_forward_travel_m"),
    ("Recording time origin (ns)", "recording_time_origin_ns"),
    ("Lidar reference after origin (s)", "reference_time_s"),
    ("Stop command after origin (s)", "stop_command_time_s"),
    ("Closest sampled clearance after origin (s)", "minimum_clearance_time_s"),
    ("Sustained stop after origin (s)", "stop_confirmed_time_s"),
    ("Evidence window after origin (s)", "window_s"),
)


def review(directory, mode, builds):
    pd = directory / "policy.json"
    p = load_policy(pd)
    runs, timelines = {}, {}
    for role in REVIEW_INPUTS[mode]:
        path = bundle_input(directory, role)
        inputs = fingerprints(path)
        recording = None
        try:
            recording = read_recording(path, p)
            result = assess(recording, p)
            result.update(recording_time_origin_ns=str(recording.time_origin_ns),
                          recorded_message_types=recording.message_types)
        except (McapError, ValueError, AttributeError, KeyError, IndexError,
                TypeError, OverflowError, EOFError, OSError, struct.error, RuntimeError) as error:
            result = {"status": "INVALID", "reasons": [f"Recording could not be read: {error}"]}
        if result["status"] in {"PASS", "FAIL"}:
            timelines[role] = timeline_samples(recording, p, result)
        controller = directory / f"{role}-controller.csv"
        if "stop_source" in p:
            if controller.is_symlink():
                raise ValueError("Controller export must be a regular file.")
            if controller.exists():
                inputs["files_sha256"][controller.name] = digest(controller)
            software = []
            try:
                result["stop_source"], software = assess_source(path, controller, recording, result, p, builds[role])
            except (McapError, ValueError, AttributeError, KeyError, IndexError, TypeError,
                    OverflowError, EOFError, OSError, struct.error, RuntimeError, csv.Error) as error:
                result["stop_source"] = {"status": "INCONCLUSIVE", "reason": str(error)}
            if role in timelines:
                start, end = result["window_s"]
                reference = result["reference_time_s"]
                timelines[role]["requested"] = [(t - reference, v) for t, v in software if start <= t <= end]
        elif controller.exists():
            raise ValueError("A controller export requires a version 2 policy.")
        runs[role] = dict(result, build=builds[role], **inputs)
    if mode == "compare":
        decision, code, reasons, delta = compare(runs["baseline"], runs["candidate"], p)
        breakdown = clearance_loss_breakdown(runs["baseline"], runs["candidate"]) if delta is not None else None
    else:
        outcome = runs["capture"]
        decision, code = {"PASS": ("PASS", 0), "FAIL": ("BLOCK", 1)}.get(outcome["status"], ("HOLD", 2))
        reasons, delta = outcome["reasons"], None
        breakdown = None
    source_evidence = {}
    if "stop_source" in p:
        source_evidence = {"required_stop_source": p["stop_source"]["required_source"],
                           "stopping_decision": decision}
        statuses = {run["stop_source"]["status"] for run in runs.values()}
        reasons = [*reasons, *(f"{role.capitalize()}: {run['stop_source']['reason']}"
                   for role, run in runs.items() if run["stop_source"]["status"] != "MET")]
        if "MISSED" in statuses or decision == "BLOCK":
            decision, code = "BLOCK", 1
        elif "INCONCLUSIVE" in statuses:
            decision, code = "HOLD", 2
        if mode == "compare":
            run_id = runs["baseline"]["stop_source"].get("run_id")
            if run_id and run_id == runs["candidate"]["stop_source"].get("run_id"):
                reasons.append("A paired source comparison needs two distinct recorded runs.")
                if decision == "PASS":
                    decision, code = "HOLD", 2
    return {
        "schema": 4 if source_evidence else 3, "mode": mode, "tool_version": __version__, "decision": decision, "exit_code": code,
        "requirement_id": p["requirement_id"], "requirement_revision": p["requirement_revision"],
        "scenario": p["scenario"], "policy_sha256": digest(pd), "topics": p["topics"],
        "limits": {key: p[key] for key in ("min_clearance_m", "max_clearance_loss_m", "max_request_delay_s")},
        "candidate_clearance_change_bounds_m": delta, "clearance_loss_breakdown_m": breakdown,
        "reasons": reasons, "runs": runs, **source_evidence,
    }, timelines


def report(result, timelines):
    roles = REVIEW_INPUTS[result["mode"]]

    def display(value):
        if value is None:
            return "—"
        if isinstance(value, list):
            return " to ".join(display(v) for v in value)
        if isinstance(value, float):
            return f"{value:.3f}"
        return html.escape(str(value))

    def line(label, key):
        cells = "".join(f"<td>{display(result['runs'][role].get(key))}</td>" for role in roles)
        return f'<tr><th scope="row">{label}</th>{cells}</tr>'

    decision = result["decision"]
    heading = display(result["requirement_id"]) + " · rev " + display(result["requirement_revision"])
    table = line("Build", "build") + line("Verdict", "status")
    source_section = ""
    if "required_stop_source" in result:
        rows = []
        for role in roles:
            run = result["runs"][role]
            source = run["stop_source"]
            bounds = source.get("response_bounds_s")
            detail = display(source["reason"])
            if "motion_evidence" in source:
                detail += f'<br>Selector decision #{display(source["sequence"])}.'
                for phase, measurement in source["motion_evidence"].items():
                    if measurement is None:
                        detail += f'<br>{phase.capitalize()} selection: insufficient pose samples.'
                    else:
                        detail += (f'<br>{phase.capitalize()} selection: lower forward travel bound '
                                   f'{display(measurement["lower_travel_m"])} m '
                                   f'({display(measurement["sample_window_s"])} s from reference).')
            rows.append(f'<tr><th>{display(role.capitalize())}</th><td>{display(run["status"])}</td>'
                        f'<td>{display(source.get("selected"))}</td><td>{display(bounds)}</td>'
                        f'<td>{display(source["status"])}<br>{detail}</td></tr>')
        source_section = (f'<section><h2>Which layer stopped the robot?</h2><p>Required first source: '
                          f'{display(result["required_stop_source"])}. Stopping behavior: {display(result["stopping_decision"])}.</p>'
                          '<table><thead><tr><th>Run</th><th>Stopping behavior</th><th>Selected source</th>'
                          '<th>Time from reference (s)</th><th>Source requirement</th></tr></thead><tbody>'
                          + "".join(rows) + '</tbody></table></section>')
    table += "".join(line(label, key) for label, key in METRICS)
    reasons = "".join(f"<li>{display(item)}</li>" for item in result["reasons"])
    why = f"<ul>{reasons}</ul>" if reasons else ""
    limits = result["limits"]
    evidence = "".join(
        f'<li><a href="{quote(path)}">{display(path)}</a></li>'
        for role in roles for path in result["runs"][role]["files_sha256"]
    )
    columns = "".join(f'<th scope="col">{role.capitalize()}</th>' for role in roles)
    clearance_loss = (f'{display(limits["max_clearance_loss_m"])} m maximum clearance loss · '
                      if result["mode"] == "compare" else "")
    title = "Stopping release check" if result["mode"] == "compare" else "Stopping assessment"
    breakdown = result["clearance_loss_breakdown_m"]
    explanation = ""
    if breakdown is not None:
        parts = (
            ("Difference at the lidar reference", "difference_at_reference"),
            ("Extra travel before the stop command", "extra_travel_before_stop_command"),
            ("Extra travel after the stop command", "extra_travel_after_stop_command"),
            ("Total sampled clearance loss", "total_sampled_clearance_loss"),
        )
        rows = "".join(f'<tr><th scope="row">{name}</th><td>{display(breakdown[key])} m</td></tr>'
                       for name, key in parts)
        explanation = f"""<section>
<h2>Where the candidate gained or lost clearance</h2>
<p>Positive values contribute to lost clearance. Negative values contribute to gained clearance.
The values are calculated from sampled poses with interpolation at the two recorded events.</p>
<table><thead><tr><th scope="col">Contribution</th><th scope="col">Clearance loss</th></tr></thead>
<tbody>{rows}</tbody></table>
</section>"""
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AMR Stop Gate · {decision}</title>
<style>
body {{font:16px/1.5 system-ui,sans-serif; color:#172632; background:#f3f6f5; margin:0}}
main {{max-width:54rem; margin:3rem auto; padding:0 1.25rem 3rem}}
h1 {{font-size:2.5rem; line-height:1.1; margin:.35em 0}}
table {{width:100%; border-collapse:collapse; background:white; font-variant-numeric: tabular-nums}}
th,td {{padding:.7em; text-align:left; border-bottom:1px solid #d4dede; overflow-wrap:anywhere}}
thead {{background:#203b42; color:white}}
a {{color:#185f59}} .BLOCK {{color:#a22b1c}} .PASS {{color:#13624f}} .HOLD {{color:#805119}}
{STYLES}
</style><main>
<header><p>{heading}</p><h1>{title} · <span class="{decision}">{decision}</span></h1>
<p>{display(result["scenario"])}</p></header>
{why}{source_section}
{stopping_timeline(result, timelines)}
{clearance_chart(result, roles)}
{explanation}
<table><thead><tr><th scope="col">Measurement</th>{columns}</tr></thead><tbody>{table}</tbody></table>
<p>Policy limits · {display(limits["min_clearance_m"])} m minimum clearance ·
{clearance_loss}{display(limits["max_request_delay_s"])} s maximum stop command delay.</p>
<p><a href="result.json">Result and input hashes</a> · <a href="policy.json">Policy</a></p>
<ul>{evidence}</ul>
<p>Scope is longitudinal clearance and stopping behavior in the configured straight-aisle test.</p>
</main></html>
"""


def result_json(result):
    return json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def sha256_arg(text):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", text):
        raise argparse.ArgumentTypeError("expected a 64-digit SHA-256 digest")
    return text.lower()


def check_digest(path, expected):
    if expected is not None and digest(path) != expected:
        raise ValueError(f"SHA-256 of {path.name} differs from the expected digest")


def prepare_output(out):
    if out.exists() or out.is_symlink():
        raise ValueError("Output directory already exists. Choose a new path.")
    out.parent.mkdir(parents=True, exist_ok=True)


def publish_output(staged, out):
    out.mkdir()
    try:
        staged.replace(out)
    except OSError:
        out.rmdir()
        raise


def build_review(mode, sources, builds, policy, out, expected_policy_sha256=None, controllers=None):
    prepare_output(out)
    with TemporaryDirectory(dir=out.parent, prefix=".amr-stop-") as temporary:
        staged = Path(temporary) / "review"
        staged.mkdir()
        shutil.copyfile(policy, staged / "policy.json")
        check_digest(staged / "policy.json", expected_policy_sha256)
        for role in REVIEW_INPUTS[mode]:
            snapshot(sources[role], staged, role)
            controller = (controllers or {}).get(role)
            if controller is not None:
                if controller.is_symlink() or not controller.is_file() or controller.stat().st_size > MAX_TRACE_BYTES:
                    raise ValueError("Supply a regular controller CSV file up to 8 MiB.")
                shutil.copyfile(controller, staged / f"{role}-controller.csv")
        result, timelines = review(staged, mode, builds)
        (staged / "result.json").write_text(result_json(result), encoding="utf-8", newline="\n")
        (staged / "report.html").write_text(report(result, timelines), encoding="utf-8", newline="\n")
        publish_output(staged, out)
    return result


def run_review(args):
    roles = REVIEW_INPUTS[args.command]
    sources = {role: getattr(args, role) for role in roles}
    builds = {role: getattr(args, f"{role}_build") for role in roles}
    controllers = {role: getattr(args, f"{role}_controller") for role in roles}
    result = build_review(args.command, sources, builds, args.policy, args.out, args.expect_policy_sha256, controllers)
    print(f"{result['decision']} · {args.out / 'report.html'}")
    for reason in result["reasons"]:
        print(f"  {reason}")
    return result["exit_code"]


def run_retest_plan(args):
    out = args.out
    if any(out.resolve().is_relative_to(root.resolve()) for root in (args.baseline, args.candidate)):
        raise ValueError("The plan output must be outside both input snapshots")
    prepare_output(out)
    with TemporaryDirectory(dir=out.parent, prefix=".amr-retest-") as temporary:
        staged = Path(temporary) / "plan"
        staged.mkdir()
        catalog = staged / "catalog.json"
        shutil.copyfile(args.catalog, catalog)
        check_digest(catalog, args.expect_catalog_sha256)
        result = retest_plan(args.baseline, args.candidate, catalog)
        if args.stopping_review is not None:
            attach_stopping_review(result, args.stopping_review, staged)
        (staged / "plan.json").write_text(result_json(result), encoding="utf-8", newline="\n")
        (staged / "report.html").write_text(retest_report(result), encoding="utf-8", newline="\n")
        publish_output(staged, out)
    print(f"{result['decision']} · {out / 'report.html'}")
    for requirement in result["requirements"]:
        print(f"  {requirement['id']} · {requirement['status']} · {requirement['reason']}")
    for path in result["unmapped_changes"]:
        print(f"  Unmapped change · {path}")
    return result["exit_code"]


def verified_review(bundle, expected_sha256=None):
    manifest = bundle / "result.json"
    check_digest(manifest, expected_sha256)
    expected = manifest.read_text(encoding="utf-8")
    stored = json.loads(expected)
    if not isinstance(stored, dict):
        raise ValueError("result.json must contain a review object")
    legacy = (stored.get("tool_version") == "0.4.0a1" or
              (stored.get("tool_version") == "0.3.0rc6" and load_policy(bundle / "policy.json")["schema"] == 1))
    if stored.get("tool_version") != __version__ and not legacy:
        raise ValueError(f"Reproduce this report with AMR Stop Gate {stored.get('tool_version', 'version unknown')}")
    mode = stored["mode"]
    if not isinstance(mode, str) or mode not in REVIEW_INPUTS:
        raise ValueError("Unknown review mode in result.json")
    builds = {role: stored["runs"][role]["build"] for role in REVIEW_INPUTS[mode]}
    reproduced, timelines = review(bundle, mode, builds)
    if legacy:
        reproduced["tool_version"] = stored["tool_version"]
        # Verify old bytes only if today's evidence checks reproduce the verdict.
        for run in reproduced["runs"].values():
            if "stop_source" in run:
                run["stop_source"].pop("motion_evidence", None)
    if (expected != result_json(reproduced)
            or (bundle / "report.html").read_text(encoding="utf-8") != report(reproduced, timelines)):
        raise ValueError("Stored report differs from the result recomputed from policy and recordings")
    return reproduced


def attach_stopping_review(plan, bundle, staged):
    review_result = verified_review(bundle)
    requirement_id = review_result["requirement_id"]
    requirement = next((r for r in plan["requirements"] if r["id"] == requirement_id), None)
    if review_result["mode"] != "compare" or requirement is None:
        raise ValueError("Stopping evidence must be a comparison for a requirement in the catalog")
    for role, run in review_result["runs"].items():
        expected = {plan["snapshot_ids"][role]}
        if "required_stop_source" in review_result:
            # The example selector serializes the same path-to-SHA256 manifest
            # with JSON's default whitespace at capture time.
            manifest = json.dumps(plan["snapshots"][role], sort_keys=True).encode("ascii")
            expected.add("sha256:" + hashlib.sha256(manifest).hexdigest())
            recorded = run["stop_source"].get("config_sha256")
            if recorded is None or run["build"] != "sha256:" + recorded:
                raise ValueError("A linked source check needs a matching recorded configuration digest.")
        if run["build"] not in expected:
            raise ValueError("The stopping review build IDs do not match both snapshot digests")
    checks = [c["id"] for c in requirement["checks"] if c.get("policy_sha256") == review_result["policy_sha256"]]
    if len(checks) != 1:
        raise ValueError("The stopping review policy digest must match exactly one catalog check")
    saved = staged / "stopping-result.json"
    saved.write_text(result_json(review_result), encoding="utf-8", newline="\n")
    plan["stopping_review"] = {
        "requirement_id": requirement_id, "check_id": checks[0],
        "decision": review_result["decision"], "result_sha256": digest(saved),
    }


def navigation_evidence(directory):
    captures = directory / "captures"
    retests, stop = None, None
    catalog = directory / "catalog.json"
    if catalog.exists():
        retests = retest_plan(directory / "baseline", directory / "candidate", catalog)
        for role in ROLES:
            check_digest(captures / f"{role}.yaml", digest(directory / role / "nav2.yaml"))
        if (directory / "stopping").exists():
            stop = verified_review(directory / "stopping")
            if stop["schema"] != 4 or "required_stop_source" not in stop:
                raise ValueError("Navigation requires stopping evidence with recorded stop-source identity")
            with TemporaryDirectory(prefix="amr-stop-link-") as temporary:
                attach_stopping_review(retests, directory / "stopping", Path(temporary))
    result = evaluate_suite(captures, stop, retests)
    scope_file = directory / "scope.json"
    partition = read_json(scope_file)["scope"] if scope_file.is_file() else "release"
    if partition not in {"release","training","held_out"}:
        raise ValueError("Unknown evaluation partition")
    result["evaluation_scope"] = partition
    policy_path = directory / "release-policy.json"
    if policy_path.exists():
        policy = load_release_policy(policy_path)
        scenarios = load_suite(captures / "suite.json")["scenarios"]
        drift = [s["id"] for s in scenarios if fingerprint(s) != policy["scenario_sha256"].get(s["id"])]
        if drift or fingerprint(result["limits"]) != policy["limits_sha256"]:
            result["reasons"].append("Scenario definitions or evaluation limits differ from approved policy")
        scope = impact(result["config_diff"], policy)
        tested = {s["id"] for s in result["scenarios"]}
        if partition != "release":
            if tested != set(policy[partition]):
                raise ValueError("Partition requires exactly its predeclared scenarios")
            scope["selected_scenarios"] = sorted(tested)
        scope["missing_scenarios"] = sorted(set(scope["selected_scenarios"]) - tested)
        result["impact"] = scope
        result["release_policy_sha256"] = digest(policy_path)
        if scope["unmapped"]:
            result["reasons"].append("Unmapped parameters require engineering review: " + ", ".join(scope["unmapped"]))
        if scope["missing_scenarios"]:
            result["reasons"].append("Required scenarios missing: " + ", ".join(scope["missing_scenarios"]))
    else:
        result["reasons"].append("Missing parameter-level release policy")
    if result["decision"] == "PASS" and result["reasons"]:
        result.update(decision="HOLD", verdict="HOLD", exit_code=2, physical_review="ENGINEERING REVIEW REQUIRED")
    result["physical_validation"] = "PENDING"
    result["human_approval"] = "PENDING"
    result["evaluation_source_sha256"] = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    result["basis_sha256"] = fingerprint(result)
    return result


def copy_navigation_inputs(source, target):
    target.mkdir()
    for name in ("suite.json", "repeats", "runtime.json", "baseline.yaml", "candidate.yaml"):
        shutil.copyfile(source / name, target / name)
    suite = load_suite(target / "suite.json")
    repeats = int((target / "repeats").read_text())
    if not 1 <= repeats <= 99:
        raise ValueError("Repeat count must be between 1 and 99")
    for scenario in suite["scenarios"]:
        for trial in range(1, repeats + 1):
            for role in ROLES:
                path = Path(scenario["id"]) / str(trial) / role
                original, copy = source / path, target / path
                if not original.is_dir():
                    continue
                (copy / "fixture").mkdir(parents=True)
                if (original / "resolved.json").is_file():
                    shutil.copyfile(original / "resolved.json", copy / "resolved.json")
                for name in FIXTURE_FILES:
                    fixture = original / "fixture" / name
                    if fixture.is_file():
                        shutil.copyfile(fixture, copy / "fixture" / name)
                if any((original / item).exists() or (original / item).is_symlink() for item in ("bag", "bag.mcap")):
                    snapshot(bundle_input(original, "bag"), copy, "bag")


def run_navigation(args):
    if not args.catalog and any((args.stopping_review, args.baseline_snapshot, args.candidate_snapshot,
                                 args.expect_catalog_sha256)):
        raise ValueError("Snapshots, a stopping review or a trusted catalog digest require --catalog")
    input_dirs = (args.captures, args.baseline_snapshot, args.candidate_snapshot, args.stopping_review)
    if any(args.out.resolve().is_relative_to(path.resolve()) for path in input_dirs if path):
        raise ValueError("The report directory must be outside the input directories")
    prepare_output(args.out)
    with TemporaryDirectory(dir=args.out.parent, prefix=".amr-nav-") as temporary:
        directory = Path(temporary) / "review"
        directory.mkdir()
        copy_navigation_inputs(args.captures, directory / "captures")
        (directory / "scope.json").write_text(json.dumps({"scope": args.scope}))
        release_policy = args.release_policy or (args.catalog.parent / "release-policy.json" if args.catalog else None)
        if release_policy and (args.release_policy or release_policy.is_file()):
            shutil.copyfile(release_policy, directory / "release-policy.json")
        if args.catalog:
            catalog = directory / "catalog.json"
            shutil.copyfile(args.catalog, catalog)
            check_digest(catalog, args.expect_catalog_sha256)
            for role in ROLES:
                target = directory / role
                if getattr(args, f"{role}_snapshot"):
                    shutil.copytree(getattr(args, f"{role}_snapshot"), target, symlinks=True)
                else:
                    target.mkdir()
                    shutil.copyfile(directory / "captures" / f"{role}.yaml", target / "nav2.yaml")
        if args.stopping_review:
            bundle = args.stopping_review
            stopping = directory / "stopping"
            stopping.mkdir()
            for name in ("policy.json", "result.json", "report.html", "baseline-controller.csv", "candidate-controller.csv"):
                if (bundle / name).is_file():
                    shutil.copyfile(bundle / name, stopping / name)
            for role in ROLES:
                snapshot(bundle_input(bundle, role), stopping, role)
        result = navigation_evidence(directory)
        (directory / "result.json").write_text(result_json(result), encoding="utf-8", newline="\n")
        (directory / "report.html").write_text(navigation_report(result), encoding="utf-8", newline="\n")
        publish_output(directory, args.out)
    print(f"{result['decision']} · {args.out / 'report.html'}")
    for item in result["scenarios"]:
        print(f"  {item['id']} · {item['outcome']}")
    for reason in result["reasons"]:
        print(f"  {reason}")
    return result["exit_code"]


def verified_navigation(bundle, expected_sha256=None):
    manifest = bundle / "result.json"
    check_digest(manifest, expected_sha256)
    result = navigation_evidence(bundle)
    if (manifest.read_text(encoding="utf-8") != result_json(result)
            or (bundle / "report.html").read_text(encoding="utf-8") != navigation_report(result)):
        raise ValueError("Stored navigation report differs from the result recomputed from its evidence")
    return result


def run_verify(args):
    bundle = args.bundle
    manifest = bundle / "result.json"
    check_digest(manifest, args.expect_result_sha256)
    stored = json.loads(manifest.read_bytes())
    if isinstance(stored, dict) and stored.get("mode") == "navigation":
        reproduced = verified_navigation(bundle, args.expect_result_sha256)
    else:
        reproduced = verified_review(bundle, args.expect_result_sha256)
    print(f"Verified · {reproduced['decision']} · {bundle}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="amr-stop-gate", description="Verify stopping and navigation behavior from ROS 2 recordings")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, dest="command")
    descriptions = {"compare": "compare baseline and candidate captures",
                    "assess": "assess one capture against its absolute requirements"}
    for mode, roles in REVIEW_INPUTS.items():
        subparser = commands.add_parser(mode, help=descriptions[mode])
        for role in roles:
            subparser.add_argument(f"--{role}", type=Path, required=True, help="MCAP file or rosbag2 directory")
            subparser.add_argument(f"--{role}-controller", type=Path, help="final command selector CSV for a version 2 policy")
            subparser.add_argument(f"--{role}-build", default=role, help="commit, build, or configuration ID")
        subparser.add_argument("--policy", type=Path, required=True)
        subparser.add_argument("--expect-policy-sha256", type=sha256_arg, help="require a trusted policy digest")
        subparser.add_argument("--out", type=Path, required=True)
    retest_parser = commands.add_parser("plan-retest", help="map changed snapshot files to safety checks")
    retest_parser.add_argument("--baseline", type=Path, required=True, help="baseline deployment snapshot directory")
    retest_parser.add_argument("--candidate", type=Path, required=True, help="candidate deployment snapshot directory")
    retest_parser.add_argument("--catalog", type=Path, required=True, help="JSON catalog of requirements and dependency files")
    retest_parser.add_argument("--expect-catalog-sha256", type=sha256_arg, help="require a trusted catalog digest")
    retest_parser.add_argument("--stopping-review", type=Path, help="attach a verified comparison for these snapshot IDs")
    retest_parser.add_argument("--out", type=Path, required=True)
    nav_parser = commands.add_parser("compare-navigation", help="evaluate paired Nav2 mission captures")
    nav_parser.add_argument("--captures", required=True, type=Path, help="output directory of the paired scenario runner")
    nav_parser.add_argument("--out", required=True, type=Path)
    nav_parser.add_argument("--catalog", type=Path, help="requirement catalog for deployment snapshots")
    nav_parser.add_argument("--scope", choices=["release","training","held_out"], default="release")
    nav_parser.add_argument("--release-policy", type=Path, help="parameter impact and physical evidence policy")
    nav_parser.add_argument("--expect-catalog-sha256", type=sha256_arg)
    nav_parser.add_argument("--baseline-snapshot", type=Path, help="deployment snapshot with nav2.yaml matching the capture")
    nav_parser.add_argument("--candidate-snapshot", type=Path, help="deployment snapshot with nav2.yaml matching the capture")
    nav_parser.add_argument("--stopping-review", type=Path, help="verified source comparison for both deployment snapshots")
    verify_parser = commands.add_parser("verify", help="recompute the review from its original inputs")
    verify_parser.add_argument("bundle", type=Path)
    verify_parser.add_argument("--expect-result-sha256", type=sha256_arg, help="require a digest from a trusted reviewer or CI system")
    optimization.add_commands(commands)
    release.add_commands(commands)
    scope = commands.add_parser("navigation-impact", help="select affected scenarios and physical retests")
    for key in ("baseline", "candidate", "policy"):
        scope.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command in ("propose-candidate","rank-candidates","validate-held-out"):
            return optimization.run(args,verified_navigation,load_release_policy)
        if args.command in ("release-status","physical-record","release-approval"):
            result = verified_navigation(args.review)
            state = (release.release_state(result,args.ledger,args.trust) if args.command == "release-status"
                     else release.record_statement(args,result))
            print(result_json(state))
            return 0
        if args.command == "navigation-impact":
            print(result_json(plan_files(args.baseline, args.candidate, args.policy)))
            return 0
        if args.command == "compare-navigation":
            return run_navigation(args)
        if args.command == "plan-retest":
            return run_retest_plan(args)
        return run_verify(args) if args.command == "verify" else run_review(args)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, McapError, EOFError, struct.error) as error:
        print(f"INVALID · {error}", file=sys.stderr)
        return 2
