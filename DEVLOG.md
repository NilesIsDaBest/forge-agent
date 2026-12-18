# ForgeAgent — Development Log

## 2026-12-18
### Multi-Model Orchestration, Schema Repair, Regression Rollback & Demo Mode
- **Role-Specific Models** (`orchestrator.py`, `cli.py`): Added `--architect-model`, `--builder-model`, and `--debugger-model` flags so each agent can run on a different model.
- **Schema Repair & `--demo` Mode** (`llm.py`, `cli.py`): Added 1-retry Pydantic validation repair in `OpenRouterClient` and offline `DemoLLMClient` (`forge "..." --demo`).
- **Regression-Count Guard** (`orchestrator.py`): Snapshots best workspace state and rolls back automatically if a debugger patch increases failing test count.

### Initial Release: Self-Healing Multi-Agent App Builder
- **Core Pipeline** (`src/forge_agent/`):
  - `schemas.py`: Strict Pydantic v2 models for `ArchitecturePlan`, `CodeBundle`, `ExecutionResult`, `StepTrace`, and `ForgeRunReport`.
  - `llm.py`: `OpenRouterClient` with schema-enforced JSON extraction, token accounting, and latency tracking.
  - `sandbox.py`: Isolated workspace with path-traversal guard and timed `pytest` execution.
  - `agents.py` & `orchestrator.py`: `ArchitectAgent -> BuilderAgent -> Sandbox -> DebuggerAgent` self-healing loop.
  - `cli.py`: Rich terminal trace table and JSON report export.
- **Verification** (`tests/test_forge_pipeline.py`): Added deterministic `pytest` suite covering path-traversal security, 2-attempt self-healing recovery, and retry-exhaustion handling.

