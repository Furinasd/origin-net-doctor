from datetime import timedelta

from origin_net_doctor.analysis import compare_sessions, session_insights, summarize_session
from origin_net_doctor.models import Observation, Session, Subject


def session(**values):
    return Session(case_id="case", objective="Compare connections", collector_host_id=values.pop("collector_host_id", "desktop"),
                   subjects=[Subject(id="desktop", platform="macos"), Subject(id="server", platform="linux")],
                   status=values.pop("status", "complete"), **values)


def observation(probe="macos.proxy", **values):
    return Observation(probe_id=probe, subject_id=values.pop("subject_id", "desktop"), collector_host_id="desktop",
                       status=values.pop("status", "completed"), **values)


def request(url, outcome="success", code=200, **values):
    return observation("http.request", outcome=outcome, requested_path="no_explicit_proxy",
                       data={"url": url, "http_code": code, "method": "GET", "address_family": "auto",
                             "expected_status": [200], "resolver": "curl_build_default"}, **values)


def test_summary_and_insights_do_not_treat_passive_collection_as_health():
    current = session()
    current.completed_at = current.started_at + timedelta(seconds=2)
    passive = observation(data={"settings": {"HTTPEnable": 0}})
    pending = observation("mihomo.version", status="denied")
    evidence = [passive, pending, request("https://one.example/"), request("https://two.example/", "failure", 503)]
    summary = summarize_session(current, evidence)
    assert summary["request_count"] == 2
    assert summary["passed_requests"] == summary["failed_requests"] == 1
    assert summary["duration_ms"] == 2000
    assert summary["probe_status_counts"] == {"completed": 3, "denied": 1}
    insights = session_insights(evidence)
    assert any(pending.evidence_id in item["evidence_ids"] for item in insights if item["level"] == "warning")
    assert not any(item["level"] == "success" for item in session_insights([passive]))


def test_configuration_diff_preserves_false_values_and_ignores_process_noise():
    before, after = session(), session()
    old = [observation(data={"settings": {"HTTPEnable": 0}, "scope": "global", "returncode": 0}),
           observation("vps.xray_service", subject_id="server", data={"queried_unit": "xray.service", "LoadState": "loaded", "ActiveState": "active", "MainPID": 10})]
    new = [observation(data={"settings": {"HTTPEnable": 1}, "scope": "global", "returncode": 0}),
           observation("vps.xray_service", subject_id="server", data={"queried_unit": "xray.service", "LoadState": "loaded", "ActiveState": "active", "MainPID": 90})]
    result = compare_sessions(before, old, after, new)
    assert result["compatible"]
    assert result["changes"] == [{"subject_id": "desktop", "probe_id": "macos.proxy", "field": "settings.HTTPEnable", "before": 0, "after": 1}]


def test_http_pairing_uses_target_and_conditions_not_row_order():
    old = [request("https://one.example/"), request("https://two.example/")]
    new = [request("https://two.example/", "failure", 503), request("https://one.example/")]
    result = compare_sessions(session(), old, session(), new)
    assert len(result["request_changes"]) == 1
    change = result["request_changes"][0]
    assert change["target"].startswith("https://two.example/")
    assert change["before"]["evidence_id"] == old[1].evidence_id
    assert change["after"]["outcome"] == "failure"
    new[0].data["address_family"] = "ipv4"
    changed_conditions = compare_sessions(session(), old, session(), new)
    assert changed_conditions["request_changes"] == []
    assert any("请求条件" in note for note in changed_conditions["notes"])


def test_incomplete_and_missing_fields_are_not_inferred_as_changes():
    old = [observation(data={"settings": {"HTTPEnable": 1, "HTTPPort": 7897}}), observation("macos.dns", data={"resolvers": []})]
    new = [observation(data={"settings": {"HTTPEnable": 1}}), observation("macos.dns", status="denied")]
    result = compare_sessions(session(), old, session(status="partial"), new)
    assert result["compatible"]
    assert result["changes"] == []
    assert any("字段覆盖不同" in note for note in result["notes"])
    assert any("采集不完整" in note for note in result["notes"])


def test_different_collector_does_not_match_same_alias():
    old = [request("https://one.example/")]
    new = [request("https://one.example/", "failure", 502)]
    result = compare_sessions(session(), old, session(collector_host_id="other-host"), new)
    assert result["compatible"] is False
    assert result["changes"] == result["request_changes"] == []
    assert "不同主机" in result["notes"][0]


def test_duplicate_same_target_requests_are_not_arbitrarily_paired():
    result = compare_sessions(session(), [request("https://one.example/"), request("https://one.example/")],
                              session(), [request("https://one.example/", "failure", 502)])
    assert result["compatible"] is False
    assert result["request_changes"] == []
    assert any("重复" in note for note in result["notes"])


def test_proxy_request_comparison_requires_the_same_known_endpoint():
    old = request("https://one.example/", "failure", 502)
    new = request("https://one.example/")
    old.requested_path = new.requested_path = "explicit_proxy"
    old.data["proxy"] = new.data["proxy"] = "http://127.0.0.1:7897"
    same_proxy = compare_sessions(session(), [old], session(), [new])
    assert same_proxy["compatible"] and len(same_proxy["request_changes"]) == 1

    new.data["proxy"] = "http://127.0.0.1:7898"
    different_proxies = compare_sessions(session(), [old], session(), [new])
    assert not different_proxies["compatible"]
    assert different_proxies["request_changes"] == []
    assert any("请求条件" in note for note in different_proxies["notes"])

    del old.data["proxy"]
    del new.data["proxy"]
    legacy = compare_sessions(session(), [old], session(), [new])
    assert not legacy["compatible"]
    assert legacy["request_changes"] == []
    assert any("缺少代理地址" in note for note in legacy["notes"])
