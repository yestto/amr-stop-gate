# SPDX-License-Identifier: Apache-2.0

import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from amr_stop_gate.bag import digest
from amr_stop_gate.cli import main
from amr_stop_gate.retest import retest_plan

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "retest"
GAZEBO = EXAMPLE.parent / "gazebo"


class RetestPlanningTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.baseline = self.root / "baseline"
        self.candidate = self.root / "candidate"
        self.catalog = self.root / "catalog.json"
        self.out = self.root / "review"
        shutil.copytree(EXAMPLE / "baseline", self.baseline)
        shutil.copytree(EXAMPLE / "candidate", self.candidate)
        shutil.copyfile(EXAMPLE / "catalog.json", self.catalog)

    def execute(self, *extra, out=None):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(["plan-retest", "--baseline", str(self.baseline), "--candidate", str(self.candidate),
                         "--catalog", str(self.catalog), "--out", str(out or self.out), *extra])

    def result(self):
        return json.loads((self.out / "plan.json").read_text())

    def make_stopping_review(self, policy=None):
        ids = retest_plan(self.baseline, self.candidate, self.catalog)["snapshot_ids"]
        path = self.root / "stopping-review"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(["compare", "--baseline", str(GAZEBO / "baseline.mcap"),
                         "--candidate", str(GAZEBO / "candidate.mcap"),
                         "--baseline-build", ids["baseline"], "--candidate-build", ids["candidate"],
                         "--policy", str(policy or GAZEBO / "policy.json"), "--out", str(path)])
        self.assertEqual(code, 1)
        return path

    def test_changed_braking_selects_simulation_and_physical_checks(self):
        self.assertEqual(self.execute("--expect-catalog-sha256", digest(self.catalog)), 1)
        result = self.result()
        self.assertEqual(result["decision"], "RETEST")
        stopping, zone = result["requirements"]
        self.assertEqual(stopping["changed_dependencies"], ["braking.json"])
        self.assertEqual([c["environment"] for c in stopping["checks"]], ["simulation", "physical"])
        self.assertEqual(zone["status"], "UNCHANGED")
        self.assertEqual(set(result["excluded_changes"]), {"release-notes.md"})
        self.assertEqual(result, retest_plan(self.baseline, self.candidate, self.catalog))
        self.assertIn("HW-STOP-01", (self.out / "report.html").read_text())

    def test_unmapped_change_holds_even_with_known_retest(self):
        (self.candidate / "new-controller.json").write_text("{}")
        self.assertEqual(self.execute(), 2)
        result = self.result()
        self.assertEqual(result["decision"], "REVIEW")
        self.assertEqual(result["unmapped_changes"], ["new-controller.json"])
        self.assertEqual(result["requirements"][0]["status"], "RETEST")
        self.assertEqual(result["requirements"][1]["status"], "REVIEW")

    def test_missing_shared_dependency_requires_review(self):
        (self.candidate / "fixture.json").unlink()
        self.assertEqual(self.execute(), 2)
        self.assertEqual(self.result()["changes"]["fixture.json"], "removed")
        self.assertTrue(all(r["missing_from_candidate"] == ["fixture.json"]
                            for r in self.result()["requirements"]))

    def test_missing_dependency_in_both_snapshots_triggers_review(self):
        (self.baseline / "fixture.json").unlink()
        (self.candidate / "fixture.json").unlink()
        self.assertEqual(self.execute(), 2)
        self.assertEqual(self.result()["requirements"][0]["missing_from_baseline"], ["fixture.json"])

    def test_excluded_changes_preserve_matching_dependency_status(self):
        shutil.copyfile(self.baseline / "braking.json", self.candidate / "braking.json")
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.result()["decision"], "UNCHANGED")
        self.assertEqual(set(self.result()["changes"]), {"release-notes.md"})

    def test_catalog_digest_mismatch_stops_before_publishing_plan(self):
        self.assertEqual(self.execute("--expect-catalog-sha256", "0" * 64), 2)
        self.assertFalse(self.out.exists())

    def test_symlink_cannot_stand_in_for_a_dependency(self):
        (self.candidate / "fixture.json").unlink()
        (self.candidate / "fixture.json").symlink_to(self.baseline / "fixture.json")
        self.assertEqual(self.execute(), 2)
        self.assertFalse(self.out.exists())

    def test_output_cannot_change_the_input_snapshot(self):
        unexpected = self.candidate / "plan"
        self.assertEqual(self.execute(out=unexpected), 2)
        self.assertFalse(unexpected.exists())

    def test_verified_stopping_evidence_matches_snapshots_and_check(self):
        review = self.make_stopping_review()
        self.assertEqual(self.execute("--stopping-review", str(review)), 1)
        result = self.result()
        self.assertEqual(result["stopping_review"]["check_id"], "SIM-STOP-01")
        self.assertEqual(result["stopping_review"]["decision"], "BLOCK")
        self.assertEqual(result["stopping_review"]["result_sha256"], digest(review / "result.json"))
        self.assertEqual(result["requirements"][0]["checks"][1]["id"], "HW-STOP-01")

    def test_verifiable_evidence_for_a_different_snapshot_is_rejected(self):
        review = self.make_stopping_review()
        (self.candidate / "braking.json").write_text('{"forward_stop_polygon_m": 0.48}')
        self.assertEqual(self.execute("--stopping-review", str(review)), 2)
        self.assertFalse(self.out.exists())

    def test_verifiable_evidence_for_a_different_policy_is_rejected(self):
        policy = self.root / "alternate-policy.json"
        data = json.loads((GAZEBO / "policy.json").read_text())
        data["min_clearance_m"] = 0.3
        policy.write_text(json.dumps(data))
        review = self.make_stopping_review(policy)
        self.assertEqual(self.execute("--stopping-review", str(review)), 2)
        self.assertFalse(self.out.exists())
