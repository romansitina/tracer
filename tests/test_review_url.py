"""Exercise review links with a temporary trace and a loopback-only server."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts"))
import reviews
import tailnet
from graph import initial_node, locked_graph
from report import preview_server


IP = "127.0.0.1"
HOST = "preview.example.ts.net"


class ReviewURLTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        directory = Path(work.name)
        root = dict(initial_node("R1", None, "research", "A1"), title="Test")
        with locked_graph(directory, create=True) as (graph, handle):
            graph.append(handle, "A1", "create", node=root)
            graph.append(handle, "A1", "finish", node=dict(root, status="completed"))
        self.trace_id = graph.trace_id
        evidence = dict(nodes=["R1"], rating="weak", reason="Data is missing.",
                        recommendation="Add the missing data.")
        draft = dict(**reviews.snapshot(graph.events), reviewer="Reviewer", summary="Verify the data.",
                     criteria=[dict(evidence, criterion=c) for c in reviews.CRITERIA],
                     agents=[dict(evidence, agent="A1")], methodology=[],
                     annotations=[dict(evidence, kind="gap", title="Gap", criterion="depth", at=1)])
        self.key = "123456abcdef"
        self.review = reviews.build(draft, graph.events, self.key, "2025-01-01T00:00:00+00:00", version=1)
        self.path = directory / "reviews" / f"{self.key}.json"
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(self.review), encoding="utf-8")

        server = preview_server(directory, self.trace_id, IP, hostname=HOST)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port
        self.prefix = server.prefix
        self.endpoint = self.prefix + "reviews/" + self.path.name

    def get(self, target, status=200, host=HOST):
        conn = http.client.HTTPConnection(IP, self.port, timeout=3)
        try:
            conn.request("GET", target, headers={"Host": f"{host}:{self.port}"})
            with conn.getresponse() as response:
                self.assertEqual(response.status, status)
                return response.headers, response.read()
        finally:
            conn.close()

    def test_link_selects_one_version_and_rejects_stale_servers(self):
        route = f"{self.port}{self.prefix}"
        other = self.path.with_name("fedcba654321.json")
        other.write_text(json.dumps(dict(self.review, id=other.stem, summary="Another version.")))
        headers, body = self.get(self.endpoint)
        self.assertEqual(json.loads(body), self.review)
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertTrue(tailnet.ready(IP, HOST, route, self.trace_id, self.key))
        # A map alone can still embed the right ID when its JSON endpoint is missing.
        _, html = self.get(self.prefix)
        self.path.unlink()
        with patch("report.page", return_value=html):
            self.assertTrue(tailnet.ready(IP, HOST, route, self.trace_id))
            self.assertFalse(tailnet.ready(IP, HOST, route, self.trace_id, self.key))

    def test_only_exact_path_and_host(self):
        self.get(self.endpoint, 404, host=IP)
        self.get("/reviews/" + self.path.name, 404)
        self.get("/" + self.endpoint, 404)
        for suffix in ("reviews", "reviews/", "reviews/../events", "reviews/%2e%2e/events",
                       "reviews/123456ABCDEF.json", "reviews/123456abcdef0.json",
                       "reviews/123456abcdef.json?x", "reviews/123456abcdef.json/",
                       "reviews/000000000000.json", "events.jsonl", ".tracer-web"):
            with self.subTest(suffix=suffix):
                self.get(self.prefix + suffix, 404)

    def test_revalidates_saved_reviews_and_skips_symlinks(self):
        with patch("sys.stderr"):
            for content in ("{", json.dumps(dict(self.review, trace_id="foreign")),
                            json.dumps(dict(self.review, scores={}))):
                self.path.write_text(content)
                self.get(self.endpoint, 404)
        other = self.path.parent.parent / "other.json"
        other.write_text(json.dumps(self.review))
        self.path.unlink()
        self.path.symlink_to(other)
        self.get(self.endpoint, 404)
        self.path.unlink()
        other.rename(self.path)
        folder = self.path.parent
        relocated = folder.with_name("elsewhere")
        folder.rename(relocated)
        folder.symlink_to(relocated, target_is_directory=True)
        self.get(self.endpoint, 404)

    def test_refuses_linked_event_log(self):
        events = self.path.parent.parent / "events.jsonl"
        moved = events.with_name("copy.jsonl")
        events.rename(moved)
        events.symlink_to(moved)
        self.get(self.endpoint, 404)


if __name__ == "__main__":
    unittest.main()
