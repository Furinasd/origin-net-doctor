import json
import os
from pathlib import Path
import platform
import shutil
from typing import Annotated, Iterator

from pydantic import ValidationError
import typer

from .adapters.http import probe_http
from .adapters.macos import collect_macos
from .adapters.mihomo import collect_mihomo
from .adapters.vps import collect_vps
from .config import HttpTarget, MacOSTarget, MihomoTarget, SnapshotConfig, VPSTarget
from .models import Observation, Session, Subject, utc_now
from .store import create_session, save_observation, save_report, save_session

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False,
                  help="Evidence-first, multi-device network troubleshooting.")


def default_output_dir() -> Path:
    base = Path.home() / ("Library/Application Support/OriginNetDoctor" if platform.system() == "Darwin"
                          else ".local/state/origin-net-doctor")
    return base / "sessions"


def collect(target, config: SnapshotConfig) -> Iterator[Observation]:
    common = {"timeout": config.timeout_seconds, "max_bytes": config.max_output_bytes}
    args = (target.subject_id, config.collector_host_id)
    if isinstance(target, MacOSTarget):
        yield from collect_macos(*args, **common)
    elif isinstance(target, MihomoTarget):
        secret = os.environ.get(target.secret_env) if target.secret_env else None
        if target.secret_env and not secret:
            yield Observation(probe_id="mihomo.controller", subject_id=args[0], collector_host_id=args[1],
                              status="denied", message="Configured credential environment variable is not set.")
        else:
            yield from collect_mihomo(*args, controller=target.controller, unix_socket=target.unix_socket,
                                      secret=secret, **common)
    elif isinstance(target, VPSTarget):
        yield from collect_vps(*args, ssh_host=target.ssh_host, **common)
    elif isinstance(target, HttpTarget):
        yield probe_http(*args, url=target.url, proxy=target.proxy, address_family=target.address_family,
                         expected_status=target.expected_status, **common)


def run_snapshot(config: SnapshotConfig, output_dir: Path) -> tuple[Session, Path]:
    session = Session(case_id=config.case_id, objective=config.objective,
                      success_criteria=config.success_criteria, collector_host_id=config.collector_host_id,
                      subjects=config.subjects, budget={"per_probe_seconds": config.timeout_seconds,
                                                       "per_probe_output_bytes": config.max_output_bytes,
                                                       "target_count": len(config.targets)})
    directory = create_session(output_dir, session)
    partial = False
    try:
        # Passive evidence is captured before active requests can change caches/connections.
        targets = sorted(config.targets, key=lambda target: target.kind == "http")
        for target in targets:
            for observation in collect(target, config):
                save_observation(directory, observation)
                session.evidence_ids.append(observation.evidence_id)
                partial |= observation.status != "completed"
                save_session(directory, session)
        session.status = "partial" if partial else "complete"
    finally:
        if session.status == "running":
            session.status = "interrupted"
        session.completed_at = utc_now()
        save_session(directory, session)
        save_report(directory)
    return session, directory


def config_error(error: ValidationError) -> None:
    # Pydantic's default display includes input values; credential-bearing inputs must not echo.
    errors = [{"location": list(item["loc"]), "code": item["type"],
               "message": "Unknown target kind; use macos, mihomo, vps or http."
               if item["type"] == "union_tag_invalid" else item["msg"]}
              for item in error.errors(include_input=False, include_url=False, include_context=False)]
    typer.echo(json.dumps({"error": "invalid_config", "details": errors}), err=True)


def finish(config: SnapshotConfig, output_dir: Path | None) -> None:
    try:
        session, directory = run_snapshot(config, output_dir or default_output_dir())
    except OSError as error:
        typer.echo(json.dumps({"error": "local_io_failure", "errno": error.errno}), err=True)
        raise typer.Exit(1)
    typer.echo(json.dumps({"session_id": session.session_id, "status": session.status,
                           "evidence_count": len(session.evidence_ids),
                           "directory": str(directory.resolve()), "report": str((directory / "report.md").resolve())}))
    raise typer.Exit(0 if session.status == "complete" else 1)


@app.command()
def capabilities():
    """List implemented collectors and local execution prerequisites (no network calls)."""
    typer.echo(json.dumps({"schema_version": "1.0", "collector_platform": platform.system(),
                          "capabilities": [
                              {"kind": "macos", "available": platform.system() == "Darwin", "scope": "collector_host"},
                              {"kind": "mihomo", "available": True, "scope": "configured_controller", "requires": "existing endpoint"},
                              {"kind": "vps", "available": shutil.which("ssh") is not None, "scope": "configured_ssh_subject", "requires": "existing SSH access"},
                              {"kind": "http", "available": shutil.which("curl") is not None, "scope": "collector_host"}],
                          "native_collectors": ["macos"], "automatic_recovery": False}, indent=2))


@app.command()
def snapshot(config: Annotated[Path, typer.Option(exists=True, dir_okay=False, help="JSON snapshot configuration")],
             output_dir: Annotated[Path | None, typer.Option(help="Evidence storage root")] = None):
    """Collect a multi-subject snapshot, persist each result, and write a report."""
    try:
        settings = SnapshotConfig.model_validate_json(config.read_text())
    except ValidationError as error:
        config_error(error)
        raise typer.Exit(2)
    finish(settings, output_dir)


@app.command()
def probe(url: Annotated[str, typer.Option(help="HTTP(S) target, without credentials or query")],
          subject: Annotated[str, typer.Option(help="Alias for the actual collector host")] = "local-host",
          proxy: Annotated[str | None, typer.Option(help="Explicit HTTP(S) proxy URL")] = None,
          timeout: Annotated[float, typer.Option(min=0.1, max=60)] = 8,
          output_dir: Annotated[Path | None, typer.Option()] = None):
    """Run one bounded local HTTP/TLS request; this is not a remote device test."""
    try:
        settings = SnapshotConfig(case_id="http-probe", objective="Verify one HTTP/TLS request",
                                  collector_host_id=subject, subjects=[Subject(id=subject, platform=platform.system())],
                                  targets=[HttpTarget(kind="http", subject_id=subject, url=url, proxy=proxy)],
                                  timeout_seconds=timeout)
    except ValidationError as error:
        config_error(error)
        raise typer.Exit(2)
    finish(settings, output_dir)


@app.command()
def report(directory: Annotated[Path, typer.Argument(exists=True, file_okay=False)]):
    """Rebuild the report from saved, versioned evidence; performs no network actions."""
    try:
        result = save_report(directory)
    except ValidationError as error:
        config_error(error)
        raise typer.Exit(2)
    typer.echo(str(result.resolve()))


@app.command()
def ui(config: Annotated[Path | None, typer.Option(help="Existing connection configuration")] = None,
       data_dir: Annotated[Path | None, typer.Option(help="Workbench data directory")] = None,
       port: Annotated[int, typer.Option(min=1024, max=65535)] = 8765,
       open_browser: Annotated[bool, typer.Option("--open-browser", help="Open the workbench in your browser")] = False):
    """Open a loopback-only workbench with live diagnostics and an isolated fault lab."""
    from .web import serve
    serve(data_dir or default_output_dir().parent, config, port, open_browser)


if __name__ == "__main__":
    app()
