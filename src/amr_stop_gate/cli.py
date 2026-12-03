# SPDX-License-Identifier: Apache-2.0

import argparse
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
from .policy import load_policy
from .recording import read_recording
from .retest import report as retest_report
from .retest import retest_plan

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
        runs[role] = dict(result, build=builds[role], **inputs)
    if mode == "compare":
        decision, code, reasons, delta = compare(runs["baseline"], runs["candidate"], p)
        breakdown = clearance_loss_breakdown(runs["baseline"], runs["candidate"]) if delta is not None else None
    else:
        outcome = runs["capture"]
        decision, code = {"PASS": ("PASS", 0), "FAIL": ("BLOCK", 1)}.get(outcome["status"], ("HOLD", 2))
        reasons, delta = outcome["reasons"], None
        breakdown = None
    return {
        "schema": 3, "mode": mode, "tool_version": __version__, "decision": decision, "exit_code": code,
        "requirement_id": p["requirement_id"], "requirement_revision": p["requirement_revision"],
        "scenario": p["scenario"], "policy_sha256": digest(pd), "topics": p["topics"],
        "limits": {key: p[key] for key in ("min_clearance_m", "max_clearance_loss_m", "max_request_delay_s")},
        "candidate_clearance_change_bounds_m": delta, "clearance_loss_breakdown_m": breakdown,
        "reasons": reasons, "runs": runs,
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
{why}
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


def build_review(mode, sources, builds, policy, out, expected_policy_sha256=None):
    prepare_output(out)
    with TemporaryDirectory(dir=out.parent, prefix=".amr-stop-") as temporary:
        staged = Path(temporary) / "review"
        staged.mkdir()
        shutil.copyfile(policy, staged / "policy.json")
        check_digest(staged / "policy.json", expected_policy_sha256)
        for role in REVIEW_INPUTS[mode]:
            snapshot(sources[role], staged, role)
        result, timelines = review(staged, mode, builds)
        (staged / "result.json").write_text(result_json(result), encoding="utf-8", newline="\n")
        (staged / "report.html").write_text(report(result, timelines), encoding="utf-8", newline="\n")
        publish_output(staged, out)
    return result


def run_review(args):
    roles = REVIEW_INPUTS[args.command]
    sources = {role: getattr(args, role) for role in roles}
    builds = {role: getattr(args, f"{role}_build") for role in roles}
    result = build_review(args.command, sources, builds, args.policy, args.out, args.expect_policy_sha256)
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
    if stored.get("tool_version") != __version__:
        raise ValueError(f"Reproduce this report with AMR Stop Gate {stored.get('tool_version', 'version unknown')}")
    mode = stored["mode"]
    if not isinstance(mode, str) or mode not in REVIEW_INPUTS:
        raise ValueError("Unknown review mode in result.json")
    builds = {role: stored["runs"][role]["build"] for role in REVIEW_INPUTS[mode]}
    reproduced, timelines = review(bundle, mode, builds)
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
    observed = {role: run["build"] for role, run in review_result["runs"].items()}
    if observed != plan["snapshot_ids"]:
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


def run_verify(args):
    bundle = args.bundle
    reproduced = verified_review(bundle, args.expect_result_sha256)
    print(f"Verified · {reproduced['decision']} · {bundle}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="amr-stop-gate", description="Verify stopping behavior from ROS 2 recordings")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, dest="command")
    descriptions = {"compare": "compare baseline and candidate captures",
                    "assess": "assess one capture against its absolute requirements"}
    for mode, roles in REVIEW_INPUTS.items():
        subparser = commands.add_parser(mode, help=descriptions[mode])
        for role in roles:
            subparser.add_argument(f"--{role}", type=Path, required=True, help="MCAP file or rosbag2 directory")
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
    verify_parser = commands.add_parser("verify", help="recompute the review from its original inputs")
    verify_parser.add_argument("bundle", type=Path)
    verify_parser.add_argument("--expect-result-sha256", type=sha256_arg, help="require a digest from a trusted reviewer or CI system")
    args = parser.parse_args(argv)
    try:
        if args.command == "plan-retest":
            return run_retest_plan(args)
        return run_verify(args) if args.command == "verify" else run_review(args)
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as error:
        print(f"INVALID · {error}", file=sys.stderr)
        return 2
