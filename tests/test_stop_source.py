# SPDX-License-Identifier: Apache-2.0
import csv
import io
import json
import runpy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory
from mcap_ros2.writer import Writer

from amr_stop_gate.cli import build_review, verified_review
from amr_stop_gate.evaluate import assess
from amr_stop_gate.policy import load_policy
from amr_stop_gate.recording import NANOSECONDS, Pose, read_recording
from amr_stop_gate.source import motion_interval
from amr_stop_gate.workspace import create_app
from test_workspace import TestClient

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/stop-source"


class SourceReviewTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def assess(self, role, controller, *, overrides=None, build="release", capture=None):
        policy = json.loads((EXAMPLE / "policy.json").read_text())
        if overrides:
            policy.update(overrides)
        path = self.root / "policy.json"
        path.write_text(json.dumps(policy))
        return build_review("assess", {"capture": capture or EXAMPLE / f"{role}.mcap"}, {"capture": build}, path,
                            self.root / "bundle", controllers={"capture": controller})

    def shifted_controller(self, offset_ns):
        with (EXAMPLE / "baseline.csv").open(newline="") as src:
            reader = csv.DictReader(src)
            path = self.root / "shifted.csv"
            with path.open("w", newline="") as dst:
                writer = csv.DictWriter(dst, fieldnames=reader.fieldnames)
                writer.writeheader()
                for row in reader:
                    row["time_ns"] = int(row["time_ns"]) + offset_ns
                    writer.writerow(row)
        return path

    def test_applied_receipt_before_issuance_beyond_clock_error_holds(self):
        result = self.assess("baseline", self.shifted_controller(20_000_000))
        self.assertEqual((result["stopping_decision"], result["decision"]), ("PASS", "HOLD"))
        self.assertIn("predates selector issuance", result["reasons"][0])
        self.assertEqual(verified_review(self.root / "bundle"), result)

    def test_applied_receipt_at_clock_error_boundary_is_accepted(self):
        result = self.assess("baseline", self.shifted_controller(5_000_000))
        self.assertEqual(result["decision"], "PASS")

    def test_downstream_receipt_can_lag_issuance(self):
        result = self.assess("baseline", self.shifted_controller(-20_000_000))
        self.assertEqual(result["decision"], "PASS")

    def test_motion_bounds_with_noise_or_sparse_samples(self):
        policy = load_policy(EXAMPLE / "policy.json")
        samples = [Pose(0, 0, 0, 0), Pose(0.1, 0.012, 0, 0)]
        self.assertIsNone(motion_interval(samples, 0.05, 0.10, 0, policy))
        interval = motion_interval(samples, 0, 0.10, 0, policy)
        self.assertAlmostEqual(interval["lower_travel_m"], 0.002)
        self.assertFalse(interval["above_rest"])

    def test_stop_command_to_stationary_robot_gets_no_stopping_credit(self):
        original = EXAMPLE / "baseline.mcap"
        policy = load_policy(EXAMPLE / "policy.json")
        recording = read_recording(original, policy)
        crossing = assess(recording, policy)["reference_time_s"]
        crossing_ns = recording.time_origin_ns + round(crossing * NANOSECONDS)
        modified = self.root / "stationary.mcap"
        # Freeze independent geometry at the lidar crossing, preserving command
        # streams, identities, sample clocks and the original selector export.
        held, schemas = {}, {}
        with original.open("rb") as src, modified.open("wb") as dst, Writer(dst) as writer:
            reader = make_reader(src, decoder_factories=[DecoderFactory()])
            for schema, channel, raw, msg in reader.iter_decoded_messages(log_time_order=False):
                topic = channel.topic
                if topic in (policy["topics"]["pose"], policy["topics"]["scan"]):
                    stamp = msg.header.stamp
                    if stamp.sec * NANOSECONDS + stamp.nanosec >= crossing_ns:
                        if topic == policy["topics"]["pose"]:
                            msg.pose.pose = held.setdefault(topic, msg.pose.pose)
                        else:
                            msg.ranges = held.setdefault(topic, msg.ranges)
                if schema.name not in schemas:
                    schemas[schema.name] = writer.register_msgdef(schema.name, schema.data.decode())
                writer.write_message(topic, schemas[schema.name], msg, log_time=raw.log_time,
                                     publish_time=raw.publish_time, sequence=raw.sequence)
        result = self.assess("baseline", EXAMPLE / "baseline.csv", capture=modified)
        self.assertEqual((result["stopping_decision"], result["decision"]), ("PASS", "HOLD"))
        source = result["runs"]["capture"]["stop_source"]
        self.assertEqual(source["status"], "INCONCLUSIVE")
        self.assertFalse(source["motion_evidence"]["before"]["above_rest"])
        self.assertIn("before stop selection", source["reason"])
        self.assertEqual(verified_review(self.root / "bundle"), result)

    def test_wrong_run_never_gets_credit(self):
        result = self.assess("candidate", EXAMPLE / "baseline.csv")
        self.assertEqual((result["stopping_decision"], result["decision"]), ("PASS", "HOLD"))
        self.assertIn("different runs", result["reasons"][0])

    def test_missing_controller_preserves_motion_measurements(self):
        result = self.assess("candidate", None)
        self.assertEqual(result["runs"]["capture"]["status"], "PASS")
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(verified_review(self.root / "bundle"), result)

    def test_capture_identity_must_match_supplied_build_digest(self):
        result = self.assess("baseline", EXAMPLE / "baseline.csv", build="sha256:" + "1" * 64)
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("build digest", result["reasons"][0])

    def test_clock_bound_straddles_the_deadline(self):
        result = self.assess("baseline", EXAMPLE / "baseline.csv", overrides={"max_request_delay_s": 0.252})
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("Clock uncertainty", result["reasons"][0])

    def test_customer_can_require_protection_instead(self):
        rule = json.loads((EXAMPLE / "policy.json").read_text())["stop_source"]
        rule["required_source"] = "protection"
        result = self.assess("candidate", EXAMPLE / "candidate.csv", overrides={"stop_source": rule})
        self.assertEqual(result["decision"], "PASS")
        self.assertEqual(result["runs"]["capture"]["stop_source"]["selected"], "protection")

    def test_conflicting_commands_are_inconclusive(self):
        trace = self.root / "export.csv"
        # A valid-looking controller stream declares a software stop. The
        # independent ROS software stream continued requesting forward motion.
        trace.write_text((EXAMPLE / "candidate.csv").read_text().replace("0.8,protection,0.0", "0.0,software,0.0"))
        result = self.assess("candidate", trace)
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("disagrees", result["reasons"][0])

    def test_gap_in_selector_sequence(self):
        rows = (EXAMPLE / "baseline.csv").read_text().splitlines()
        del rows[len(rows)//2]
        path = self.root / "gap.csv"
        path.write_text("\n".join(rows))
        result = self.assess("baseline", path)
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("sequence gap", result["reasons"][0])

    def test_reverification_detects_altered_raw_controller_file(self):
        self.assess("baseline", EXAMPLE / "baseline.csv")
        bundle = self.root / "bundle"
        path = bundle / "capture-controller.csv"
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
        with self.assertRaisesRegex(ValueError, "differs"):
            verified_review(bundle)

    def test_one_capture_cannot_count_as_a_pair(self):
        roles = ("baseline", "candidate")
        result = build_review("compare", dict.fromkeys(roles, EXAMPLE / "baseline.mcap"),
                              dict.fromkeys(roles, "build"), EXAMPLE / "policy.json",
                              self.root / "pair", controllers=dict.fromkeys(roles, EXAMPLE / "baseline.csv"))
        self.assertEqual(result["decision"], "HOLD")

    def test_source_demo_reproduces_and_links_physical_retest(self):
        demo = self.root / "demo"
        runpy.run_path(str(EXAMPLE / "build.py"))["build"](demo)
        pair = verified_review(demo / "intervention/stopping-review")
        self.assertEqual((pair["stopping_decision"], pair["decision"]), ("PASS", "BLOCK"))
        baseline = pair["runs"]["baseline"]["stop_source"]
        self.assertEqual(baseline["status"], "MET")
        self.assertTrue(all(m["above_rest"] for m in baseline["motion_evidence"].values()))
        self.assertIn("lower forward travel bound", (demo / "intervention/stopping-review/report.html").read_text())
        self.assertEqual(pair["runs"]["candidate"]["stop_source"]["software_mps_at_selection"], 0.8)
        self.assertEqual(pair["runs"]["candidate"]["stop_source"]["applied_mps_at_selection"], 0)
        plan = json.loads((demo / "intervention/retest-plan/plan.json").read_text())
        self.assertEqual(plan["stopping_review"]["check_id"], "SIM-SOURCE-01")
        self.assertIn("HW-SOURCE-01", [c["id"] for c in plan["requirements"][0]["checks"]])
        if TestClient is not None:
            with TestClient(create_app(self.root / "reviews", demo, demo / "intervention"),
                            base_url="http://127.0.0.1") as client:
                self.assertEqual(client.get("/api/reviews/demo").json()["retest"], plan)
                with ZipFile(io.BytesIO(client.get("/api/reviews/demo/download").content)) as archive:
                    self.assertEqual(archive.read("stopping-review/candidate-controller.csv"),
                                     (EXAMPLE / "candidate.csv").read_bytes())

    @unittest.skipIf(TestClient is None, "Requires workspace dependencies")
    def test_browser_upload_api_uses_same_verifier(self):
        data = {"title": "Stop source", "baseline_build": "B", "candidate_build": "C"}
        files = {role: (name, (EXAMPLE / name).read_bytes()) for role, name in (
            ("policy", "policy.json"), ("baseline", "baseline.mcap"), ("candidate", "candidate.mcap"),
            ("baseline_controller", "baseline.csv"), ("candidate_controller", "candidate.csv"))}
        with TestClient(create_app(self.root / "reviews", EXAMPLE), base_url="http://127.0.0.1") as client:
            for expected in ("BLOCK", "HOLD"):
                response = client.post("/api/reviews", data=data, files=files)
                self.assertEqual(response.status_code, 201, response.text)
                result = client.get("/api/reviews/" + response.json()["id"]).json()["result"]
                self.assertEqual(result["decision"], expected)
                files.pop("candidate_controller", None)
