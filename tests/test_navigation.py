# SPDX-License-Identifier: Apache-2.0
import io
import json
import runpy
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from fastapi.testclient import TestClient
except (ImportError, RuntimeError):
    TestClient = None

from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory
from mcap_ros2.writer import Writer

from amr_stop_gate.bag import digest
from amr_stop_gate.cli import main
from amr_stop_gate.navigation import FIXTURE_FILES, WAREHOUSE_WALLS, evaluate_suite, obstacle_encounter
from amr_stop_gate.workspace import create_app

PROJECT = Path(__file__).resolve().parents[1]


class NavigationEvidenceTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inputs = self.root / "captures"
        self.inputs.mkdir()
        self.output = self.root / "review"
        self.suite = json.loads((PROJECT / "examples/navigation/suite.json").read_text())
        self.scenario = self.suite["scenarios"][0]
        self.scenario.update(start=[-2.4, 0, 0], goals=[[-1.4, 0, 0]])
        self.suite["scenarios"] = [self.scenario]
        self.write_suite()
        (self.inputs / "repeats").write_text("2")
        (self.inputs / "runtime.json").write_text("{}")
        for role, number in (("baseline", 10), ("candidate", 20)):
            (self.inputs / f"{role}.yaml").write_text(f"controller: {{ros__parameters: {{weight: {number}}}}}")
        self.ros_messages = {}
        with (PROJECT / "examples/gazebo/baseline.mcap").open("rb") as stream:
            reader = make_reader(stream, decoder_factories=[DecoderFactory()])
            for schema, _, _, message in reader.iter_decoded_messages():
                if schema.name in {"nav_msgs/msg/Odometry", "geometry_msgs/msg/Twist", "sensor_msgs/msg/LaserScan"}:
                    self.ros_messages.setdefault(schema.name, (schema.data.decode(), message))
                if len(self.ros_messages) == 3:
                    break

    def write_suite(self):
        (self.inputs / "suite.json").write_text(json.dumps(self.suite))

    def capture(self, trial, role, *, status="SUCCEEDED", breach=False, omit_end=False, stale_clock=False, drive_after_end=False, late_result=False, bad_selector_clock=False, goal_reached_after_end=False):
        out = self.inputs / f"straight/{trial}/{role}"
        fixture = out / "fixture"
        fixture.mkdir(parents=True)
        for name in FIXTURE_FILES:
            (fixture / name).write_text("" if name != "geometry.json" else json.dumps(
                {"static_boxes": WAREHOUSE_WALLS, "moving_box": None}))
        with Writer(str(out / "bag.mcap")) as writer:
            event = writer.register_msgdef("std_msgs/msg/String", "string data\n")
            msg_types = {name: writer.register_msgdef(name, definition)
                         for name, (definition, _) in self.ros_messages.items()}

            def record(kind, stamp, **kwargs):
                data = dict(event=kind, stamp_ns=stamp, **kwargs)
                writer.write_message("/benchmark/events", event, {"data": json.dumps(data)},
                                     log_time=stamp + (10**9 if stale_clock else 0)
                                     + (100_000_000 if late_result and kind == "result" else 0))

            start, end = 10, 30 if role == "baseline" else 25
            for count in range(5, end + 3):
                ns = count * 100_000_000
                if count == start:
                    record("start", ns, role=role, scenario="straight", trial=trial,
                           suite_sha256=digest(self.inputs / "suite.json"),
                           config_sha256=digest(self.inputs / f"{role}.yaml"),
                           geometry_sha256=digest(fixture / "geometry.json"))
                    record("goal", ns, index=0)
                p = min(max(count - start, 0) / (end - start), 1)
                msg = self.ros_messages["nav_msgs/msg/Odometry"][1]
                msg.header.frame_id = "world"
                msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(ns, 10**9)
                msg.pose.pose.position.x = -2.4 + p
                if goal_reached_after_end and end - 10 <= count < end:
                    msg.pose.pose.position.x = -1.8
                msg.pose.pose.position.y = 2.7 if breach and count == start + 2 else 0.0
                msg.pose.pose.orientation.x = msg.pose.pose.orientation.y = msg.pose.pose.orientation.z = 0.0
                msg.pose.pose.orientation.w = 1.0
                writer.write_message("/truth/robot", msg_types["nav_msgs/msg/Odometry"], msg, log_time=ns)
                scan = self.ros_messages["sensor_msgs/msg/LaserScan"][1]
                scan.header.stamp.sec, scan.header.stamp.nanosec = divmod(ns, 10**9)
                writer.write_message("/scan", msg_types["sensor_msgs/msg/LaserScan"], scan, log_time=ns)
                if count == (end + 1 if drive_after_end else start + 1):
                    writer.write_message("/cmd_vel", msg_types["geometry_msgs/msg/Twist"],
                                         self.ros_messages["geometry_msgs/msg/Twist"][1], log_time=ns)
                if count == start + 2 and bad_selector_clock:
                    writer.write_message("/verification/selector", event,
                                         {"data": json.dumps({"stamp_ns": ns + 10**9})}, log_time=ns)
                if count == end:
                    stamp = ns - 20_000_000 if goal_reached_after_end else ns
                    record("result", stamp, index=0, status=status, recoveries=0)
                    if not omit_end:
                        record("end", stamp)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(tuple(map(str, args)))

    def compare(self):
        return self.cli("compare-navigation", "--captures", self.inputs, "--catalog",
                        PROJECT / "examples/navigation/catalog.json", "--out", self.output)

    def result(self):
        return json.loads((self.output / "result.json").read_text())

    def test_paired_metrics_are_verified_and_require_bound_stop_evidence(self):
        for trial in (1, 2):
            for role in ("baseline", "candidate"):
                self.capture(trial, role)
        self.assertEqual(self.compare(), 2)
        result = self.result()
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["physical_review"], "ENGINEERING REVIEW REQUIRED")
        self.assertEqual(result["scenarios"][0]["outcome"], "FASTER IN EACH RECORDED PAIR")
        self.assertAlmostEqual(result["scenarios"][0]["metrics"]["completion_s"]["paired_delta_median"], -.5)
        self.assertEqual(result["retest_plan"]["decision"], "RETEST")
        self.assertEqual(self.cli("verify", self.output), 0)
        (self.output / "captures/straight/2/candidate/bag.mcap").write_bytes(b"broken")
        self.assertEqual(self.cli("verify", self.output), 2)

    def test_clearance_breach_blocks_despite_faster_candidate(self):
        for trial in (1, 2):
            self.capture(trial, "baseline")
            self.capture(trial, "candidate", breach=True)
        self.assertEqual(self.compare(), 1)
        self.assertEqual(self.result()["scenarios"][0]["trials"][0]["candidate"]["clearance_decision"], "BLOCK")

    def test_timeout_incomplete_and_stale_recordings_never_receive_speed_credit(self):
        self.capture(1, "baseline")
        self.capture(1, "candidate", status="TIMEOUT")
        self.capture(2, "baseline", stale_clock=True)
        self.capture(2, "candidate", omit_end=True)
        self.assertEqual(self.compare(), 1)
        scenario = self.result()["scenarios"][0]
        self.assertEqual(scenario["metrics"], {})
        self.assertEqual(scenario["trials"][0]["candidate"]["status"], "TIMEOUT")
        self.assertIsNone(scenario["trials"][0]["candidate"]["metrics"]["completion_s"])
        self.assertEqual(scenario["trials"][1]["baseline"]["clearance_decision"], "HOLD")
        self.assertEqual(scenario["trials"][1]["candidate"]["clearance_decision"], "HOLD")

    @unittest.skipIf(TestClient is None, "Workspace test dependencies are optional.")
    def test_workspace_serves_verified_navigation_evidence_only(self):
        for trial in (1, 2):
            for role in ("baseline", "candidate"):
                self.capture(trial, role)
        self.assertEqual(self.compare(), 2)
        assets = self.root / "assets"
        assets.mkdir()
        app = create_app(self.root / "workspace", assets, navigation=self.output,
                         ledger=self.root / "ledger", signers=self.root / "signers")
        with TestClient(app, base_url="http://127.0.0.1") as client:
            self.assertEqual(client.get("/api/reviews").json()["navigation_report"], "/navigation/report.html")
            self.assertEqual(client.get("/api/reviews").json()["navigation_release"], "/release-status")
            status = client.get("/release-status")
            self.assertEqual(status.status_code, 200)
            self.assertIn("Human approval <strong>PENDING", status.text)
            report = client.get("/navigation/report.html")
            self.assertEqual(report.status_code, 200)
            self.assertIn("Trajectories over the warehouse map", report.text)
            self.assertEqual(client.get("/navigation/captures/straight/1/baseline/bag.mcap").status_code, 200)
            self.assertEqual(client.get("/navigation/other").status_code, 404)
            (self.output / "report.html").write_text("edited")
            self.assertEqual(client.get("/navigation/report.html").status_code, 409)


    def test_stop_source_review_must_match_both_navigation_snapshots(self):
        for trial in (1, 2):
            for role in ("baseline", "candidate"):
                self.capture(trial, role)
        example = PROJECT / "examples/stop-source"
        demo = self.root / "stop-demo"
        with redirect_stdout(io.StringIO()):
            runpy.run_path(str(example / "build.py"))["build"](demo)
        error = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(error):
            code = main(tuple(map(str, ("compare-navigation", "--captures", self.inputs,
                       "--catalog", example / "catalog.json", "--stopping-review",
                       demo / "intervention/stopping-review", "--out", self.output))))
        self.assertEqual(code, 2)
        self.assertIn("build IDs do not match", error.getvalue())
        self.assertFalse(self.output.exists())

    def test_required_timeout_fails_even_with_passing_stopping_review(self):
        for trial in (1, 2):
            self.capture(trial, "baseline")
            self.capture(trial, "candidate", status="TIMEOUT" if trial == 2 else "SUCCEEDED")
        result = evaluate_suite(self.inputs, {"decision": "PASS"}, {"decision": "RETEST"})
        self.assertEqual((result["verdict"], result["exit_code"]), ("FAIL", 1))
        self.assertIn("candidate", " ".join(result["reasons"]))

    def test_post_mission_goal_pose_cannot_prove_success(self):
        for trial in (1, 2):
            self.capture(trial, "baseline")
            self.capture(trial, "candidate", goal_reached_after_end=True)
        self.assertEqual(self.compare(), 1)
        candidate = self.result()["scenarios"][0]["trials"][0]["candidate"]
        self.assertEqual(candidate["status"], "GOAL_CRITERIA_FAILED")
        self.assertGreater(candidate["goals"][0]["goal_error_m"], self.suite["goal_tolerance_m"])

    def test_post_mission_command_cannot_cover_the_trial(self):
        for trial in (1, 2):
            for role in ("baseline", "candidate"):
                self.capture(trial, role, drive_after_end=True)
        self.assertEqual(self.compare(), 2)
        self.assertIn("drive command", " ".join(self.result()["reasons"]))

    def test_action_result_received_after_mission_cannot_satisfy_required_goal(self):
        for trial in (1, 2):
            for role in ("baseline", "candidate"):
                self.capture(trial, role, late_result=True)
        self.assertEqual(self.compare(), 2)
        self.assertIn("mission receipt window", " ".join(self.result()["reasons"]))

    def test_invalid_selector_clock_preserves_independent_fail(self):
        for trial in (1, 2):
            self.capture(trial, "baseline", bad_selector_clock=True)
            self.capture(trial, "candidate", breach=True, bad_selector_clock=True)
        self.assertEqual(self.compare(), 1)
        baseline, candidate = (self.result()["scenarios"][0]["trials"][0][role]
                               for role in ("baseline", "candidate"))
        self.assertEqual((baseline["verdict"], candidate["verdict"]), ("HOLD", "FAIL"))
        self.assertIn("Selector and bag clocks differ", candidate["protection_reason"])

    def test_pallet_crossing_without_a_concurrent_robot_is_inconclusive(self):
        pallet = [(0, 0, -1), (1, 0, 0), (2, 0, 1)]
        self.assertFalse(obstacle_encounter([(1, -2, 0)], pallet, 0, 2, [0,0,.5,.5], .22))
        self.assertFalse(obstacle_encounter([(1, 0, 0)], pallet, 0, 0.9, [0,0,.5,.5], .22))
        self.assertTrue(obstacle_encounter([(1, -.8, 0)], pallet, 0, 2, [0,0,.5,.5], .22))
