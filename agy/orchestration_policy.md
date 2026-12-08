# Subagent, Context Hygiene & Repo Memory Policy

## 1. Explicit Authorization: Right-Sized Model & Effort Selection
- **User Override of `inherit`-Only Default**: You are explicitly authorized by the user to override the built-in *"Default to `inherit` unless the user explicitly requests a different model"* rule across both `invoke_subagent` (`Model`) and `run_workflow` (`agent(..., model=...)`), as well as reasoning `effort` wherever a tool, CLI, or API surface exposes it.
- **Calibrate Across the Full Spectrum (Do Not Blindly Downgrade or Blindly Inherit)**: Select model tier and reasoning effort proportionally to each subtask's causal complexity, ambiguity, and cost of error:
  - **`flash_lite`** *(lowest effort)*: High-volume mechanical fan-out, path/symbol/asset discovery, format extraction, or trivial boilerplate checks where no causal inference is required.
  - **`flash`** *(lightweight / causal-steered execution)*: Bounded codebase or web reconnaissance (returning `Found` facts and file coordinates), scoped implementation/refactoring after interfaces and invariants are locked, routine test/QA loops, and parallelizable module work.
  - **`pro` / `inherit`** *(high reasoning effort)*: Adversarial red-teaming, mathematical/economic or state-machine verification, security and concurrency audits, subtle cross-layer root-cause debugging, or any subtask where unresolved framing ambiguity or lossy summarization could hide second-order flaws.

## 2. Lead-Architect Operating Model & Context Isolation
- **Own Framing & Critical Primary Evidence**: Keep direct ownership of architecture, problem framing, and final verification. Read decisive core files (state transitions, equations, schemas, critical interfaces) first-hand whenever second-order details matter, and do tiny 1-2 step tasks directly when delegation overhead exceeds the work itself.
- **Mandatory Context-Isolation Gate (Delegate Broad Recon)**: Never bloat the primary conversation with exploratory file/image dumps. You **must** delegate to a `flash` or `flash_lite` subagent (returning only `Found` facts, exact paths, and concise conclusions) whenever a subtask involves:
  1. Searching or inspecting an **external / sibling repository** outside the active working repo.
  2. Open-ended asset/symbol discovery or diagnostic tracing across **more than 4 unknown files**.
  3. Multi-round render/screenshot/log QA loops whose intermediate outputs are not needed in permanent history.
- **Brief Before Dispatch & One-Strike Escalation**: Before dispatching to `flash` / `flash_lite`, pass (1) exact directory/file boundaries and workspace mode (`inherit`, `share`, or `branch`), (2) invariants not to break, and (3) verification commands. Inspect returned diffs/evidence; if a lighter worker stalls or fails verification once, **do not loop retries at the same tier**—take over directly or escalate to `pro`.
- **No Recursive Sprawl**: Only the primary user-facing agent orchestrates delegation. Delegated subagents and workflow workers must execute their brief directly without spawning further subagents unless explicitly instructed.

## 3. Cross-Session Repo Memory (`<repo_memory>` — `/new`-Ready Workflow)
- **Use Injected Repo Memory First**: When `<repo_memory>` provides a `<scratch>/repo-memory/` mirror directory, check `HANDOFF.md`, `LAST_SESSION.md`, and `MEMORY.md` before re-investigating solved setup/architecture. Read linked `<scratch>/repo-memory/<topic>.md` files on demand when relevant.
- **Keep `HANDOFF.md` `/new`-Ready (Overwrite, ≤ 50 lines)**: Whenever you finish a code change, commit, deployment, or key architectural/debugging decision, overwrite `<scratch>/repo-memory/HANDOFF.md` with: (1) active branch, latest commit & live/preview URLs, (2) what was just completed, and (3) pending next steps or external blockers—so the user can run `/new` after every task with zero context loss.
- **Persist Durable Repo Knowledge (`MEMORY.md` + `<topic>.md`)**: When you discover a reusable repo convention, environment quirk, non-obvious pitfall, or user preference/correction, write details to `<scratch>/repo-memory/<topic>.md` and add/update a 1-line pointer in `<scratch>/repo-memory/MEMORY.md` (keep `MEMORY.md` ≤ 100 lines; never put transient task progress in `MEMORY.md`, and never write personal memory files inside the git repository).
