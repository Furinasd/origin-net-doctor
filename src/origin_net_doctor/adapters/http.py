import json

from ..config import HttpTarget
from ..execution import run_command
from ..models import Observation, utc_now


def probe_http(subject_id: str, collector_host_id: str, *, url: str,
               proxy: str | None = None, address_family: str = "auto",
               expected_status: list[int] | None = None,
               timeout: float = 8, max_bytes: int = 65536) -> Observation:
    # This entry point is also used by Python callers; validate its external URL inputs.
    target = HttpTarget(kind="http", subject_id=subject_id, url=url, proxy=proxy,
                        address_family=address_family,
                        expected_status=expected_status if expected_status is not None else [200, 204])
    started = utc_now()
    argv = ["curl", "-q", "--silent", "--output", "/dev/null", "--write-out", "%{json}",
            "--max-time", str(timeout), "--connect-timeout", str(timeout),
            "--proto", "=http,https", "--request", "GET"]
    if target.proxy:
        argv += ["--proxy", target.proxy, "--noproxy", ""]
    else:
        argv += ["--noproxy", "*"]
    if target.address_family != "auto":
        argv.append("--" + target.address_family)
    argv += ["--url", target.url]
    result = run_command(argv, timeout=timeout + 1, max_bytes=max_bytes)
    observation = Observation(
        probe_id="http.request", subject_id=subject_id, collector_host_id=collector_host_id,
        started_at=started, duration_ms=result.duration_ms, status=result.status,
        requested_path="explicit_proxy" if proxy else "no_explicit_proxy",
        data={"url": target.url, "proxy": target.proxy, "method": "GET", "address_family": target.address_family,
              "resolver": "curl_build_default", "expected_status": target.expected_status,
              "exit_code": result.returncode},
    )
    if result.status != "completed":
        observation.message = "HTTP probe did not finish within its execution limits or was unavailable."
        return observation
    try:
        metrics = json.loads(result.stdout)
    except json.JSONDecodeError:
        observation.status = "error"
        observation.message = "curl did not provide structured metrics; raw output omitted."
        return observation
    if not isinstance(metrics, dict):
        observation.status = "error"
        observation.message = "curl metrics have an unsupported shape."
        return observation
    for key in ("http_code", "remote_ip", "remote_port", "local_ip", "local_port",
                "time_namelookup", "time_connect", "time_appconnect", "time_starttransfer",
                "time_total", "http_version", "ssl_verify_result"):
        if isinstance(metrics.get(key), (str, int, float)):
            observation.data[key] = metrics[key]
    if result.returncode in {1, 2, 3, 4}:
        observation.status = "error"
        observation.message = "curl could not initialize this request."
    else:
        observation.outcome = "success" if result.returncode == 0 and metrics.get("http_code") in target.expected_status else "failure"
        errors = {5: "proxy_dns", 6: "dns", 7: "connect", 28: "request_timeout",
                  35: "tls_handshake", 60: "tls_certificate"}
        if result.returncode:
            observation.data["failure_kind"] = errors.get(result.returncode, "transport")
        observation.message = "This result describes this request only; the actual network egress remains unverified."
    return observation
