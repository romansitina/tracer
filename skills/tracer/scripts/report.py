"""Portable HTML snapshots and a read-only web preview of one trace."""
import json
import os
import re
import secrets
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from graph import locked_graph, require


def page(events, live=False, directory=None):
    template = (Path(__file__).resolve().parents[1] / "assets" / "report.html").read_text("utf-8")
    require(template.count("__TRACE_DATA__") == 1, "Invalid report template")
    # JSON inside an HTML script element must never contain a literal end tag.
    payload = dict(events=events, live=live)
    if directory and events and events[-1]["action"] == "finish":
        from reviews import LABELS, versions
        reviews = versions(directory, events)
        if reviews:
            payload.update(reviews=reviews, reviewLabels=LABELS)
    # Presentation labels for archived traces live outside the immutable log.
    titles = directory / "short-titles.json" if directory else None
    if titles and titles.is_file() and not titles.is_symlink():
        names = json.loads(titles.read_text("utf-8"))
        require(isinstance(names, dict) and all(isinstance(s, str) and s.strip()
                                                for s in names.values()),
                "Short titles must map node IDs to nonempty strings")
        known = {e["node"]["id"] for e in events if "node" in e}
        payload["shortTitles"] = {key: value for key, value in names.items() if key in known}
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    return template.replace("__TRACE_DATA__", data).encode("utf-8")


def render(directory, events):
    content = page(events, directory=directory)
    target = directory / "report.html"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
        try:
            temp.write(content)
            temp.close()
            os.replace(temp.name, target)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    return target


def preview_server(directory, trace_id, ip, port=0, hostname=None):
    # Only exact preview routes under one secret prefix, never a directory.
    prefix = f"/{secrets.token_urlsafe(18)}/"
    review_path = re.compile(re.escape(prefix) + r"reviews/([0-9a-f]{12})\.json")

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self):
            if self.headers.get_all("Host") != [address]:
                self.send_error(404)
                return
            # BaseHTTPRequestHandler normalizes leading double slashes in self.path.
            path = self.requestline.split()[1]
            match = review_path.fullmatch(path)
            if path not in (prefix, prefix + "events") and not match:
                self.send_error(404)
                return
            if match and (directory.is_symlink() or (directory / "events.jsonl").is_symlink()):
                self.send_error(404)
                return
            try:
                with locked_graph(directory, trace_id=trace_id) as (graph, _):
                    events = graph.events
                if path == prefix:
                    body, mime = page(events, live=not graph.finished, directory=directory), "text/html"
                else:
                    data = events
                    if match:
                        from reviews import versions
                        # Serve the validated object without opening any URL-derived path.
                        data = next((r for r in versions(directory, events) if r["id"] == match[1]), None)
                        if data is None:
                            self.send_error(404)
                            return
                    body, mime = json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json"
            except (OSError, ValueError):
                self.send_error(500, "Could not read the trace")
                return
            self.server.last_access = time.monotonic()
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer((ip, port), Handler)
    server.last_access = time.monotonic()
    address = f"{hostname or ip}:{server.server_port}"
    server.prefix = prefix
    server.url = f"http://{address}{prefix}"
    return server


def watch(directory, trace_id, port, *, until_finished=False):
    with preview_server(directory, trace_id, "127.0.0.1", port) as server:
        print(server.url, flush=True)
        if not until_finished:
            return server.serve_forever()
        # Leave time for open maps to fetch the final event before exiting.
        server.timeout = 1
        deadline = None
        size = None
        while deadline is None or time.monotonic() < deadline:
            server.handle_request()
            length = (directory / "events.jsonl").stat().st_size
            if size != length:
                size = length
                with locked_graph(directory, trace_id=trace_id) as (graph, _):
                    if graph.finished:
                        deadline = time.monotonic() + 5
