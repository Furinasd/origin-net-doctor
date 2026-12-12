"""An isolated, measured network fault lab; never changes the host network."""

from __future__ import annotations

from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
from pathlib import Path
import threading
from time import monotonic
from uuid import uuid4

from .adapters.http import probe_http
from .models import Observation, utc_now
from .store import save_observation, write_private


_SCENARIOS = [
    {
        "id": "proxy_route",
        "title": "代理转发路径异常",
        "description": "应用经代理访问失败，但服务本身仍可直连。调查不同路径，找到失效的转发目标。",
        "symptom": "代理请求返回 HTTP 502",
    },
    {
        "id": "upstream_failure",
        "title": "上游服务暂不可用",
        "description": "相同的代理报错来自上游服务。用独立请求区分代理故障与服务拒绝请求。",
        "symptom": "代理请求返回 HTTP 502",
    },
]


def _respond(handler: BaseHTTPRequestHandler, status: int, body: str,
             content_type: str = "text/plain; charset=utf-8") -> None:
    encoded = body.encode()
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(encoded)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(encoded)


class _Fixture:
    """One loopback application behind one loopback reverse proxy."""

    def __init__(self):
        self.route = "/resource"
        self.origin_available = True
        fixture = self

        class OriginHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    _respond(self, 200, "origin process is responding")
                elif self.path == "/resource":
                    _respond(self, 200 if fixture.origin_available else 503,
                             "application response" if fixture.origin_available else "service temporarily unavailable")
                else:
                    _respond(self, 404, "resource not found")

            def log_message(self, *_):
                pass

        class ProxyHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    _respond(self, 200, "proxy process is responding")
                elif self.path == "/route":
                    _respond(self, 200, json.dumps({"resource_path": fixture.route}), "application/json")
                elif self.path == "/resource":
                    connection = http.client.HTTPConnection("127.0.0.1", fixture.origin.server_port, timeout=2)
                    try:
                        connection.request("GET", fixture.route)
                        response = connection.getresponse()
                        response.read()
                        _respond(self, 200 if response.status == 200 else 502,
                                 "forwarded application response" if response.status == 200 else "upstream request failed")
                    finally:
                        connection.close()
                else:
                    _respond(self, 404, "resource not found")

            def log_message(self, *_):
                pass

        self.origin = ThreadingHTTPServer(("127.0.0.1", 0), OriginHandler)
        try:
            self.proxy = ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler)
        except OSError:
            self.origin.server_close()
            raise
        self.threads = []
        for server in (self.origin, self.proxy):
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            self.threads.append(thread)

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.proxy.server_port}/resource"

    @property
    def origin_endpoint(self) -> str:
        return f"http://127.0.0.1:{self.origin.server_port}/resource"

    def close(self) -> None:
        for server in (self.proxy, self.origin):
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join()


class LabManager:
    """Manage one active sandbox plus persisted experiment history.

    The app service serializes actions. Measurements use the same HTTP probe as
    live diagnostics. Investigation reads observations and the sandbox's exposed
    operational interfaces, never scenario IDs or fault-injection state.
    """

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._experiments = {}
        self._fixtures: dict[str, _Fixture] = {}
        for path in root.glob("*/experiment.json"):
            experiment = json.loads(path.read_text())
            self._experiments[experiment["id"]] = experiment
            if experiment["phase"] in {"faulty", "diagnosed"}:
                experiment["phase"] = "interrupted"
                self._step(experiment, "interrupted", "实验运行已结束",
                           "应用已重新启动，原隔离测试服务不再运行；历史证据仍可查看。")
                self._save(experiment)

    def scenarios(self) -> list[dict]:
        return deepcopy(_SCENARIOS)

    def list(self) -> list[dict]:
        return [self.get(item["id"]) for item in sorted(
            self._experiments.values(), key=lambda item: item["created_at"], reverse=True)]

    def get(self, experiment_id: str) -> dict:
        experiment = deepcopy(self._experiments[experiment_id])
        experiment["runnable"] = experiment_id in self._fixtures and experiment["phase"] in {"faulty", "diagnosed"}
        return experiment

    def _save(self, experiment: dict) -> None:
        write_private(self.root / experiment["id"] / "experiment.json",
                      json.dumps(experiment, ensure_ascii=False, indent=2))

    def _step(self, experiment: dict, step_id: str, title: str, detail: str,
              evidence_ids: list[str] | None = None) -> None:
        experiment["steps"].append({"id": step_id, "title": title, "detail": detail,
                                    "status": "completed", "at": utc_now().isoformat(),
                                    "evidence_ids": evidence_ids or []})

    def _record(self, experiment: dict, observation: Observation) -> dict:
        save_observation(self.root / experiment["id"], observation)
        data = observation.model_dump(mode="json")
        experiment["observations"].append(data)
        self._save(experiment)
        return data

    def _probe(self, experiment: dict, url: str, label: str) -> dict:
        observation = probe_http("lab-device", "local-lab", url=url, expected_status=[200], timeout=2)
        observation.probe_id = f"lab.{label}"
        observation.data["environment"] = "isolated_loopback"
        observation.message = "本工具拥有的隔离本地链路测量，不代表真实设备或生产网络状态。"
        return self._record(experiment, observation)

    def create(self, scenario_id: str) -> dict:
        scenario = next((item for item in _SCENARIOS if item["id"] == scenario_id), None)
        if scenario is None:
            raise ValueError("未知故障场景。")
        self.close()
        experiment_id = uuid4().hex
        directory = self.root / experiment_id
        directory.mkdir(mode=0o700)
        (directory / "evidence").mkdir(mode=0o700)
        fixture = _Fixture()
        self._fixtures[experiment_id] = fixture
        experiment = {
            "schema_version": "1.0", "id": experiment_id, "scenario_id": scenario_id,
            "title": scenario["title"], "description": scenario["description"],
            "phase": "faulty", "created_at": utc_now().isoformat(),
            "subject_id": "lab-device", "collector_host_id": "local-lab",
            "endpoint": fixture.endpoint, "origin_endpoint": fixture.origin_endpoint,
            "baseline": None, "observations": [], "steps": [], "diagnosis": None,
            "verification": None, "hypotheses": [
                {"id": "proxy", "title": "代理转发路径异常", "status": "candidate", "evidence_ids": []},
                {"id": "upstream", "title": "上游服务拒绝请求", "status": "candidate", "evidence_ids": []},
            ],
        }
        self._experiments[experiment_id] = experiment
        self._save(experiment)
        baseline = self._probe(experiment, fixture.endpoint, "baseline")
        experiment["baseline"] = baseline
        self._step(experiment, "baseline", "建立正常基线", "向隔离代理发送真实应用请求，记录注入故障前的状态。", [baseline["evidence_id"]])
        if baseline["outcome"] != "success":
            experiment["phase"] = "interrupted"
            self._step(experiment, "baseline_failed", "基线未通过", "没有健康基线，未继续注入故障。请检查探针运行能力。")
            fixture.close()
            del self._fixtures[experiment_id]
            self._save(experiment)
            return self.get(experiment_id)
        if scenario_id == "proxy_route":
            fixture.route = "/missing"
        else:
            fixture.origin_available = False
        failed = self._probe(experiment, fixture.endpoint, "fault_observed")
        self._step(experiment, "inject", "复现连接异常", "只改变隔离测试服务的状态，再次请求相同目标；响应结果由实际探针决定。", [failed["evidence_id"]])
        if failed["outcome"] != "failure":
            experiment["phase"] = "interrupted"
            self._step(experiment, "injection_unverified", "故障未被测量确认", "未观察到预期请求失败，停止调查，不生成故障定位结论。")
            fixture.close()
            del self._fixtures[experiment_id]
        self._save(experiment)
        return self.get(experiment_id)

    def _active(self, experiment_id: str, phase: str) -> tuple[dict, _Fixture]:
        experiment = self._experiments[experiment_id]
        if experiment["phase"] != phase or experiment_id not in self._fixtures:
            raise ValueError("当前实验阶段不允许此操作，请按调查流程继续或创建新实验。")
        return experiment, self._fixtures[experiment_id]

    def _route_observation(self, experiment: dict, fixture: _Fixture) -> dict:
        started_at, started = utc_now(), monotonic()
        connection = http.client.HTTPConnection("127.0.0.1", fixture.proxy.server_port, timeout=2)
        try:
            connection.request("GET", "/route")
            response = connection.getresponse()
            config = json.loads(response.read())
        finally:
            connection.close()
        observation = Observation(
            probe_id="lab.proxy_route_config", subject_id="lab-device", collector_host_id="local-lab",
            started_at=started_at, duration_ms=round((monotonic() - started) * 1000),
            status="completed", outcome="unknown", requested_path="owned_loopback_control",
            data={"http_code": response.status, "expected_resource_path": "/resource",
                  "configured_resource_path": config["resource_path"], "environment": "isolated_loopback"},
            message="通过隔离代理的 HTTP 管理接口读取当前转发路径。",
        )
        return self._record(experiment, observation)

    def investigate(self, experiment_id: str) -> dict:
        experiment, fixture = self._active(experiment_id, "faulty")
        request = self._probe(experiment, fixture.endpoint, "investigate_proxy")
        self._step(experiment, "confirm_failure", "确认异常仍在发生", "先重测原失败路径，避免调查已消失的现场。", [request["evidence_id"]])
        direct = self._probe(experiment, fixture.origin_endpoint, "investigate_origin")
        self._step(experiment, "compare_paths", "对照上游直连路径", "直接请求同一上游资源，区分代理转发问题和上游服务问题。", [request["evidence_id"], direct["evidence_id"]])
        evidence_ids = [request["evidence_id"], direct["evidence_id"]]
        diagnosis = None
        if request["data"].get("http_code") == 502 and direct["outcome"] == "success":
            health = self._probe(experiment, fixture.endpoint.replace("/resource", "/health"), "proxy_health")
            route = self._route_observation(experiment, fixture)
            evidence_ids += [health["evidence_id"], route["evidence_id"]]
            self._step(experiment, "inspect_proxy", "检查代理健康与转发目标", "上游直连成功，继续检查代理本身和运行中的转发配置。", evidence_ids[-2:])
            if health["outcome"] == "success" and route["data"]["configured_resource_path"] != route["data"]["expected_resource_path"]:
                diagnosis = {"title": "代理转发目标错误", "confidence": "confirmed",
                             "reason": "相同资源直连返回 200，代理健康检查返回 200，但代理实际转发路径与预期资源不一致。",
                             "evidence_ids": evidence_ids, "action_id": "restore_proxy_route", "action_label": "恢复代理转发目标"}
                experiment["hypotheses"][0].update(status="supported", evidence_ids=evidence_ids)
                experiment["hypotheses"][1].update(status="ruled_out", evidence_ids=[direct["evidence_id"]])
        elif request["data"].get("http_code") == 502 and direct["data"].get("http_code") == 503:
            health = self._probe(experiment, fixture.origin_endpoint.replace("/resource", "/health"), "origin_health")
            evidence_ids.append(health["evidence_id"])
            self._step(experiment, "inspect_origin", "区分进程存活与应用可用", "上游资源返回 503，改为检查上游健康路径，验证是否是应用层拒绝请求。", [direct["evidence_id"], health["evidence_id"]])
            if health["outcome"] == "success":
                diagnosis = {"title": "上游应用服务暂不可用", "confidence": "confirmed",
                             "reason": "代理路径返回 502，直连资源返回 503，而上游健康路径返回 200；失败已经出现在上游应用层。",
                             "evidence_ids": evidence_ids, "action_id": "restore_origin_service", "action_label": "恢复隔离上游服务"}
                experiment["hypotheses"][0].update(status="not_primary", evidence_ids=[direct["evidence_id"]])
                experiment["hypotheses"][1].update(status="supported", evidence_ids=evidence_ids)
        if diagnosis is None:
            diagnosis = {"title": "现有证据不足以选择修复", "confidence": "unknown",
                         "reason": "实际测量与可区分的两种故障模式不一致。保留证据，不自动尝试修复。",
                         "evidence_ids": evidence_ids, "action_id": None, "action_label": None}
        experiment["diagnosis"] = diagnosis
        experiment["phase"] = "diagnosed"
        self._step(experiment, "diagnosis", diagnosis["title"], diagnosis["reason"], diagnosis["evidence_ids"])
        self._save(experiment)
        return self.get(experiment_id)

    def repair(self, experiment_id: str) -> dict:
        experiment, fixture = self._active(experiment_id, "diagnosed")
        diagnosis = experiment["diagnosis"]
        action = diagnosis["action_id"]
        if action == "restore_proxy_route":
            fixture.route = "/resource"
        elif action == "restore_origin_service":
            fixture.origin_available = True
        else:
            raise ValueError("当前诊断没有证据支持的修复动作。")
        self._step(experiment, "repair", diagnosis["action_label"], "执行范围仅为本工具拥有的隔离测试服务，未修改系统代理、DNS 或远端配置。", diagnosis["evidence_ids"])
        after = self._probe(experiment, fixture.endpoint, "verification")
        before = next(item for item in reversed(experiment["observations"])
                      if item["probe_id"] == "lab.investigate_proxy")
        verified = before["outcome"] == "failure" and after["outcome"] == "success"
        experiment["verification"] = {"success": verified, "before_evidence_id": before["evidence_id"],
                                      "after_evidence_id": after["evidence_id"],
                                      "before_http_code": before["data"].get("http_code"),
                                      "after_http_code": after["data"].get("http_code")}
        experiment["phase"] = "restored" if verified else "diagnosed"
        self._step(experiment, "verify", "原请求复测通过" if verified else "原请求仍未恢复",
                   "使用相同入口重新发起真实 HTTP 请求，按实际响应判定恢复。", [before["evidence_id"], after["evidence_id"]])
        self._save(experiment)
        return self.get(experiment_id)

    def close(self) -> None:
        for experiment_id, fixture in self._fixtures.items():
            fixture.close()
            experiment = self._experiments[experiment_id]
            if experiment["phase"] in {"faulty", "diagnosed"}:
                experiment["phase"] = "interrupted"
                self._step(experiment, "interrupted", "隔离实验已停止", "测试服务已关闭，已采集证据保留。")
                self._save(experiment)
        self._fixtures.clear()
