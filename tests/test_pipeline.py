from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import stat
import selectors
import sys
import threading
from time import monotonic, sleep

from pydantic import ValidationError
import pytest
from typer.testing import CliRunner

from origin_net_doctor.cli import app, run_snapshot
from origin_net_doctor.config import SnapshotConfig
from origin_net_doctor.execution import run_command
from origin_net_doctor.models import Observation, Session, Subject
from origin_net_doctor.store import create_session, read_session, save_observation, save_report


@contextmanager
def http_server(code=204):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(code)
            self.send_header("Set-Cookie", "PRIVATE_SENTINEL")
            self.end_headers()
            self.wfile.write(b"PRIVATE_SENTINEL")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def settings(targets, **extra):
    return SnapshotConfig.model_validate({
        "case_id": "generic-intermittent-connectivity", "objective": "Observe multiple subjects",
        "collector_host_id": "desktop", "subjects": [{"id": "desktop", "platform": "linux"},
                                                      {"id": "phone", "platform": "android"}],
        "targets": targets, **extra,
    })


def test_multi_subject_partial_snapshot_and_report(tmp_path, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    with http_server() as url:
        config = settings([{"kind": "http", "subject_id": "desktop", "url": url},
                           {"kind": "mihomo", "subject_id": "phone"}])
        session, directory = run_snapshot(config, tmp_path)
    saved, evidence = read_session(directory)
    assert session.status == saved.status == "partial"
    assert len(evidence) == 2
    assert evidence[0].subject_id == "phone"  # Passive capture precedes active probes.
    assert evidence[0].status == "unsupported"
    assert evidence[1].outcome == "success"
    assert evidence[1].observed_path == "unknown"
    assert evidence[1].requested_path == "no_explicit_proxy"
    for path in directory.rglob("*"):
        if path.is_file():
            assert "PRIVATE_SENTINEL" not in path.read_text()
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    report = save_report(directory)
    assert "phone" in report.read_text() and "desktop" in report.read_text()


def test_failed_http_response_is_completed_measurement(tmp_path):
    with http_server(503) as url:
        session, directory = run_snapshot(settings([{"kind": "http", "subject_id": "desktop", "url": url}]), tmp_path)
    _, evidence = read_session(directory)
    assert session.status == "complete"
    assert evidence[0].status == "completed" and evidence[0].outcome == "failure"
    assert evidence[0].data["http_code"] == 503


def test_explicit_proxy_endpoint_is_saved_with_request_evidence(tmp_path):
    with http_server() as proxy:
        config = settings([{"kind": "http", "subject_id": "desktop",
                            "url": "http://target.invalid/resource", "proxy": proxy}])
        _, directory = run_snapshot(config, tmp_path)
    _, evidence = read_session(directory)
    assert evidence[0].requested_path == "explicit_proxy"
    assert evidence[0].data["proxy"] == proxy
    assert evidence[0].outcome == "success"
    assert "PRIVATE_SENTINEL" not in evidence[0].model_dump_json()


@pytest.mark.parametrize("target", [
    {"kind": "http", "subject_id": "phone", "url": "https://example.com/"},
    {"kind": "macos", "subject_id": "phone"},
    {"kind": "mihomo", "subject_id": "undeclared"},
])
def test_does_not_attribute_local_request_to_remote_device(target):
    with pytest.raises(ValidationError):
        settings([target])


@pytest.mark.parametrize("url", [
    "https://user:PRIVATE_SENTINEL@example.com/", "https://example.com/?token=PRIVATE_SENTINEL",
    "https://example.com:PRIVATE_SENTINEL/", "https://[PRIVATE_SENTINEL]/",
])
def test_invalid_url_never_echoes_input(url, tmp_path):
    result = CliRunner().invoke(app, ["probe", "--url", url, "--output-dir", str(tmp_path)])
    assert result.exit_code == 2
    assert "PRIVATE_SENTINEL" not in result.output
    assert not list(tmp_path.iterdir())


def test_invalid_discriminator_never_echoes_input(tmp_path):
    config = tmp_path / "input.json"
    config.write_text(json.dumps({"case_id": "test", "objective": "test", "collector_host_id": "local",
                                 "subjects": [{"id": "local"}],
                                 "targets": [{"kind": "PRIVATE_SENTINEL", "subject_id": "local"}]}))
    result = CliRunner().invoke(app, ["snapshot", "--config", str(config)])
    assert result.exit_code == 2
    assert "PRIVATE_SENTINEL" not in result.output


def test_missing_credential_is_evidence_not_unauthenticated_retry(tmp_path, monkeypatch):
    monkeypatch.delenv("OND_TEST_SECRET", raising=False)
    config = settings([{"kind": "mihomo", "subject_id": "phone", "secret_env": "OND_TEST_SECRET", "controller": "http://127.0.0.1:1"}])
    session, directory = run_snapshot(config, tmp_path)
    _, evidence = read_session(directory)
    assert session.status == "partial" and evidence[0].status == "denied"
    assert len(evidence) == 1


def test_cli_end_to_end_and_offline_rebuild(tmp_path):
    runner = CliRunner()
    with http_server() as url:
        result = runner.invoke(app, ["probe", "--url", url, "--subject", "workstation", "--output-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    output = json.loads(result.stdout)
    report = runner.invoke(app, ["report", output["directory"]])
    assert report.exit_code == 0
    assert Path(output["report"]).is_file()


def test_timeout_kills_child_holding_output_open():
    start = monotonic()
    result = run_command([sys.executable, "-c", "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])"], timeout=0.2, max_bytes=1024)
    assert result.status == "timeout"
    assert monotonic() - start < 2


def test_output_limit_stops_producer():
    result = run_command([sys.executable, "-c", "import os;\nwhile True: os.write(1,b'x'*4096)"], timeout=2, max_bytes=1024)
    assert result.status == "error"
    assert len(result.stdout) + len(result.stderr) <= 1024


def test_unavailable_command_is_not_target_failure():
    result = run_command(["/nonexistent/ond-test-command"], timeout=1, max_bytes=1024)
    assert result.status == "unsupported"


def test_cancel_cleans_child_after_command_parent_exits(tmp_path, monkeypatch):
    marker = tmp_path / "child-survived"
    child = "import time,pathlib;time.sleep(0.6);pathlib.Path(" + repr(str(marker)) + ").write_text('alive')"
    parent = "import subprocess,sys;subprocess.Popen([sys.executable,'-c'," + repr(child) + "])"

    class InterruptSelector(selectors.DefaultSelector):
        def select(self, timeout=None):
            sleep(0.2)  # The command parent exits while its child retains the pipes.
            raise KeyboardInterrupt

    monkeypatch.setattr(selectors, "DefaultSelector", InterruptSelector)
    with pytest.raises(KeyboardInterrupt):
        run_command([sys.executable, "-c", parent], timeout=3, max_bytes=1024)
    sleep(0.7)
    assert not marker.exists()


def test_evidence_survives_stale_index_and_schema_is_checked(tmp_path):
    session = Session(case_id="test", objective="test", collector_host_id="desktop", subjects=[Subject(id="desktop")])
    directory = create_session(tmp_path, session)
    observation = Observation(probe_id="test", subject_id="desktop", collector_host_id="desktop", status="completed")
    save_observation(directory, observation)
    _, evidence = read_session(directory)
    assert evidence[0].evidence_id == observation.evidence_id
    with pytest.raises(FileExistsError):
        save_observation(directory, observation)
    payload = json.loads((directory / "session.json").read_text())
    payload["schema_version"] = "2.0"
    (directory / "session.json").write_text(json.dumps(payload))
    with pytest.raises(ValidationError):
        read_session(directory)
