from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import Subject


def public_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        raise ValueError("Invalid URL host or port") from None
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or any(ord(c) < 33 for c in value)):
        raise ValueError("Use an HTTP(S) URL without credentials, query, fragment or whitespace")
    return value


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_id: str


class MacOSTarget(Target):
    kind: Literal["macos"]


class MihomoTarget(Target):
    kind: Literal["mihomo"]
    controller: str | None = None
    unix_socket: str | None = None
    secret_env: str | None = None

    @field_validator("controller")
    @classmethod
    def controller_url(cls, value):
        if value is not None:
            public_url(value)
            if urlsplit(value).path not in {"", "/"}:
                raise ValueError("Controller must be a base URL")
        return value

    @model_validator(mode="after")
    def transport(self):
        if self.controller and self.unix_socket:
            raise ValueError("Choose controller or unix_socket, not both")
        return self


class VPSTarget(Target):
    kind: Literal["vps"]
    ssh_host: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$")


class HttpTarget(Target):
    kind: Literal["http"]
    url: str
    proxy: str | None = None
    address_family: Literal["auto", "ipv4", "ipv6"] = "auto"
    expected_status: list[int] = Field(default_factory=lambda: [200, 204], min_length=1)

    _url = field_validator("url")(public_url)

    @field_validator("proxy")
    @classmethod
    def proxy_url(cls, value):
        return public_url(value) if value is not None else None

    @field_validator("expected_status")
    @classmethod
    def status_codes(cls, value):
        if any(code < 100 or code > 599 for code in value):
            raise ValueError("Expected HTTP statuses must be between 100 and 599")
        return value


TargetConfig = Annotated[MacOSTarget | MihomoTarget | VPSTarget | HttpTarget, Field(discriminator="kind")]


class SnapshotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str
    objective: str
    collector_host_id: str
    subjects: list[Subject] = Field(min_length=1, max_length=32)
    success_criteria: list[str] = Field(default_factory=list)
    targets: list[TargetConfig] = Field(min_length=1, max_length=32)
    timeout_seconds: float = Field(default=8, gt=0, le=60)
    max_output_bytes: int = Field(default=65536, ge=1024, le=1048576)

    @model_validator(mode="after")
    def references(self):
        ids = [subject.id for subject in self.subjects]
        if len(set(ids)) != len(ids):
            raise ValueError("Subject ids must be unique")
        if self.collector_host_id not in ids:
            raise ValueError("collector_host_id must identify a declared subject")
        for target in self.targets:
            if target.subject_id not in ids:
                raise ValueError("Every target must identify a declared subject")
            if target.kind in {"macos", "http"} and target.subject_id != self.collector_host_id:
                raise ValueError("Local macOS/HTTP probes must identify the collector host")
        return self
