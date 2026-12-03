# SPDX-License-Identifier: Apache-2.0

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory
from mcap_ros2.writer import Writer

from amr_stop_gate.evaluate import assess, covered
from amr_stop_gate.policy import load_policy
from amr_stop_gate.recording import NANOSECONDS, read_recording

DEMO = Path(__file__).resolve().parents[1] / "examples" / "gazebo"
EPOCH_SHIFT_S = 1_780_000_000
MSG_SEPARATOR = "\n" + "=" * 80 + "\n"


def rewrite_example(source, output, stamp_commands=True, command_lag_ns=0):
    with source.open("rb") as incoming, output.open("wb") as outgoing:
        reader = make_reader(incoming, decoder_factories=[DecoderFactory()])
        schemas = {}
        with Writer(outgoing) as writer:
            for schema, channel, raw, msg in reader.iter_decoded_messages(log_time_order=False):
                log_ns = raw.log_time + EPOCH_SHIFT_S * NANOSECONDS
                schema_name, definition = schema.name, schema.data.decode()
                if hasattr(msg, "header"):
                    msg.header.stamp.sec += EPOCH_SHIFT_S
                if stamp_commands and schema.name == "geometry_msgs/msg/Twist":
                    schema_name = "geometry_msgs/msg/TwistStamped"
                    definition = MSG_SEPARATOR.join([
                        "std_msgs/Header header\ngeometry_msgs/Twist twist\n",
                        "MSG: std_msgs/Header\nbuiltin_interfaces/Time stamp\nstring frame_id\n",
                        "MSG: builtin_interfaces/Time\nint32 sec\nuint32 nanosec\n",
                        "MSG: geometry_msgs/Twist\n" + definition,
                    ])
                    sec, nanosec = divmod(log_ns - command_lag_ns, NANOSECONDS)
                    msg = {"header": {"stamp": {"sec": sec, "nanosec": nanosec}, "frame_id": "base_link"},
                           "twist": msg}
                if schema_name not in schemas:
                    schemas[schema_name] = writer.register_msgdef(schema_name, definition)
                writer.write_message(channel.topic, schemas[schema_name], msg, log_time=log_ns, sequence=raw.sequence)


class RecordingTimestampTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.capture = Path(temp.name) / "epoch.mcap"
        self.source = DEMO / "baseline.mcap"
        self.policy = load_policy(DEMO / "policy.json")

    def test_timestamp_shift_preserves_the_verdict_and_metrics(self):
        original = read_recording(self.source, self.policy)
        rewrite_example(self.source, self.capture, stamp_commands=False)
        shifted = read_recording(self.capture, self.policy)
        self.assertEqual(shifted.time_origin_ns - original.time_origin_ns, EPOCH_SHIFT_S * NANOSECONDS)
        self.assertEqual(shifted.scan, original.scan)
        self.assertEqual(assess(shifted, self.policy), assess(original, self.policy))
        # These genuine scan records include intervals at the 50 ms limit.
        # The shift must not make an exact-limit interval appear too long.
        self.assertEqual(
            covered(shifted.scan, 4.0, 5.0, 0.05, "Lidar"),
            covered(original.scan, 4.0, 5.0, 0.05, "Lidar"),
        )

    def test_stamped_commands_are_supported_and_keep_receipt_timing(self):
        rewrite_example(self.source, self.capture, command_lag_ns=20_000_000)
        recorded = read_recording(self.capture, self.policy)
        self.assertEqual(recorded.message_types["filtered"], "geometry_msgs/msg/TwistStamped")
        self.assertEqual(assess(recorded, self.policy)["status"], "PASS")
        self.assertAlmostEqual(assess(recorded, self.policy)["reference_to_stop_command_s"], 0.251, places=3)

    def test_stamped_command_clock_mismatch_prevents_scoring(self):
        rewrite_example(self.source, self.capture, command_lag_ns=500_000_000)
        with self.assertRaisesRegex(ValueError, "header and bag clocks diverge"):
            read_recording(self.capture, self.policy)
