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
from .evaluate import assess, compare
from .policy import load_policy
from .recording import read_recording

ROLES = ("baseline", "candidate")
METRICS = (
    ("Robot start position along aisle (m)", "start_x_m"),
    ("Closest sampled clearance (m)", "minimum_sampled_clearance_m"),
    ("Estimated clearance bounds (m)", "clearance_bounds_m"),
    ("Lidar reference to stop command (s)", "reference_to_stop_command_s"),
    ("Forward travel after stop command (m)", "post_command_forward_travel_m"),
    ("Lidar reference at bag time (s)", "reference_time_s"),
    ("Stop command at bag time (s)", "stop_command_time_s"),
    ("Closest sampled clearance at bag time (s)", "minimum_clearance_time_s"),
    ("Sustained stop at bag time (s)", "stop_confirmed_time_s"),
    ("Evidence window at bag time (s)", "window_s"),
)


def review(directory, builds):
    pd = directory / "policy.json"
    p = load_policy(pd)
    runs = {}
    for role in ROLES:
        path = bundle_input(directory, role)
        inputs = fingerprints(path)
        try:
            result = assess(read_recording(path, p), p)
        except (McapError, ValueError, AttributeError, KeyError, IndexError,
                TypeError, OverflowError, EOFError, OSError, struct.error, RuntimeError) as error:
            result = {"status": "INVALID", "reasons": [f"Recording could not be read: {error}"]}
        runs[role] = dict(result, build=builds[role], **inputs)
    decision, code, reasons, delta = compare(runs["baseline"], runs["candidate"], p)
    return {
        "schema": 2, "tool_version": __version__, "decision": decision, "exit_code": code,
        "requirement_id": p["requirement_id"], "requirement_revision": p["requirement_revision"],
        "scenario": p["scenario"], "policy_sha256": digest(pd), "topics": p["topics"],
        "limits": {key: p[key] for key in ("min_clearance_m", "max_clearance_loss_m", "max_request_delay_s")},
        "candidate_clearance_change_bounds_m": delta, "reasons": reasons, "runs": runs,
    }


def report(result):
    def display(value):
        if value is None:
            return "—"
        if isinstance(value, list):
            return " to ".join(display(v) for v in value)
        if isinstance(value, float):
            return f"{value:.3f}"
        return html.escape(str(value))

    def line(label, key):
        values = [display(result["runs"][role].get(key)) for role in ROLES]
        return f"<tr><th scope=\"row\">{label}</th><td>{values[0]}</td><td>{values[1]}</td></tr>"

    decision = result["decision"]
    heading = display(result["requirement_id"]) + " · rev " + display(result["requirement_revision"])
    table = line("Build", "build") + line("Verdict", "status")
    table += "".join(line(label, key) for label, key in METRICS)
    reasons = "".join(f"<li>{display(item)}</li>" for item in result["reasons"])
    why = f"<ul>{reasons}</ul>" if reasons else ""
    limits = result["limits"]
    evidence = "".join(
        f'<li><a href="{quote(path)}">{display(path)}</a></li>'
        for role in ROLES for path in result["runs"][role]["files_sha256"]
    )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AMR Stop Gate · {decision}</title>
<style>
body {{font:16px/1.5 system-ui,sans-serif; color:#172632; background:#f3f6f5; margin:0}}
main {{max-width:54rem; margin:3rem auto; padding:0 1.25rem 3rem}}
h1 {{font-size:2.5rem; line-height:1.1; margin:.35em 0}}
table {{width:100%; border-collapse:collapse; background:white; font-variant-numeric: tabular-nums}}
th,td {{padding:.7em; text-align:left; border-bottom:1px solid #d4dede}}
thead {{background:#203b42; color:white}}
a {{color:#185f59}} .BLOCK {{color:#a22b1c}} .PASS {{color:#13624f}} .HOLD {{color:#805119}}
</style><main>
<header><p>{heading}</p><h1>Stopping release check · <span class="{decision}">{decision}</span></h1>
<p>{display(result["scenario"])}</p></header>
{why}
<table><thead><tr><th>Measurement</th><th>Baseline</th><th>Candidate</th></tr></thead><tbody>{table}</tbody></table>
<p>Acceptance limits are {display(limits["min_clearance_m"])} m minimum clearance,
{display(limits["max_clearance_loss_m"])} m maximum clearance loss,
and {display(limits["max_request_delay_s"])} s maximum stop command delay.</p>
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


def run_compare(args):
    out = args.out
    if out.exists() or out.is_symlink():
        raise ValueError("Output directory already exists. Choose a new path.")
    out.parent.mkdir(parents=True, exist_ok=True)
    builds = {role: getattr(args, f"{role}_build") for role in ROLES}
    with TemporaryDirectory(dir=out.parent, prefix=".amr-stop-") as temporary:
        staged = Path(temporary) / "review"
        staged.mkdir()
        shutil.copyfile(args.policy, staged / "policy.json")
        check_digest(staged / "policy.json", args.expect_policy_sha256)
        for role in ROLES:
            snapshot(getattr(args, role), staged, role)
        result = review(staged, builds)
        (staged / "result.json").write_text(result_json(result), encoding="utf-8", newline="\n")
        (staged / "report.html").write_text(report(result), encoding="utf-8", newline="\n")
        out.mkdir()
        try:
            staged.replace(out)
        except OSError:
            out.rmdir()
            raise
    print(f"{result['decision']} · {out / 'report.html'}")
    for reason in result["reasons"]:
        print(f"  {reason}")
    return result["exit_code"]


def run_verify(args):
    bundle = args.bundle
    manifest = bundle / "result.json"
    check_digest(manifest, args.expect_result_sha256)
    expected = manifest.read_text(encoding="utf-8")
    stored = json.loads(expected)
    if not isinstance(stored, dict):
        raise ValueError("result.json must contain a review object")
    if stored.get("tool_version") != __version__:
        raise ValueError(f"Reproduce this report with AMR Stop Gate {stored.get('tool_version', 'version unknown')}")
    builds = {role: stored["runs"][role]["build"] for role in ROLES}
    reproduced = review(bundle, builds)
    if expected != result_json(reproduced) or (bundle / "report.html").read_text(encoding="utf-8") != report(reproduced):
        raise ValueError("Stored report differs from the result recomputed from policy and recordings")
    print(f"Verified · {reproduced['decision']} · {bundle}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="amr-stop-gate", description="Verify stopping behavior from ROS 2 recordings")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, dest="command")
    compare_parser = commands.add_parser("compare", help="write a self-contained release review")
    for role in ROLES:
        compare_parser.add_argument(f"--{role}", type=Path, required=True, help="MCAP file or rosbag2 directory")
        compare_parser.add_argument(f"--{role}-build", default=role, help="commit, build, or configuration ID")
    compare_parser.add_argument("--policy", type=Path, required=True)
    compare_parser.add_argument("--expect-policy-sha256", type=sha256_arg, help="require a trusted policy digest")
    compare_parser.add_argument("--out", type=Path, required=True)
    verify_parser = commands.add_parser("verify", help="recompute the review from its original inputs")
    verify_parser.add_argument("bundle", type=Path)
    verify_parser.add_argument("--expect-result-sha256", type=sha256_arg, help="require a digest from a trusted reviewer or CI system")
    args = parser.parse_args(argv)
    try:
        return run_compare(args) if args.command == "compare" else run_verify(args)
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as error:
        print(f"INVALID · {error}", file=sys.stderr)
        return 2
