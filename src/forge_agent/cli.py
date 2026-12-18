from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from forge_agent.llm import DemoLLMClient, LLMClient, OpenRouterClient
from forge_agent.orchestrator import ForgeOrchestrator


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="forge",
        description="ForgeAgent: Self-healing multi-agent app builder.",
    )
    parser.add_argument("prompt", help="Natural-language specification of the app/module to build.")
    parser.add_argument("--out", default="./workspace", help="Sandbox output directory (default: ./workspace).")
    parser.add_argument("--model", default="openrouter/free", help="Default OpenRouter model ID.")
    parser.add_argument("--architect-model", default=None, help="Optional override model for ArchitectAgent.")
    parser.add_argument("--builder-model", default=None, help="Optional override model for BuilderAgent.")
    parser.add_argument("--debugger-model", default=None, help="Optional override model for DebuggerAgent.")
    parser.add_argument("--max-retries", type=int, default=3, help="Max debugger self-heal retries.")
    parser.add_argument("--report", default="forge_report.json", help="Path to write JSON run report.")
    parser.add_argument("--demo", action="store_true", help="Run offline self-healing demo without an API key.")
    args = parser.parse_args()

    console = Console()
    if args.demo:
        base_client: LLMClient = DemoLLMClient(model="demo/architect")
        arch_client: LLMClient = base_client
        build_client: LLMClient = DemoLLMClient(model="demo/builder")
        debug_client: LLMClient = DemoLLMClient(model="demo/debugger")
        model_label = "offline-demo"
    else:
        base_client = OpenRouterClient(model=args.model)
        arch_client = OpenRouterClient(model=args.architect_model) if args.architect_model else base_client
        build_client = OpenRouterClient(model=args.builder_model) if args.builder_model else base_client
        debug_client = OpenRouterClient(model=args.debugger_model) if args.debugger_model else base_client
        model_label = args.model

    orchestrator = ForgeOrchestrator(
        client=base_client,
        workspace_dir=Path(args.out),
        max_retries=args.max_retries,
        architect_client=arch_client,
        builder_client=build_client,
        debugger_client=debug_client,
    )

    console.print(Panel.fit(f"[bold cyan]ForgeAgent[/bold cyan]\nModel: {model_label}\nWorkspace: {args.out}"))
    report = orchestrator.run(args.prompt)

    table = Table(title="Execution Trace")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Agent", style="cyan")
    table.add_column("Model", style="dim")
    table.add_column("Status")
    table.add_column("Latency", justify="right")
    table.add_column("Tokens (P/C)", justify="right")
    table.add_column("Detail")

    for t in report.traces:
        status_str = "[green]OK[/green]" if t.status == "ok" else "[red]FAILED[/red]"
        table.add_row(
            str(t.step_index),
            t.agent,
            t.model,
            status_str,
            f"{t.latency_ms} ms",
            f"{t.prompt_tokens}/{t.completion_tokens}",
            t.detail,
        )

    console.print(table)
    Path(args.report).write_text(report.model_dump_json(indent=2), encoding="utf-8")

    if report.success:
        console.print(f"[bold green]PASSED[/bold green] in {report.attempts} attempt(s) ({report.total_latency_ms} ms).")
        return 0

    console.print(f"[bold red]FAILED[/bold red] after {report.attempts} attempt(s).\n{report.final_output}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
