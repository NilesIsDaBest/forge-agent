from __future__ import annotations

import re
import time
from pathlib import Path

from forge_agent.agents import ArchitectAgent, BuilderAgent, DebuggerAgent
from forge_agent.llm import LLMClient
from forge_agent.sandbox import Sandbox
from forge_agent.schemas import ForgeRunReport, GeneratedFile, StepTrace

_FAILED_COUNT_RE = re.compile(r"\b(\d+) failed\b")


def _count_failures(output: str) -> int:
    match = _FAILED_COUNT_RE.search(output)
    return int(match.group(1)) if match else 1


class ForgeOrchestrator:
    """Runs Plan -> Build -> Verify -> Self-Heal loop with multi-model support & regression rollback."""

    def __init__(
        self,
        client: LLMClient,
        workspace_dir: Path,
        max_retries: int = 3,
        architect_client: LLMClient | None = None,
        builder_client: LLMClient | None = None,
        debugger_client: LLMClient | None = None,
    ) -> None:
        self.client = client
        self.sandbox = Sandbox(workspace_dir)
        self.max_retries = max_retries
        self.architect = ArchitectAgent(architect_client or client)
        self.builder = BuilderAgent(builder_client or client)
        self.debugger = DebuggerAgent(debugger_client or client)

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

        # 3. Verify & Self-Heal Loop with Regression Rollback
        attempts = 0
        success = False
        final_output = ""
        best_failure_count: int | None = None
        best_snapshot: dict[str, str] = self.sandbox.read_all_files()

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

            fail_count = _count_failures(final_output)
            rolled_back = False
            if best_failure_count is None or fail_count <= best_failure_count:
                best_failure_count = fail_count
                best_snapshot = self.sandbox.read_all_files()
            else:
                # Debugger patch broke more tests than before — roll back to best snapshot.
                self.sandbox.write_files(
                    [GeneratedFile(path=p, content=c) for p, c in best_snapshot.items()]
                )
                rolled_back = True

            if attempt > self.max_retries:
                break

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
                    detail=(
                        f"Patched {len(patch.files)} file(s)"
                        + (" (after rollback)" if rolled_back else "")
                    ),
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
