"""Summaries and comparable observations, without automatic root-cause claims."""

from collections import Counter, defaultdict
from datetime import timedelta

from .models import Observation, Session


def summarize_session(session: Session, evidence: list[Observation]) -> dict:
    requests = [item for item in evidence if item.probe_id == "http.request"]
    end = session.completed_at or max(
        (item.started_at + timedelta(milliseconds=item.duration_ms) for item in evidence),
        default=session.started_at,
    )
    return {
        "id": session.session_id,
        "case_id": session.case_id,
        "objective": session.objective,
        "started_at": session.started_at.isoformat(),
        "status": session.status,
        "subjects": [subject.model_dump() for subject in session.subjects],
        "subject_count": len(session.subjects),
        "evidence_count": len(evidence),
        "request_count": len(requests),
        "passed_requests": sum(item.status == "completed" and item.outcome == "success" for item in requests),
        "failed_requests": sum(item.status == "completed" and item.outcome == "failure" for item in requests),
        "duration_ms": round((end - session.started_at).total_seconds() * 1000),
        "probe_status_counts": dict(Counter(item.status for item in evidence)),
    }


def session_insights(evidence: list[Observation]) -> list[dict]:
    insights = []
    incomplete = [item for item in evidence if item.status != "completed"]
    requests = [item for item in evidence if item.probe_id == "http.request"]
    failed = [item for item in requests if item.status == "completed" and item.outcome == "failure"]
    passed = [item for item in requests if item.status == "completed" and item.outcome == "success"]
    if incomplete:
        insights.append({
            "level": "warning", "title": f"{len(incomplete)} 项采集未完成",
            "detail": "查看对应证据的权限、超时或接口错误；采集失败本身不能证明目标网络故障。",
            "evidence_ids": [item.evidence_id for item in incomplete],
        })
    if failed:
        insights.append({
            "level": "warning", "title": f"{len(failed)} 次请求未达到预期",
            "detail": "已记录请求失败或不符合预期的响应。需要结合设备、解析与路径证据继续调查，尚未确定根因。",
            "evidence_ids": [item.evidence_id for item in failed],
        })
    if passed:
        insights.append({
            "level": "success", "title": f"{len(passed)} 次请求响应符合预期",
            "detail": "结论只适用于本次已测目标与请求，不代表其他设备或实际应用已恢复。",
            "evidence_ids": [item.evidence_id for item in passed],
        })
    if not requests:
        insights.append({
            "level": "info", "title": "尚无应用请求结果",
            "detail": "当前只有状态采集；添加 HTTP 探针或实际应用测试后才能验证请求结果。",
            "evidence_ids": [],
        })
    unknown_paths = [item for item in requests if item.observed_path == "unknown"]
    if unknown_paths:
        insights.append({
            "level": "info", "title": "实际出口尚待验证",
            "detail": "请求使用方式已经记录，但尚无独立证据确认实际出口；未使用显式代理也可能经过 TUN。",
            "evidence_ids": [item.evidence_id for item in unknown_paths],
        })
    return insights


_CONFIG_FIELDS = {
    "macos.proxy": ("settings", "scope"),
    "macos.dns": ("resolvers",),
    "macos.route_ipv4": ("interface", "gateway", "destination", "mask", "route_present"),
    "macos.route_ipv6": ("interface", "gateway", "destination", "mask", "route_present"),
    "macos.platform": ("ProductName", "ProductVersion", "BuildVersion"),
    "mihomo.configs": ("selected",),
    "mihomo.version": ("selected",),
    "vps.platform": ("system", "kernel_release"),
    "vps.xray_version": ("version",),
    "vps.xray_service": ("queried_unit", "LoadState", "ActiveState", "SubState"),
    "vps.xui_service": ("queried_unit", "LoadState", "ActiveState", "SubState"),
}


def _config_values(item: Observation) -> dict:
    values = {key: item.data[key] for key in _CONFIG_FIELDS[item.probe_id] if key in item.data}
    if item.probe_id == "macos.dns" and "resolvers" in values:
        # Resolver order is meaningful; volatile numeric indices are not identities.
        values["resolvers"] = [
            {key: resolver[key] for key in ("scope", "nameservers", "interface") if key in resolver}
            for resolver in values["resolvers"]
        ]

    def flatten(data: dict, prefix: str = "") -> dict:
        fields = {}
        for key, value in data.items():
            name = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                fields.update(flatten(value, name))
            else:
                fields[name] = value
        return fields

    return flatten(values)


def _key(item: Observation) -> tuple:
    base = (item.subject_id, item.probe_id)
    if item.probe_id == "http.request":
        return base + (
            item.data.get("url"), item.requested_path, item.data.get("proxy"), item.data.get("address_family"),
            item.data.get("method"), item.data.get("resolver"),
            tuple(sorted(item.data.get("expected_status", []))),
        )
    if item.probe_id in {"vps.xray_service", "vps.xui_service"}:
        return base + (item.data.get("queried_unit"),)
    return base


def _request_result(item: Observation) -> dict:
    return {
        "outcome": item.outcome,
        "http_code": item.data.get("http_code"),
        "failure_kind": item.data.get("failure_kind"),
        "evidence_id": item.evidence_id,
    }


def compare_sessions(before_session: Session, before_evidence: list[Observation],
                     after_session: Session, after_evidence: list[Observation]) -> dict:
    result = {"before_id": before_session.session_id, "after_id": after_session.session_id,
              "compatible": False, "notes": [], "changes": [], "request_changes": []}
    notes = result["notes"]
    if before_session.collector_host_id != after_session.collector_host_id:
        notes.append("两次采集来自不同主机，未自动配对同名设备或请求；请使用同一采集主机的记录。")
        return result

    before_subjects = {subject.id: subject.platform for subject in before_session.subjects}
    after_subjects = {subject.id: subject.platform for subject in after_session.subjects}
    subjects = set(before_subjects) & set(after_subjects)
    for subject in sorted(subjects.copy()):
        # The existing CLI labels macOS as Darwin; snapshot configuration uses macos.
        platforms = {"macos" if value.lower() == "darwin" else value.lower()
                     for value in (before_subjects[subject], after_subjects[subject])}
        if len(platforms) > 1 and "unknown" not in platforms:
            subjects.remove(subject)
            notes.append(f"设备 {subject} 的平台标识不同，已排除，避免将同名设备视为同一对象。")
    if not subjects:
        notes.append("两次记录没有可确认的共同设备。")
        return result
    if set(before_subjects) != set(after_subjects):
        notes.append("设备范围不同，仅比较共同设备的同条件观测。")
    if before_session.status != "complete" or after_session.status != "complete":
        notes.append("至少一份会话未完整完成，仅比较双方已完成的观测。")

    indices = []
    for evidence in (before_evidence, after_evidence):
        index = defaultdict(list)
        for item in evidence:
            if item.subject_id in subjects and (item.probe_id in _CONFIG_FIELDS or item.probe_id == "http.request"):
                if item.probe_id == "http.request" and item.requested_path == "explicit_proxy" and not item.data.get("proxy"):
                    notes.append(f"{item.subject_id} 的显式代理请求缺少代理地址，无法确认请求条件相同，已跳过。")
                    continue
                index[_key(item)].append(item)
        indices.append(index)
    before, after = indices
    if before.keys() != after.keys():
        notes.append("部分探针、目标或请求条件仅存在于一份记录中，未作为配置变化或故障进行比较。")

    for key in sorted(before.keys() & after.keys(), key=str):
        subject, probe = key[:2]
        if len(before[key]) != 1 or len(after[key]) != 1:
            notes.append(f"{subject} / {probe} 存在重复的同条件观测，无法唯一配对，已跳过。")
            continue
        old, new = before[key][0], after[key][0]
        if old.status != "completed" or new.status != "completed":
            notes.append(f"{subject} / {probe} 的采集不完整，不能把缺失值当作配置变化。")
            continue
        if probe == "http.request":
            if old.outcome == "unknown" or new.outcome == "unknown":
                notes.append(f"{subject} 的请求缺少明确结果，未进行成功或失败对比。")
                continue
            result["compatible"] = True
            old_result, new_result = _request_result(old), _request_result(new)
            if any(old_result[field] != new_result[field] for field in ("outcome", "http_code", "failure_kind")):
                result["request_changes"].append({
                    "subject_id": subject,
                    "target": f"{old.data.get('url')} · {old.requested_path or '未标注路径'} · {old.data.get('address_family', '未标注地址族')}",
                    "before": old_result, "after": new_result,
                })
        else:
            old_values, new_values = _config_values(old), _config_values(new)
            if old_values.keys() != new_values.keys():
                notes.append(f"{subject} / {probe} 的字段覆盖不同，仅比较共同字段。")
            common_fields = old_values.keys() & new_values.keys()
            result["compatible"] |= bool(common_fields)
            for field in sorted(common_fields):
                if old_values[field] != new_values[field]:
                    result["changes"].append({"subject_id": subject, "probe_id": probe, "field": field,
                                              "before": old_values[field], "after": new_values[field]})
    if not result["compatible"]:
        notes.append("没有足够的共同已完成观测，暂不能进行有效对比。")
    else:
        notes.append("变化仅表示两次观测不同，不自动构成故障原因；请求方式相同也不证明实际出口相同。")
    return result
