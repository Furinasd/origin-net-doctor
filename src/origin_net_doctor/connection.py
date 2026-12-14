"""Read a local fallback pair. No controller writes or profile import."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import http.client
import json
from math import isfinite
import os
from pathlib import Path
import threading
import time

from .adapters.http import probe_http
from .adapters.mihomo import _UnixHTTPConnection

OBSERVER = Path.home() / "Library/Application Support/io.github.clash-verge-rev.clash-verge-rev/resilience"
ROLES = ("primary", "secondary")
MAX_AGE = 120
GROUP = "Origin Auto"
CHECK = "Origin Check"


def _controller():
    if not hasattr(os, "getuid"):
        return {}
    sock = f"/var/run/clash-verge-service/users/{os.getuid()}/verge-mihomo.sock"
    conn = _UnixHTTPConnection(sock, 2)
    try:
        conn.request("GET", "/proxies")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Controller did not return a proxy list")
        raw = response.read(2_097_153)
        if len(raw) > 2_097_152:
            raise ValueError("Controller response too large")
        return json.loads(raw)["proxies"]
    finally:
        conn.close()


def _line(node, now, test_url):
    # Per-URL health is authoritative for fallback. Another target's successful
    # request may have updated the global flag while this test still fails.
    if node.get("extra") and test_url:
        node = node["extra"].get(test_url, {})
    history = node.get("history") or []
    if not history:
        return {"alive": None, "ms": None, "time": None}
    last = history[-1]
    at = datetime.fromisoformat(last["time"]).timestamp()
    delay = last["delay"]
    if not isinstance(delay, (int, float)) or not isfinite(delay):
        raise ValueError("Invalid delay")
    # A stale observation or an untested node must never paint a green indicator.
    alive = node.get("alive") is True and delay > 0 if 0 <= now - at <= MAX_AGE else None
    return {"alive": alive, "ms": round(delay) if alive else None, "time": at}


def _pair(proxies, previous_names):
    group = proxies.get(GROUP)
    if group is not None:
        members = group.get("all", [])
        if group.get("type") != "Fallback":
            raise ValueError("Expected fallback")
        if len(members) == 3 and members[0] == CHECK:
            inner = proxies.get(CHECK, {})
            if inner.get("type") != "Fallback" or inner.get("all") != members[1:]:
                raise ValueError("Inconsistent fallback pair")
            chosen = group.get("now")
            group = {**group, "all": members[1:], "alternate": inner.get("testUrl"),
                     "now": inner.get("now") if chosen == CHECK else chosen,
                     "fixed": group.get("fixed") or inner.get("fixed")}
        elif len(members) != 2:
            raise ValueError("Expected a fallback pair")
        selectors = [v for key, v in proxies.items() if key != "GLOBAL"
                     and v.get("type") == "Selector" and GROUP in v.get("all", [])]
        if selectors and not any(v.get("now") == GROUP for v in selectors):
            pinned = selectors[0].get("now") if len(selectors) == 1 else None
            return group, "mihomo", pinned, True
        return group, "mihomo", group.get("now"), False
    # The existing helper stores its two priority entries in order. Only match
    # the managed selector graph, never a coincidental system-wide default.
    if len(previous_names) >= 2:
        for name, item in proxies.items():
            if item.get("type") != "Fallback" or item.get("all") != previous_names:
                continue
            for parent_name, parent in proxies.items():
                if parent_name != "GLOBAL" and parent.get("type") == "Selector" and parent.get("all") == [name, *previous_names]:
                    chosen = parent.get("now")
                    return item, "observer", item.get("now") if chosen == name else chosen, chosen != name
    return None


def _summarize(proxies, observer, now):
    stamp = observer.get("time")
    if type(stamp) not in (int, float) or not 0 < stamp <= now:
        stamp = None
    active = stamp is not None and now - stamp <= MAX_AGE
    result = dict(status="unavailable", source="none", selected=None, updated_at=None,
                  observer_active=active, routes={}, changes=[], mode="unknown")
    pair = _pair(proxies, list(observer.get("nodes", {})))
    if not pair:
        if stamp and not active:
            result.update(status="stale", updated_at=stamp)
        return result
    group, source, selected, manual = pair
    names = group["all"][:2]
    if len(set(names)) != 2:
        raise ValueError("Duplicate entries")
    routes = {}
    for role, name in zip(ROLES, names):
        node = proxies.get(name, {})
        line = _line(node, now, group.get("testUrl"))
        if group.get("alternate") and not line["alive"]:
            other = _line(node, now, group["alternate"])
            if other["alive"] or line["alive"] is False and other["alive"] is None:
                line = other
        routes[role] = line
    role = ROLES[names.index(selected)] if selected in names else None
    result.update(source=source, routes=routes, selected=role, updated_at=now)
    if all(r["alive"] is False for r in routes.values()):
        result.update(status="offline", mode="pinned" if manual or group.get("fixed") else "auto")
    elif manual or group.get("fixed"):
        # The previous helper can pin a rescue route. Never infer success or
        # automatic selection from its label or the fallback group's candidate.
        result.update(status="manual", mode="pinned")
    elif role is None:
        result["status"] = "unknown"
    else:
        result["mode"] = "auto"
        alive = [line["alive"] for line in routes.values()]
        if routes[role]["alive"] is None:
            result["status"] = "stale" if routes[role]["time"] else "unknown"
            result["updated_at"] = routes[role]["time"]
        elif not routes[role]["alive"]:
            result["status"] = "unknown"
        elif alive == [True, True]:
            result["status"] = "healthy"
        else:
            result["status"] = "degraded"
    return result


class ConnectionMonitor:
    """Keep only changes seen during this service lifetime. Never persist node names."""
    def __init__(self):
        self.lock = threading.Lock()
        self.changes = deque(maxlen=30)
        self.last = None

    def snapshot(self):
        with self.lock:
            try:
                path = OBSERVER / "status.json"
                observer = json.loads(path.read_text()) if path.is_file() else {}
                if not isinstance(observer, dict):
                    raise ValueError("Invalid observer")
                result = _summarize(_controller(), observer, time.time())
            except (FileNotFoundError, ConnectionRefusedError):
                result = _summarize({}, {}, time.time())
            except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, AttributeError):
                result = _summarize({}, {}, time.time())
                result["status"] = "unknown"
            selected = result["selected"]
            state = (result["source"], selected)
            if result["status"] not in ("healthy", "degraded"):
                self.last = None
            else:
                if self.last and self.last[0] == state[0] and self.last[1] != selected:
                    self.changes.appendleft({"time": result["updated_at"], "to": selected})
                self.last = state
            result["changes"] = list(self.changes)
            return result


connection_snapshot = ConnectionMonitor().snapshot


def check_connection():
    """Only these anonymous HTTPS requests, only after explicit interaction."""
    def test(target):
        name, url = target
        report = probe_http("local", "local", url=url, expected_status=[204], timeout=5)
        return {"name": name, "ms": report.duration_ms,
                "outcome": report.outcome if report.status == "completed" else "unknown"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        checks = list(pool.map(test, [("Google", "https://www.gstatic.com/generate_204"),
                                      ("Cloudflare", "https://cp.cloudflare.com/generate_204")]))
    return {"time": time.time(), "checks": checks}
