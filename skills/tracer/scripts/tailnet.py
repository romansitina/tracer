"""Start or reuse one read-only, Tailscale-only map per trace."""
import fcntl
import http.client
import ipaddress
import json
import os
import re
import select
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

from graph import require
from report import preview_server

MAC_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
TAILNET = ipaddress.ip_network("100.64.0.0/10")
STATE = ".tracer-web"
IDLE_SECONDS = 24 * 60 * 60


def identity():
    cli = shutil.which("tailscale") or MAC_APP
    try:
        result = subprocess.run([cli, "status", "--json"], capture_output=True,
                                stdin=subprocess.DEVNULL, check=True, timeout=6)
        status = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        raise ValueError("Could not read Tailscale status. Run tracer show --offline to save a local map.") from err
    require(isinstance(status, dict), "Invalid Tailscale status.")
    node = status.get("Self") or {}
    require(status.get("BackendState") == "Running" and node.get("Online") is not False,
            "Tailscale is disconnected. Run tracer show --offline to save a local map.")
    addresses = node.get("TailscaleIPs") or status.get("TailscaleIPs") or []
    ip = next((s for s in addresses if ipaddress.ip_address(s) in TAILNET), None)
    require(ip, "Tailscale has no available IPv4 address.")
    dns = (node.get("DNSName") or "").rstrip(".").lower()
    if re.fullmatch(r"[a-z0-9.-]+\.ts\.net", dns):
        try:
            if socket.gethostbyname(dns) == ip:
                return ip, dns
        except OSError:
            pass
    return ip, ip


def ready(ip, host, route, trace_id, review_id=None):
    # Never follow redirects, consult HTTP proxies or use a host from a workspace file.
    match = re.fullmatch(r"([0-9]{1,5})(/[A-Za-z0-9_-]{24}/)", route)
    if not match or not 1024 <= int(match[1]) <= 65535:
        return False
    if review_id is not None and not re.fullmatch(r"[0-9a-f]{12}", review_id):
        return False
    conn = http.client.HTTPConnection(ip, int(match[1]), timeout=3)
    headers = {"Host": f"{host}:{match[1]}"}
    try:
        conn.request("GET", match[2], headers=headers)
        response = conn.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            return False
        body = response.read()
        if b'id="trace-data"' not in body or json.dumps(trace_id).encode() not in body:
            return False
        if review_id is None:
            return True
        # Older servers embed reviews in the map but cannot serve their JSON.
        if json.dumps(review_id).encode() not in body:
            return False
        conn.request("GET", f"{match[2]}reviews/{review_id}.json", headers=headers)
        response = conn.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            return False
        review = json.load(response)
        return (isinstance(review, dict) and review.get("id") == review_id
                and review.get("trace_id") == trace_id)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return False
    finally:
        conn.close()


def share(directory, trace_id, review_id=None):
    ip, host = identity()
    # The state is local to this trace. Concurrent show commands reuse the same server.
    fd = os.open(directory / STATE, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as state:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
                "Invalid Tracer server state file.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        route = state.read(128).decode("ascii", "replace")
        if not ready(ip, host, route, trace_id, review_id):
            process = subprocess.Popen(
                [sys.executable, "-E", "-s", "-B", str(Path(__file__).resolve()),
                 str(directory), trace_id, ip, host],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True, cwd="/",
            )
            try:
                with process.stdout as pipe:
                    require(select.select([pipe], [], [], 6)[0], "Timed out starting the Tailscale preview.")
                    route = pipe.readline(128).decode("ascii").strip()
                require(ready(ip, host, route, trace_id, review_id),
                        "Could not load the map over Tailscale. Check the connection and trace.")
                state.seek(0)
                state.write(route.encode("ascii"))
                state.truncate()
            except BaseException:
                process.terminate()
                process.wait(timeout=3)
                raise
        return f"http://{host}:{route}"


def serve(directory, trace_id, ip, host):
    require(ipaddress.ip_address(ip) in TAILNET, "Expected a Tailscale address")
    with preview_server(directory, trace_id, ip, hostname=host) as server:
        route = f"{server.server_port}{server.prefix}"
        print(route, flush=True)
        sys.stdout.close()
        server.timeout = 15
        while time.monotonic() - server.last_access < IDLE_SECONDS:
            server.handle_request()
            if not (directory / "events.jsonl").is_file() or not (directory / STATE).is_file():
                break


if __name__ == "__main__":
    serve(Path(sys.argv[1]), *sys.argv[2:])
