"""Explicit transport schemas. Never serialize an agent or a full run snapshot."""

from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool

from forge_agent.observability.models import RunSpan

Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=2**63 - 1)]
NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class CreateTask(Command):
    agent: NonBlank
    input: NonBlank
    session_id: NonBlank | None = None
    workspace_id: NonBlank | None = None
    input_artifact_ids: tuple[NonBlank, ...] = ()


class Availability(Command):
    enabled: StrictBool


class Approval(Command):
    interrupt_id: NonBlank
    approved: StrictBool


class Receipt(Command):
    operation_id: NonBlank
    output: JsonValue


class AgentInfo(BaseModel):
    name: str
    version: str
    description: str
    provider: str | None
    model: str | None
    tools: list[str]
    subagents: tuple[str, ...]
    entrypoint: bool
    can_start: bool


class ToolOption(BaseModel):
    name: str
    description: str
    write: bool = False
    requires_approval: bool = False
    source: str = "local"


class SkillOption(BaseModel):
    name: str
    description: str
    version: str = "1"
    requires_tools: list[str] = Field(default_factory=list)


class AgentOptions(BaseModel):
    enabled: bool
    tools: list[ToolOption]
    skills: list[str]
    skill_details: list[SkillOption] = Field(default_factory=list)
    default_provider: str | None
    default_model: str | None
    models: list[str]


class CreateAgent(Command):
    name: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    description: str = ""
    instructions: NonBlank
    model_name: NonBlank | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int = Field(default=2048, gt=0, le=16384)
    tools: tuple[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")], ...] = ()
    skills: tuple[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")], ...] = ()


class UpdateAgent(Command):
    description: str = ""
    instructions: NonBlank
    model_name: NonBlank | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int = Field(default=2048, gt=0, le=16384)
    tools: tuple[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")], ...] = ()
    skills: tuple[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")], ...] = ()


class AgentConfigView(BaseModel):
    name: str
    version: str
    description: str
    instructions: str
    model_name: str | None
    temperature: float | None
    max_output_tokens: int
    tools: list[str]
    skills: list[str]


class RunView(RunSpan):
    output: str | None
    error: str | None
    waiting_payload: dict[str, JsonValue]
    artifact_ids: tuple[str, ...]
    source_run_id: str | None
