"""Read a fixed Linux snapshot through an existing, trusted SSH host alias."""

from collections.abc import Iterator
import ipaddress
import re
import shlex

from ..execution import run_command
from ..models import Observation, utc_now


# This is the entire remote command surface. No caller input enters this script.
# GNU timeout bounds remote work even if the management connection is interrupted.
_SNAPSHOT_SCRIPT = r"""
export LC_ALL=C
printf '__OND_SECTION__:platform\n'
uname -s
uname -r
printf '__OND_STATUS__:0\n'
if [ "$(uname -s)" != Linux ]; then exit 69; fi
xray_matches=
xray_process_status=unsupported
if command -v pgrep >/dev/null 2>&1; then
  xray_matches="$(pgrep -l -x 'xray|xray-linux-.*')"
  xray_process_status=$?
fi
printf '__OND_SECTION__:xray_process\n'
printf '%s\n' "$xray_matches"
printf '__OND_STATUS__:%s\n' "$xray_process_status"
printf '__OND_SECTION__:xray_version\n'
if [ "$xray_process_status" = 0 ]; then
  read -r xray_pid xray_name <<EOF
$xray_matches
EOF
  case "$xray_pid" in
    ''|*[!0-9]*) printf '__OND_STATUS__:invalid_pid\n' ;;
    *)
      "/proc/$xray_pid/exe" version
      xray_version_status=$?
      printf '__OND_VERSION_SOURCE__:running_process\n'
      printf '__OND_VERSION_PID__:%s\n' "$xray_pid"
      printf '__OND_STATUS__:%s\n' "$xray_version_status"
      ;;
  esac
elif [ "$xray_process_status" = 1 ] && command -v xray >/dev/null 2>&1; then
  xray version
  xray_version_status=$?
  printf '__OND_VERSION_SOURCE__:installed_command\n'
  printf '__OND_STATUS__:%s\n' "$xray_version_status"
else printf '__OND_STATUS__:unsupported\n'; fi
printf '__OND_SECTION__:xray_service\n'
if command -v systemctl >/dev/null 2>&1; then
  systemctl show --no-pager --property=LoadState --property=ActiveState --property=SubState --property=MainPID --property=MemoryCurrent --property=TasksCurrent xray.service
  printf '__OND_STATUS__:%s\n' "$?"
else printf '__OND_STATUS__:unsupported\n'; fi
printf '__OND_SECTION__:xui_service\n'
if command -v systemctl >/dev/null 2>&1; then
  systemctl show --no-pager --property=LoadState --property=ActiveState --property=SubState --property=MainPID --property=MemoryCurrent --property=TasksCurrent x-ui.service
  printf '__OND_STATUS__:%s\n' "$?"
else printf '__OND_STATUS__:unsupported\n'; fi
printf '__OND_SECTION__:tcp_listeners\n'
if command -v ss >/dev/null 2>&1; then
  ss -H -lntp
  printf '__OND_STATUS__:%s\n' "$?"
else printf '__OND_STATUS__:unsupported\n'; fi
printf '__OND_SECTION__:resources\n'
if [ -r /proc/loadavg ] && [ -r /proc/meminfo ] && command -v awk >/dev/null 2>&1; then
  awk '{print "load1=" $1; print "load5=" $2; print "load15=" $3}' /proc/loadavg
  awk '/^MemTotal:/ {print "memory_total_kib=" $2} /^MemAvailable:/ {print "memory_available_kib=" $2}' /proc/meminfo
  printf '__OND_STATUS__:%s\n' "$?"
else printf '__OND_STATUS__:unsupported\n'; fi
"""
REMOTE_COMMAND = "if command -v timeout >/dev/null 2>&1; then exec timeout --signal=TERM --kill-after=1s 5s sh -c " + shlex.quote(_SNAPSHOT_SCRIPT) + "; else exit 69; fi"
_SECTIONS = ("platform", "xray_version", "xray_service", "xui_service", "xray_process", "tcp_listeners", "resources")


def _sections(output: str) -> dict:
    sections = {}
    current = None
    for line in output.splitlines():
        if line.startswith("__OND_SECTION__:"):
            name = line.removeprefix("__OND_SECTION__:")
            current = {"lines": [], "status": None} if name in _SECTIONS else None
            if current is not None:
                sections[name] = current
        elif current is not None:
            if line.startswith("__OND_STATUS__:"):
                current["status"] = line.removeprefix("__OND_STATUS__:")
            else:
                current["lines"].append(line)
    return sections


def _listener_fields(lines: list[str]) -> dict:
    listeners = []
    for line in lines:
        fields = line.split()
        if len(fields) < 5 or fields[0] != "LISTEN":
            continue
        address, separator, port = fields[3].rpartition(":")
        if not separator or not port.isdigit() or not 0 <= int(port) <= 65535:
            continue
        address = address.strip("[]").split("%", 1)[0]
        if address != "*":
            try:
                address = str(ipaddress.ip_address(address))
            except ValueError:
                continue
        listeners.append({"address": address, "port": int(port), "xray_owner_visible": bool(re.search(r'\("(?:xray|xray-linux-[A-Za-z0-9._-]{1,32})",pid=\d+,', line))})
    return {"listeners": listeners, "ownership_note": "Ownership is limited by the SSH user's permissions; a listener does not establish proxy data-plane health."}


def _safe_data(section: str, lines: list[str]) -> dict:
    if section == "platform":
        data = {"system": "Linux"} if lines and lines[0] == "Linux" else {}
        if len(lines) > 1 and re.fullmatch(r"[0-9][0-9A-Za-z.+_-]{0,127}", lines[1]):
            data["kernel_release"] = lines[1]
        return data
    if section == "xray_version":
        if lines and (match := re.match(r"^Xray ([0-9]{1,4}(?:\.[0-9]{1,4}){1,3})(?:\s|$)", lines[0])):
            data = {"version": match[1]}
            for line in lines[1:]:
                if line in {"__OND_VERSION_SOURCE__:running_process", "__OND_VERSION_SOURCE__:installed_command"}:
                    data["source"] = line.removeprefix("__OND_VERSION_SOURCE__:")
                elif match := re.fullmatch(r"__OND_VERSION_PID__:([1-9][0-9]{0,9})", line):
                    data["process_pid"] = int(match[1])
            return data
        return {}
    if section == "xray_process":
        processes = []
        for line in lines:
            if match := re.fullmatch(r"([1-9][0-9]{0,9})\s+(xray|xray-linux-[A-Za-z0-9._-]{1,32})", line):
                processes.append({"pid": int(match[1]), "name": match[2]})
        return {"processes": processes, "matching_process_found": bool(processes), "match_scope": "Linux process comm, limited to 15 characters", "process_name_pattern": "xray|xray-linux-.*"}
    if section == "tcp_listeners":
        return _listener_fields(lines)
    data = {"queried_unit": "xray.service" if section == "xray_service" else "x-ui.service"} if section in {"xray_service", "xui_service"} else {}
    for line in lines:
        key, _, value = line.partition("=")
        if section in {"xray_service", "xui_service"}:
            if key == "LoadState" and value in {"stub", "loaded", "not-found", "bad-setting", "error", "merged", "masked"}:
                data[key] = value
            elif key == "ActiveState" and value in {"active", "reloading", "inactive", "failed", "activating", "deactivating", "maintenance", "refreshing"}:
                data[key] = value
            elif key == "SubState" and value in {"running", "dead", "exited", "failed", "start", "stop", "auto-restart", "listening", "reload", "stop-sigterm", "stop-sigkill", "final-sigterm", "final-sigkill"}:
                data[key] = value
            elif key in {"MainPID", "MemoryCurrent", "TasksCurrent"} and re.fullmatch(r"[0-9]{1,20}", value):
                data[key] = int(value)
        elif section == "resources":
            if key in {"memory_total_kib", "memory_available_kib"} and re.fullmatch(r"[0-9]{1,20}", value):
                data[key] = int(value)
            elif key in {"load1", "load5", "load15"} and re.fullmatch(r"[0-9]{1,8}\.[0-9]{1,4}", value):
                data[key] = float(value)
    return data


def collect_vps(subject_id: str, collector_host_id: str, *, ssh_host: str, timeout: float = 8, max_bytes: int = 65536) -> Iterator[Observation]:
    common = {"subject_id": subject_id, "collector_host_id": collector_host_id, "requested_path": "management_ssh"}
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", ssh_host):
        yield Observation(probe_id="vps.snapshot", **common, status="denied", message="Use an existing SSH host alias containing only letters, digits, dots, underscores or hyphens.")
        return
    argv = [
        "/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "UpdateHostKeys=no", "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
        "-o", "PermitLocalCommand=no", "-o", "ControlMaster=no", "-o", "ControlPath=none",
        "-o", "ConnectionAttempts=1", "-o", f"ConnectTimeout={max(1, int(timeout))}",
        ssh_host, REMOTE_COMMAND,
    ]
    started_at = utc_now()
    result = run_command(argv, timeout=timeout, max_bytes=max_bytes)
    common.update(started_at=started_at, duration_ms=result.duration_ms)
    if result.status != "completed" or result.returncode != 0:
        status = result.status
        message = "SSH management collection failed; this does not establish proxy data-plane failure. Command output was omitted."
        if status == "completed":
            if result.returncode == 69:
                status = "unsupported"
                message = "The remote snapshot requires Linux and GNU timeout; no configuration was changed."
            elif result.returncode in {124, 137}:
                status = "timeout"
            elif "Permission denied" in result.stderr or "Host key verification failed" in result.stderr:
                status = "denied"
            else:
                status = "error"
        yield Observation(probe_id="vps.snapshot", **common, status=status, data={"returncode": result.returncode}, message=message)
        return

    sections = _sections(result.stdout)
    for section in _SECTIONS:
        part = sections.get(section)
        if part is None or part["status"] is None:
            status, data, message = "error", {}, "Remote snapshot section was missing or incomplete."
        else:
            code = part["status"]
            # pgrep exit 1 is an observed absence, not a failed collector.
            status = "completed" if code == "0" or (section == "xray_process" and code == "1") else "unsupported" if code == "unsupported" else "error"
            data = _safe_data(section, part["lines"]) if status == "completed" else {}
            message = None if status == "completed" else "Remote section could not be collected; a required tool may be missing or unavailable."
            if section in {"xray_service", "xui_service"}:
                unit_data = _safe_data(section, part["lines"])
                if unit_data.get("LoadState") == "not-found":
                    status, data, message = "completed", unit_data, None
            if section == "xray_version" and status == "completed" and not data:
                status, message = "error", "The Xray version response did not contain a recognized version."
            if section == "xray_process" and code == "0" and not data["matching_process_found"]:
                status, data, message = "error", {}, "The process lookup response did not contain a recognized PID and process name."
        yield Observation(probe_id=f"vps.{section}", **common, status=status, data=data, message=message)
