from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class FileSpec(BaseModel):
    path: str = Field(description="Relative file path inside the sandbox workspace.")
    purpose: str = Field(description="Short description of what this file does.")


class ArchitecturePlan(BaseModel):
    app_name: str
    summary: str
    files: list[FileSpec]
    test_command: str = "pytest -q"


class GeneratedFile(BaseModel):
    path: str
    content: str


class CodeBundle(BaseModel):
    files: list[GeneratedFile]
    notes: str = ""


class ExecutionResult(BaseModel):
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


class StepTrace(BaseModel):
    step_index: int
    agent: Literal["architect", "builder", "sandbox", "debugger"]
    model: str
    status: Literal["ok", "failed"]
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    detail: str = ""


class ForgeRunReport(BaseModel):
    prompt: str
    workspace: str
    success: bool
    attempts: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_latency_ms: int
    plan: ArchitecturePlan | None = None
    traces: list[StepTrace] = Field(default_factory=list)
    final_output: str = ""

