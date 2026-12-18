from __future__ import annotations

import json
from pathlib import Path

from forge_agent.llm import LLMClient, LLMResponse
from forge_agent.schemas import ArchitecturePlan, CodeBundle, ExecutionResult


class ArchitectAgent:
    SYSTEM_PROMPT = (
        "You are a senior software architect. Given a user app or module specification, "
        "design a minimal, clean Python package with a pytest test suite. "
        "Keep file paths relative (e.g., 'app.py', 'test_app.py') and set test_command to 'pytest -q'."
    )

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def plan(self, user_prompt: str) -> tuple[ArchitecturePlan, LLMResponse]:
        return self.client.complete_json(self.SYSTEM_PROMPT, user_prompt, ArchitecturePlan)


class BuilderAgent:
    SYSTEM_PROMPT = (
        "You are a senior Python engineer. Given an ArchitecturePlan, write complete, runnable, "
        "well-structured Python implementation and pytest unit test files. "
        "Do not leave TODOs or placeholders."
    )

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def build(self, user_prompt: str, plan: ArchitecturePlan) -> tuple[CodeBundle, LLMResponse]:
        prompt = (
            f"User Request:\n{user_prompt}\n\n"
            f"Architecture Plan:\n{plan.model_dump_json(indent=2)}"
        )
        return self.client.complete_json(self.SYSTEM_PROMPT, prompt, CodeBundle)


class DebuggerAgent:
    SYSTEM_PROMPT = (
        "You are a debugging specialist. You are given the current workspace files and the failing "
        "pytest/execution output. Return a CodeBundle containing ONLY the updated files needed to fix the failure."
    )

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def fix(
        self,
        user_prompt: str,
        workspace_files: dict[str, str],
        last_result: ExecutionResult,
    ) -> tuple[CodeBundle, LLMResponse]:
        # Prioritize files mentioned in the failing traceback and test files to minimize token bloat.
        combined_err = f"{last_result.stdout}\n{last_result.stderr}"
        focused = {
            path: content
            for path, content in workspace_files.items()
            if path in combined_err or Path(path).name.startswith("test_")
        }
        files_dump = json.dumps(focused or workspace_files, indent=2)
        prompt = (
            f"Original Request:\n{user_prompt}\n\n"
            f"Current Files:\n{files_dump}\n\n"
            f"Failing Command: {last_result.command} (exit={last_result.exit_code})\n"
            f"STDOUT:\n{last_result.stdout}\n\n"
            f"STDERR:\n{last_result.stderr}"
        )
        return self.client.complete_json(self.SYSTEM_PROMPT, prompt, CodeBundle)

