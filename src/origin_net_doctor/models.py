from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from . import __version__


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Observation(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    evidence_id: str = Field(default_factory=lambda: uuid4().hex)
    probe_id: str
    subject_id: str
    collector_host_id: str
    source_type: Literal["measurement"] = "measurement"
    collector_version: str = __version__
    started_at: datetime = Field(default_factory=utc_now)
    duration_ms: int = 0
    status: Literal["completed", "timeout", "denied", "unsupported", "error", "cancelled"]
    outcome: Literal["success", "failure", "unknown"] = "unknown"
    data: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None
    requested_path: str | None = None
    observed_path: str = "unknown"


class Subject(BaseModel):
    id: str
    platform: str = "unknown"


class Session(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    session_id: str = Field(default_factory=lambda: uuid4().hex)
    case_id: str
    objective: str
    success_criteria: list[str] = Field(default_factory=list)
    collector_host_id: str
    subjects: list[Subject]
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None
    status: Literal["running", "complete", "partial", "interrupted"] = "running"
    evidence_ids: list[str] = Field(default_factory=list)
    budget: dict[str, int | float] = Field(default_factory=dict)
