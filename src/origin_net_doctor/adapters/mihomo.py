"""Bounded reads of Mihomo's passive controller endpoints."""

from collections.abc import Iterator
from datetime import datetime, timezone
import http.client
import ipaddress
import json
import re
import socket
import threading
import time
from urllib.parse import urlsplit

from ..models import Observation


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class _UnsupportedResponse(ValueError):
    pass


def _selected_version(payload: dict) -> dict:
    version = payload.get("version")
    # Do not persist arbitrary server text as a version or an error message.
    if not isinstance(version, str) or not re.fullmatch(
        r"v?\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.-]{1,48})?|alpha-[0-9a-f]{7,40}",
        version,
    ):
        raise _UnsupportedResponse("Unrecognized version response.")
    selected = {"version": version}
    if type(payload.get("meta")) is bool:
        selected["meta"] = payload["meta"]
    return selected


def _selected_configs(payload: dict) -> dict:
    selected = {}
    for name in ("port", "socks-port", "redir-port", "tproxy-port", "mixed-port"):
        value = payload.get(name)
        if type(value) is int and 0 <= value <= 65535:
            selected[name] = value
    for name in ("allow-lan", "ipv6", "tcp-concurrent", "unified-delay"):
        if type(payload.get(name)) is bool:
            selected[name] = payload[name]
    for name, values in {
        "mode": ("rule", "global", "direct"),
        "log-level": ("silent", "error", "warning", "info", "debug"),
    }.items():
        if payload.get(name) in values:
            selected[name] = payload[name]
    tun = payload.get("tun")
    if isinstance(tun, dict):
        safe_tun = {}
        for name in ("enable", "auto-route", "auto-detect-interface", "strict-route"):
            if type(tun.get(name)) is bool:
                safe_tun[name] = tun[name]
        if tun.get("stack") in ("system", "gvisor", "mixed"):
            safe_tun["stack"] = tun["stack"]
        if safe_tun:
            selected["tun"] = safe_tun
    if not selected:
        raise _UnsupportedResponse("No recognized safe configuration fields.")
    return selected


def collect_mihomo(
    subject_id: str,
    collector_host_id: str,
    *,
    controller: str | None = None,
    unix_socket: str | None = None,
    secret: str | None = None,
    timeout: float = 5.0,
    max_bytes: int = 65536,
) -> Iterator[Observation]:
    """Read /version and /configs from an explicitly supplied controller.

    Controller hosts must be numeric IP literals or localhost; Unix sockets are
    also supported. DNS hostnames await a resolver with its own elapsed deadline.
    No health checks, discovery, configuration writes, or raw response retention.
    Successful collection describes the control API, not proxy data-plane health.
    """
    requested_path = "mihomo-unix-controller" if unix_socket else "mihomo-http-controller"

    def result(probe_id, started_at, started, status, outcome="unknown", data=None, message=None):
        return Observation(
            probe_id=probe_id,
            subject_id=subject_id,
            collector_host_id=collector_host_id,
            status=status,
            outcome=outcome,
            started_at=started_at,
            duration_ms=round((time.monotonic() - started) * 1000),
            requested_path=requested_path,
            data=data or {},
            message=message,
        )

    started_at, started = datetime.now(timezone.utc), time.monotonic()
    if not controller and not unix_socket:
        yield result("mihomo.controller", started_at, started, "unsupported", message="No controller endpoint supplied.")
        return
    if (controller and unix_socket) or timeout <= 0 or max_bytes <= 0:
        yield result("mihomo.controller", started_at, started, "denied", message="Supply one controller transport and positive limits.")
        return
    if secret and ("\r" in secret or "\n" in secret):
        yield result("mihomo.controller", started_at, started, "denied", message="Invalid controller authentication header.")
        return
    if secret:
        try:
            secret.encode("latin-1")
        except UnicodeEncodeError:
            yield result("mihomo.controller", started_at, started, "denied", message="Controller authentication must be representable as an HTTP header.")
            return

    if controller:
        try:
            address = urlsplit(controller)
            port = address.port
            if (
                address.scheme not in ("http", "https")
                or not address.hostname
                or address.username is not None
                or address.password is not None
                or address.path not in ("", "/")
                or address.query
                or address.fragment
            ):
                raise ValueError
        except ValueError:
            yield result("mihomo.controller", started_at, started, "denied", message="Controller must be an HTTP(S) base URL without credentials, query, or path.")
            return
        host = "127.0.0.1" if address.hostname == "localhost" else address.hostname
        try:
            ipaddress.ip_address(host)
        except ValueError:
            yield result("mihomo.controller", started_at, started, "unsupported", message="Controller DNS hostnames are not supported in this stage; supply a numeric IP, localhost, or Unix socket to keep connection time bounded.")
            return

    for endpoint, select in (("/version", _selected_version), ("/configs", _selected_configs)):
        started_at, started = datetime.now(timezone.utc), time.monotonic()
        probe_id = "mihomo." + endpoint[1:]
        data = {"endpoint": endpoint}
        connection = None
        deadline_timer = None
        deadline_expired = threading.Event()
        try:
            if unix_socket:
                if not hasattr(socket, "AF_UNIX"):
                    yield result(probe_id, started_at, started, "unsupported", data=data, message="Unix sockets are unavailable on this platform.")
                    continue
                connection = _UnixHTTPConnection(unix_socket, timeout)
            else:
                connection_type = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
                connection = connection_type(host, port, timeout=timeout)
            connection.connect()
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise TimeoutError
            active_socket = connection.sock
            active_socket.settimeout(remaining)

            def expire_deadline():
                deadline_expired.set()
                try:
                    active_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # The response may already have closed its socket.

            # Socket timeouts alone reset on each read and permit an endless drip.
            deadline_timer = threading.Timer(remaining, expire_deadline)
            deadline_timer.daemon = True
            deadline_timer.start()
            headers = {"Accept": "application/json"}
            if secret:
                headers["Authorization"] = "Bearer " + secret
            connection.request("GET", endpoint, headers=headers)
            response = connection.getresponse()
            data["http_status"] = response.status
            if response.status != 200:
                status = "denied" if response.status in (401, 403) else "unsupported" if response.status == 404 else "error"
                yield result(probe_id, started_at, started, status, data=data, message="Controller did not return HTTP 200; body omitted.")
                continue
            raw = response.read(max_bytes + 1)
            if deadline_expired.is_set() or time.monotonic() - started >= timeout:
                raise TimeoutError
            if len(raw) > max_bytes:
                yield result(probe_id, started_at, started, "error", data=data, message="Controller response exceeded the byte limit; body omitted.")
                continue
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise _UnsupportedResponse("Expected a JSON object.")
            selected = select(payload)
            if secret and secret in selected.get("version", ""):
                raise _UnsupportedResponse("Version response contains authentication data; value omitted.")
            data["selected"] = selected
            data["field_policy"] = "allowlist; other fields omitted"
            yield result(probe_id, started_at, started, "completed", data=data)
        except TimeoutError:
            yield result(probe_id, started_at, started, "timeout", data=data, message="Controller request timed out.")
        except PermissionError:
            yield result(probe_id, started_at, started, "denied", data=data, message="Controller access denied by the operating system.")
        except _UnsupportedResponse as error:
            yield result(probe_id, started_at, started, "unsupported", data=data, message=str(error))
        except (json.JSONDecodeError, UnicodeDecodeError):
            yield result(probe_id, started_at, started, "error", data=data, message="Controller returned invalid JSON; body omitted.")
        except (OSError, http.client.HTTPException) as error:
            data["error_type"] = type(error).__name__
            if isinstance(error, OSError) and error.errno is not None:
                data["errno"] = error.errno
            if deadline_expired.is_set():
                yield result(probe_id, started_at, started, "timeout", data=data, message="Controller request timed out.")
            else:
                yield result(probe_id, started_at, started, "error", data=data, message="Controller request failed; exception details omitted.")
        finally:
            if deadline_timer is not None:
                deadline_timer.cancel()
                deadline_timer.join()
            if connection is not None:
                connection.close()
