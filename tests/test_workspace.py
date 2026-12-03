# SPDX-License-Identifier: Apache-2.0

import io
import runpy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

try:
    from fastapi.testclient import TestClient
except (ImportError, RuntimeError):
    TestClient = None

from amr_stop_gate.workspace import create_app

PROJECT = Path(__file__).resolve().parents[1]
GAZEBO = PROJECT / "examples/gazebo"


@unittest.skipIf(TestClient is None, "Workspace tests require the optional workspace dependencies and httpx2.")
class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        (self.assets / "index.html").write_text("Review workspace", encoding="utf-8")

    def client(self, demo=None):
        return TestClient(create_app(self.root / "reviews", self.assets, demo), base_url="http://127.0.0.1")

    def test_demo_review_reproduces_and_exports_linked_evidence(self):
        demo = self.root / "demo"
        demo.mkdir()
        builder = runpy.run_path(str(PROJECT / "examples/pitch/build.py"))["build"]
        builder(demo, self.root)

        with self.client(demo) as client:
            self.assertEqual(client.get("/").text, "Review workspace")
            self.assertEqual(client.get("/api/reviews").json()["reviews"][0]["id"], "demo")
            result = client.get("/api/reviews/demo").json()
            self.assertEqual(result["result"]["decision"], "BLOCK")
            self.assertEqual(result["retest"]["decision"], "RETEST")
            report = client.get("/api/reviews/demo/evidence/report.html")
            self.assertIn("Stopping timeline", report.text)
            self.assertIn("frame-ancestors 'self'", report.headers["content-security-policy"])
            self.assertEqual(client.get("/api/reviews/demo/evidence/unrelated.json").status_code, 404)
            archive = client.get("/api/reviews/demo/download")
            self.assertEqual(archive.status_code, 200)
            with ZipFile(io.BytesIO(archive.content)) as archive_files:
                self.assertEqual(archive_files.read("stopping-review/result.json"),
                                 (demo / "stopping-review/result.json").read_bytes())
                self.assertIn("retest-plan/report.html", archive_files.namelist())
                self.assertIn("snapshots/candidate/braking.json", archive_files.namelist())
            (demo / "retest-plan/report.html").write_text("Changed retest report", encoding="utf-8")
            self.assertEqual(client.get("/api/reviews/demo").status_code, 409)

    def test_new_comparison_uses_the_existing_gate_and_persists(self):
        data = {"title": "New controller config", "baseline_build": "before", "candidate_build": "after"}
        files = {role: (filename, (GAZEBO / filename).read_bytes()) for role, filename in (
            ("baseline", "baseline.mcap"), ("candidate", "candidate.mcap"), ("policy", "policy.json"),
        )}
        with self.client() as client:
            response = client.post("/api/reviews", data=data, files=files, headers={"Origin": "https://example.test"})
            self.assertEqual(response.status_code, 403)
            self.assertEqual(client.get("/api/reviews").json()["reviews"], [])
            response = client.post("/api/reviews", data=data, files=files, headers={"Origin": "http://127.0.0.1"})
            self.assertEqual(response.status_code, 201, response.text)
            review_id = response.json()["id"]

        with self.client() as client:
            stored = client.get(f"/api/reviews/{review_id}").json()
            self.assertEqual(stored["review"]["title"], data["title"])
            self.assertEqual(stored["result"]["decision"], "BLOCK")
            self.assertEqual(stored["result"]["runs"]["candidate"]["build"], "after")
            self.assertIsNone(stored["retest"])
