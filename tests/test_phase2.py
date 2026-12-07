# SPDX-License-Identifier: Apache-2.0
import copy
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from mcap_ros2.writer import Writer
from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory

from amr_stop_gate.bag import digest
from amr_stop_gate.impact import impact, load_policy
from amr_stop_gate.mission_protection import verify_protection
from amr_stop_gate.mission_telemetry import MissionTelemetry
from amr_stop_gate.navigation import read_json
from amr_stop_gate.optimization import admissible, propose, rank, validate_held_out
from amr_stop_gate.release import record_statement, release_state
from amr_stop_gate.source import first_trigger

LAB = Path(__file__).resolve().parents[1] / "examples/navigation"
POLICY = load_policy(LAB / "release-policy.json")
ID = ["cross", "candidate", 1, "a"*64]
TUNE = next(iter(POLICY["approved_tunables"]))


class TelemetryCoverageTest(unittest.TestCase):
    def test_orders_and_timestamp_bases_are_reported(self):
        telemetry = MissionTelemetry()
        telemetry.record("/scan", "sensor_msgs/msg/LaserScan", "ros_header", 400, 425)
        telemetry.record("/scan", "sensor_msgs/msg/LaserScan", "ros_header", 500, 600)
        p = telemetry.assess(350, 550, .5, False)
        self.assertEqual(p["status"], "HOLD")
        self.assertEqual(p["channels"]["/scan"]["samples_in_window"], 1)
        self.assertEqual(p["channels"]["/scan"]["samples_excluded"], 1)
        self.assertEqual(p["channels"]["/scan"]["max_source_to_log_delta_ns"], 25)
        self.assertEqual(telemetry.timestamps("/scan", 350, 550), {400})
        self.assertIn("/clock has no usable samples inside the mission window", p["reasons"])

    def test_startup_offsets_are_excluded_and_clock_reset_is_held(self):
        telemetry = MissionTelemetry()
        for source, recorded in [(10, 600_000_010), (1_000_000_000, 1_000_000_010),
                                 (1_100_000_000, 1_100_000_000)]:
            telemetry.record("/clock", "rosgraph_msgs/msg/Clock", "clock_payload", source, recorded)
        p = telemetry.assess(990_000_000, 1_110_000_000, .5, False)
        self.assertFalse(any("/clock" in reason for reason in p["reasons"]))
        telemetry.record("/clock", "rosgraph_msgs/msg/Clock", "clock_payload", 1_050_000_000, 1_050_000_000)
        p = telemetry.assess(990_000_000, 1_110_000_000, .5, False)
        self.assertIn("/clock moved backwards during capture", p["reasons"])


class SelectorTest(unittest.TestCase):
    def samples(self):
        trace, applied, commands, scans = [], [], [], []
        for i in range(9):
            ns = i * 50_000_000
            t = ns/1e9
            guard = 3 <= i < 6
            request = [0.3, 0., 0.]
            output = [0.,0.,0.] if guard else request
            trace.append((t,dict(kind="simulated",identity=ID,seq=i,stamp_ns=ns,scan_ns=ns,
                                 request_ns=ns,occupied=guard,source="protection" if guard else "software",
                                 request=request,applied=output)))
            applied.append((t,*output))
            commands.append((t,*request))
            scans.append((t,guard))
        return trace,applied,commands,scans

    def check(self, s):
        return verify_protection(*s,.05,.35,0,ID)

    def test_verified_override_has_duration_and_frequency(self):
        p=self.check(self.samples())
        self.assertEqual(p["status"],"PASS")
        self.assertEqual(p["intervention_count"],1)
        self.assertAlmostEqual(p["intervention_s"],.15)
        self.assertEqual(p["stops"][0]["initiator"],"PROTECTION")

    def test_source_ambiguity_both_orders(self):
        for a,b in [(1.,1.),(1.,1.04),(1.02,1.)]:
            self.assertEqual(first_trigger(a,b,.05),"INDETERMINATE")
        self.assertEqual(first_trigger(1.,1.2,.05),"SOFTWARE")
        self.assertEqual(first_trigger(1.2,1.,.05),"PROTECTION")
        s=self.samples()
        s[2][3]=(.15,0.,0.,0.)
        s[0][3][1]["request"]=[0.,0.,0.]
        self.assertEqual(self.check(s)["status"],"HOLD")

    def test_released_guard_cannot_get_credit_for_a_later_software_stop(self):
        trace, applied, commands, scans = self.samples()
        for i, (t, decision) in enumerate(trace):
            occupied = i == 2
            request = [0.3, 0., 0.] if i == 3 else [0., 0., 0.]
            decision.update(occupied=occupied, request=request, applied=request,
                            source="protection" if occupied else "software")
            applied[i] = (t, *request)
            commands[i] = (t, *request)
            scans[i] = (t, occupied)
        result = self.check((trace, applied, commands, scans))
        self.assertEqual([edge["initiator"] for edge in result["stops"]], ["SOFTWARE"])

    def test_bracketing_decisions_alone_cannot_cover_mission(self):
        with self.assertRaisesRegex(ValueError, "no decision inside"):
            verify_protection(*self.samples(), .11, .12, 0, ID)

    def test_gaps_mismatch_and_missing_evidence(self):
        for mutation in ("seq","identity","watchdog","applied","request","scan","missing","timestamp"):
            with self.subTest(mutation=mutation):
                s=self.samples()
                if mutation=="seq": s[0][3][1]["seq"]+=1
                if mutation=="identity": s[0][3][1]["identity"]=["other"]
                if mutation=="watchdog": s[0][3][1]["source"]="watchdog"
                if mutation=="applied": s[1][3]=(.15,.5,0.,0.)
                if mutation=="request": s[0][3][1]["request"]=[.75,0.,0.]
                if mutation=="scan": s[3][3]=(.15,False)
                if mutation=="missing": s[0].clear()
                if mutation=="timestamp": s[1][3]=(.16,0.,0.,0.)
                with self.assertRaises(ValueError): self.check(s)


def run_fixture(group, verdict="PASS", config="c", change=-.1):
    scores={k:{"paired_delta_median":change} for k in POLICY["objectives"]}
    return dict(basis_sha256="b"*64,verdict=verdict,release_policy_sha256="p",evaluation_scope=group,
                repeats=2, runtime=dict(image_id="sim",git_revision="rev",source_sha256={"suite":"f"}),
                evaluation_source_sha256={"module":"d"},
                inputs_sha256={"candidate.yaml":config,"baseline.yaml":"base","suite.json":"suite-"+group},
                config_diff=[{"path":TUNE.split("."),"candidate":8,"change":"modified"}],
                scenarios=[dict(id=n,expected="SUCCEEDED",metrics=scores) for n in POLICY[group]])


class OptimizationTest(unittest.TestCase):
    def test_fail_and_hold_cannot_outrank_safe_candidate(self):
        selection=rank([run_fixture("training","HOLD","fastest",-10),
                        run_fixture("training","FAIL","fast",-5),run_fixture("training")],POLICY)
        self.assertEqual(selection["selected"],"c")
        self.assertEqual(len(selection["disqualified"]),2)
        self.assertEqual(validate_held_out(selection,run_fixture("held_out"),POLICY)["result"],"VALIDATED")
        self.assertEqual(validate_held_out(selection,run_fixture("held_out","FAIL"),POLICY)["result"],"FAIL")
        with self.assertRaises(ValueError): validate_held_out(selection,run_fixture("held_out",config="fast"),POLICY)

    def test_isolation_and_no_improvement(self):
        with self.assertRaises(ValueError): rank([run_fixture("held_out")],POLICY)
        mixed=run_fixture("training")
        mixed["scenarios"].append(run_fixture("held_out")["scenarios"][0])
        with self.assertRaises(ValueError): rank([mixed],POLICY)
        self.assertIsNone(rank([run_fixture("training",change=.01)],POLICY)["selected"])
        self.assertIsNone(rank([run_fixture("training","HOLD")],POLICY)["selected"])

    def test_bounds_and_unknown_impact(self):
        for k,v in ((TUNE,2),(TUNE,float("nan")),("collision_monitor.stop",0)):
            with self.assertRaises(ValueError): admissible(k,v,POLICY)
        p=impact([{"path":["unknown"]}],POLICY)
        self.assertTrue(p["needs_engineering_review"])
        self.assertEqual(set(p["selected_scenarios"]),set(POLICY["scenarios"]))
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/"proposed.yaml"
            propose(LAB/"baseline.yaml",{TUNE:7.},POLICY,target)
            self.assertTrue(target.is_file())


class SignedReviewTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.key=self.root/"test-key"
        subprocess.run(["ssh-keygen","-q","-t","ed25519","-N","","-f",str(self.key)],check=True)
        self.trust=self.root/"allowed_signers"
        self.trust.write_text("fixture-reviewer "+self.key.with_suffix(".pub").read_text())
        self.ledger=self.root/"ledger"
        self.config="a"*64
        self.r=dict(basis_sha256="b"*64,verdict="PASS",evaluation_scope="release",
                    inputs_sha256={"baseline.yaml":"0"*64,"candidate.yaml":self.config},
                    impact=dict(physical_retests={"HW-NAV-01":POLICY["physical"]["HW-NAV-01"]}))
        (self.root/"result.json").write_text(json.dumps(self.r))

    def args(self,cmd,**kwargs):
        return SimpleNamespace(command=cmd,review=self.root,ledger=self.ledger,trust=self.trust,signing_key=self.key,
                               reviewer="fixture-reviewer",comment="Unit test only",**kwargs)

    def write_capture(self, origin, config=None, sample_time=2):
        # Explicitly synthetic unit-test input. No file is published as physical evidence.
        path=self.root/"unit-fixture.mcap"
        samples = {}
        with (LAB.parent / "gazebo/baseline.mcap").open("rb") as stream:
            for schema, _, _, msg in make_reader(stream,decoder_factories=[DecoderFactory()]).iter_decoded_messages():
                if schema.name in {"nav_msgs/msg/Odometry", "geometry_msgs/msg/Twist"}:
                    samples[schema.name] = (schema.data.decode(), msg)
                if len(samples) == 2: break
        with Writer(str(path)) as w:
            schema=w.register_msgdef("std_msgs/msg/String","string data\n")
            for event,t in (("start",1),("end",3)):
                d=dict(event=event,test="HW-NAV-01",config_sha256=config or self.config,origin=origin,
                       robot_id="unit-test-fixture",procedure_revision="unit-test")
                w.write_message("/verification/physical_run",schema,dict(data=json.dumps(d)),log_time=t)
                if event=="start":
                    for topic in POLICY["physical"]["HW-NAV-01"]["telemetry"]:
                        name = POLICY["physical"]["HW-NAV-01"]["telemetry_types"][topic][0]
                        definition, msg = samples[name]
                        w.write_message(topic,w.register_msgdef(name,definition),msg,log_time=sample_time)
        return path

    def test_fixture_cannot_complete_physical_review_or_authorize(self):
        r=record_statement(self.args("physical-record",mcap=self.write_capture("fixture"),origin="fixture",
                                     outcome="PASS",test="HW-NAV-01"),self.r)
        self.assertEqual(r["physical"]["HW-NAV-01"]["status"],"PENDING")
        with self.assertRaises(ValueError): record_statement(self.args("release-approval",decision="APPROVE"),self.r)
        reject=record_statement(self.args("release-approval",decision="REJECT"),self.r)
        self.assertEqual(reject["approval"],"REJECTED")
        other=copy.deepcopy(self.r)
        other["basis_sha256"]="e"*64
        self.assertEqual(release_state(other,self.ledger,self.trust)["approval"],"STALE")

    def test_physical_telemetry_outside_the_window_does_not_clear_a_retest(self):
        capture = self.write_capture("fixture", sample_time=4)
        with self.assertRaisesRegex(ValueError, "Missing physical telemetry inside the test window"):
            record_statement(self.args("physical-record", mcap=capture, origin="fixture",
                                       outcome="PASS", test="HW-NAV-01"), self.r)
        self.assertFalse((self.ledger / "records").exists())

    def test_config_mismatch_and_signature_tamper(self):
        with self.assertRaises(ValueError):
            record_statement(self.args("physical-record",mcap=self.write_capture("fixture","c"*64),origin="fixture",
                                       outcome="PASS",test="HW-NAV-01"),self.r)
        record_statement(self.args("release-approval",decision="REJECT"),self.r)
        f=next(self.ledger.glob("records/*/record.sig"))
        f.write_text("tampered")
        with self.assertRaises(ValueError): release_state(self.r,self.ledger,self.trust)
