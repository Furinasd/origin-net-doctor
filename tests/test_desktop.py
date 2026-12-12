"""The desktop owns its service via stdin, with no fixed port or external runtime."""
import json
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen


def test_desktop_service_starts_and_stops_with_parent(tmp_path):
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).parents[1] / "desktop/service.py"), str(tmp_path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )
    try:
        endpoint = child.stdout.readline().strip()
        assert endpoint.startswith("http://127.0.0.1:")
        with urlopen(endpoint + "/api/bootstrap", timeout=5) as response:
            payload = json.load(response)
        assert payload["capabilities"]["local_only"] is True
        assert len(payload["scenarios"]) == 2
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
