import json
import os
from pathlib import Path
from uuid import uuid4

from .models import Observation, Session


def write_private(path: Path, text: str) -> None:
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def create_session(root: Path, session: Session) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    directory = root / session.session_id
    directory.mkdir(mode=0o700)
    (directory / "evidence").mkdir(mode=0o700)
    save_session(directory, session)
    return directory


def save_session(directory: Path, session: Session) -> None:
    write_private(directory / "session.json", session.model_dump_json(indent=2))


def save_observation(directory: Path, observation: Observation) -> None:
    path = directory / "evidence" / f"{observation.evidence_id}.json"
    if path.exists():
        raise FileExistsError("Evidence records are immutable")
    write_private(path, observation.model_dump_json(indent=2))


def read_session(directory: Path) -> tuple[Session, list[Observation]]:
    session = Session.model_validate_json((directory / "session.json").read_text())
    observations = [Observation.model_validate_json(path.read_text())
                    for path in (directory / "evidence").glob("*.json")]
    observations.sort(key=lambda item: (item.started_at, item.evidence_id))
    return session, observations


def markdown_report(session: Session, observations: list[Observation]) -> str:
    # Escape user-provided text before embedding it in Markdown.
    def plain(value: str) -> str:
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("`", "&#96;").replace("\n", " ")

    lines = ["# Origin Net Doctor evidence report", "", f"Case: {plain(session.case_id)}",
             f"Session: {session.session_id}", f"Status: **{session.status}**",
             f"Objective: {plain(session.objective)}", f"Collector: {plain(session.collector_host_id)}", "",
             "Collection status and request outcome are separate. Passive snapshots do not establish network health.",
             "No root cause is automatically asserted. Actual egress remains unknown without independent evidence.", ""]
    if session.success_criteria:
        lines += ["## User-defined success criteria", ""]
        lines += [f"- {plain(item)}" for item in session.success_criteria]
        lines.append("")
    for item in observations:
        lines += [f"## {plain(item.probe_id)} · {plain(item.subject_id)}", "",
                  f"Evidence: `{item.evidence_id}` · {item.started_at.isoformat()} · {item.duration_ms} ms",
                  f"Execution: **{item.status}** · Request outcome: **{item.outcome}**",
                  f"Requested path: {plain(item.requested_path or 'unspecified')} · Observed path: {plain(item.observed_path)}", ""]
        if item.message:
            lines += [plain(item.message), ""]
        # JSON data is already field-selected by adapters. Indentation prevents Markdown execution.
        lines += ["    " + line for line in json.dumps(item.data, ensure_ascii=False, indent=2).splitlines()]
        lines.append("")
    if not observations:
        lines += ["No completed evidence records are available.", ""]
    return "\n".join(lines)


def save_report(directory: Path) -> Path:
    session, observations = read_session(directory)
    path = directory / "report.md"
    write_private(path, markdown_report(session, observations))
    return path
