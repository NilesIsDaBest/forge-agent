from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from forge_agent.llm import OpenRouterClient
from forge_agent.orchestrator import ForgeOrchestrator


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="forge",
        description="ForgeAgent: Self-healing multi-agent app builder.",
    )
    parser.add_argument("prompt", help="Natural-language specification of the app/module to build.")
    parser.add_argument("--out", default="./workspace", help="Sandbox output directory (default: ./workspace).")
    parser.add_argument("--model", default="openrouter/free", help="OpenRouter model ID.")
    parser.add_argument("--max-retries", type=int, default=3, help="Max debugger self-heal retries.")
    parser.add_argument("--report", default="forge_report.json", help="Path to write JSON run report.")
    args = parser.parse_args()

    console = Console()
    client = OpenRouterClient(model=args.model)
    orchestrator = ForgeOrchestrator(
        client=client,
        workspace_dir=Path(args.out),
        max_retries=args.max_retries,
    )

    console.print(Panel.fit(f"[bold cyan]ForgeAgent[/bold cyan]\nModel: {args.model}\nWorkspace: {args.out}"))
    report = orchestrator.run(args.prompt)

    table = Table(title="Execution Trace")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Agent", style="cyan")
    table.add_column("Status")
    table.add_column("Latency", justify="right")
    table.add_column("Tokens (P/C)", justify="right")
    table.add_column("Detail")

    for t in report.traces:
        status_str = "[green]OK[/green]" if t.status == "ok" else "[red]FAILED[/red]"
        table.add_row(
            str(t.step_index),
            t.agent,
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

