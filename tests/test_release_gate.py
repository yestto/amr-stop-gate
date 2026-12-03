# SPDX-License-Identifier: Apache-2.0

import io
import json
import math
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mcap.reader import make_reader
from mcap.writer import Writer

from amr_stop_gate.cli import main
from amr_stop_gate.evaluate import assess, clearance_loss_breakdown, compare
from amr_stop_gate.policy import load_policy
from amr_stop_gate.recording import read_recording

DEMO = Path(__file__).resolve().parents[1] / "examples" / "gazebo"


class ReleaseReviewTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bundle = self.root / "review"
        self.policy = load_policy(DEMO / "policy.json")

    def command(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(args)

    def compare(self, candidate):
        return self.command("compare", "--baseline", str(DEMO / "baseline.mcap"),
                            "--candidate", str(candidate), "--policy", str(DEMO / "policy.json"),
                            "--out", str(self.bundle))

    def result(self):
        return json.loads((self.bundle / "result.json").read_text())

    def test_real_regression_blocks_and_recomputes(self):
        self.assertEqual(self.compare(DEMO / "candidate.mcap"), 1)
        result = self.result()
        self.assertEqual(result["decision"], "BLOCK")
        baseline, candidate = (result["runs"][role] for role in ("baseline", "candidate"))
        self.assertAlmostEqual(baseline["minimum_sampled_clearance_m"], 0.795, places=3)
        self.assertAlmostEqual(candidate["minimum_sampled_clearance_m"], 0.075, places=3)
        self.assertAlmostEqual(candidate["reference_to_stop_command_s"], 1.152, places=3)
        report = (self.bundle / "report.html").read_text()
        self.assertIn("Clearance at the recorded checkpoints", report)
        self.assertIn("0.250 m policy minimum", report)
        self.assertIn("0.075 m", report)
        data = report.split('id="trace-data">', 1)[1].split('</script>', 1)[0]
        timelines = json.loads(data)["runs"]
        for role in ("baseline", "candidate"):
            trace = timelines[role]
            self.assertEqual(trace["events"]["command"], result["runs"][role]["reference_to_stop_command_s"])
            self.assertIn([trace["events"]["command"], 0.0], trace["filtered"])
            self.assertEqual(min(value for _, value in trace["clearance"]),
                             result["runs"][role]["minimum_sampled_clearance_m"])
        breakdown = result["clearance_loss_breakdown_m"]
        self.assertAlmostEqual(breakdown["total_sampled_clearance_loss"], 0.720, places=3)
        self.assertGreater(breakdown["extra_travel_before_stop_command"], 0.70)
        self.assertLess(abs(breakdown["extra_travel_after_stop_command"]), 0.01)
        self.assertAlmostEqual(
            sum(value for key, value in breakdown.items() if key != "total_sampled_clearance_loss"),
            breakdown["total_sampled_clearance_loss"],
        )
        self.assertEqual(self.command("verify", str(self.bundle)), 0)
        (self.bundle / "report.html").write_text(report.replace('id="trace-data">', 'id="trace-data"> ', 1))
        self.assertEqual(self.command("verify", str(self.bundle)), 2)
        (self.bundle / "report.html").write_text(report)
        self.assertEqual(self.compare(DEMO / "candidate.mcap"), 2)
        (self.bundle / "result.json").write_text("[]")
        self.assertEqual(self.command("verify", str(self.bundle)), 2)
        result["decision"] = "PASS"
        (self.bundle / "result.json").write_text(json.dumps(result))
        self.assertEqual(self.command("verify", str(self.bundle)), 2)

    def test_unchanged_baseline_passes(self):
        self.assertEqual(self.compare(DEMO / "baseline.mcap"), 0)
        self.assertEqual(self.result()["decision"], "PASS")

    def test_missing_ground_truth_interval_holds(self):
        source = DEMO / "baseline.mcap"
        altered = self.root / "gap.mcap"
        with source.open("rb") as inp, altered.open("wb") as out:
            writer = Writer(out)
            writer.start(profile="ros2")
            summary = make_reader(inp).get_summary()
            schemas = {sid: writer.register_schema(s.name, s.encoding, s.data)
                       for sid, s in summary.schemas.items()}
            channels = {cid: writer.register_channel(c.topic, c.message_encoding, schemas[c.schema_id])
                        for cid, c in summary.channels.items()}
            inp.seek(0)
            for _, channel, message in make_reader(inp).iter_messages(log_time_order=False):
                if channel.topic == self.policy["topics"]["pose"] and 18.8 < message.log_time / 1e9 < 19.2:
                    continue
                writer.add_message(channels[channel.id], message.log_time, message.data, message.publish_time)
            writer.finish()
        self.assertEqual(self.compare(altered), 2)
        result = self.result()
        self.assertEqual(result["decision"], "HOLD")
        candidate = result["runs"]["candidate"]
        self.assertEqual(candidate["status"], "INVALID")
        self.assertIn("Ground truth gap", candidate["reasons"][0])
        report = (self.bundle / "report.html").read_text()
        self.assertNotIn('class="clearance-chart"', report)
        self.assertIn("Trace unavailable for Candidate", report)
        data = report.split('id="trace-data">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(list(json.loads(data)["runs"]), ["baseline"])

    def test_truncated_mcap_holds(self):
        damaged = self.root / "truncated.mcap"
        damaged.write_bytes((DEMO / "baseline.mcap").read_bytes()[:63])
        self.assertEqual(self.compare(damaged), 2)
        self.assertEqual(self.result()["runs"]["candidate"]["status"], "INVALID")

    def test_on_time_command_does_not_override_measured_clearance(self):
        recording = read_recording(DEMO / "candidate.mcap", self.policy)
        # Simulate an upstream evaluator that reports an earlier command but
        # leaves every observed motion and lidar sample intact.
        early_stop = 22.15 - recording.time_origin_ns / 1_000_000_000
        recording.filtered = [(t, 0.0 if t >= early_stop else v) for t, v in recording.filtered]
        result = assess(recording, self.policy)
        self.assertLess(result["reference_to_stop_command_s"], self.policy["max_request_delay_s"])
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["reasons"], ["Measured clearance fell below the acceptance limit."])
        baseline = assess(read_recording(DEMO / "baseline.mcap", self.policy), self.policy)
        breakdown = clearance_loss_breakdown(baseline, result)
        self.assertLess(abs(breakdown["extra_travel_before_stop_command"]), 0.05)
        self.assertGreater(breakdown["extra_travel_after_stop_command"], 0.65)

    def test_breakdown_requires_ordered_events(self):
        baseline = assess(read_recording(DEMO / "baseline.mcap", self.policy), self.policy)
        early_stop = dict(baseline, stop_command_time_s=baseline["reference_time_s"] - 0.10)
        self.assertIsNone(clearance_loss_breakdown(baseline, early_stop))

    def test_creep_command_is_not_a_stop(self):
        recording = read_recording(DEMO / "baseline.mcap", self.policy)
        recording.filtered = [(t, 0.02 if v == 0.0 else v) for t, v in recording.filtered]
        result = assess(recording, self.policy)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("No filtered stop command followed approach motion.", result["reasons"])

    def test_zero_net_displacement_can_hide_motion(self):
        recording = read_recording(DEMO / "baseline.mcap", self.policy)
        quiet_start = assess(recording, self.policy)["stop_confirmed_time_s"]
        rest_x = recording.pose[-1].x
        recording.pose = [
            replace(p, x=rest_x + 0.005 * math.sin(math.tau * p.t / 0.10))
            if p.t >= quiet_start else p
            for p in recording.pose
        ]
        result = assess(recording, self.policy)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("Ground truth did not demonstrate a sustained stop", result["reasons"][0])

    def test_single_capture_assessment_verifies(self):
        self.assertEqual(self.command("assess", "--capture", str(DEMO / "baseline.mcap"),
                                      "--capture-build", "demo", "--policy", str(DEMO / "policy.json"),
                                      "--out", str(self.bundle)), 0)
        result = self.result()
        self.assertEqual(result["mode"], "assess")
        self.assertEqual(list(result["runs"]), ["capture"])
        self.assertEqual(result["decision"], "PASS")
        self.assertEqual(self.command("verify", str(self.bundle)), 0)

    def test_missing_required_topic_names_the_missing_signal(self):
        policy = json.loads((DEMO / "policy.json").read_text())
        policy["topics"]["pose"] = "/lab/tracking"
        path = self.root / "policy.json"
        path.write_text(json.dumps(policy))
        self.assertEqual(self.command("assess", "--capture", str(DEMO / "baseline.mcap"),
                                      "--policy", str(path), "--out", str(self.bundle)), 2)
        result = self.result()
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("Missing required ROS 2 topics: /lab/tracking", result["reasons"][0])

    def test_complete_capture_without_reference_is_not_exercised(self):
        recording = read_recording(DEMO / "baseline.mcap", self.policy)
        policy = dict(self.policy, reference_range_m=0.5)
        self.assertEqual(assess(recording, policy)["status"], "NOT_EXERCISED")

    def test_different_start_holds_comparison(self):
        some_run = {"status": "PASS", "reasons": [], "clearance_bounds_m": [0.8, 0.82]}
        baseline = dict(some_run, start_x_m=-4.0)
        candidate = dict(some_run, start_x_m=-3.5)
        decision, code, reasons, _ = compare(baseline, candidate, self.policy)
        self.assertEqual((decision, code), ("HOLD", 2))
        self.assertIn("Starting positions differ", reasons[0])
