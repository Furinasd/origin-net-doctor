"""A same-origin, loopback-only workbench for the local diagnostic engine."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import mimetypes
from pathlib import Path
import platform
import re
import threading
from time import monotonic
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import __version__
from .analysis import compare_sessions, session_insights, summarize_session
from .config import SnapshotConfig
from .lab import LabManager
from .models import utc_now
from .store import markdown_report, read_session, write_private

_ID = re.compile(r"[0-9a-f]{32}")
WEB_ROOT = Path(__file__).parent / "web_dist"
log = logging.getLogger(__name__)


class APIError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class RecordingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_seconds: int = Field(default=300, ge=1, le=3600, strict=True)
    interval_seconds: int = Field(default=15, ge=1, le=300, strict=True)


def default_config() -> SnapshotConfig:
    targets = [{"kind": "http", "subject_id": "workstation", "url": "https://www.gstatic.com/generate_204", "expected_status": [204]}]
    if platform.system() == "Darwin":
        targets.insert(0, {"kind": "macos", "subject_id": "workstation"})
    return SnapshotConfig.model_validate({
        "case_id": "connectivity-check", "objective": "检查当前配置设备与应用连接",
        "collector_host_id": "workstation", "subjects": [{"id": "workstation", "platform": platform.system().lower()}],
        "targets": targets,
    })


def experiment_report(experiment: dict) -> str:
    lines = ["# Origin Net Doctor · 隔离故障调查", "", f"实验：{experiment['title']}",
             f"ID：{experiment['id']}", f"阶段：{experiment['phase']}",
             "范围：本工具创建的 loopback 服务；不代表生产网络或真实设备故障已解决。", ""]
    for step in experiment["steps"]:
        lines.extend([f"## {step['title']}", "", step["detail"], "",
                      "证据：" + ", ".join(step["evidence_ids"]), ""])
    lines.extend(["## 原始测量记录（允许字段）", ""])
    for item in experiment["observations"]:
        lines.extend([f"### {item['probe_id']}", "",
                      f"证据 ID：{item['evidence_id']} · 结果：{item['outcome']}", ""])
        lines.extend("    " + line for line in json.dumps(item["data"], ensure_ascii=False, indent=2).splitlines())
        lines.append("")
    return "\n".join(lines)


class Workbench:
    def __init__(self, data_dir: Path, config_path: Path | None = None):
        self.data_dir = data_dir
        data_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir = data_dir / "sessions"
        self.sessions_dir.mkdir(exist_ok=True)
        self.config_path = config_path or data_dir / "config.json"
        self.config = SnapshotConfig.model_validate_json(self.config_path.read_text()) if self.config_path.exists() else default_config()
        state_path = data_dir / "workbench.json"
        self.baseline_id = json.loads(state_path.read_text())["baseline_id"] if state_path.exists() else None
        self.lab = LabManager(data_dir / "labs")
        self.lab_lock = threading.RLock()
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.recording_stop = threading.Event()
        self.recordings_dir = data_dir / "recordings"
        self.recordings_dir.mkdir(exist_ok=True)
        self.recordings = {}
        for path in self.recordings_dir.glob("*.json"):
            recording = json.loads(path.read_text())
            if recording["status"] == "running":
                recording["status"] = "interrupted"
                write_private(path, json.dumps(recording, ensure_ascii=False))
            self.recordings[recording["id"]] = recording
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ond-task")

    def close(self):
        self.recording_stop.set()
        self.executor.shutdown(wait=True)
        self.lab.close()

    def session(self, session_id: str):
        if not isinstance(session_id, str) or not _ID.fullmatch(session_id):
            raise APIError(404, "找不到这条诊断记录。")
        directory = self.sessions_dir / session_id
        if not (directory / "session.json").is_file():
            raise APIError(404, "找不到这条诊断记录。")
        try:
            return read_session(directory)
        except (ValidationError, UnicodeDecodeError):
            raise APIError(422, "这条诊断记录或证据格式有误，无法读取。原文件已保留。") from None

    def _history(self):
        rows = []
        unreadable = 0
        for path in self.sessions_dir.glob("*/session.json"):
            try:
                session, evidence = read_session(path.parent)
            except (ValidationError, UnicodeDecodeError):
                unreadable += 1
                continue
            rows.append(summarize_session(session, evidence))
        rows.sort(key=lambda item: item["started_at"], reverse=True)
        return rows, unreadable

    def summaries(self):
        rows, unreadable = self._history()
        if unreadable:
            log.warning("Skipped %d unreadable diagnostic sessions", unreadable)
        return rows

    def bootstrap(self):
        with self.lock:
            config = self.config.model_dump(mode="json")
            jobs = deepcopy(list(self.jobs.values()))
            recordings = deepcopy(sorted(self.recordings.values(), key=lambda item: item["started_at"], reverse=True))
        with self.lab_lock:
            labs = self.lab.list()
        sessions, unreadable = self._history()
        return {"config": config, "sessions": sessions, "unreadable_sessions": unreadable, "labs": labs,
                "scenarios": self.lab.scenarios(), "baseline_id": self.baseline_id, "jobs": jobs, "recordings": recordings,
                "capabilities": {"platform": platform.system(), "version": __version__, "local_only": True}}

    def submit(self, kind: str, action, progress=None) -> dict:
        with self.lock:
            if any(job["status"] in {"queued", "running"} for job in self.jobs.values()):
                raise APIError(409, "已有任务正在执行，请待它完成后再继续。")
            if kind == "record":
                self.recording_stop.clear()
            job = {"id": uuid4().hex, "kind": kind, "status": "queued", "created_at": utc_now().isoformat(), "result": None, "error": None}
            if progress is not None:
                job["progress"] = progress
            self.jobs[job["id"]] = job
            # Keep task metadata bounded; durable evidence lives in session/lab files.
            if len(self.jobs) > 30:
                del self.jobs[next(iter(self.jobs))]

        def work():
            with self.lock:
                job["status"] = "running"
            return action()

        def finish(future):
            error = future.exception()
            with self.lock:
                if error is None:
                    job.update(status="complete", result=future.result())
                else:
                    # Task failures are visible; never convert a failed operation into success.
                    if kind == "record" and progress["status"] != "error":
                        progress.update(status="error", completed_at=utc_now().isoformat())
                    job.update(status="error", error=str(error) if isinstance(error, APIError) else f"任务未完成（{type(error).__name__}），已保留现有证据。")
                    log.error("Workbench task %s failed: %s", kind, type(error).__name__)

        future = self.executor.submit(work)
        future.add_done_callback(finish)
        with self.lock:
            return deepcopy(job)

    def scan(self):
        # Import here to keep CLI startup independent of the optional workbench.
        from .cli import run_snapshot
        with self.lock:
            config = self.config.model_copy(deep=True)
        session, _ = run_snapshot(config, self.sessions_dir)
        return {"session_id": session.session_id}

    def record(self, options: RecordingOptions):
        from .cli import run_snapshot
        with self.lock:
            config = self.config.model_copy(deep=True)
        recording = {"id": uuid4().hex, "status": "running", "started_at": utc_now().isoformat(),
                     "completed_at": None, "case_id": config.case_id, "objective": config.objective,
                     **options.model_dump(), "session_ids": [], "failed_requests": 0, "request_count": 0,
                     "stop_requested": False}

        def persist():
            write_private(self.recordings_dir / f"{recording['id']}.json", json.dumps(recording, ensure_ascii=False))

        def run():
            deadline = monotonic() + options.duration_seconds
            with self.lock:
                persist()
                self.recordings[recording["id"]] = recording
            terminal_status = "error"
            try:
                # No overlapping rounds. Finish the current bounded snapshot on stop/deadline.
                while not self.recording_stop.is_set() and monotonic() < deadline and len(recording["session_ids"]) < 120:
                    session, directory = run_snapshot(config, self.sessions_dir)
                    _, evidence = read_session(directory)
                    summary = summarize_session(session, evidence)
                    with self.lock:
                        recording["session_ids"].append(session.session_id)
                        recording["failed_requests"] += summary["failed_requests"]
                        recording["request_count"] += summary["request_count"]
                        persist()
                    self.recording_stop.wait(max(0, min(options.interval_seconds, deadline - monotonic())))
                terminal_status = "stopped" if self.recording_stop.is_set() else "complete"
            finally:
                with self.lock:
                    recording.update(status=terminal_status, completed_at=utc_now().isoformat())
                    persist()
            return {"recording_id": recording["id"], "session_ids": recording["session_ids"]}

        return self.submit("record", run, recording)

    def stop_recording(self, job_id: str):
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None or job["kind"] != "record":
                raise APIError(404, "找不到这次连续留证任务。")
            if job["status"] in {"queued", "running"}:
                job["progress"]["stop_requested"] = True
                self.recording_stop.set()
            return deepcopy(job)

    def lab_action(self, method: str, argument: str):
        with self.lab_lock:
            try:
                experiment = getattr(self.lab, method)(argument)
            except KeyError:
                raise APIError(404, "找不到这次实验。") from None
            except ValueError as error:
                raise APIError(409, str(error)) from None
        return {"experiment": experiment}


def make_server(app: Workbench, port: int = 8765, web_root: Path = WEB_ROOT) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Requests can contain private case names; the UI exposes operation results.

        def _send(self, status: int, body, content_type="application/json; charset=utf-8", filename=None):
            payload = json.dumps(body, ensure_ascii=False).encode() if content_type.startswith("application/json") else body if isinstance(body, bytes) else body.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(payload)

        def _local_request(self, mutation=False):
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            host = self.headers.get("Host")
            if host not in hosts:
                raise APIError(403, "此服务仅接受本机工作台请求。")
            origin = self.headers.get("Origin")
            if origin and origin != f"http://{host}":
                raise APIError(403, "不接受跨来源请求。")
            if mutation and (self.headers.get("X-OND-Request") != "local-ui" or self.headers.get_content_type() != "application/json"):
                raise APIError(403, "操作必须由本机工作台发起。")

        def _body(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise APIError(400, "请求长度无效。") from None
            if not 0 < size <= 65536:
                raise APIError(400, "请求必须包含不超过 64 KiB 的 JSON。")
            try:
                data = json.loads(self.rfile.read(size))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise APIError(400, "请求不是有效的 JSON。") from None
            if not isinstance(data, dict):
                raise APIError(400, "请求需要 JSON 对象。")
            return data

        def _dispatch(self):
            self._local_request(self.command in {"POST", "PUT"})
            parsed = urlsplit(self.path)
            path = unquote(parsed.path)
            if self.command == "GET":
                if path == "/api/connection":
                    from .connection import connection_snapshot
                    return self._send(200, connection_snapshot())
                if path == "/api/bootstrap":
                    return self._send(200, app.bootstrap())
                if path == "/api/config":
                    return self._send(200, app.config.model_dump(mode="json"))
                if path == "/api/sessions":
                    return self._send(200, app.summaries())
                if match := re.fullmatch(r"/api/jobs/([0-9a-f]{32})", path):
                    with app.lock:
                        job = deepcopy(app.jobs.get(match[1]))
                    if job is None:
                        raise APIError(404, "任务已结束或应用已重新启动，请刷新记录。")
                    return self._send(200, job)
                if match := re.fullmatch(r"/api/sessions/([0-9a-f]{32})(/report)?", path):
                    session, evidence = app.session(match[1])
                    if match[2]:
                        report = markdown_report(session, evidence)
                        write_private(app.sessions_dir / match[1] / "report.md", report)
                        return self._send(200, report, "text/markdown; charset=utf-8", f"ond-{match[1]}.md")
                    return self._send(200, {"session": session.model_dump(mode="json"), "evidence": [item.model_dump(mode="json") for item in evidence],
                                            "summary": summarize_session(session, evidence), "insights": session_insights(evidence)})
                if path == "/api/compare":
                    query = parse_qs(parsed.query)
                    before, before_evidence = app.session(query.get("before", [""])[0])
                    after, after_evidence = app.session(query.get("after", [""])[0])
                    return self._send(200, compare_sessions(before, before_evidence, after, after_evidence))
                if path == "/api/labs":
                    with app.lab_lock:
                        return self._send(200, app.lab.list())
                if match := re.fullmatch(r"/api/labs/([0-9a-f]{32})(/report)?", path):
                    with app.lab_lock:
                        try:
                            experiment = app.lab.get(match[1])
                        except KeyError:
                            raise APIError(404, "找不到这次实验。") from None
                    if match[2]:
                        return self._send(200, experiment_report(experiment), "text/markdown; charset=utf-8", f"ond-experiment-{match[1]}.md")
                    return self._send(200, experiment)
                if path.startswith("/api/"):
                    raise APIError(404, "接口不存在。")
                asset = (web_root / path.lstrip("/")).resolve()
                if not asset.is_relative_to(web_root.resolve()):
                    raise APIError(404, "文件不存在。")
                if not asset.is_file():
                    asset = web_root / "index.html"
                if not asset.is_file():
                    raise APIError(503, "工作台尚未构建，请先运行 frontend 的 build 命令。")
                mime = mimetypes.guess_type(asset.name)[0] or "application/octet-stream"
                return self._send(200, asset.read_bytes(), mime)

            body = self._body()
            if self.command == "POST" and path == "/api/connection/check":
                if body:
                    raise APIError(400, "检查连接时请发送空对象。")
                from .connection import check_connection
                return self._send(200, check_connection())
            if self.command == "PUT" and path == "/api/config":
                try:
                    config = SnapshotConfig.model_validate(body)
                except ValidationError:
                    raise APIError(400, "连接配置无效：请检查设备归属、URL 和目标类型；URL 不应包含凭据或查询参数。") from None
                with app.lock:
                    write_private(app.config_path, config.model_dump_json(indent=2))
                    app.config = config
                return self._send(200, config.model_dump(mode="json"))
            if self.command == "POST" and path == "/api/scans":
                return self._send(202, app.submit("scan", app.scan))
            if self.command == "POST" and path == "/api/recordings":
                try:
                    options = RecordingOptions.model_validate(body)
                except ValidationError:
                    raise APIError(400, "留证时长需为 1–3600 秒，轮次间隔为 1–300 秒。") from None
                return self._send(202, app.record(options))
            if self.command == "POST" and (match := re.fullmatch(r"/api/jobs/([0-9a-f]{32})/stop", path)):
                return self._send(200, app.stop_recording(match[1]))
            if self.command == "POST" and path == "/api/baseline":
                session, _ = app.session(body.get("session_id", ""))
                if session.status != "complete":
                    raise APIError(409, "请选用采集完成的诊断作为基线。")
                app.baseline_id = session.session_id
                write_private(app.data_dir / "workbench.json", json.dumps({"baseline_id": app.baseline_id}))
                return self._send(200, {"baseline_id": app.baseline_id})
            if self.command == "POST" and path == "/api/labs":
                scenario = body.get("scenario_id")
                if scenario not in {item["id"] for item in app.lab.scenarios()}:
                    raise APIError(400, "请选择已有的隔离故障场景。")
                return self._send(202, app.submit("lab.create", lambda: app.lab_action("create", scenario)))
            if self.command == "POST" and (match := re.fullmatch(r"/api/labs/([0-9a-f]{32})/(investigate|repair)", path)):
                return self._send(202, app.submit("lab." + match[2], lambda: app.lab_action(match[2], match[1])))
            raise APIError(404, "接口不存在。")

        def _handle(self):
            try:
                self._dispatch()
            except APIError as error:
                self._send(error.status, {"error": str(error)})
            except OSError as error:
                log.error("Workbench I/O failed: %s", type(error).__name__)
                self._send(500, {"error": f"本地读写未完成（{type(error).__name__}），请检查运行权限。"})

        do_GET = do_POST = do_PUT = _handle

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(data_dir: Path, config_path: Path | None, port: int, open_browser: bool = False):
    app = Workbench(data_dir, config_path)
    server = make_server(app, port)
    print(f"Origin Net Doctor: http://127.0.0.1:{server.server_port}", flush=True)
    if open_browser:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{server.server_port}")
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()
