"""Check methodology recording, delegation and replay in isolated workspaces."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts" / "tracer"
METHOD = "1. Compare monthly revenue.\n2. Check the impact of price changes."
START = ("start", "Revenue trends", "--methodology", METHOD)


class MethodologyTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("TRACER_")}

    def cli(self, *args, reject=False):
        result = subprocess.run(
            [CLI, *args], cwd=self.root, env=self.env, text=True,
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode == 0, not reject, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def graph(self):
        return json.loads(self.cli("show", "--json"))

    def test_start_records_methodology_and_stop_leaves_it_unrated(self):
        trace = Path(self.cli(*START))
        nodes = self.graph()["nodes"]
        self.assertEqual(list(nodes), ["R1", "R1.M1"])
        self.assertEqual(nodes["R1"]["title"], "Revenue trends")
        method = nodes["R1.M1"]
        self.assertEqual(method["parent"], "R1")
        self.assertEqual(method["type"], "methodology")
        self.assertEqual(method["title"], "Research plan")
        self.assertEqual(method["short_title"], "Methodology")
        self.assertEqual(method["author"], "A1")
        self.assertEqual(method["detail"], METHOD)
        self.assertEqual(method["relations"], [{"type": "plans", "target": "R1"}])
        self.assertIsNone(method["outcome"])
        report = Path(self.cli("show", "--offline"))
        self.assertEqual(report, trace / "report.html")
        self.assertIn(json.dumps(METHOD, ensure_ascii=False), report.read_text("utf-8"))
        self.cli("stop", "--detail", "Done")
        graph = self.graph()
        self.assertTrue(graph["finished"])
        self.assertEqual(graph["nodes"]["R1.M1"], method)
        self.cli("validate")

    def test_start_completes_an_empty_trace_only_once(self):
        trace = Path(self.cli("start"))
        log = trace / "events.jsonl"
        initial = log.read_bytes()
        self.cli("start", "Revenue trends", "--methodology", "   ", reject=True)
        self.assertEqual(log.read_bytes(), initial)
        self.assertEqual(self.cli(*START), str(trace))
        nodes = self.graph()["nodes"]
        self.assertEqual(nodes["R1"]["title"], "Revenue trends")
        self.assertEqual(nodes["R1.M1"]["detail"], METHOD)
        recorded = log.read_bytes()
        self.assertTrue(recorded.startswith(initial))
        self.assertEqual(self.cli(*START), str(trace))
        self.assertEqual(self.cli("start"), str(trace))
        self.assertEqual(log.read_bytes(), recorded)

    def test_methodology_cannot_be_replaced_or_duplicated(self):
        log = Path(self.cli(*START)) / "events.jsonl"
        before = log.read_bytes()
        self.cli("start", "Revenue trends", "--methodology", "New plan", reject=True)
        self.cli("update", "R1.M1", "--detail", "New plan", reject=True)
        self.cli("add", "methodology", "--parent", "R1", "--title", "Another plan",
                 "--detail", METHOD, reject=True)
        self.cli("add", "question", "--parent", "R1.M1", "--title", "Why?", reject=True)
        self.cli("delegate", "--scope", "R1.M1", reject=True)
        self.assertEqual(log.read_bytes(), before)
        self.cli("validate")

    def test_no_retroactive_methodology_after_work_or_delegation(self):
        for action in (("add", "question", "--parent", "R1", "--title", "Why?"),
                       ("delegate", "--scope", "R1")):
            with self.subTest(command=action[0]):
                log = Path(self.cli("start")) / "events.jsonl"
                self.cli(*action)
                before = log.read_bytes()
                self.cli(*START, reject=True)
                self.assertEqual(log.read_bytes(), before)
                self.assertNotIn("R1.M1", self.graph()["nodes"])
                self.cli("stop")

    def test_delegation_includes_methodology_alongside_explicit_context(self):
        self.cli(*START)
        question = self.cli("add", "question", "--parent", "R1", "--title", "Why?")
        handoff = json.loads(self.cli("delegate", "--scope", question, "--context", "R1"))
        self.assertCountEqual(handoff["context"], ["R1", "R1.M1"])
        agent = self.graph()["agents"][handoff["agent_id"]]
        self.assertEqual(agent["context"], handoff["context"])
        nested = json.loads(self.cli("--agent", agent["id"], "delegate", "--scope", question))
        self.assertIn("R1.M1", nested["context"])
        self.cli("validate")

    def test_validate_rejects_methodology_edits_in_log(self):
        log = Path(self.cli(*START)) / "events.jsonl"
        event = json.loads(log.read_bytes().splitlines()[-1])
        event["seq"] += 1
        event["action"] = "update"
        event["node"]["detail"] = "Retroactive change"
        with log.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
        self.cli("validate", reject=True)


if __name__ == "__main__":
    unittest.main()
