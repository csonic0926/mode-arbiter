# Mode Arbiter

## Author's Note

> If you miss the human-computer interaction experience of Claude Code back when Opus 4.6 was still available—or want lightweight, associative models like Neon in Antigravity (`agy`) to reason through causal structure instead of lexical autocomplete—this instruction pack is for you.

## What this is

Mode Arbiter is a public, installable instruction and attention-steering pack for **OpenAI Codex** and **Google Antigravity (`agy` CLI / IDE / App)**.

It is intentionally **not** a general LLM prompt collection and not a multi-agent framework. Depending on your target platform, it installs either a Codex instruction + skill set or a model-scoped Antigravity `PreInvocation` hook so the model behaves more deliberately:

- calibrate the user's real intent (`Found` vs `Inferred` vs `Target`) and route casual dialogue away from report generation;
- choose between exploratory reframing (`HSFRM`), disciplined convergence (`HDPRM`), and reciprocal co-construction (`DUET` vs `DELIVERY`) per turn;
- break associative first-frame lock-in and trace state writers, readers, and causal invariants before mutating code;
- inspect adjacent local context before committing on non-trivial tasks;
- avoid premature status reports or "next steps" lists when the objective is not actually done;
- keep final user-facing replies compressed so every sentence advances the dialogue state.

---

## Quick install

```bash
git clone https://github.com/csonic0926/mode-arbiter.git
cd mode-arbiter

# Install for Google Antigravity (agy) — orchestration + /new repo memory + Neon causal hook
./install.sh --agy

# Install for OpenAI Codex
./install.sh --codex

# Install for both platforms (or run ./install.sh interactively to pick)
./install.sh --all
```

---

## Platform 1: Google Antigravity (`agy`)

### Three-layer architecture: Lead-Architect Orchestration + `/new`-Ready Repo Memory + Model-Scoped Causal Hook

Static global rules (`~/.gemini/GEMINI.md`) load on **every** model, whereas lifecycle hooks inspect `modelName`, `cwd`, and tool events dynamically. The `--agy` installer combines three complementary layers:

1. **Global Orchestration, Thin Control-Plane Gate & Context-Isolation Policy (`~/.gemini/GEMINI.md`, managed marker block):**
   - Overrides the built-in *"Default to `inherit`"* subagent restriction across `invoke_subagent` and `run_workflow` (`agent(..., model=...)`).
   - Calibrates model tier (`flash_lite` / `flash` / `pro` / `inherit`) and reasoning `effort` across the full spectrum—enforcing a **mandatory context-isolation & Carbon thin control-plane gate**: external/sibling repos, >4-file discovery, render/QA loops, **and any Carbon/`pro` edit task requiring `>2` tool rounds or `>15` lines changed (even in a single file)** must be delegated to Neon (`Model="flash"`).
   - Recommends running the primary control plane on **`Carbon (Medium)`** paired with a **resident warm Neon worker** (`invoke_subagent(TypeName="self", Model="flash", ...)` reused across turns via `send_message(Recipient=<conversationId>, ...)`) or **`run_workflow` Neon pipelines** (`agent(..., model="flash")` with `pipeline`/`parallel`) for multi-stage work.
   - *(Pass `./install.sh --agy --no-orchestration` to skip modifying `~/.gemini/GEMINI.md`.)*
2. **Cross-Session Per-Repo Memory & `/new` Handoff Hook (`PreInvocation` + `PostToolUse` + `Stop`):**
   - Designed so you can confidently run **`/new` on every task** without losing repo knowledge or polluted `git status`:
     - **Durable Repo Memory (`MEMORY.md` + `<topic>.md`)**: Progressive-disclosure index (`<=120` lines inlined; topic files read on demand). In `auto` / `claude` mode, shares `~/.claude/projects/<repo-slug>/memory/` **bi-directionally with Claude Code** so both tools share one project brain; falls back to `~/.gemini/repo-memory/<repo-slug>/memory/` when `~/.claude` is absent (or with `--memory-mode standalone`).
     - **Rolling Task Handoff (`HANDOFF.md`)**: Overwrite-in-place (`<=50` lines) summary of active branch, latest commit/preview URL, completed work, and open blockers, stored out-of-tree in a sibling `agy-handoff/` folder (`~/.claude/projects/<repo-slug>/agy-handoff/` or `~/.gemini/repo-memory/<repo-slug>/agy-handoff/`).
     - **Zero-Token `Stop` Hook Safety Net (`LAST_SESSION.md`)**: Automatically captures branch, HEAD commit, dirty files, and the last user request + assistant outcome on turn completion (`0` LLM tokens), preserving continuity even if you hit `/new` immediately after a Q&A turn.
     - **Zero Permission Popups (`<artifactDir>/scratch/repo-memory/` mirror)**: Mirrors repo memory into each session's sandboxed `scratch/repo-memory/` directory and syncs edits back via `PostToolUse` / `Stop`—no `BypassSandbox` or out-of-workspace prompts needed.
   - *(Pass `./install.sh --agy --no-memory` to disable repo memory, `--memory-mode claude|standalone` to pin storage location, or `--skip-home` / `--no-skip-home` to exclude or include `$HOME`-rooted sessions — `$HOME` is included by default so personal cross-project sessions share `~/.claude/projects/<home-slug>/memory/`.)*
3. **Model-Scoped Multi-Route Causal & Carbon Stability Hook (`PreInvocation`):**
   - **Neon / `flash` route (`["neon", "flash"]` -> `mode_arbiter_neon.md`):** injects the self-contained `mode_arbiter_neon.md` causal/attention scaffolding once per session. Pattern `"flash"` matches `flash` / `gemini-*-flash` accurately while **never matching `flash_lite` / `flash-lite`** (which stay at `{}` zero injection). Structured `run_workflow` `finish` JSON outputs omit the 3-line mode header to keep schema validation intact.
   - **Carbon / `pro` Thin Control-Plane route (`["carbon", "pro"]` -> `mode_arbiter_carbon.md`, primary conversations only):** injects a concise thin control-plane directive (zero `HSFRM/HDPRM/COLLAB` header) keeping Carbon on `<=2` inline probes/turn and steering execution to warm Neon subagents or `run_workflow`.
   - **Cross-`/new` Model Persistence:** persists the primary session's resolved model per `app_data_dir` (isolated across `antigravity-cli`, `antigravity-cli-alt`, etc.) with `<app_data_dir>/settings.json` fallback so `/new` sessions starting with `modelName: "auto"` retain the active route immediately (and delegated subagents never overwrite the primary model cache).
   - **Carbon Anti-Disconnect Guard (`carbon_guard`, primary conversations only):**
     - **Mid-turn inline loop brake:** injects a one-shot soft brake at `invocationNum == 3` and a final hard brake at `invocationNum == 6` (never spamming intermediate steps or subagents) to prevent long inline tool loops from triggering `language_server` streaming RPC disconnects.
     - **Long-trajectory step checkpoints:** emits a bucketed checkpoint at step `35, 50, 65, ...` (new turns only) with a concise TUI `user_markdown` banner and a reminder for Carbon to sync `HANDOFF.md` before `/new` or `/compact`.

### Installed files (`--agy`)

```text
~/.gemini/GEMINI.md                                  # Managed orchestration & memory block (preserves your other rules)
~/.gemini/config/hooks.json                          # Merged 'mode-arbiter' key (backs up existing hooks.json)
~/.gemini/config/mode-arbiter/mode_arbiter_neon.md
~/.gemini/config/mode-arbiter/mode_arbiter_carbon.md
~/.gemini/config/mode-arbiter/mode_arbiter_hook.py
~/.gemini/config/mode-arbiter/repo_memory_hook.py
~/.gemini/config/mode-arbiter/config.json
```

### Customizing routes, `carbon_guard`, & periodic reminders (`agy`)

By default, `config.json` enables dual routes (Neon/`flash` + primary-only Carbon/`pro`) and `carbon_guard`, with `reminder_interval = 0`. You can tune this at install time or by editing `~/.gemini/config/mode-arbiter/config.json`:

```bash
# Override Neon route model patterns (or use '*' for all models)
./install.sh --agy --models neon flash

# Inject a short 1-line causal reminder every 4 user turns on Neon sessions
./install.sh --agy --reminder-interval 4
```

`~/.gemini/config/mode-arbiter/config.json`:

```json
{
  "routes": [
    {
      "models": ["neon", "flash"],
      "instruction_file": "mode_arbiter_neon.md"
    },
    {
      "models": ["carbon", "pro"],
      "instruction_file": "mode_arbiter_carbon.md",
      "primary_only": true
    }
  ],
  "carbon_guard": {
    "enabled": true,
    "max_inline_invocations": 3,
    "hard_inline_invocations": 6,
    "step_warn_threshold": 35,
    "step_warn_interval": 15
  },
  "reminder_interval": 0,
  "reminder_text": "[Mode Arbiter Reminder] Anchor on causal structure rather than lexical association...",
  "repo_memory": {
    "enabled": true,
    "mode": "auto",
    "skip_home": false,
    "max_memory_lines": 120,
    "max_handoff_lines": 60
  }
}
```

---

## Platform 2: OpenAI Codex

### Installed files (`--codex`)

```text
~/.codex/instructions/mode_arbiter_codex.md
~/.codex/skills/codex-user-intent-task-calibration/SKILL.md
~/.codex/skills/codex-dialogue-state-compression/SKILL.md
~/.codex/skills/codex-conversation-mode/SKILL.md
~/.codex/skills/codex-continuation-phase-gate/SKILL.md
```

It also updates `~/.codex/config.toml` (creating a timestamped backup if the file already exists):

```toml
model_instructions_file = "~/.codex/instructions/mode_arbiter_codex.md"
```

### Included Codex skills

- **`codex-user-intent-task-calibration`**: separates explicit evidence from likely intent at turn entry and routes the turn as either `execution` or `conversation` (with artifact-scope protection).
- **`codex-dialogue-state-compression`**: strips filler from final execution replies so every sentence moves the conversation forward.
- **`codex-conversation-mode`**: keeps casual dialogue human and proportional instead of turning chat into a structured report.
- **`codex-continuation-phase-gate`**: prevents half-finished reconnaissance inside unresolved task loops from being presented as a final answer.

*(On `agy`, these four lifecycle behaviors are distilled directly into `mode_arbiter_neon.md` so no global skills pollute non-target models.)*

---

## Visible mode header

Mode Arbiter surfaces a compact conditioning anchor at the start of every response.

On **Antigravity (`agy` / Neon)** (dual-axis reasoning + collaboration):

```text
HSFRM: dominant
HDPRM: guardrail
COLLAB: duet
```

On **Codex**:

```text
HSFRM: dominant
HDPRM: guardrail
```

- **HSFRM** is the exploratory and causal-reframing mode for ambiguous, open-ended, or framing-unstable work.
- **HDPRM** is the evidence-bound convergence mode for constrained, implementation-heavy, or correctness-sensitive work.
- **COLLAB** (`delivery` vs `duet`) distinguishes turns ready for self-contained closure from turns where surfacing an open causal gap or tradeoff fork lets human judgment steer the frame.

If you prefer not to render the header, edit the `<visible_mode_header>` block in `agy/mode_arbiter_neon.md` or `mode_arbiter_codex.md` and re-run `./install.sh`.

---

## Updating

```bash
cd mode-arbiter
git pull
./install.sh --agy    # or --codex / --all
```

Re-running `--agy` preserves your existing `target_models` and `reminder_interval` in `~/.gemini/config/mode-arbiter/config.json` unless you pass `--models` or `--reminder-interval` to override them.

## Uninstalling

```bash
# Uninstall from Antigravity (removes ~/.gemini/config/mode-arbiter, cleans 'mode-arbiter' in hooks.json & GEMINI.md, preserves saved repo memories)
./install.sh --agy --uninstall

# Uninstall from Codex
./install.sh --codex --uninstall

# Uninstall from both
./install.sh --all --uninstall
```

## License

MIT
