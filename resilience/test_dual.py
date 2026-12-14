"""Offline tests. The opt-in integration test runs only a separate loopback core."""
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
from time import monotonic, sleep, time
import unittest

if __package__:
    from .dual import DEFAULT_GROUP, group
else:
    from dual import DEFAULT_GROUP, group


class TestGroup(unittest.TestCase):
    def test_fragment(self):
        spec = group("优先入口", "备用入口")
        self.assertEqual(spec["proxies"], ["优先入口", "备用入口"])
        self.assertEqual(spec["name"], "Origin Auto")
        self.assertEqual(spec["type"], "fallback")
        self.assertEqual(spec["interval"], 30)
        self.assertFalse(spec["lazy"])
        self.assertEqual(spec["expected-status"], 204)
        self.assertTrue(spec["url"].startswith("https://"))

    def test_reject_reserved_or_duplicate(self):
        for names in (("a", "DIRECT"), ("", "b"), ("a", "a"), ("a", "b", "a"),
                      (" a", "b"), ("a", "b\n"), ("a", "pass"), ("REJECT", "b")):
            with self.subTest(names=names), self.assertRaises(ValueError):
                group(*names)


LOCAL = "127.0.0.1"


@contextmanager
def server(handler):
    with ThreadingHTTPServer((LOCAL, 0), handler) as service:
        thread = Thread(target=service.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield service.server_port
        finally:
            service.shutdown()
            thread.join()


class Target(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    reached = Event()
    primary_down = Event()

    def do_GET(self):
        if self.path == "/request":
            self.reached.set()
        health = self.path in ("/health", "/alternate")
        self.send_response((503 if self.path == "/health" and self.primary_down.is_set() else 204)
                           if health else 200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET  # Mihomo probes the health endpoint with HEAD.


def local_proxy(target, available, forwarded):
    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            if self.path != f"{LOCAL}:{target}" or not available.is_set():
                self.send_error(503)
                return
            with socket.create_connection((LOCAL, target), timeout=2) as upstream:
                self.send_response(200)
                self.end_headers()
                # Forward only to this test's HTTP server. Each request closes its connection.
                while True:
                    ready, _, _ = select.select([self.connection, upstream], [], [], 2)
                    if not ready:
                        return
                    for source in ready:
                        data = source.recv(4096)
                        if not data:
                            return
                        if source is self.connection and b"GET /request " in data:
                            forwarded.set()
                        (upstream if source is self.connection else self.connection).sendall(data)

    return Proxy


def request(port, path, timeout=2):
    client = HTTPConnection(LOCAL, port, timeout=timeout)
    try:
        client.request("GET", path, headers={"Connection": "close"})
        result = client.getresponse()
        return result.status, result.read()
    finally:
        client.close()


@unittest.skipUnless(os.environ.get("OND_TEST_MIHOMO"), "set OND_TEST_MIHOMO to opt into macOS isolation")
class TestIsolatedMihomo(unittest.TestCase):
    def test_failover_and_recovery(self):
        # Exercise this checkout even if the Python package has not been installed.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        try:
            from origin_net_doctor.connection import _summarize
        finally:
            sys.path.pop(0)

        paths = ("Preferred", "Backup")
        extension = Path(__file__).resolve().parents[1] / "plugin/test.cjs"
        specs = json.loads(subprocess.check_output(["node", str(extension), "--emit"]))
        samples = []
        Target.primary_down.clear()
        available = [Event(), Event()]
        forwarded = [Event(), Event()]
        with ExitStack() as stack:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            target = stack.enter_context(server(Target))
            url = f"http://{LOCAL}:{target}"
            for spec, endpoint in zip(specs, ["/alternate","/health"]):
                spec.update(url=url + endpoint, interval=1, timeout=1000)
            proxies = []
            for i, name in enumerate(paths):
                available[i].set()
                handler = local_proxy(target, available[i], forwarded[i])
                proxies.append(dict(name=name, type="http", server=LOCAL, port=stack.enter_context(server(handler))))
            with socket.socket() as a, socket.socket() as b:
                a.bind((LOCAL, 0))
                b.bind((LOCAL, 0))
                control, outbound = a.getsockname()[1], b.getsockname()[1]
            config = {
                "external-controller": f"{LOCAL}:{control}", "mixed-port": outbound,
                "allow-lan": False, "bind-address": LOCAL, "mode": "rule", "log-level": "silent",
                "tun": {"enable": False}, "dns": {"enable": False}, "geo-auto-update": False,
                "proxies": proxies, "proxy-groups": specs, "rules": [f"MATCH,{DEFAULT_GROUP}"],
            }
            profile = directory / "test.json"
            profile.write_text(json.dumps(config))
            # Enforce isolation even if the installed core changes its defaults.
            policy = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'
            proc = subprocess.Popen(
                ["/usr/bin/sandbox-exec", "-p", policy, os.environ["OND_TEST_MIHOMO"],
                 "-d", str(directory), "-f", str(profile)], cwd=directory,
                env={"HOME": str(directory), "TMPDIR": str(directory)},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                def wait_for(index, expected_status):
                    expected = paths[index]
                    deadline = monotonic() + 12
                    observed = None
                    while monotonic() < deadline:
                        self.assertIsNone(proc.poll(), "isolated core exited before health check")
                        try:
                            status, body = request(control, "/proxies")
                        except ConnectionRefusedError:
                            sleep(0.1)
                            continue
                        self.assertEqual(status, 200)
                        snapshot = json.loads(body)["proxies"]
                        data = snapshot[DEFAULT_GROUP]
                        self.assertEqual(data["all"], ["Origin Check", *paths])
                        self.assertEqual(data["type"].lower(), "fallback")
                        observed = data["now"]
                        if observed == "Origin Check":
                            observed = snapshot["Origin Check"]["now"]
                        self.assertEqual(data["testUrl"], specs[1]["url"])
                        nodes = [snapshot[name] for name in paths]
                        live = [e.is_set() for e in available]
                        observed_health = [[node["extra"].get(s["url"], {}).get("alive") for node in nodes] for s in specs]
                        expected_health = [live, [False,False] if Target.primary_down.is_set() else live]
                        if observed == expected and observed_health == expected_health:
                            view = _summarize(snapshot, {}, time())
                            self.assertEqual(view["source"], "mihomo")
                            self.assertEqual(view["mode"], "auto")
                            self.assertEqual(view["selected"], ("primary", "secondary")[index])
                            self.assertEqual(view["status"], expected_status)
                            self.assertEqual([view["routes"][r]["alive"] for r in ("primary", "secondary")], live)
                            samples.append(view)
                            return
                        sleep(0.15)
                    self.fail(f"expected {expected}, observed {observed}")

                def check_path(index, expected_status):
                    wait_for(index, expected_status)
                    for event in forwarded:
                        event.clear()
                    Target.reached.clear()
                    self.assertEqual(request(outbound, url + "/request")[0], 200)
                    self.assertTrue(Target.reached.is_set())
                    self.assertTrue(forwarded[index].is_set())
                    self.assertFalse(forwarded[1 - index].is_set())

                check_path(0, "healthy")
                available[0].clear()
                check_path(1, "degraded")
                check_path(1, "degraded")
                # Break the primary health target while the preferred path is
                # also broken. Only the second target can still prove a path.
                Target.primary_down.set()
                check_path(1, "degraded")
                Target.primary_down.clear()
                available[1].clear()
                # With both unavailable the group still names the first item. Its new request must fail.
                wait_for(0, "offline")
                Target.reached.clear()
                try:
                    status, _ = request(outbound, url + "/request", timeout=10)
                except (HTTPException, ConnectionError, TimeoutError):
                    status = None
                if status is not None:
                    self.assertGreaterEqual(status, 500)
                self.assertFalse(Target.reached.is_set(), "traffic bypassed the unavailable pair")
                available[1].set()
                check_path(1, "degraded")
                available[0].set()
                check_path(0, "healthy")
                if os.environ.get("OND_CANARY"):
                    (Path(os.environ["OND_CANARY"])).write_text(json.dumps(samples[:3]))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    unittest.main()
