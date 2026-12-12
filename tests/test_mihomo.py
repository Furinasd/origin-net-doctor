from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import socketserver
import tempfile
import threading
import time

import pytest

from origin_net_doctor.adapters.mihomo import collect_mihomo


SENTINEL = "DO_NOT_PERSIST_SECRET_39e208"


@contextmanager
def controller_server(responses, *, unix_socket=None):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            status, payload, delay, *drip_interval = responses[self.path]
            time.sleep(delay)
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                if drip_interval:
                    for byte in body:
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        time.sleep(drip_interval[0])
                else:
                    self.wfile.write(body)
            except BrokenPipeError:
                pass

    if unix_socket:
        server = socketserver.UnixStreamServer(str(unix_socket), Handler)
        connection = {"unix_socket": str(unix_socket)}
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        connection = {"controller": f"http://127.0.0.1:{server.server_port}"}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield connection, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def collect(connection, **kwargs):
    return list(collect_mihomo("router-living-room", "collector-laptop", **connection, **kwargs))


def serialized(observations):
    return "\n".join(item.model_dump_json() for item in observations)


def test_collects_only_safe_fields_and_never_requests_healthcheck():
    responses = {
        "/version": (200, {"version": "v1.19.3", "meta": True, "secret": SENTINEL}, 0),
        "/configs": (200, {
            "mode": "rule", "mixed-port": 7890, "allow-lan": False,
            "secret": SENTINEL, "authentication": [SENTINEL], "dns": {"nameserver": [SENTINEL]},
            "tun": {"enable": True, "stack": "mixed", "auto-route": True, "device": SENTINEL},
        }, 0),
    }
    with controller_server(responses) as (connection, requests):
        observations = collect(connection, secret=SENTINEL)
    assert [item.status for item in observations] == ["completed", "completed"]
    assert all(item.outcome == "unknown" for item in observations)
    assert requests == [("/version", "Bearer " + SENTINEL), ("/configs", "Bearer " + SENTINEL)]
    assert observations[1].data["selected"] == {
        "mode": "rule", "mixed-port": 7890, "allow-lan": False,
        "tun": {"enable": True, "auto-route": True, "stack": "mixed"},
    }
    assert SENTINEL not in serialized(observations)
    assert all(item.subject_id == "router-living-room" for item in observations)
    assert all(item.collector_host_id == "collector-laptop" for item in observations)
    assert all(item.observed_path == "unknown" for item in observations)


@pytest.mark.parametrize("status, expected", [(401, "denied"), (403, "denied"), (404, "unsupported"), (500, "error")])
def test_http_errors_preserve_status_without_error_body(status, expected):
    responses = {
        "/version": (status, {"message": SENTINEL}, 0),
        "/configs": (200, {"mode": "direct"}, 0),
    }
    with controller_server(responses) as (connection, _):
        observations = collect(connection)
    assert observations[0].status == expected
    assert observations[0].outcome == "unknown"
    assert observations[0].data["http_status"] == status
    assert observations[1].status == "completed"
    assert SENTINEL not in serialized(observations)


def test_timeout_preserves_other_endpoint_result():
    responses = {
        "/version": (200, {"version": "v1.19.3"}, 0.1),
        "/configs": (200, {"mode": "global"}, 0),
    }
    with controller_server(responses) as (connection, _):
        observations = collect(connection, timeout=0.02)
    assert [item.status for item in observations] == ["timeout", "completed"]


def test_response_limit_does_not_persist_partial_body():
    responses = {
        "/version": (200, {"version": "v1.19.3", "secret": SENTINEL * 100}, 0),
        "/configs": (200, {"mode": "rule"}, 0),
    }
    with controller_server(responses) as (connection, _):
        observations = collect(connection, max_bytes=64)
    assert [item.status for item in observations] == ["error", "completed"]
    assert "byte limit" in observations[0].message
    assert SENTINEL not in serialized(observations)


def test_slow_response_cannot_extend_the_elapsed_deadline():
    responses = {
        "/version": (200, {"version": "v1.19.3"}, 0, 0.01),
        "/configs": (200, {"mode": "rule"}, 0),
    }
    with controller_server(responses) as (connection, _):
        observations = collect(connection, timeout=0.06)
    assert [item.status for item in observations] == ["timeout", "completed"]
    assert observations[0].duration_ms < 200


@pytest.mark.parametrize("payload", [{"version": [SENTINEL]}, {"version": SENTINEL}, [SENTINEL]])
def test_unrecognized_response_is_unsupported(payload):
    responses = {"/version": (200, payload, 0), "/configs": (200, {"mode": "rule"}, 0)}
    with controller_server(responses) as (connection, _):
        observations = collect(connection)
    assert observations[0].status == "unsupported"
    assert SENTINEL not in serialized(observations)


def test_invalid_json_does_not_leak_body():
    responses = {"/version": (200, SENTINEL.encode(), 0), "/configs": (200, {"mode": "rule"}, 0)}
    with controller_server(responses) as (connection, _):
        observations = collect(connection)
    assert observations[0].status == "error"
    assert SENTINEL not in serialized(observations)


def test_controller_cannot_reflect_authentication_in_version():
    secret = "auth123"
    responses = {"/version": (200, {"version": "v1.19.3-" + secret}, 0),
                 "/configs": (200, {"mode": "rule"}, 0)}
    with controller_server(responses) as (connection, _):
        observations = collect(connection, secret=secret)
    assert observations[0].status == "unsupported"
    assert secret not in serialized(observations)


def test_configuration_values_must_match_allowlisted_types():
    responses = {
        "/version": (200, {"version": "v1.19.3"}, 0),
        "/configs": (200, {"mode": SENTINEL, "mixed-port": True, "ipv6": SENTINEL,
                            "tun": {"enable": SENTINEL, "stack": SENTINEL}}, 0),
    }
    with controller_server(responses) as (connection, _):
        observations = collect(connection)
    assert observations[1].status == "unsupported"
    assert SENTINEL not in serialized(observations)


def test_no_endpoint_does_not_discover_machine_configuration():
    observations = collect({})
    assert len(observations) == 1
    assert observations[0].status == "unsupported"


def test_dns_hostname_is_unsupported_without_attempting_a_connection(monkeypatch):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("Hostname must be rejected before network access")
    monkeypatch.setattr("http.client.HTTPConnection", unexpected_connection)
    observations = collect({"controller": "http://controller.example:9090"})
    assert len(observations) == 1
    assert observations[0].status == "unsupported"
    assert "numeric IP" in observations[0].message


def test_localhost_is_normalized_before_connecting(monkeypatch):
    import http.client
    connection_type = http.client.HTTPConnection

    def numeric_connection(host, *args, **kwargs):
        assert host == "127.0.0.1"
        return connection_type(host, *args, **kwargs)

    monkeypatch.setattr("http.client.HTTPConnection", numeric_connection)
    responses = {"/version": (200, {"version": "v1.19.3"}, 0),
                 "/configs": (200, {"mode": "rule"}, 0)}
    with controller_server(responses) as (connection, _):
        connection["controller"] = connection["controller"].replace("127.0.0.1", "localhost")
        observations = collect(connection)
    assert [item.status for item in observations] == ["completed", "completed"]


@pytest.mark.parametrize("secret", [SENTINEL + "\r\n", SENTINEL + "\u79d8"])
def test_invalid_authentication_header_is_denied_without_leaking_secret(secret):
    observations = collect({"controller": "http://127.0.0.1:9090"}, secret=secret)
    assert len(observations) == 1
    assert observations[0].status == "denied"
    assert SENTINEL not in serialized(observations)


@pytest.mark.parametrize("connection", [
    {"controller": "http://user:" + SENTINEL + "@localhost:9090"},
    {"controller": "http://localhost:9090/?secret=" + SENTINEL},
    {"controller": "http://localhost:9090", "unix_socket": "/tmp/not-used.sock"},
])
def test_invalid_endpoint_rejected_without_credentials_in_error(connection):
    observations = collect(connection)
    assert len(observations) == 1
    assert observations[0].status == "denied"
    assert SENTINEL not in serialized(observations)


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_unix_socket_transport():
    responses = {"/version": (200, {"version": "alpha-abcdef12", "meta": True}, 0),
                 "/configs": (200, {"mode": "rule"}, 0)}
    # macOS limits the entire socket path to 104 bytes; pytest's path can be longer.
    with tempfile.TemporaryDirectory(prefix="ond-") as short_directory:
        with controller_server(responses, unix_socket=Path(short_directory) / "api.sock") as (connection, _):
            observations = collect(connection)
    assert [item.status for item in observations] == ["completed", "completed"]
    assert all(item.requested_path == "mihomo-unix-controller" for item in observations)
