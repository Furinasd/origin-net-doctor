"""Fixed, read-only macOS snapshots; only selected network fields leave memory."""

from collections.abc import Iterator
import ipaddress
import platform
import re

from ..execution import run_command
from ..models import Observation, utc_now


_INTERFACE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,31}")
_INTERFACE_FLAGS = {"UP", "BROADCAST", "DEBUG", "LOOPBACK", "POINTOPOINT", "RUNNING", "NOARP", "PROMISC", "ALLMULTI", "MULTICAST", "SIMPLEX"}


def _platform_fields(output: str) -> dict:
    data = {}
    for line in output.splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        if key == "ProductName" and value in {"macOS", "Mac OS X"}:
            data[key] = value
        elif key == "ProductVersion" and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}", value):
            data[key] = value
        elif key == "BuildVersion" and re.fullmatch(r"[0-9]{1,3}[A-Z][0-9]{1,6}[a-z]?", value):
            data[key] = value
    return data


def _address(value: str) -> str | None:
    # Zone identifiers are reported separately as interface names, never copied raw.
    try:
        return str(ipaddress.ip_address(value.split("%", 1)[0]))
    except ValueError:
        return None


def _proxy_fields(output: str) -> dict:
    allowed = {"HTTPEnable", "HTTPPort", "HTTPSEnable", "HTTPSPort", "SOCKSEnable", "SOCKSPort", "ProxyAutoConfigEnable", "ProxyAutoDiscoveryEnable"}
    values = {}
    depth = 0
    for line in output.splitlines():
        if line.rstrip().endswith(("<dictionary> {", "<array> {")):
            depth += 1
            continue
        if line.strip() == "}":
            depth -= 1
            continue
        match = re.fullmatch(r"\s*(\w+)\s*:\s*(\d+)\s*", line)
        if depth == 1 and match and match[1] in allowed:
            values[match[1]] = int(match[2])
    return {"settings": values, "scope": "global", "omitted_fields": ["proxy_hostnames", "pac_url", "authentication", "exceptions", "scoped_proxy_settings"]}


def _dns_fields(output: str) -> dict:
    resolvers = []
    current = None
    scope = "global"
    for line in output.splitlines():
        if line.strip() == "DNS configuration (for scoped queries)":
            scope = "scoped"
        elif line.strip() == "DNS configuration (for supplemental queries)":
            scope = "supplemental"
        elif match := re.fullmatch(r"resolver #(\d+)", line.strip()):
            current = {"index": int(match[1]), "scope": scope, "nameservers": []}
            resolvers.append(current)
        elif current is not None:
            if match := re.fullmatch(r"\s*nameserver\[\d+\]\s*:\s*(\S+)\s*", line):
                if address := _address(match[1]):
                    current["nameservers"].append(address)
            elif match := re.fullmatch(r"\s*if_index\s*:\s*(\d+)\s*\(([^)]+)\)\s*", line):
                current["interface_index"] = int(match[1])
                if _INTERFACE.fullmatch(match[2]):
                    current["interface"] = match[2]
    return {"resolvers": resolvers, "omitted_fields": ["search_domains", "resolver_domains"]}


def _route_fields(output: str) -> dict:
    route = {}
    for line in output.splitlines():
        key, separator, value = line.strip().partition(":")
        if not separator:
            continue
        value = value.strip()
        if key == "interface" and _INTERFACE.fullmatch(value):
            route[key] = value
        elif key in {"gateway", "destination", "mask"}:
            if value == "default":
                route[key] = value
            elif address := _address(value):
                route[key] = address
            elif key == "gateway" and re.fullmatch(r"link#\d+", value):
                route[key] = value
    return route


def _interface_fields(output: str) -> dict:
    interfaces = []
    current = None
    for line in output.splitlines():
        if match := re.match(r"^(\S+): flags=[0-9a-fA-F]+<([^>]*)> mtu (\d+)", line):
            current = None
            if _INTERFACE.fullmatch(match[1]):
                current = {"name": match[1], "flags": [flag for flag in match[2].split(",") if flag in _INTERFACE_FLAGS], "mtu": int(match[3]), "addresses": []}
                interfaces.append(current)
        elif current is not None:
            if match := re.match(r"\s+inet6?\s+(\S+)", line):
                if address := _address(match[1]):
                    current["addresses"].append(address)
            elif line.strip() in {"status: active", "status: inactive"}:
                current["status"] = line.strip().split(": ", 1)[1]
    return {"interfaces": interfaces, "omitted_fields": ["hardware_addresses", "descriptions"]}


def collect_macos(subject_id: str, collector_host_id: str, *, timeout: float = 5, max_bytes: int = 65536) -> Iterator[Observation]:
    if platform.system() != "Darwin":
        yield Observation(probe_id="macos.snapshot", subject_id=subject_id, collector_host_id=collector_host_id, status="unsupported", message="macOS collection requires a macOS collector host.")
        return

    probes = [
        ("macos.proxy", ["/usr/sbin/scutil", "--proxy"], _proxy_fields),
        ("macos.dns", ["/usr/sbin/scutil", "--dns"], _dns_fields),
        ("macos.route_ipv4", ["/sbin/route", "-n", "get", "-inet", "default"], _route_fields),
        ("macos.route_ipv6", ["/sbin/route", "-n", "get", "-inet6", "default"], _route_fields),
        ("macos.interfaces", ["/sbin/ifconfig", "-a"], _interface_fields),
        ("macos.platform", ["/usr/bin/sw_vers"], _platform_fields),
    ]
    for probe_id, argv, parse in probes:
        started_at = utc_now()
        result = run_command(argv, timeout=timeout, max_bytes=max_bytes)
        status = result.status
        if status == "completed" and result.returncode != 0:
            status = "error"
        data = parse(result.stdout) if status == "completed" else {}
        if result.status == "completed" and result.returncode != 0:
            if "Operation not permitted" in result.stderr:
                status, data = "denied", {"error_category": "permission_denied", "os_error": "EPERM"}
            elif "Permission denied" in result.stderr:
                status, data = "denied", {"error_category": "permission_denied", "os_error": "EACCES"}
        if probe_id == "macos.platform" and status == "completed" and "ProductVersion" not in data:
            status = "error"
        if probe_id.startswith("macos.route_") and status == "error" and result.status == "completed" and "not in table" in result.stderr:
            status, data = "completed", {"route_present": False}
        elif probe_id.startswith("macos.route_") and status == "completed":
            if data:
                data["route_present"] = True
            else:
                status = "error"
        data["returncode"] = result.returncode
        yield Observation(
            probe_id=probe_id, subject_id=subject_id, collector_host_id=collector_host_id,
            started_at=started_at, duration_ms=result.duration_ms, status=status,
            data=data, message=None if status == "completed" else "System snapshot could not be collected; command output was omitted.",
        )
