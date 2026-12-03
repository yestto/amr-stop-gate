# SPDX-License-Identifier: Apache-2.0

import hashlib
import html
import json
import os
import re
import stat
from pathlib import Path, PurePosixPath

from . import __version__
from .bag import digest


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 for c in value)


def file_path(value):
    if nonempty_text(value):
        path = PurePosixPath(value)
        if path.parts and not path.is_absolute() and ".." not in path.parts and "\\" not in value:
            if path.as_posix() == value:
                return value
    raise ValueError(f"Expected a canonical relative file path, got {value!r}")


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate catalog key {key!r}")
        result[key] = value
    return result


def load_catalog(path):
    catalog = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicate_keys)
    if (not isinstance(catalog, dict) or set(catalog) != {"schema", "requirements", "excluded_files"}
            or type(catalog["schema"]) is not int or catalog["schema"] != 1):
        raise ValueError("Expected a version 1 retest catalog with requirements and excluded_files")
    exclusions = catalog["excluded_files"]
    if not isinstance(exclusions, dict):
        raise ValueError("excluded_files must map relative paths to reasons")
    for path, reason in exclusions.items():
        file_path(path)
        if not nonempty_text(reason):
            raise ValueError(f"An exclusion reason is required for {path}")
    requirements = catalog["requirements"]
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("The catalog must contain at least one requirement")
    ids = set()
    for requirement in requirements:
        validate_requirement(requirement, ids, exclusions)
        ids.add(requirement["id"])
    return catalog


def validate_requirement(requirement, ids, exclusions):
    if (not isinstance(requirement, dict)
            or set(requirement) != {"id", "statement", "dependencies", "checks"}
            or not all(nonempty_text(requirement[name]) for name in ("id", "statement"))):
        raise ValueError("Each requirement needs an ID, statement, dependencies, and checks")
    name = requirement["id"]
    if name in ids:
        raise ValueError(f"Duplicate requirement ID {name!r}")
    paths = requirement["dependencies"]
    if not isinstance(paths, list) or not paths:
        raise ValueError(f"{name} requires at least one dependency file")
    names = [file_path(path) for path in paths]
    if len(set(names)) != len(names):
        raise ValueError(f"{name} has duplicate dependency files")
    if set(names).intersection(exclusions):
        raise ValueError(f"{name} includes a dependency listed as excluded")
    checks = requirement["checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError(f"{name} requires at least one check")
    check_ids = set()
    for check in checks:
        if (not isinstance(check, dict) or set(check) - {"policy_sha256"} != {"id", "environment", "procedure"}
                or not all(nonempty_text(check[key]) for key in ("id", "procedure"))
                or check["environment"] not in ("simulation", "physical")):
            raise ValueError(f"{name} contains an invalid check")
        if "policy_sha256" in check and (
                not isinstance(check["policy_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", check["policy_sha256"])):
            raise ValueError(f"{name} contains an invalid policy SHA-256")
        if check["id"] in check_ids:
            raise ValueError(f"{name} contains a duplicate check ID {check['id']!r}")
        check_ids.add(check["id"])


def snapshot_files(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Expected a real snapshot directory at {root}")

    def on_error(error):
        raise error

    files = {}
    for directory, subdirs, names in os.walk(root, onerror=on_error, followlinks=False):
        subdirs.sort()
        for name in subdirs:
            if (Path(directory) / name).is_symlink():
                raise ValueError(f"Symbolic link in snapshot: {(Path(directory) / name).relative_to(root)}")
        for name in sorted(names):
            path = Path(directory) / name
            relative = file_path(path.relative_to(root).as_posix())
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode):
                raise ValueError(f"Expected a regular snapshot file: {relative}")
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(path, flags), "rb") as stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or signature(before) != signature(opened):
                    raise ValueError(f"Snapshot changed while opening: {relative}")
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            after = path.lstat()
            if signature(before) != signature(after):
                raise ValueError(f"Snapshot changed while reading: {relative}")
            files[relative] = checksum
    return files


def signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def snapshot_id(files):
    manifest = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("ascii")
    return f"sha256:{hashlib.sha256(manifest).hexdigest()}"


def retest_plan(baseline_root, candidate_root, catalog_path):
    catalog = load_catalog(catalog_path)
    baseline = snapshot_files(baseline_root)
    candidate = snapshot_files(candidate_root)
    changes = {
        path: ("added" if path not in baseline else "removed" if path not in candidate else "modified")
        for path in sorted(baseline.keys() | candidate.keys())
        if baseline.get(path) != candidate.get(path)
    }
    all_dependencies = {path for req in catalog["requirements"] for path in req["dependencies"]}
    exclusions = catalog["excluded_files"]
    unknown = sorted(changes.keys() - all_dependencies - exclusions.keys())
    decisions = []
    for requirement in catalog["requirements"]:
        dependencies = set(requirement["dependencies"])
        missing_baseline = sorted(dependencies - baseline.keys())
        missing_candidate = sorted(dependencies - candidate.keys())
        changed = sorted(dependencies & changes.keys())
        if missing_baseline or missing_candidate:
            status, reason = "REVIEW", "At least one dependency is missing from a snapshot."
        elif changed:
            status, reason = "RETEST", "A declared dependency changed. Run the listed checks."
        elif unknown:
            status, reason = "REVIEW", "An unmapped change could affect this requirement."
        else:
            status, reason = "UNCHANGED", "The declared dependency files have matching hashes."
        decisions.append(dict(requirement, status=status, reason=reason, changed_dependencies=changed,
                              missing_from_baseline=missing_baseline, missing_from_candidate=missing_candidate))
    statuses = {item["status"] for item in decisions}
    decision, code = ("REVIEW", 2) if unknown or "REVIEW" in statuses else (
        ("RETEST", 1) if "RETEST" in statuses else ("UNCHANGED", 0)
    )
    return {
        "schema": 1, "tool_version": __version__, "decision": decision, "exit_code": code,
        "catalog_sha256": digest(catalog_path),
        "snapshots": {"baseline": baseline, "candidate": candidate},
        "snapshot_ids": {"baseline": snapshot_id(baseline), "candidate": snapshot_id(candidate)},
        "changes": changes,
        "unmapped_changes": unknown, "excluded_changes": {path: exclusions[path] for path in changes if path in exclusions},
        "requirements": decisions,
    }


def report(plan):
    escape = html.escape

    def list_of(items):
        return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>" if items else ""

    rows = []
    for req in plan["requirements"]:
        observed = [f"{path} ({plan['changes'][path]})" for path in req["changed_dependencies"]]
        observed += [f"{path} missing from baseline" for path in req["missing_from_baseline"]]
        observed += [f"{path} missing from candidate" for path in req["missing_from_candidate"]]
        checks = [f"{c['environment'].capitalize()} · {c['id']} · {c['procedure']}" for c in req["checks"]]
        rows.append(
            f'<tr><th scope="row">{escape(req["id"])}<br><small>{escape(req["statement"])}</small></th>'
            f'<td><strong>{req["status"]}</strong><p>{escape(req["reason"])}</p>{list_of(observed)}</td>'
            f'<td>{list_of(checks)}</td></tr>'
        )
    unmapped = list_of([f"{path} ({plan['changes'][path]})" for path in plan["unmapped_changes"]])
    excluded = list_of([f"{path} · {reason}" for path, reason in plan["excluded_changes"].items()])
    findings = ""
    if unmapped:
        findings += "<h2>Changes needing a dependency review</h2>" + unmapped
    if excluded:
        findings += "<h2>Excluded changes and their reasons</h2>" + excluded
    evidence = plan.get("stopping_review")
    if evidence:
        findings += (f'<h2>Verified stopping review</h2><p>{escape(evidence["requirement_id"])} · '
                     f'{escape(evidence["check_id"])} · {escape(evidence["decision"])}. '
                     '<a href="stopping-result.json">Result and capture hashes</a></p>')
    decision = plan["decision"]
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AMR retest plan · {decision}</title>
<style>
body {{margin:0; background:#f3f6f5; color:#172632; font:16px/1.5 system-ui,sans-serif}}
main {{max-width:62rem; margin:3rem auto; padding:0 1.25rem 3rem}}
h1 {{font-size:2.5rem; line-height:1.1}}
table {{width:100%; border-collapse:collapse; background:white}}
th, td {{padding:.85rem; text-align:left; vertical-align:top; border-bottom:1px solid #d4dede}}
thead {{background:#203b42; color:white}}
td p {{margin:.3rem 0}}
td ul {{padding-left:1rem; margin:.3rem 0}}
small {{font-weight:normal}}
a {{color:#185f59}}
</style><main>
<h1>AMR retest plan · {decision}</h1>
<p>Changes are matched to dependencies declared in the review catalog.
A qualified reviewer determines whether the listed checks and existing evidence support release.</p>
{findings}
<table><thead><tr><th scope="col">Requirement</th><th scope="col">Decision and evidence</th>
<th scope="col">Mapped checks</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<p><a href="plan.json">Plan and file hashes</a> · <a href="catalog.json">Review catalog</a></p>
</main></html>
"""
