# ForgeAgent

A **self-healing multi-agent app builder** that turns natural-language specs into tested Python code inside an isolated sandbox, automatically recovering from failing test runs with full token & latency telemetry.

## Architecture

```
User Spec
   │
   ▼
[Architect Agent] ──► Structured ArchitecturePlan (Pydantic)
   │
   ▼
[Builder Agent]   ──► Implementation + pytest suite
   │
   ▼
[Sandbox Runner]  ──► Executes `pytest -q` (with path-traversal guard)
   │
   ├── Pass ──► ForgeRunReport (JSON + Rich trace table)
   └── Fail ──► [Debugger Agent] reads stdout/stderr & patches files (up to max_retries)
```

## Key Engineering Highlights
- **Structured Outputs:** All agent handoffs are validated with strict **Pydantic v2** JSON schemas (`ArchitecturePlan`, `CodeBundle`, `ForgeRunReport`).
- **Sandboxed Execution:** Path-traversal protection (`SandboxSecurityError`) blocks writes outside the target workspace; test runs are timed and captured.
- **Self-Healing Loop:** Failing `pytest` tracebacks are fed back to `DebuggerAgent` for targeted patches.
- **Full Observability:** Every step logs agent role, model ID, latency (`ms`), and prompt/completion token counts to `forge_report.json`.

## Quickstart

```bash
pip install -e ".[dev]"
pytest
```

Run the offline self-healing demo (no API key required):

```bash
forge "Build a price calculator" --demo --out ./workspace
```

Or run live with role-specific models on OpenRouter:

```bash
export OPENROUTER_API_KEY="sk-or-..."
forge "Build a URL shortener service in Python with unit tests" \
  --architect-model openrouter/free \
  --builder-model qwen/qwen-2.5-7b-instruct:free \
  --debugger-model openrouter/free
```

