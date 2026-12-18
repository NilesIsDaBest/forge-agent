from __future__ import annotations

from pathlib import Path
from typing import TypeVar

import pytest
from pydantic import BaseModel

from forge_agent.llm import DemoLLMClient, LLMResponse
from forge_agent.orchestrator import ForgeOrchestrator
from forge_agent.sandbox import Sandbox, SandboxSecurityError
from forge_agent.schemas import ArchitecturePlan, CodeBundle, FileSpec, GeneratedFile

T = TypeVar("T", bound=BaseModel)


class ScriptedLLMClient:
    """Deterministic mock LLM client for verifying multi-agent orchestration & self-healing."""

    def __init__(self, broken_on_build: bool = True) -> None:
        self.model = "mock/scripted"
        self.broken_on_build = broken_on_build
        self.calls: list[str] = []

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
        if schema is ArchitecturePlan:
            self.calls.append("architect")
            result = ArchitecturePlan(
                app_name="mini-calc",
                summary="Tiny calculator module with unit tests.",
                files=[
                    FileSpec(path="calc.py", purpose="Arithmetic helpers"),
                    FileSpec(path="test_calc.py", purpose="Unit tests"),
                ],
                test_command="pytest -q",
            )
            return result, LLMResponse("{}", 100, 50, 12, self.model)  # type: ignore[return-value]

        if "Failing Command:" in user_prompt:
            self.calls.append("debugger")
            fixed_impl = "def add(a: int, b: int) -> int:\n    return a + b\n"
            if not self.broken_on_build:
                fixed_impl = "def add(a: int, b: int) -> int:\n    return a - b\n"
            result = CodeBundle(
                files=[GeneratedFile(path="calc.py", content=fixed_impl)],
                notes="Fixed operator in add()",
            )
            return result, LLMResponse("{}", 180, 70, 15, self.model)  # type: ignore[return-value]

        self.calls.append("builder")
        impl = (
            "def add(a: int, b: int) -> int:\n    return a - b\n"
            if self.broken_on_build
            else "def add(a: int, b: int) -> int:\n    return a + b\n"
        )
        tests = (
            "from calc import add\n\n"
            "def test_add():\n"
            "    assert add(2, 3) == 5\n"
        )
        result = CodeBundle(
            files=[
                GeneratedFile(path="calc.py", content=impl),
                GeneratedFile(path="test_calc.py", content=tests),
            ]
        )
        return result, LLMResponse("{}", 200, 90, 20, self.model)  # type: ignore[return-value]


def test_sandbox_blocks_path_traversal(tmp_path: Path) -> None:
    sandbox = Sandbox(tmp_path / "ws")
    with pytest.raises(SandboxSecurityError):
        sandbox.write_files([GeneratedFile(path="../escape.py", content="print('bad')")])


def test_sandbox_blocks_disallowed_test_command(tmp_path: Path) -> None:
    sandbox = Sandbox(tmp_path / "ws")
    with pytest.raises(SandboxSecurityError):
        sandbox.run_verification("rm -rf /")


def test_self_healing_loop_recovers_from_buggy_build(tmp_path: Path) -> None:
    client = ScriptedLLMClient(broken_on_build=True)
    orchestrator = ForgeOrchestrator(client=client, workspace_dir=tmp_path / "ws", max_retries=2)

    report = orchestrator.run("Build an add(a, b) calculator with pytest tests.")

    assert report.success is True
    assert report.attempts == 2
    assert client.calls == ["architect", "builder", "debugger"]
    assert report.total_prompt_tokens == 480
    assert report.total_completion_tokens == 210
    assert [t.agent for t in report.traces] == [
        "architect",
        "builder",
        "sandbox",
        "debugger",
        "sandbox",
    ]
    assert report.traces[2].status == "failed"
    assert report.traces[4].status == "ok"


def test_max_retries_exhausted_returns_failure_report(tmp_path: Path) -> None:
    class AlwaysBrokenClient(ScriptedLLMClient):
        def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
            if "Failing Command:" in user_prompt:
                self.calls.append("debugger")
                return (
                    CodeBundle(files=[GeneratedFile(path="calc.py", content="def add(a, b):\n    return 0\n")]),  # type: ignore[return-value]
                    LLMResponse("{}", 50, 20, 10, self.model),
                )
            return super().complete_json(system_prompt, user_prompt, schema)

    client = AlwaysBrokenClient(broken_on_build=True)
    orchestrator = ForgeOrchestrator(client=client, workspace_dir=tmp_path / "ws", max_retries=1)

    report = orchestrator.run("Build an add(a, b) calculator.")

    assert report.success is False
    assert report.attempts == 2
    assert client.calls == ["architect", "builder", "debugger"]


def test_demo_client_and_role_specific_models(tmp_path: Path) -> None:
    arch = DemoLLMClient(model="demo/architect-pro")
    build = DemoLLMClient(model="demo/coder-fast")
    debug = DemoLLMClient(model="demo/debugger-pro")

    orchestrator = ForgeOrchestrator(
        client=arch,
        workspace_dir=tmp_path / "demo_ws",
        max_retries=2,
        architect_client=arch,
        builder_client=build,
        debugger_client=debug,
    )
    report = orchestrator.run("Build a price * qty calculator")

    assert report.success is True
    assert report.attempts == 2
    assert report.traces[0].model == "demo/architect-pro"
    assert report.traces[1].model == "demo/coder-fast"
    assert report.traces[3].model == "demo/debugger-pro"


def test_regression_rollback_triggers_when_patch_breaks_more_tests(tmp_path: Path) -> None:
    class RegressionClient:
        def __init__(self) -> None:
            self.model = "mock/regression"
            self.debug_calls = 0

        def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
            if schema is ArchitecturePlan:
                return (
                    ArchitecturePlan(
                        app_name="reg-test",
                        summary="Two-test module",
                        files=[FileSpec(path="m.py", purpose="mod"), FileSpec(path="test_m.py", purpose="tests")],
                    ),  # type: ignore[return-value]
                    LLMResponse("{}", 10, 10, 5, self.model),
                )
            if "Failing Command:" in user_prompt:
                self.debug_calls += 1
                if self.debug_calls == 1:
                    # Worse patch: breaks BOTH tests (2 failed > 1 failed)
                    return (
                        CodeBundle(files=[GeneratedFile(path="m.py", content="def a(): return 0\ndef b(): return 0\n")]),  # type: ignore[return-value]
                        LLMResponse("{}", 10, 10, 5, self.model),
                    )
                # Good patch on second debug
                return (
                    CodeBundle(files=[GeneratedFile(path="m.py", content="def a(): return 1\ndef b(): return 2\n")]),  # type: ignore[return-value]
                    LLMResponse("{}", 10, 10, 5, self.model),
                )
            return (
                CodeBundle(
                    files=[
                        GeneratedFile(path="m.py", content="def a(): return 1\ndef b(): return 0\n"),
                        GeneratedFile(path="test_m.py", content="from m import a, b\ndef test_a(): assert a() == 1\ndef test_b(): assert b() == 2\n"),
                    ]
                ),  # type: ignore[return-value]
                LLMResponse("{}", 10, 10, 5, self.model),
            )

    orchestrator = ForgeOrchestrator(client=RegressionClient(), workspace_dir=tmp_path / "reg_ws", max_retries=2)
    report = orchestrator.run("Two-test module")

    assert report.success is True
    assert any("(after rollback)" in t.detail for t in report.traces if t.agent == "debugger")

