from __future__ import annotations

import time
from pathlib import Path

from forge_agent.agents import ArchitectAgent, BuilderAgent, DebuggerAgent
from forge_agent.llm import LLMClient
from forge_agent.sandbox import Sandbox
from forge_agent.schemas import ForgeRunReport, StepTrace


class ForgeOrchestrator:
    """Runs Plan -> Build -> Verify -> Self-Heal loop with full trace telemetry."""

    def __init__(
        self,
        client: LLMClient,
        workspace_dir: Path,
        max_retries: int = 3,
    ) -> None:
        self.client = client
        self.sandbox = Sandbox(workspace_dir)
        self.max_retries = max_retries
        self.architect = ArchitectAgent(client)
        self.builder = BuilderAgent(client)
        self.debugger = DebuggerAgent(client)

    def run(self, user_prompt: str) -> ForgeRunReport:
        t_start = time.perf_counter()
        traces: list[StepTrace] = []
        step = 1

        # 1. Architect phase
        plan, arch_meta = self.architect.plan(user_prompt)
        traces.append(
            StepTrace(
                step_index=step,
                agent="architect",
                model=arch_meta.model,
                status="ok",
                latency_ms=arch_meta.latency_ms,
                prompt_tokens=arch_meta.prompt_tokens,
                completion_tokens=arch_meta.completion_tokens,
                detail=f"Planned {len(plan.files)} file(s) for '{plan.app_name}'",
            )
        )
        step += 1

        # 2. Builder phase
        bundle, build_meta = self.builder.build(user_prompt, plan)
        self.sandbox.write_files(bundle.files)
        traces.append(
            StepTrace(
                step_index=step,
                agent="builder",
                model=build_meta.model,
                status="ok",
                latency_ms=build_meta.latency_ms,
                prompt_tokens=build_meta.prompt_tokens,
                completion_tokens=build_meta.completion_tokens,
                detail=f"Wrote {len(bundle.files)} file(s)",
            )
        )
        step += 1

        # 3. Verify & Self-Heal Loop
        attempts = 0
        success = False
        final_output = ""

        for attempt in range(1, self.max_retries + 2):
            attempts = attempt
            exec_result = self.sandbox.run_verification(plan.test_command)
            final_output = (exec_result.stdout + "\n" + exec_result.stderr).strip()
            traces.append(
                StepTrace(
                    step_index=step,
                    agent="sandbox",
                    model="local-subprocess",
                    status="ok" if exec_result.passed else "failed",
                    latency_ms=exec_result.duration_ms,
                    detail=f"Attempt {attempt}: exit={exec_result.exit_code}",
                )
            )
            step += 1

            if exec_result.passed:
                success = True
                break

            if attempt > self.max_retries:
                break

            # Debugger heals the failing workspace
            current_files = self.sandbox.read_all_files()
            patch, fix_meta = self.debugger.fix(user_prompt, current_files, exec_result)
            self.sandbox.write_files(patch.files)
            traces.append(
                StepTrace(
                    step_index=step,
                    agent="debugger",
                    model=fix_meta.model,
                    status="ok",
                    latency_ms=fix_meta.latency_ms,
                    prompt_tokens=fix_meta.prompt_tokens,
                    completion_tokens=fix_meta.completion_tokens,
                    detail=f"Patched {len(patch.files)} file(s)",
                )
            )
            step += 1

        total_latency_ms = int((time.perf_counter() - t_start) * 1000)
        return ForgeRunReport(
            prompt=user_prompt,
            workspace=str(self.sandbox.root),
            success=success,
            attempts=attempts,
            total_prompt_tokens=sum(t.prompt_tokens for t in traces),
            total_completion_tokens=sum(t.completion_tokens for t in traces),
            total_latency_ms=total_latency_ms,
            plan=plan,
            traces=traces,
            final_output=final_output,
        )

