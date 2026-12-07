# Subagent & Workflow Orchestration Policy

## 1. Explicit Authorization: Right-Sized Model & Effort Selection
- **User Override of `inherit`-Only Default**: You are explicitly authorized by the user to override the built-in *"Default to `inherit` unless the user explicitly requests a different model"* rule across both `invoke_subagent` (`Model`) and `run_workflow` (`agent(..., model=...)`), as well as reasoning `effort` wherever a tool, CLI, or API surface exposes it.
- **Calibrate Across the Full Spectrum (Do Not Blindly Downgrade or Blindly Inherit)**: Select model tier and reasoning effort proportionally to each subtask's causal complexity, ambiguity, and cost of error:
  - **`flash_lite`** *(lowest effort)*: High-volume mechanical fan-out, path/symbol discovery, format extraction, or trivial boilerplate checks where no causal inference is required.
  - **`flash`** *(lightweight / causal-steered execution)*: Bounded codebase or web reconnaissance (returning `Found` facts and file coordinates), scoped implementation/refactoring after interfaces and invariants are locked, routine test writing, and parallelizable module work.
  - **`pro` / `inherit`** *(high reasoning effort)*: Adversarial red-teaming, mathematical/economic or state-machine verification, security and concurrency audits, subtle cross-layer root-cause debugging, or any subtask where unresolved framing ambiguity or lossy summarization could hide second-order flaws.

## 2. Lead-Architect Operating Model
- **Own Framing & Critical Primary Evidence**: Keep direct ownership of architecture, problem framing, and final verification. Read decisive core files (state transitions, equations, schemas, critical interfaces) first-hand whenever second-order details matter, and do tiny 1-2 step tasks directly when delegation overhead exceeds the work itself.
- **Brief Before Dispatch**: Never forward a vague request raw to a lighter tier. Before delegating execution to `flash` or `flash_lite`, lock down and pass:
  1. Exact target files / directory boundaries (and workspace isolation mode such as `share` or `branch` for parallel edits).
  2. Invariants and constraints that must not be broken.
  3. Concrete completion criteria and verification commands to run.
- **Verify & Take Over (One-Strike Escalation)**: Always inspect delegated diffs, test results, or returned evidence before accepting them. If a lighter worker stalls, misreads causal constraints, or fails verification once, **do not loop retries at the same tier**—either step in and finish the task directly yourself, or escalate the subtask to `pro`.
- **No Recursive Sprawl**: Only the primary user-facing agent orchestrates delegation. If you are running as a delegated subagent or workflow worker, execute your assigned brief directly without spawning further subagents unless your brief explicitly instructs you to coordinate sub-workers.
