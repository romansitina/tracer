"""Exercise task, purpose and result through the CLI in isolated workspaces."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts" / "tracer"
sys.path.insert(0, str(CLI.parent))
from graph import CODES


TASK = "Find out why revenue fell."
PURPOSE = "Decide whether to change prices."
PLAN = "Compare price lists and order counts."
RATIONALE = "Separate the effects of price and sales volume."
METHOD = ("--methodology", PLAN, "--methodology-purpose", RATIONALE)
START = ("start", "Revenue trends", "--task", TASK, "--purpose", PURPOSE, *METHOD)
STEP_TASK = "Compare price lists."
STEP_PURPOSE = "Check the impact of discounts."
STEP = ("--task", STEP_TASK, "--purpose", STEP_PURPOSE)
RESULT = "Prices stayed the same."
SUMMARY = "Order volume fell."


class StructuredNodesTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("TRACER_")}

    def cli(self, *args, reject=False):
        result = subprocess.run([CLI, *args], cwd=self.root, env=self.env, text=True,
                                capture_output=True, timeout=15)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode == 0, not reject, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def nodes(self, *args):
        return json.loads(self.cli("show", "--json", *args))["nodes"]

    def test_two_stage_start_is_repeatable_and_preserves_history(self):
        trace = self.cli("start")
        log = Path(trace) / "events.jsonl"
        initial = log.read_bytes()
        self.cli(*START[:-1], "  ", reject=True)
        self.assertEqual(log.read_bytes(), initial)
        self.assertEqual(self.cli(*START), trace)
        recorded = log.read_bytes()
        self.assertTrue(recorded.startswith(initial))
        self.assertEqual(self.cli(*START), trace)
        self.assertEqual(self.cli("start"), trace)
        self.cli(*START[:-1], "Different reason", reject=True)
        self.cli("update", "R1.M1", "--result", RESULT, reject=True)
        self.cli("update", "R1.M1", "--purpose", "Different reason", reject=True)
        self.assertEqual(log.read_bytes(), recorded)
        first = self.nodes("--at", "1")
        self.assertEqual(list(first), ["R1"])
        self.assertNotIn("task", first["R1"])
        root = self.nodes()["R1"]
        self.assertEqual((root["title"], root["task"], root["purpose"]), (START[1], TASK, PURPOSE))

    def test_all_node_types_replay_before_and_after_completion(self):
        log = Path(self.cli(*START)) / "events.jsonl"
        method = self.nodes()["R1.M1"]
        self.assertEqual((method["task"], method["detail"], method["purpose"]),
                         (PLAN, PLAN, RATIONALE))
        self.assertNotIn("result", method)
        steps = {kind: f"R1.{code}1" for kind, code in CODES.items()
                 if kind not in ("research", "methodology")}
        for kind, key in steps.items():
            self.assertEqual(self.cli("add", kind, "--parent", "R1", "--title", kind, *STEP), key)
        before = log.read_bytes()
        for key in steps.values():
            self.cli("update", key, "--result", RESULT, "--status", "completed")
        self.cli("stop", "--result", SUMMARY)
        self.assertTrue(log.read_bytes().startswith(before))
        active = self.nodes("--at", str(len(before.splitlines())))
        done = self.nodes()
        self.assertEqual(done["R1.M1"], method)
        for key in ["R1", *steps.values()]:
            with self.subTest(node=key):
                expected = (TASK, PURPOSE) if key == "R1" else (STEP_TASK, STEP_PURPOSE)
                for node in (active[key], done[key]):
                    self.assertEqual((node["task"], node["purpose"]), expected)
                self.assertEqual(active[key]["status"], "active")
                self.assertNotIn("result", active[key])
                self.assertEqual(done[key]["status"], "completed")
                self.assertEqual(done[key]["result"], SUMMARY if key == "R1" else RESULT)
        self.cli("validate")

    def test_incomplete_or_blank_assignments_leave_no_events(self):
        self.cli(*START[:-2], reject=True)
        self.assertFalse(list(self.root.rglob("events.jsonl")))
        invalid = (("--task", TASK), ("--purpose", PURPOSE),
                   ("--task", " ", "--purpose", PURPOSE), ("--task", TASK, "--purpose", "\t"))
        for fields in invalid:
            with self.subTest(fields=fields):
                self.cli("start", "Prices", *fields, *METHOD, reject=True)
                self.assertFalse(list(self.root.rglob("events.jsonl")))
        log = Path(self.cli(*START)) / "events.jsonl"
        before = log.read_bytes()
        for fields in ((), *invalid):
            with self.subTest(fields=fields):
                self.cli("add", "question", "--parent", "R1", "--title", "Prices?", *fields, reject=True)
                self.assertEqual(log.read_bytes(), before)

    def test_updates_keep_assignment_and_require_a_result_at_completion(self):
        log = Path(self.cli(*START)) / "events.jsonl"
        add = ("add", "verification", "--parent", "R1", "--title", "Price lists", *STEP)
        self.cli(*add, "--result", RESULT, reject=True)
        key = self.cli(*add)
        before = log.read_bytes()
        self.cli("update", "R1", "--result", SUMMARY, reject=True)
        for change in (("--task", "New task"), ("--purpose", "Different reason"),
                       ("--status", "completed"), ("--status", "completed", "--result", "  "),
                       ("--status", "active", "--result", RESULT)):
            with self.subTest(change=change):
                self.cli("update", key, *change, reject=True)
                self.assertEqual(log.read_bytes(), before)
        self.cli("update", key, "--result", RESULT, "--status", "completed")
        self.cli("validate")

    def test_agent_can_record_finding_and_limitation_in_one_event_each(self):
        log = Path(self.cli(*START)) / "events.jsonl"
        agent = json.loads(self.cli("delegate", "--scope", "R1"))["agent_id"]
        before = len(log.read_bytes().splitlines())
        for kind, key, result, flags in (
            ("finding", "R1.F1", RESULT, ()),
            ("limitation", "R1.L1", "The January price list is missing.", ("--status", "completed")),
        ):
            node_id = self.cli("--agent", agent, "add", kind, "--parent", "R1", "--title", kind,
                               *STEP, "--result", result, *flags)
            self.assertEqual(node_id, key)
            node = json.loads(self.cli("show", key))
            self.assertEqual((node["author"], node["status"]), (agent, "completed"))
            self.assertEqual((node["task"], node["purpose"], node["result"]),
                             (STEP_TASK, STEP_PURPOSE, result))
        self.assertEqual(len(log.read_bytes().splitlines()), before + 2)
        self.cli("validate")

    def test_validate_rejects_rewritten_assignments_and_missing_results(self):
        log = Path(self.cli(*START)) / "events.jsonl"
        key = self.cli("add", "hypothesis", "--parent", "R1", "--title", "Discounts", *STEP)
        self.cli("update", key, "--result", RESULT, "--status", "completed")
        *prefix, last = log.read_bytes().splitlines(keepends=True)
        for field in ("task", "purpose", "result"):
            with self.subTest(field=field):
                event = json.loads(last)
                if field == "result":
                    del event["node"][field]
                else:
                    event["node"][field] = "Retroactive change"
                log.write_bytes(b"".join(prefix) + json.dumps(event).encode() + b"\n")
                self.cli("validate", reject=True)

    def test_legacy_detail_only_trace_still_replays(self):
        self.cli("start", "Prices", "--methodology", PLAN)
        key = self.cli("add", "verification", "--parent", "R1", "--title", "Price lists")
        self.cli("update", key, "--detail", RESULT, "--status", "completed")
        self.cli("stop", "--detail", "Done")
        nodes = self.nodes()
        self.assertEqual(nodes["R1"]["detail"], "Done")
        self.assertEqual(nodes[key]["detail"], RESULT)
        self.assertNotIn("task", nodes[key])
        self.cli("validate")

    def test_existing_legacy_work_can_finish_without_fabricated_intent(self):
        self.cli("start", "Earlier task")
        key = self.cli("add", "verification", "--parent", "R1", "--title", "Price lists")
        self.cli("update", key, "--result", RESULT)
        self.cli("stop", "--result", RESULT)
        for node in self.nodes().values():
            self.assertEqual(node["result"], RESULT)
            self.assertNotIn("purpose", node)
        self.cli("validate")


if __name__ == "__main__":
    unittest.main()
