import json

import pytest

from origin_net_doctor.lab import LabManager


@pytest.mark.parametrize("scenario,action,followup", [
    ("proxy_route", "restore_proxy_route", "lab.proxy_route_config"),
    ("upstream_failure", "restore_origin_service", "lab.origin_health"),
])
def test_real_isolated_fault_investigation_and_repair(tmp_path, scenario, action, followup):
    manager = LabManager(tmp_path)
    try:
        experiment = manager.create(scenario)
        assert experiment["phase"] == "faulty"
        assert experiment["baseline"]["outcome"] == "success"
        assert experiment["observations"][-1]["data"]["http_code"] == 502
        assert experiment["observations"][-1]["outcome"] == "failure"
        with pytest.raises(ValueError):
            manager.repair(experiment["id"])

        # Fault selection is not an input to the investigation's decision logic.
        manager._experiments[experiment["id"]]["scenario_id"] = "not-used-by-investigation"
        diagnosed = manager.investigate(experiment["id"])
        assert diagnosed["phase"] == "diagnosed"
        assert diagnosed["diagnosis"]["confidence"] == "confirmed"
        assert diagnosed["diagnosis"]["action_id"] == action
        assert followup in [item["probe_id"] for item in diagnosed["observations"]]

        restored = manager.repair(experiment["id"])
        assert restored["phase"] == "restored"
        assert restored["verification"]["success"] is True
        assert restored["verification"]["before_http_code"] == 502
        assert restored["verification"]["after_http_code"] == 200
        all_ids = {item["evidence_id"] for item in restored["observations"]}
        assert set(restored["diagnosis"]["evidence_ids"]) <= all_ids
        for observation in restored["observations"]:
            path = tmp_path / experiment["id"] / "evidence" / f"{observation['evidence_id']}.json"
            assert json.loads(path.read_text())["evidence_id"] == observation["evidence_id"]
    finally:
        manager.close()

    reopened = LabManager(tmp_path)
    assert reopened.get(experiment["id"])["phase"] == "restored"
    assert reopened.get(experiment["id"])["runnable"] is False


def test_new_sandbox_stops_previous_and_preserves_history(tmp_path):
    manager = LabManager(tmp_path)
    try:
        previous = manager.create("proxy_route")
        current = manager.create("upstream_failure")
        assert manager.get(previous["id"])["phase"] == "interrupted"
        assert manager.get(previous["id"])["runnable"] is False
        assert manager.get(current["id"])["runnable"] is True
        assert len(manager.list()) == 2
        with pytest.raises(ValueError):
            manager.investigate(previous["id"])
    finally:
        manager.close()


def test_restart_marks_unfinished_experiment_interrupted(tmp_path):
    manager = LabManager(tmp_path)
    try:
        experiment = manager.create("proxy_route")
        # Simulate persisted active state being opened in a new app instance.
        reopened = LabManager(tmp_path)
        saved = reopened.get(experiment["id"])
        assert saved["phase"] == "interrupted"
        assert saved["runnable"] is False
        assert len(saved["observations"]) == 2
    finally:
        manager.close()
