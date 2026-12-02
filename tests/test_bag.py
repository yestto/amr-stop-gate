# SPDX-License-Identifier: Apache-2.0

import io
import json
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from mcap.reader import make_reader
from mcap.writer import Writer

from amr_stop_gate.bag import digest
from amr_stop_gate.cli import main

DEMO = Path(__file__).resolve().parents[1] / "examples" / "gazebo"


def split_capture(source, target):
    target.mkdir()
    with source.open("rb") as stream:
        messages = list(make_reader(stream).iter_messages(log_time_order=False))
    midpoint = len(messages) // 2
    totals = Counter()
    parts = []
    for i, group in enumerate((messages[:midpoint], messages[midpoint:])):
        name = f"capture_{i}.mcap"
        parts.append({"path": name, "message_count": len(group)})
        with (target / name).open("wb") as stream:
            writer = Writer(stream)
            writer.start(profile="ros2")
            channels = {}
            for schema, channel, message in group:
                if channel.id not in channels:
                    schema_id = writer.register_schema(schema.name, schema.encoding, schema.data)
                    channels[channel.id] = writer.register_channel(channel.topic, channel.message_encoding, schema_id)
                writer.add_message(channels[channel.id], message.log_time, message.data, message.publish_time)
                totals[channel.topic] += 1
            writer.finish()
    info = {
        "version": 9, "storage_identifier": "mcap", "files": parts,
        "relative_file_paths": [item["path"] for item in parts],
        "message_count": sum(totals.values()),
        "topics_with_message_count": [
            {"topic_metadata": {"name": topic}, "message_count": n} for topic, n in totals.items()
        ],
    }
    return {"rosbag2_bagfile_information": info}


class RosbagDirectoryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.native = self.root / "recording"
        self.review = self.root / "review"
        self.meta = split_capture(DEMO / "baseline.mcap", self.native)

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(args)

    def compare(self, *extra):
        (self.native / "metadata.yaml").write_text(yaml.safe_dump(self.meta), encoding="utf-8")
        return self.invoke("compare", "--baseline", str(DEMO / "baseline.mcap"),
                           "--candidate", str(self.native), "--policy", str(DEMO / "policy.json"),
                           "--out", str(self.review), *extra)

    def candidate(self):
        return json.loads((self.review / "result.json").read_text())["runs"]["candidate"]

    def test_split_matches_original_and_verifies_with_digest(self):
        self.assertEqual(self.compare("--expect-policy-sha256", digest(DEMO / "policy.json")), 0)
        result = self.candidate()
        self.assertEqual(result["status"], "PASS")
        self.assertAlmostEqual(result["minimum_sampled_clearance_m"], 0.795, places=3)
        self.assertEqual(set(result["files_sha256"]), {
            "candidate/metadata.yaml", "candidate/capture_0.mcap", "candidate/capture_1.mcap",
        })
        token = digest(self.review / "result.json")
        self.assertEqual(self.invoke("verify", str(self.review), "--expect-result-sha256", token), 0)
        self.assertEqual(self.invoke("verify", str(self.review), "--expect-result-sha256", "0" * 64), 2)
        (self.review / "candidate/capture_1.mcap").unlink()
        self.assertEqual(self.invoke("verify", str(self.review), "--expect-result-sha256", token), 2)

    def test_missing_part_holds_and_review_reproduces(self):
        (self.native / "capture_1.mcap").unlink()
        self.assertEqual(self.compare(), 2)
        self.assertEqual(self.candidate()["status"], "INVALID")
        self.assertIn("Missing MCAP parts: capture_1.mcap", self.candidate()["reasons"][0])
        self.assertEqual(self.invoke("verify", str(self.review)), 0)

    def test_topic_counts_are_checked_against_actual_records(self):
        topics = self.meta["rosbag2_bagfile_information"]["topics_with_message_count"]
        topics[0]["message_count"] += 1
        topics[1]["message_count"] -= 1
        self.assertEqual(self.compare(), 2)
        self.assertIn("MCAP topic counts differ", self.candidate()["reasons"][0])

    def test_escaping_part_is_rejected(self):
        self.meta["rosbag2_bagfile_information"]["relative_file_paths"][0] = "../external.mcap"
        self.assertEqual(self.compare(), 2)
        self.assertIn("plain MCAP filenames", self.candidate()["reasons"][0])

    def test_pinned_policy_mismatch_stops_before_generating_review(self):
        self.assertEqual(self.compare("--expect-policy-sha256", "0" * 64), 2)
        self.assertFalse(self.review.exists())
