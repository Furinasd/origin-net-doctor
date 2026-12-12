import pytest

from origin_net_doctor.adapters import macos, vps
from origin_net_doctor.execution import CommandResult


def result(stdout="", *, status="completed", returncode=0, stderr=""):
    return CommandResult(status, returncode, stdout, stderr, 12)


def test_macos_filters_sensitive_fields_and_preserves_network_facts(monkeypatch):
    monkeypatch.setattr(macos.platform, "system", lambda: "Darwin")
    outputs = [
        "<dictionary> {\n HTTPEnable : 1\n HTTPPort : 7890\n HTTPProxy : SECRET_HOST\n ProxyAutoConfigURLString : https://SECRET_PAC\n AuthPassword : SECRET_AUTH\n}\n",
        "DNS configuration\nresolver #1\n search domain[0] : SECRET_DOMAIN\n nameserver[0] : 192.0.2.53\n if_index : 14 (en0)\n",
        "route to: default\ndestination: default\ngateway: 192.0.2.1\ninterface: en0\nSECRET_ROUTE\n",
        "destination: default\ngateway: fe80::1%en0\ninterface: en0\n",
        "en0: flags=8863<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n ether SECRET_MAC\n inet 192.0.2.2 netmask 0xffffff00\n inet6 fe80::2%en0 prefixlen 64\n description: SECRET_DESCRIPTION\n status: active\n",
        "ProductName:\tmacOS\nProductVersion:\t27.0.1\nBuildVersion:\t26A100\nOther:\tSECRET_PLATFORM\n",
    ]
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return result(outputs[len(calls) - 1], stderr="SECRET_STDERR")

    monkeypatch.setattr(macos, "run_command", fake_run)
    observations = list(macos.collect_macos("target-mac", "collector", timeout=2, max_bytes=2048))
    assert len(observations) == 6
    assert observations[0].data["settings"] == {"HTTPEnable": 1, "HTTPPort": 7890}
    assert observations[1].data["resolvers"][0]["nameservers"] == ["192.0.2.53"]
    assert observations[3].data["gateway"] == "fe80::1"
    assert observations[4].data["interfaces"][0]["addresses"] == ["192.0.2.2", "fe80::2"]
    assert observations[5].data == {"ProductName": "macOS", "ProductVersion": "27.0.1", "BuildVersion": "26A100", "returncode": 0}
    assert all(item.outcome == "unknown" and item.subject_id == "target-mac" for item in observations)
    assert all(kwargs == {"timeout": 2, "max_bytes": 2048} for _, kwargs in calls)
    assert "SECRET" not in "".join(item.model_dump_json() for item in observations)


def test_macos_unsupported_does_not_run_commands(monkeypatch):
    monkeypatch.setattr(macos.platform, "system", lambda: "Windows")
    monkeypatch.setattr(macos, "run_command", lambda *args, **kwargs: pytest.fail("must not run"))
    observations = list(macos.collect_macos("windows", "host"))
    assert [item.status for item in observations] == ["unsupported"]


def test_macos_does_not_merge_scoped_proxy_or_dns_settings():
    proxy = macos._proxy_fields("""<dictionary> {
  ExceptionsList : <array> {
    0 : SECRET_DOMAIN
  }
  HTTPEnable : 0
  __SCOPED__ : <dictionary> {
    en0 : <dictionary> {
      HTTPEnable : 1
      HTTPPort : 9999
    }
  }
}
""")
    assert proxy["settings"] == {"HTTPEnable": 0}
    dns = macos._dns_fields("""DNS configuration
resolver #1
 nameserver[0] : 192.0.2.53
DNS configuration (for scoped queries)
resolver #1
 nameserver[0] : 192.0.2.54
""")
    assert [item["scope"] for item in dns["resolvers"]] == ["global", "scoped"]


def test_macos_missing_default_route_is_a_fact_not_collector_failure(monkeypatch):
    monkeypatch.setattr(macos.platform, "system", lambda: "Darwin")
    runs = iter([result(), result(), result(), result(returncode=1, stderr="route: message indicates error: not in table\nSECRET"), result(), result("ProductVersion: 27.0.1")])
    monkeypatch.setattr(macos, "run_command", lambda *args, **kwargs: next(runs))
    observations = list(macos.collect_macos("device", "collector"))
    assert observations[3].status == "completed"
    assert observations[3].data["route_present"] is False
    assert observations[3].outcome == "unknown"
    assert "SECRET" not in observations[3].model_dump_json()


def test_macos_failure_remains_collection_failure_and_continues(monkeypatch):
    monkeypatch.setattr(macos.platform, "system", lambda: "Darwin")
    runs = iter([result("SECRET", status="timeout", returncode=-9), result("SECRET", returncode=1, stderr="SECRET"), result("interface: en0"), result("interface: en0"), result(), result("ProductVersion: 27.0.1")])
    monkeypatch.setattr(macos, "run_command", lambda *args, **kwargs: next(runs))
    observations = list(macos.collect_macos("device", "collector"))
    assert [item.status for item in observations] == ["timeout", "error", "completed", "completed", "completed", "completed"]
    assert all(item.outcome == "unknown" for item in observations)
    assert "SECRET" not in "".join(item.model_dump_json() for item in observations)


@pytest.mark.parametrize("error_text,error_code", [("Operation not permitted", "EPERM"), ("Permission denied", "EACCES")])
def test_macos_permission_failures_preserve_safe_category(monkeypatch, error_text, error_code):
    monkeypatch.setattr(macos.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(macos, "run_command", lambda *args, **kwargs: result(returncode=71, stderr=f"route: {error_text} SECRET"))
    route = next(item for item in macos.collect_macos("mac", "collector") if item.probe_id == "macos.route_ipv4")
    assert route.status == "denied"
    assert route.data == {"error_category": "permission_denied", "os_error": error_code, "returncode": 71}
    assert route.outcome == "unknown"
    assert "SECRET" not in route.model_dump_json()


_REMOTE_OUTPUT = """__OND_SECTION__:platform
Linux
6.8.0-31-generic
__OND_STATUS__:0
__OND_SECTION__:xray_version
Xray 25.10.15 (Xray, Penetrates Everything.) SECRET_BUILD_METADATA
SECRET_VERSION_FOOTER
__OND_VERSION_SOURCE__:running_process
__OND_VERSION_PID__:101
__OND_STATUS__:0
__OND_SECTION__:xray_service
LoadState=loaded
ActiveState=active
SubState=running
MainPID=101
MemoryCurrent=12000000
TasksCurrent=8
Environment=SECRET_AUTH
ExecStart=SECRET_ARGV
__OND_STATUS__:0
__OND_SECTION__:xui_service
LoadState=not-found
ActiveState=inactive
SubState=dead
__OND_STATUS__:1
__OND_SECTION__:xray_process
101 xray
__OND_STATUS__:0
__OND_SECTION__:tcp_listeners
LISTEN 0 4096 0.0.0.0:443 0.0.0.0:* users:(("xray",pid=101,fd=3))
LISTEN 0 128 [::]:22 [::]:* users:(("SECRET_PROCESS",pid=12,fd=3))
__OND_STATUS__:0
__OND_SECTION__:resources
load1=0.12
load5=0.24
load15=0.36
memory_total_kib=2097152
memory_available_kib=1048576
SECRET_ENV=SECRET_VALUE
__OND_STATUS__:0
"""


def test_vps_fixed_ssh_contract_and_filtered_snapshot(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return result(_REMOTE_OUTPUT, stderr="SECRET_STDERR")

    monkeypatch.setattr(vps, "run_command", fake_run)
    observations = list(vps.collect_vps("vps-1", "mac-1", ssh_host="test-vps", timeout=8, max_bytes=8192))
    argv, kwargs = calls[0]
    assert len(calls) == 1
    assert argv[-2:] == ["test-vps", vps.REMOTE_COMMAND]
    assert {"BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no", "ForwardAgent=no", "PermitLocalCommand=no", "ControlPath=none"} <= set(argv)
    assert kwargs == {"timeout": 8, "max_bytes": 8192}
    assert "timeout --signal=TERM --kill-after=1s 5s" in argv[-1]
    assert all(item.status == "completed" and item.outcome == "unknown" and item.requested_path == "management_ssh" and item.observed_path == "unknown" for item in observations)
    assert observations[1].data == {"version": "25.10.15", "source": "running_process", "process_pid": 101}
    assert observations[2].data["MainPID"] == 101
    assert observations[2].data["queried_unit"] == "xray.service"
    assert observations[3].data["queried_unit"] == "x-ui.service"
    assert observations[4].data["processes"] == [{"pid": 101, "name": "xray"}]
    assert observations[4].data["matching_process_found"] is True
    assert observations[5].data["listeners"] == [{"address": "0.0.0.0", "port": 443, "xray_owner_visible": True}, {"address": "::", "port": 22, "xray_owner_visible": False}]
    assert observations[6].data["load1"] == 0.12
    assert "SECRET" not in "".join(item.model_dump_json() for item in observations)


@pytest.mark.parametrize("host", ["-oProxyCommand=evil", "server name", "server\nname", "server;id", "user@server", ""])
def test_vps_rejects_non_alias_inputs(monkeypatch, host):
    monkeypatch.setattr(vps, "run_command", lambda *args, **kwargs: pytest.fail("must not run"))
    observations = list(vps.collect_vps("vps", "collector", ssh_host=host))
    assert [item.status for item in observations] == ["denied"]


@pytest.mark.parametrize("command_result,expected", [
    (result(status="timeout", returncode=-9, stderr="SECRET"), "timeout"),
    (result(returncode=255, stderr="Permission denied SECRET_AUTH"), "denied"),
    (result(returncode=255, stderr="Host key verification failed SECRET_HOST"), "denied"),
    (result(returncode=255, stderr="SECRET_CONNECTION_FAILURE"), "error"),
    (result(returncode=69, stderr="SECRET"), "unsupported"),
    (result(returncode=124, stderr="SECRET"), "timeout"),
])
def test_vps_transport_failures_do_not_claim_target_failure(monkeypatch, command_result, expected):
    monkeypatch.setattr(vps, "run_command", lambda *args, **kwargs: command_result)
    observations = list(vps.collect_vps("vps", "collector", ssh_host="test-vps"))
    assert len(observations) == 1
    assert observations[0].status == expected
    assert observations[0].outcome == "unknown"
    assert "SECRET" not in observations[0].model_dump_json()


def test_vps_missing_tools_and_absent_xray_are_distinct(monkeypatch):
    output = """__OND_SECTION__:xray_process
__OND_STATUS__:1
__OND_SECTION__:xray_service
__OND_STATUS__:unsupported
__OND_SECTION__:xray_version
__OND_STATUS__:unsupported
__OND_SECTION__:tcp_listeners
SECRET_INVALID_PARTIAL_OUTPUT
"""
    monkeypatch.setattr(vps, "run_command", lambda *args, **kwargs: result(output))
    observations = {item.probe_id: item for item in vps.collect_vps("vps", "collector", ssh_host="test-vps")}
    assert observations["vps.xray_process"].status == "completed"
    assert observations["vps.xray_process"].data["processes"] == []
    assert observations["vps.xray_process"].data["matching_process_found"] is False
    assert observations["vps.xray_process"].data["process_name_pattern"] == "xray|xray-linux-.*"
    assert observations["vps.xray_service"].status == "unsupported"
    assert observations["vps.xray_version"].status == "unsupported"
    assert observations["vps.tcp_listeners"].status == "error"
    assert observations["vps.platform"].status == "error"
    assert "SECRET" not in "".join(item.model_dump_json() for item in observations.values())


def test_version_parse_failure_does_not_emit_unrecognized_text(monkeypatch):
    monkeypatch.setattr(macos.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(macos, "run_command", lambda *args, **kwargs: result("ProductVersion: SECRET_VERSION"))
    platform = list(macos.collect_macos("mac", "collector"))[-1]
    assert platform.status == "error"
    assert "SECRET" not in platform.model_dump_json()
    monkeypatch.setattr(vps, "run_command", lambda *args, **kwargs: result("__OND_SECTION__:xray_version\nSECRET_VERSION\n__OND_STATUS__:0\n"))
    version = next(item for item in vps.collect_vps("vps", "collector", ssh_host="test-vps") if item.probe_id == "vps.xray_version")
    assert version.status == "error"
    assert "SECRET" not in version.model_dump_json()


def test_vps_xui_packaging_does_not_infer_xray_down_from_missing_unit(monkeypatch):
    output = """__OND_SECTION__:xray_process
987 xray-linux-amd6
__OND_STATUS__:0
__OND_SECTION__:xray_version
Xray 25.10.15 SECRET_BUILD
__OND_VERSION_SOURCE__:running_process
__OND_VERSION_PID__:987
__OND_STATUS__:0
__OND_SECTION__:xray_service
LoadState=not-found
ActiveState=inactive
SubState=dead
__OND_STATUS__:1
__OND_SECTION__:xui_service
LoadState=loaded
ActiveState=active
MainPID=100
__OND_STATUS__:0
__OND_SECTION__:tcp_listeners
LISTEN 0 4096 0.0.0.0:443 0.0.0.0:* users:(("xray-linux-amd6",pid=987,fd=3))
__OND_STATUS__:0
"""
    monkeypatch.setattr(vps, "run_command", lambda *args, **kwargs: result(output))
    observations = {item.probe_id: item for item in vps.collect_vps("vps", "collector", ssh_host="test-vps")}
    process = observations["vps.xray_process"]
    assert process.data["processes"] == [{"pid": 987, "name": "xray-linux-amd6"}]
    assert process.data["matching_process_found"] is True
    assert process.outcome == "unknown"
    assert observations["vps.xray_version"].data == {"version": "25.10.15", "source": "running_process", "process_pid": 987}
    unit = observations["vps.xray_service"]
    assert unit.status == "completed"
    assert unit.data["queried_unit"] == "xray.service"
    assert unit.data["LoadState"] == "not-found"
    assert unit.outcome == "unknown"
    assert observations["vps.xui_service"].data["queried_unit"] == "x-ui.service"
    assert observations["vps.xui_service"].data["LoadState"] == "loaded"
    assert observations["vps.tcp_listeners"].data["listeners"][0]["xray_owner_visible"] is True
    assert "SECRET" not in "".join(item.model_dump_json() for item in observations.values())
