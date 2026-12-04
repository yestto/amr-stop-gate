# SPDX-License-Identifier: Apache-2.0
"""Signed, append-only reviewer statements kept outside immutable simulation bundles."""
import fcntl
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from mcap.reader import NonSeekingReader
from mcap_ros2.decoder import DecoderFactory

from .bag import digest
from .impact import fingerprint
from .navigation import read_json
from .retest import no_duplicate_keys

NAMESPACE = "amr-stop-gate-release-v1"


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def signature_check(record, signature, trust):
    result = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(trust), "-I", record["reviewer"],
                             "-n", NAMESPACE, "-s", str(signature)], input=encoded(record), capture_output=True)
    if result.returncode:
        raise ValueError("Untrusted or invalid SSH signature for " + record["reviewer"])


def physical_metadata(path, test, config, kind, required):
    events, stamps = [], {name: [] for name in required}
    with path.open("rb") as stream:
        reader = NonSeekingReader(stream, validate_crcs=True)
        decoder = DecoderFactory()
        for schema, channel, raw in reader.iter_messages(log_time_order=False):
            if channel.topic == "/verification/physical_run":
                if schema is None or schema.name != "std_msgs/msg/String":
                    raise ValueError("Unexpected physical run identity type")
                decode = decoder.decoder_for(channel.message_encoding, schema)
                marker = json.loads(decode(raw.data).data, object_pairs_hook=no_duplicate_keys)
                if (marker["test"] != test or marker["config_sha256"] != config or marker["origin"] != kind
                        or not marker["robot_id"].strip() or not marker["procedure_revision"].strip()):
                    raise ValueError("Recording identity differs from the declared physical test")
                events.append((raw.log_time, marker))
            elif channel.topic in stamps:
                if schema is None or schema.name not in required[channel.topic]:
                    raise ValueError("Unexpected physical telemetry type on " + channel.topic)
                decode = decoder.decoder_for(channel.message_encoding, schema)
                if decode is None:
                    raise ValueError("Unsupported physical telemetry encoding")
                decode(raw.data)
                stamps[channel.topic].append(raw.log_time)
    if (len(events) != 2 or [m["event"] for _,m in events] != ["start","end"]
            or events[0][0] >= events[1][0]
            or any(events[0][1][key] != events[1][1][key] for key in ("robot_id","procedure_revision"))):
        raise ValueError("Physical recording requires matching start and end identity markers")
    for topic, times in stamps.items():
        if not any(events[0][0] <= t <= events[1][0] for t in times):
            raise ValueError("Missing physical telemetry inside the test window on " + topic)
    return {k: events[0][1][k] for k in ("robot_id", "procedure_revision")}


def validate_hex(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9a-f]{64}",value):
        raise ValueError("Invalid evidence digest")
    return value


def release_state(result, ledger, trust):
    tests = result.get("impact", {}).get("physical_retests", {})
    physical = {k: dict(status="PENDING", evidence=None) for k in tests}
    approvals, stale, fixtures = [], [], []
    for folder in sorted((ledger/"records").glob("*")):
        record = read_json(folder/"record.json")
        if folder.name != fingerprint(record):
            raise ValueError("Signed statement digest mismatch")
        signature_check(record, folder/"record.sig", trust)
        if record["basis_sha256"] != result["basis_sha256"]:
            stale.append(folder.name)
            continue
        if record["candidate_sha256"] != result["inputs_sha256"]["candidate.yaml"] or record["baseline_sha256"] != result["inputs_sha256"]["baseline.yaml"]:
            raise ValueError("Signed configuration binding is inconsistent")
        if record["type"] == "approval":
            approvals.append((record["utc"], folder.name, record))
            continue
        key = record["test"]
        sha = validate_hex(record["recording_sha256"])
        blob = ledger/"blobs"/(sha+".mcap")
        if key not in tests or digest(blob) != sha:
            raise ValueError("Physical test or MCAP digest mismatch")
        meta = physical_metadata(blob,key,record["candidate_sha256"],record["origin"],tests[key]["telemetry_types"])
        if meta != record["recording_identity"]:
            raise ValueError("Physical test identity changed")
        if record["origin"] == "fixture":
            fixtures.append(folder.name)
        elif record["utc"] >= physical[key].get("utc",""):
            physical[key] = dict(status=record["outcome"], evidence=folder.name,
                                 utc=record["utc"], reviewer=record["reviewer"], recording_sha256=sha)
    evidence_sha = fingerprint(physical)
    ready = result.get("evaluation_scope") == "release" and result["verdict"] == "PASS" and bool(physical) and all(x["status"]=="PASS" for x in physical.values())
    status, reviewer, approval_evidence = "PENDING", None, None
    if approvals:
        _, ref, latest = max(approvals)
        approval_evidence = dict(record_sha256=ref, utc=latest["utc"], comment=latest["comment"],
                                 decision=latest["decision"], reviewer=latest["reviewer"])
        if latest["physical_evidence_sha256"] != evidence_sha:
            stale.append(ref)
            status = "STALE"
        elif latest["decision"] == "REJECT":
            status, reviewer = "REJECTED", latest["reviewer"]
        elif ready:
            status, reviewer = "APPROVED", latest["reviewer"]
    if stale and status == "PENDING":
        status = "STALE"
    return dict(basis_sha256=result["basis_sha256"], simulation=result["verdict"], physical=physical,
                physical_evidence_sha256=evidence_sha, fixture_records=fixtures, stale_records=stale,
                eligible_for_approval=ready, approval=status, reviewer=reviewer,
                approval_evidence=approval_evidence)


@contextmanager
def locked(ledger):
    ledger.mkdir(parents=True, exist_ok=True)
    with (ledger/".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def record_statement(args, result):
    ledger = args.ledger
    if not args.comment.strip() or not args.reviewer.strip():
        raise ValueError("Provide a reviewer identity and substantive review comment")
    with locked(ledger), TemporaryDirectory(dir=ledger) as tmp:
        tmp = Path(tmp)
        state = release_state(result, ledger, args.trust)
        record = dict(basis_sha256=result["basis_sha256"], reviewer=args.reviewer, comment=args.comment,
                      utc=datetime.now(timezone.utc).isoformat(), simulation=result["verdict"],
                      candidate_sha256=result["inputs_sha256"]["candidate.yaml"],
                      baseline_sha256=result["inputs_sha256"]["baseline.yaml"],
                      simulation_report_sha256=digest(args.review/"result.json"))
        if args.command == "physical-record":
            tests = result.get("impact",{}).get("physical_retests",{})
            if args.test not in tests:
                raise ValueError("Physical test is outside the release plan")
            copy = tmp/"capture.mcap"
            shutil.copyfile(args.mcap,copy)
            identity = physical_metadata(copy,args.test,record["candidate_sha256"],args.origin,tests[args.test]["telemetry_types"])
            sha = digest(copy)
            record.update(type="physical", test=args.test, recording_sha256=sha, recording_identity=identity,
                          origin=args.origin, outcome=args.outcome)
        else:
            if args.decision == "APPROVE" and not state["eligible_for_approval"]:
                raise ValueError("Approval requires simulation PASS and all signed physical passes for this evidence basis")
            record.update(type="approval", decision=args.decision, physical_evidence_sha256=state["physical_evidence_sha256"],
                          physical=state["physical"])
        stage = tmp/"statement"
        stage.mkdir()
        payload = stage/"record.json"
        payload.write_bytes(encoded(record))
        signing = subprocess.run(["ssh-keygen","-Y","sign","-f",str(args.signing_key),"-n",NAMESPACE,str(payload)],
                                 capture_output=True)
        if signing.returncode:
            raise ValueError("Reviewer signature failed: " + signing.stderr.decode(errors="replace").strip())
        sig = stage/"record.sig"
        (stage/"record.json.sig").rename(sig)
        signature_check(record,sig,args.trust)
        if record["type"] == "physical":
            (ledger/"blobs").mkdir(exist_ok=True)
            os.replace(copy,ledger/"blobs"/(sha+".mcap"))
        target = ledger/"records"/fingerprint(record)
        target.parent.mkdir(exist_ok=True)
        stage.rename(target)
        return release_state(result,ledger,args.trust)


def add_commands(commands):
    for name in ("release-status","physical-record","release-approval"):
        p = commands.add_parser(name, help={"release-status":"verify release reviewer signatures and physical evidence",
            "physical-record":"import and sign a site MCAP or labeled fixture",
            "release-approval":"sign a decision for the exact verified release evidence"}[name])
        for field in ("review","ledger","trust"):
            p.add_argument("--"+field,type=Path,required=True)
        if name != "release-status":
            p.add_argument("--signing-key",type=Path,required=True)
            p.add_argument("--reviewer",required=True)
            p.add_argument("--comment",required=True)
        if name == "physical-record":
            p.add_argument("--mcap",type=Path,required=True)
            p.add_argument("--origin",choices=["physical","fixture"],required=True)
            p.add_argument("--outcome",choices=["PASS","FAIL"],required=True)
            p.add_argument("--test",required=True)
        elif name == "release-approval":
            p.add_argument("--decision",choices=["APPROVE","REJECT"],required=True)
