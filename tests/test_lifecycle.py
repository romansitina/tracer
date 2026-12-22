"""Exercise workspace commands in separate processes with no inherited trace."""

import json
import os
import re
import selectors
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


CLI = Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts" / "tracer"


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("TRACER_")}
        # Never let a lifecycle test publish a trace on the host's tailnet.
        tailscale = self.root / "tailscale"
        tailscale.write_text("""#!/bin/sh
echo "$*" >> "$0.calls"
[ "$*" = "status --json" ] || exit 1
echo '{"BackendState":"Stopped"}'
""", encoding="utf-8")
        tailscale.chmod(0o700)
        self.env["PATH"] = str(self.root) + os.pathsep + self.env.get("PATH", os.defpath)

    def run_cli(self, *args, cwd=None):
        return subprocess.run(
            [CLI, *args], cwd=cwd or self.root, env=self.env, text=True,
            capture_output=True, timeout=15,
        )

    def cli(self, *args, cwd=None, reject=False):
        result = self.run_cli(*args, cwd=cwd)
        self.assertEqual(result.returncode == 0, not reject, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def assert_report(self, trace, output):
        report = trace / "report.html"
        self.assertEqual(output, str(report))
        data = re.search(r'<script[^>]+id="trace-data"[^>]*>(.*?)</script>',
                         report.read_text("utf-8"), re.S)
        self.assertIsNotNone(data)
        events = (trace / "events.jsonl").read_text("utf-8").splitlines()
        self.assertEqual(json.loads(data[1])["events"], list(map(json.loads, events)))

    def test_no_trace(self):
        for command in ("show", "stop"):
            with self.subTest(command=command):
                self.cli(command, reject=True)
        self.assertFalse(list(self.root.rglob("events.jsonl")))

    def test_english_defaults_and_diagnostics(self):
        self.assertIn("start or resume a trace", " ".join(self.cli("--help").split()))
        self.assertIn("No trace in this directory", self.run_cli("stop").stderr)
        self.cli("start")
        self.assertEqual(json.loads(self.cli("show", "R1"))["title"], "Research")
        self.assertIn("Unknown node ID R1.Q1", self.run_cli("show", "R1.Q1").stderr)

    def test_start_reuses_trace_and_offline_show_refreshes_report(self):
        trace = Path(self.cli("start", "Revenue trends"))
        self.assertEqual(trace.parent, self.root / ".tracer")
        log = trace / "events.jsonl"
        original = log.read_bytes()
        self.assertEqual(self.cli("start"), str(trace))
        self.assertEqual(log.read_bytes(), original)
        self.assert_report(trace, self.cli("show", "--offline"))
        self.assertEqual(log.read_bytes(), original)

        node = self.cli("add", "question", "--parent", "R1", "--title", "When did revenue fall?")
        self.assertEqual(node, "R1.Q1")
        updated = log.read_bytes()
        graph = json.loads(self.cli("show", "--json"))
        self.assertFalse(graph["finished"])
        self.assertEqual(graph["nodes"]["R1"]["title"], "Revenue trends")
        self.assertEqual(graph["nodes"][node]["title"], "When did revenue fall?")
        self.assert_report(trace, self.cli("show", "--offline"))
        self.assertEqual(log.read_bytes(), updated)

    def test_only_default_show_needs_tailscale(self):
        trace = Path(self.cli("start"))
        node = self.cli("add", "finding", "--parent", "R1", "--title", "Result")
        log = trace / "events.jsonl"
        before = log.read_bytes()
        calls = self.root / "tailscale.calls"
        self.assertFalse(calls.exists())

        result = self.run_cli("show")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Tailscale", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(log.read_bytes(), before)
        self.assertIn("status --json", calls.read_text("utf-8").splitlines())
        calls.unlink()

        self.assert_report(trace, self.cli("show", "--offline"))
        self.assert_report(trace, self.cli("render"))
        self.assertIn(node, json.loads(self.cli("show", "--json"))["nodes"])
        self.assertEqual(json.loads(self.cli("show", node))["title"], "Result")
        self.assertEqual(list(json.loads(self.cli("show", "--at", "1"))["nodes"]), ["R1"])
        self.assertEqual(log.read_bytes(), before)
        self.assert_report(trace, self.cli("stop"))
        self.assertFalse(calls.exists())

    def test_stop_seals_trace_and_next_start_preserves_it(self):
        trace = Path(self.cli("start"))
        self.assert_report(trace, self.cli("stop", "--detail", "Done"))
        log = trace / "events.jsonl"
        sealed = log.read_bytes()
        graph = json.loads(self.cli("show", "--json"))
        self.assertTrue(graph["finished"])
        self.assertEqual(graph["nodes"]["R1"]["detail"], "Done")
        self.assert_report(trace, self.cli("stop"))
        self.assert_report(trace, self.cli("show", "--offline"))
        self.cli("add", "finding", "--parent", "R1", "--title", "Too late", reject=True)
        self.assertEqual(log.read_bytes(), sealed)

        new_trace = Path(self.cli("start", "Next study"))
        self.assertNotEqual(new_trace, trace)
        current = json.loads(self.cli("show", "--json"))
        self.assertNotEqual(current["trace_id"], graph["trace_id"])
        self.assertFalse(current["finished"])
        self.assertEqual(current["nodes"]["R1"]["title"], "Next study")
        self.assertEqual(log.read_bytes(), sealed)

    def test_concurrent_start_and_stop(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            starts = list(pool.map(self.cli, ["start"] * 6))
            self.assertEqual(len(set(starts)), 1)
            trace = Path(starts[0])
            log = trace / "events.jsonl"
            self.assertEqual(list(self.root.rglob("events.jsonl")), [log])
            stops = list(pool.map(self.cli, ["stop"] * 6))
        self.assertEqual(stops, [str(trace / "report.html")] * 6)
        actions = [json.loads(line)["action"] for line in log.read_bytes().splitlines()]
        self.assertEqual(actions, ["create", "finish"])
        self.assert_report(trace, stops[0])

    def test_live_show_follows_one_trace_through_stop(self):
        trace = Path(self.cli("start"))
        http = build_opener(ProxyHandler({}))
        with subprocess.Popen([CLI, "show", "--live"], cwd=self.root, env=self.env,
                              text=True, stdout=subprocess.PIPE) as proc:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=5))
                    url = proc.stdout.readline().strip()
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                with http.open(url, timeout=5) as response:
                    self.assertIn(b'"live": true', response.read())
                self.cli("add", "finding", "--parent", "R1", "--title", "New result")
                with http.open(url + "events", timeout=5) as response:
                    self.assertEqual(json.load(response)[-1]["node"]["title"], "New result")
                self.cli("stop")
                self.assert_report(trace, self.cli("show", "--live"))
                self.cli("start", "Second")
                with http.open(url + "events", timeout=5) as response:
                    events = json.load(response)
                self.assertEqual([event["action"] for event in events], ["create", "create", "finish"])
                self.assertEqual(proc.wait(timeout=10), 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()

    def test_workspace_isolation_and_explicit_trace(self):
        other = self.root / "another directory"
        other.mkdir()
        first = Path(self.cli("start", "First"))
        self.cli("show", cwd=other, reject=True)
        self.cli("stop", cwd=other, reject=True)
        second = Path(self.cli("start", "Second", cwd=other))
        self.assertEqual(second.parent, other / ".tracer")
        before = (first / "events.jsonl").read_bytes()
        self.cli("--trace", second, "add", "finding", "--parent", "R1", "--title", "Evidence")
        self.assert_report(second, self.cli("--trace", second, "show", "--offline"))
        graph = json.loads(self.cli("show", "--json", cwd=other))
        self.assertEqual(graph["nodes"]["R1.F1"]["title"], "Evidence")
        self.assert_report(first, self.cli("show", "--offline"))
        self.assertEqual((first / "events.jsonl").read_bytes(), before)
        self.assert_report(second, self.cli("stop", cwd=other))
        self.assertFalse(json.loads(self.cli("show", "--json"))["finished"])

    def test_subagent_cannot_start_or_stop(self):
        self.cli("--agent", "A2", "start", reject=True)
        trace = Path(self.cli("start"))
        agent = json.loads(self.cli("delegate", "--scope", "R1"))["agent_id"]
        log = trace / "events.jsonl"
        before = log.read_bytes()
        self.cli("--agent", agent, "start", reject=True)
        self.cli("--agent", agent, "stop", reject=True)
        self.assertEqual(log.read_bytes(), before)
        self.assertEqual(self.cli("start"), str(trace))


if __name__ == "__main__":
    unittest.main()
