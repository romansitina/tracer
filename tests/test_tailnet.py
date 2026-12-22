"""Exercise Tailscale discovery and the share URL on loopback only."""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "tracer" / "scripts"))
import tailnet
from graph import initial_node, locked_graph
from report import preview_server


class TailnetTest(unittest.TestCase):
    @patch("tailnet.socket.gethostbyname")
    @patch("tailnet.subprocess.run")
    def test_selects_own_tailnet_address(self, run, resolve):
        ips = ["fd7a:115c:a1e0::1", "100.80.1.2"]
        node = dict(Online=True, DNSName="mini.example.ts.net.", TailscaleIPs=ips)
        run.return_value.stdout = json.dumps(dict(BackendState="Running", Self=node))
        resolve.return_value = ips[1]
        self.assertEqual(tailnet.identity(), (ips[1], "mini.example.ts.net"))
        resolve.return_value = "192.168.0.2"
        self.assertEqual(tailnet.identity(), (ips[1], ips[1]))
        node["TailscaleIPs"] = ["0.0.0.0", "192.168.0.2", "127.0.0.1"]
        run.return_value.stdout = json.dumps(dict(BackendState="Running", Self=node))
        with self.assertRaisesRegex(ValueError, "Tailscale"):
            tailnet.identity()

    @patch("tailnet.identity", return_value=("127.0.0.1", "127.0.0.1"))
    @patch("tailnet.subprocess.Popen", side_effect=AssertionError("unexpected new server"))
    def test_reuses_one_live_map_through_finish(self, *_):
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            root = dict(initial_node("R1", None, "research", "A1"), title="Test")
            with locked_graph(directory, create=True) as (graph, handle):
                graph.append(handle, "A1", "create", node=root)
                key = graph.trace_id
            ip = "127.0.0.1"
            http = build_opener(ProxyHandler({}))
            with preview_server(directory, key, ip) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    route = f"{server.server_port}{server.prefix}"
                    (directory / tailnet.STATE).write_text(route)
                    self.assertFalse(tailnet.ready(ip, ip, route, "some-other-trace"))
                    url = tailnet.share(directory, key)
                    self.assertEqual(url, server.url)
                    with http.open(url, timeout=3) as res:
                        self.assertIn(b'"live": true', res.read())
                    with locked_graph(directory, write=True) as (graph, handle):
                        graph.append(handle, "A1", "finish", node=dict(root, status="completed"))
                    self.assertEqual(tailnet.share(directory, key), url)
                    with http.open(url + "events", timeout=3) as res:
                        self.assertEqual(json.load(res), graph.events)
                    with http.open(url, timeout=3) as res:
                        self.assertIn(b'"live": false', res.read())
                    with self.assertRaises(HTTPError) as err:
                        http.open(url + tailnet.STATE, timeout=3)
                    self.assertEqual(err.exception.code, 404)
                    err.exception.close()
                finally:
                    server.shutdown()
                    worker.join()


if __name__ == "__main__":
    unittest.main()
