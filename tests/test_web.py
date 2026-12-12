from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import sys
import threading
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from origin_net_doctor.models import Session, Subject
from origin_net_doctor.store import create_session
from origin_net_doctor.web import Workbench, make_server


@contextmanager
def app_server(tmp_path):
    app = Workbench(tmp_path)
    server = make_server(app, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield app, server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        app.close()


def request(port, method, path, data=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    standard = {"Content-Type": "application/json", "X-OND-Request": "local-ui"}
    standard.update(headers or {})
    connection.request(method, path, json.dumps(data) if data is not None else None, standard)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, body


def complete_job(port, job):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        status, payload = request(port, "GET", f"/api/jobs/{job['id']}")
        assert status == 200
        current = json.loads(payload)
        if current["status"] in {"complete", "error"}:
            assert current["status"] == "complete", current
            return current["result"]
        sleep(0.02)
    raise AssertionError("Local job did not finish")


def test_workbench_api_runs_measured_lab_flow_and_exports(tmp_path):
    with app_server(tmp_path) as (app, port):
        status, payload = request(port, "GET", "/api/bootstrap")
        assert status == 200 and len(json.loads(payload)["scenarios"]) == 2
        status, payload = request(port, "POST", "/api/labs", {"scenario_id": "proxy_route"})
        assert status == 202
        experiment = complete_job(port, json.loads(payload))["experiment"]
        assert experiment["observations"][-1]["data"]["http_code"] == 502
        for action in ("investigate", "repair"):
            status, payload = request(port, "POST", f"/api/labs/{experiment['id']}/{action}", {})
            assert status == 202
            experiment = complete_job(port, json.loads(payload))["experiment"]
        assert experiment["phase"] == "restored" and experiment["verification"]["success"]
        status, report = request(port, "GET", f"/api/labs/{experiment['id']}/report")
        assert status == 200
        assert experiment["verification"]["after_evidence_id"].encode() in report
        assert b"PRIVATE" not in report


def test_settings_and_scan_history_use_real_saved_records(tmp_path):
    with app_server(tmp_path) as (_, port):
        config = {"case_id": "request-test", "objective": "Check one local request",
                  "collector_host_id": "desktop", "subjects": [{"id": "desktop", "platform": "linux"}],
                  "targets": [{"kind": "http", "subject_id": "desktop", "url": "http://127.0.0.1:1"}],
                  "timeout_seconds": 0.2}
        assert request(port, "PUT", "/api/config", config)[0] == 200
        status, payload = request(port, "POST", "/api/scans", {})
        assert status == 202
        session_id = complete_job(port, json.loads(payload))["session_id"]
        status, payload = request(port, "GET", f"/api/sessions/{session_id}")
        detail = json.loads(payload)
        assert status == 200 and detail["summary"]["failed_requests"] == 1
        assert detail["evidence"][0]["outcome"] == "failure"
        assert request(port, "POST", "/api/baseline", {"session_id": session_id})[0] == 200
        status, payload = request(port, "GET", f"/api/compare?before={session_id}&after={session_id}")
        assert status == 200 and json.loads(payload)["changes"] == []
        assert (tmp_path / "sessions" / session_id / "report.md").is_file()


def test_local_api_rejects_cross_site_actions_and_credentials(tmp_path):
    with app_server(tmp_path) as (_, port):
        assert request(port, "POST", "/api/scans", {}, {"Origin": "https://untrusted.example"})[0] == 403
        assert request(port, "GET", "/api/bootstrap", headers={"Host": "untrusted.example"})[0] == 403
        assert request(port, "POST", "/api/scans", {}, {"X-OND-Request": ""})[0] == 403
        config = {"case_id": "test", "objective": "test", "collector_host_id": "local", "subjects": [{"id": "local"}],
                  "targets": [{"kind": "mihomo", "subject_id": "local", "controller": "http://user:PRIVATE_SENTINEL@127.0.0.1"}]}
        status, payload = request(port, "PUT", "/api/config", config)
        assert status == 400 and b"PRIVATE_SENTINEL" not in payload
        assert not (tmp_path / "config.json").exists()


def test_connection_api_accepts_only_local_fixed_checks(tmp_path, monkeypatch):
    checks = []

    def check_connection():
        checks.append(True)
        return {"tested": True}

    monkeypatch.setitem(sys.modules, "origin_net_doctor.connection", SimpleNamespace(
        connection_snapshot=lambda: {"tested": False}, check_connection=check_connection))
    with app_server(tmp_path) as (_, port):
        status, payload = request(port, "GET", "/api/connection")
        assert status == 200 and json.loads(payload) == {"tested": False}
        path = "/api/connection/check"
        assert request(port, "POST", path, {"url": "https://example.org"})[0] == 400
        assert request(port, "POST", path, [], {})[0] == 400
        assert request(port, "POST", path, {}, {"Origin": "https://untrusted.example"})[0] == 403
        assert checks == []
        status, payload = request(port, "POST", path, {})
        assert status == 200 and json.loads(payload) == {"tested": True}
        assert checks == [True]


def test_recording_is_bounded_persistent_and_keeps_failed_requests(tmp_path):
    with app_server(tmp_path) as (_, port):
        config = {"case_id": "intermittent", "objective": "Capture failed requests", "collector_host_id": "host",
                  "subjects": [{"id": "host"}], "targets": [{"kind": "http", "subject_id": "host", "url": "http://127.0.0.1:1"}], "timeout_seconds": 0.1}
        assert request(port, "PUT", "/api/config", config)[0] == 200
        status, payload = request(port, "POST", "/api/recordings", {"duration_seconds": 1, "interval_seconds": 1})
        assert status == 202
        result = complete_job(port, json.loads(payload))
        assert len(result["session_ids"]) == 1
        recording = json.loads(request(port, "GET", "/api/bootstrap")[1])["recordings"][0]
        assert recording["status"] == "complete" and recording["failed_requests"] == 1
    reopened = Workbench(tmp_path)
    try:
        assert reopened.bootstrap()["recordings"][0] == recording
        assert reopened.summaries()[0]["id"] == result["session_ids"][0]
    finally:
        reopened.close()


def test_recording_stop_is_prompt_and_boundary_rejects_unbounded_input(tmp_path):
    with app_server(tmp_path) as (_, port):
        assert request(port, "POST", "/api/recordings", {"duration_seconds": 3601})[0] == 400
        config = {"case_id": "stop", "objective": "Stop recording", "collector_host_id": "host",
                  "subjects": [{"id": "host"}], "targets": [{"kind": "http", "subject_id": "host", "url": "http://127.0.0.1:1"}], "timeout_seconds": 0.1}
        request(port, "PUT", "/api/config", config)
        status, payload = request(port, "POST", "/api/recordings", {"duration_seconds": 3600, "interval_seconds": 300})
        job = json.loads(payload)
        assert status == 202
        assert request(port, "POST", "/api/scans", {})[0] == 409
        assert request(port, "POST", f"/api/jobs/{job['id']}/stop", {})[0] == 200
        complete_job(port, job)
        assert json.loads(request(port, "GET", "/api/bootstrap")[1])["recordings"][0]["status"] == "stopped"


def test_initial_recording_write_failure_leaves_no_running_task(tmp_path, monkeypatch):
    calls = []

    def disk_full(path, text):
        calls.append(path)
        raise OSError("PRIVATE_SENTINEL")

    monkeypatch.setattr("origin_net_doctor.web.write_private", disk_full)
    with app_server(tmp_path) as (app, port):
        status, payload = request(port, "POST", "/api/recordings", {})
        assert status == 202
        app.executor.submit(lambda: None).result(timeout=5)
        status, payload = request(port, "GET", "/api/bootstrap")
        assert status == 200 and b"PRIVATE_SENTINEL" not in payload
        result = json.loads(payload)
        assert len(calls) == 1
        assert result["recordings"] == []
        job = result["jobs"][0]
        assert job["status"] == job["progress"]["status"] == "error"
        assert job["progress"]["completed_at"] and "OSError" in job["error"]


@pytest.mark.parametrize("file,content", [
    ("session.json", b'{"PRIVATE_SENTINEL":'),
    ("evidence/broken.json", b'{"probe_id":"PRIVATE_SENTINEL"}'),
    ("evidence/broken.json", b"\xffPRIVATE_SENTINEL"),
])
def test_bad_history_is_reported_and_other_sessions_remain_available(tmp_path, file, content):
    with app_server(tmp_path) as (app, port):
        for case in ("valid", "broken"):
            session = Session(case_id=case, objective=case, collector_host_id="local",
                              subjects=[Subject(id="local")], status="complete")
            directory = create_session(app.sessions_dir, session)
            if case == "valid":
                valid_id = session.session_id
        damaged = directory / file
        damaged.write_bytes(content)
        status, payload = request(port, "GET", "/api/bootstrap")
        assert status == 200 and b"PRIVATE_SENTINEL" not in payload
        data = json.loads(payload)
        assert data["unreadable_sessions"] == 1
        assert [s["id"] for s in data["sessions"]] == [valid_id]
        assert json.loads(request(port, "GET", "/api/sessions")[1]) == data["sessions"]
        assert request(port, "GET", f"/api/sessions/{valid_id}")[0] == 200
        status, report = request(port, "GET", f"/api/sessions/{valid_id}/report")
        assert status == 200 and valid_id.encode() in report
        assert (app.sessions_dir / valid_id / "report.md").read_bytes() == report
        for suffix in ("", "/report"):
            status, payload = request(port, "GET", f"/api/sessions/{session.session_id}{suffix}")
            assert status == 422 and b"PRIVATE_SENTINEL" not in payload
            assert "原文件" in json.loads(payload)["error"]
        assert damaged.read_bytes() == content
        assert not (directory / "report.md").exists()
