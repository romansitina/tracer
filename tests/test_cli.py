"""Black-box checks for the installed skill's executable, using throwaway traces."""

import json
import os
import re
import selectors
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener


CLI = Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts" / "tracer"


class TracerTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.trace = self.root / "research"
        self.log = self.trace / "events.jsonl"
        self.assertEqual(self.cli("init", "Research", "--dir", self.trace), str(self.trace))

    def cli(self, *args, agent="A1", reject=False):
        env = {k: v for k, v in os.environ.items() if not k.startswith("TRACER_")}
        if args[0] != "init":
            env.update(TRACER_DIR=str(self.trace), TRACER_AGENT=agent)
        result = subprocess.run(
            [CLI, *args], cwd=self.root, env=env, text=True,
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode == 0, not reject, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def add(self, kind, parent, title, *flags, **kwargs):
        return self.cli("add", kind, "--parent", parent, "--title", title, *flags, **kwargs)

    def events(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_local_ids_cross_links_and_replay(self):
        q = self.add("question", "R1", "What changed?")
        h1 = self.add("hypothesis", q, "Price change")
        h2 = self.add("hypothesis", q, "Change in traffic")
        v = self.add("verification", h1, "Compare price lists", "--rel", "tests", h1)
        self.assertEqual(v, "R1.Q1.H1.V1")
        other = self.add("verification", h2, "Compare traffic")
        self.assertEqual(other, "R1.Q1.H2.V1")
        before = self.log.read_bytes()
        self.cli("update", v, "--title", "Price lists match", "--status", "completed",
                 "--outcome", "refuted", "--evidence", "prices.csv", "Unchanged at €25")
        self.cli("link", v, "contradicts", h1)
        s = self.add("synthesis", q, "Summary", "--rel", "synthesizes", v,
                     "--rel", "synthesizes", other)
        self.assertEqual(s, "R1.Q1.S1")
        self.assertTrue(self.log.read_bytes().startswith(before))
        old = json.loads(self.cli("show", v, "--at", str(len(before.splitlines()))))
        self.assertEqual(old["title"], "Compare price lists")
        self.assertEqual(old["relations"], [{"type": "tests", "target": h1}])
        self.assertEqual(old["incoming"], [])
        now = json.loads(self.cli("show", v))
        self.assertEqual(now["id"], v)
        self.assertEqual((now["status"], now["outcome"]), ("completed", "refuted"))
        self.assertEqual(now["evidence"], [{"source": "prices.csv", "note": "Unchanged at €25"}])
        self.assertIn({"type": "contradicts", "target": h1}, now["relations"])
        self.assertIn({"type": "synthesizes", "source": s}, now["incoming"])
        self.cli("validate")

    def test_optional_short_title(self):
        old = self.add("hypothesis", "R1", "Price change")
        self.assertNotIn("short_title", json.loads(self.cli("show", old)))
        title = "More shoppers abandon orders with the new checkout"
        h = self.add("hypothesis", "R1", title, "--short-title", "New checkout")
        self.cli("update", h, "--status", "completed")
        self.assertEqual(json.loads(self.cli("show", h))["short_title"], "New checkout")
        self.cli("update", h, "--short-title", "Checkout change")
        self.cli("update", h, "--short-title", "  ", reject=True)
        node = json.loads(self.cli("show", h))
        self.assertEqual(node["title"], title)
        self.assertEqual(node["short_title"], "Checkout change")
        self.cli("validate")

    def test_short_titles_on_archived_trace(self):
        h = self.add("hypothesis", "R1", "A shift in traffic sources reduced overall conversion")
        self.cli("finish")
        before = self.log.read_bytes()
        label = "Traffic mix </script>"
        (self.trace / "short-titles.json").write_text(json.dumps({h: label, "R1.H99": "unused"}))
        self.cli("render")
        html = (self.trace / "report.html").read_text()
        self.assertNotIn(label, html)
        data = re.search(r'<script[^>]+id="trace-data"[^>]*>(.*?)</script>', html, re.S)
        self.assertEqual(json.loads(data[1])["shortTitles"], {h: label})
        self.assertEqual(self.log.read_bytes(), before)

    def test_concurrent_id_allocation(self):
        def write(i):
            return self.add("finding", "R1", f"Finding {i}")

        with ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(write, range(12)))
        self.assertCountEqual(ids, [f"R1.F{i}" for i in range(1, 13)])
        self.assertEqual([e["seq"] for e in self.events()], list(range(1, 14)))
        self.cli("validate")

    def test_nested_delegation(self):
        q = self.add("question", "R1", "Subquestion")
        f = self.add("finding", "R1", "Finding from another branch")
        handoff = json.loads(self.cli("delegate", "--scope", q, "--context", f))
        self.assertEqual(handoff["trace_id"], self.events()[0]["trace_id"])
        self.assertEqual(handoff["scope"], q)
        self.assertIn(f, handoff["context"])
        agent = handoff["agent_id"]
        h = self.add("hypothesis", q, "Possible cause", "--rel", "derives_from", f, agent=agent)
        nested = json.loads(self.cli("delegate", "--scope", h, agent=agent))["agent_id"]
        v = self.add("verification", h, "Check", agent=nested)
        self.assertEqual(json.loads(self.cli("show", h))["author"], agent)
        self.assertEqual(json.loads(self.cli("show", v))["author"], nested)
        before = self.log.read_bytes()
        self.cli("update", f, "--detail", "Outside the branch", agent=agent, reject=True)
        self.add("finding", q, "Outside the branch", agent=nested, reject=True)
        self.cli("delegate", "--scope", "R1", agent=agent, reject=True)
        self.cli("finish", agent=nested, reject=True)
        self.assertEqual(self.log.read_bytes(), before)
        self.cli("validate")

    def test_integrity(self):
        h = self.add("hypothesis", "R1", "Assumption")
        v = self.add("verification", h, "Check", "--rel", "tests", h)
        before = self.log.read_bytes()
        self.add("unknown", h, "Unknown type", reject=True)
        self.add("finding", "R1.Q9", "Missing parent", reject=True)
        self.cli("link", v, "unknown", h, reject=True)
        self.cli("link", v, "supports", "R1.H9", reject=True)
        self.cli("update", v, "--parent", "R1", reject=True)
        self.assertEqual(self.log.read_bytes(), before)
        events = self.events()
        events[-1]["node"]["relations"][0]["target"] = "R1.H9"
        self.log.write_text("".join(json.dumps(e) + "\n" for e in events))
        self.cli("validate", reject=True)

    def test_report_escapes_embedded_data(self):
        payload = "</script><script>alert('tracer-test')</script>"
        self.add("finding", "R1", payload)
        for action in ("render", "finish"):
            self.cli(action)
            html = (self.trace / "report.html").read_text()
            self.assertIn("tracer-test", html)
            self.assertNotIn(payload, html)
            self.assertIn(self.events()[0]["trace_id"], html)
            data = re.search(r'<script[^>]+id="trace-data"[^>]*>(.*?)</script>', html, re.S)
            self.assertEqual(json.loads(data[1]), {"events": self.events(), "live": False})
        self.assertEqual(self.events()[-1]["action"], "finish")
        before = self.log.read_bytes()
        self.add("finding", "R1", "After closing", reject=True)
        self.cli("render")
        self.assertEqual(self.log.read_bytes(), before)
        self.cli("validate")

    def test_watch_tracks_only_the_selected_log(self):
        http = build_opener(ProxyHandler({}))
        env = {k: v for k, v in os.environ.items() if not k.startswith("TRACER_")}
        with subprocess.Popen([CLI, "--trace", self.trace, "watch"], env=env,
                              text=True, stdout=subprocess.PIPE) as proc:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=5))
                    url = proc.stdout.readline().strip()
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                with http.open(url, timeout=5) as response:
                    self.assertIn(b'"live": true', response.read())
                for title in ("First", "Second"):
                    self.add("finding", "R1", title)
                    with http.open(url + "events", timeout=5) as response:
                        self.assertEqual(json.load(response), self.events())
                with self.assertRaises(HTTPError) as error:
                    http.open(url + "events.jsonl", timeout=5)
                self.assertEqual(error.exception.code, 404)
                error.exception.close()
            finally:
                proc.terminate()


if __name__ == "__main__":
    unittest.main()
