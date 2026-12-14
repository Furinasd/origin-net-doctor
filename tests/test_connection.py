"""Synthetic fallback histories only. No client, production profile or network required."""

from datetime import datetime, timezone
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from origin_net_doctor import connection


NOW = 1_800_000_000
SECRET = "PRIVATE_SENTINEL"
FIRST, SECOND, RETIRED = (f"{SECRET}-{i}" for i in range(3))
TEST_URL = f"https://example.org/{SECRET}"


def line(delay=35, age=0):
    checked = datetime.fromtimestamp(NOW - age, timezone.utc).isoformat()
    return {"alive": delay > 0, "history": [{"time": checked, "delay": delay}]}


def auto_pair():
    return {
        connection.GROUP: {"type": "Fallback", "all": [FIRST, SECOND], "now": FIRST, "testUrl": TEST_URL},
        FIRST: line(), SECOND: line(52),
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    proxies = auto_pair()
    monkeypatch.setattr(connection, "OBSERVER", tmp_path)
    monkeypatch.setattr(connection, "_controller", lambda: proxies)
    monkeypatch.setattr(connection, "time", SimpleNamespace(time=lambda: NOW))
    return proxies, connection.ConnectionMonitor().snapshot


def test_monitor_only_reads_controller_state_and_keeps_raw_response_private(tmp_path, monkeypatch):
    raw = json.dumps({"proxies": auto_pair(), "secret": SECRET}).encode()
    socket = Mock()
    socket.getresponse.return_value = SimpleNamespace(status=200, read=BytesIO(raw).read)
    monkeypatch.setattr(connection, "_UnixHTTPConnection", lambda path, timeout: socket)
    monkeypatch.setattr(connection, "os", SimpleNamespace(getuid=lambda: 1234))
    monkeypatch.setattr(connection, "OBSERVER", tmp_path)
    monkeypatch.setattr(connection, "time", SimpleNamespace(time=lambda: NOW))
    result = connection.ConnectionMonitor().snapshot()
    socket.request.assert_called_once_with("GET", "/proxies")
    socket.close.assert_called_once()
    assert result["status"] == "healthy"
    assert SECRET not in json.dumps(result) and not list(tmp_path.iterdir())


@pytest.mark.parametrize("global_prefix", [["DIRECT"], []])
def test_legacy_pair_follows_the_managed_selector_only(client, tmp_path, global_prefix):
    proxies, snapshot = client
    names = [FIRST, SECOND, RETIRED]
    observer = {"time": NOW, "nodes": dict.fromkeys(names), "selected": RETIRED, "message": SECRET}
    path = tmp_path / "status.json"
    path.write_text(json.dumps(observer))
    original = path.read_bytes()
    del proxies[connection.GROUP]
    proxies.update({
        "GLOBAL": {"type": "Selector", "all": [*global_prefix, "Auto", *names], "now": SECOND},
        "Other": {"type": "Fallback", "all": [FIRST, SECOND], "now": SECOND},
        "Auto": {"type": "Fallback", "all": names, "now": FIRST},
        RETIRED: line(),
    })
    assert snapshot()["status"] == "unavailable"
    proxies["Managed"] = {"type": "Selector", "all": ["Auto", *names], "now": "Auto"}
    result = snapshot()
    assert result["source"] == "observer" and result["observer_active"]
    assert result["status"] == "healthy" and result["selected"] == "primary"
    assert set(result["routes"]) == {"primary", "secondary"}
    assert SECRET not in json.dumps(result)

    proxies["Managed"]["now"] = SECOND
    result = snapshot()
    assert (result["mode"], result["status"], result["selected"]) == ("pinned", "manual", "secondary")
    assert not result["changes"]
    proxies["Managed"]["now"] = "Auto"
    proxies["Auto"]["now"] = SECOND
    assert not snapshot()["changes"]
    proxies["Auto"]["now"] = RETIRED
    result = snapshot()
    assert result["status"] == "unknown" and result["selected"] is None
    assert SECRET not in json.dumps(result)
    assert path.read_bytes() == original


def test_both_failed_is_offline_even_when_controller_still_selects_first(client):
    proxies, snapshot = client
    proxies[FIRST] = line(0)
    proxies[SECOND] = line(0)
    result = snapshot()
    assert result["status"] == "offline"
    assert all(route["alive"] is False and route["ms"] is None for route in result["routes"].values())
    assert not result["changes"]


def test_only_the_fallback_target_decides_line_health(client):
    proxies, snapshot = client
    proxies[FIRST]["extra"] = {TEST_URL: line(0), "other": line(3)}
    proxies[SECOND] = {**line(0), "extra": {TEST_URL: line(42)}}
    proxies[connection.GROUP]["now"] = SECOND
    result = snapshot()
    assert result["status"] == "degraded"
    assert result["routes"]["primary"]["alive"] is False
    assert result["routes"]["secondary"] == {"alive": True, "ms": 42, "time": NOW}
    del proxies[FIRST]["extra"][TEST_URL]
    assert snapshot()["routes"]["primary"]["alive"] is None


def test_cold_start_and_expired_measurements_do_not_show_success(client, tmp_path):
    proxies, snapshot = client
    proxies[FIRST] = {"alive": True, "history": []}
    result = snapshot()
    assert result["status"] == "unknown" and result["updated_at"] is None
    proxies[FIRST] = line(age=connection.MAX_AGE + 1)
    result = snapshot()
    assert result["status"] == "stale" and result["routes"]["primary"]["alive"] is None
    assert result["updated_at"] == NOW - connection.MAX_AGE - 1
    proxies.clear()
    assert snapshot()["status"] == "unavailable"
    (tmp_path / "status.json").write_text(json.dumps({"time": NOW - connection.MAX_AGE - 1}))
    result = snapshot()
    assert result["status"] == "stale" and not result["observer_active"]


@pytest.mark.parametrize("stamp", [SECRET, {"private": SECRET}, float("inf")])
def test_malformed_observer_time_cannot_escape_into_the_api(client, tmp_path, stamp):
    proxies, snapshot = client
    proxies.clear()
    (tmp_path / "status.json").write_text(json.dumps({"time": stamp}))
    result = snapshot()
    assert SECRET not in json.dumps(result, allow_nan=False)
    assert result["updated_at"] is None and not result["observer_active"]


def test_switch_and_recovery_are_recorded_once_without_private_names(client):
    proxies, snapshot = client
    assert snapshot()["changes"] == []
    proxies[FIRST] = line(0)
    proxies[connection.GROUP]["now"] = SECOND
    switch = {"time": NOW, "to": "secondary"}
    assert snapshot()["changes"] == [switch]
    assert snapshot()["changes"] == [switch]
    proxies[FIRST] = line()
    proxies[connection.GROUP]["now"] = FIRST
    result = snapshot()
    assert result["changes"] == [{"time": NOW, "to": "primary"}, switch]
    assert SECRET not in json.dumps(result)


@pytest.mark.parametrize("gap", ["manual", "unavailable", "offline"])
def test_do_not_infer_a_switch_across_unobserved_or_pinned_periods(client, monkeypatch, gap):
    proxies, snapshot = client
    assert snapshot()["status"] == "healthy"
    if gap == "manual":
        proxies[connection.GROUP].update(fixed=SECOND, now=SECOND)
    elif gap == "offline":
        proxies.update({FIRST: line(0), SECOND: line(0)})
    else:
        def disconnected():
            raise ConnectionRefusedError(SECRET)

        monkeypatch.setattr(connection, "_controller", disconnected)
    result = snapshot()
    assert result["status"] == gap and result["changes"] == []
    assert SECRET not in json.dumps(result)
    proxies.update(auto_pair())
    proxies[connection.GROUP]["now"] = SECOND
    monkeypatch.setattr(connection, "_controller", lambda: proxies)
    result = snapshot()
    assert result["selected"] == "secondary" and result["changes"] == []


def test_check_connection_only_tests_fixed_targets_and_returns_safe_fields(monkeypatch):
    urls = []

    def probe(subject, host, *, url, expected_status, timeout):
        assert subject == host == "local" and expected_status == [204] and timeout == 5
        urls.append(url)
        return SimpleNamespace(status="completed" if "gstatic" in url else "timeout",
                               outcome="success", duration_ms=46, message=SECRET, data={"address": SECRET})

    monkeypatch.setattr(connection, "probe_http", probe)
    result = connection.check_connection()
    assert sorted(urls) == ["https://cp.cloudflare.com/generate_204", "https://www.gstatic.com/generate_204"]
    assert set(result) == {"time", "checks"}
    assert result["checks"] == [{"name": "Google", "ms": 46, "outcome": "success"},
                                {"name": "Cloudflare", "ms": 46, "outcome": "unknown"}]
    assert SECRET not in json.dumps(result)


def test_pair_must_not_claim_switching_when_the_controlling_group_is_pinned(client):
    proxies, snapshot = client
    proxies['Control'] = {'type': 'Selector', 'all': [connection.GROUP, FIRST, SECOND], 'now': SECOND}
    result = snapshot()
    assert result['status'] == 'manual' and result['selected'] == 'secondary'
    proxies['Control']['now'] = connection.GROUP
    result = snapshot()
    assert result['status'] == 'healthy' and result['selected'] == 'primary'
    assert result['changes'] == []


def test_nested_fallback_preserves_second_target_and_manual_override(client):
    proxies, snapshot = client
    second_url = 'https://example.org/alternate'
    proxies[connection.GROUP].update(all=[connection.CHECK, FIRST, SECOND], now=connection.CHECK)
    proxies[connection.CHECK] = {'type':'Fallback', 'testUrl':second_url,
                                 'all':[FIRST, SECOND], 'now':SECOND}
    proxies[FIRST] = {'extra':{TEST_URL:line(0), second_url:line(0)}}
    proxies[SECOND] = {'extra':{TEST_URL:line(0), second_url:line(70)}}
    live = snapshot()
    assert (live['selected'], live['status']) == ('secondary', 'degraded')
    assert live['routes']['secondary']['ms'] == 70
    assert SECRET not in json.dumps(live)
    proxies[connection.CHECK]['fixed'] = SECOND
    assert snapshot()['status'] == 'manual'
    proxies[SECOND]['extra'][second_url] = line(0)
    assert snapshot()['status'] == 'offline'
    proxies[connection.CHECK]['all'].reverse()
    assert snapshot()['status'] == 'unknown'
