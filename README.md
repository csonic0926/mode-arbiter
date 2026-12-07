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

# Install for Google Antigravity (agy) — targets Neon by default, leaves Carbon untouched
./install.sh --agy

# Install for OpenAI Codex
./install.sh --codex

# Install for both platforms (or run ./install.sh interactively to pick)
./install.sh --all
```

---

## Platform 1: Google Antigravity (`agy`)

### Two-layer architecture: Lead-Architect Orchestration + Model-Scoped Causal Hook

Static global rules (`~/.gemini/GEMINI.md`) load on **every** model, whereas `PreInvocation` hooks inspect `modelName` dynamically. The `--agy` installer combines both cleanly:

1. **Global Orchestration Policy (`~/.gemini/GEMINI.md`, managed marker block):**
   - Overrides the built-in *"Default to `inherit`"* subagent restriction across `invoke_subagent` and `run_workflow` (`agent(..., model=...)`).
   - Calibrates model tier (`flash_lite` / `flash` / `pro` / `inherit`) and reasoning `effort` across the full spectrum—delegating bounded recon and well-scoped implementation to lighter tiers while keeping architecture, primary core-file evidence, math/invariant audits, and adversarial red-teaming on `pro` / `inherit` (with a 1-strike circuit breaker to take over directly if a lighter worker stalls).
   - *(Pass `./install.sh --agy --no-orchestration` if you only want the Neon hook without modifying `~/.gemini/GEMINI.md`.)*
2. **Model-Scoped Causal & Attention Hook (`~/.gemini/config/hooks.json` → `PreInvocation`):**
   - **Non-target models (e.g., Carbon):** returns `{}` immediately—zero Mode Arbiter tokens injected, keeping the lead model's reasoning environment clean.
   - **Target models (default: `neon`):** injects the self-contained `mode_arbiter_neon.md` causal/attention scaffolding once per conversation (and cleanly activates or deactivates across mid-session model switches).

### Installed files (`--agy`)

```text
~/.gemini/GEMINI.md                                  # Managed orchestration block (preserves your other rules)
~/.gemini/config/hooks.json                          # Merged 'mode-arbiter' key (backs up existing hooks.json)
~/.gemini/config/mode-arbiter/mode_arbiter_neon.md
~/.gemini/config/mode-arbiter/mode_arbiter_hook.py
~/.gemini/config/mode-arbiter/config.json
```

### Customizing target models & periodic reminders (`agy`)

By default, Mode Arbiter activates when the model name contains `neon` and injects once per session (`reminder_interval = 0`). You can tune this at install time or by editing `~/.gemini/config/mode-arbiter/config.json`:

```bash
# Target multiple model families (or use '*' for all models)
./install.sh --agy --models neon flash

# Inject a short 1-line causal reminder every 4 user turns to test long-session retention
./install.sh --agy --reminder-interval 4
```

`~/.gemini/config/mode-arbiter/config.json`:

```json
{
  "target_models": [
    "neon"
  ],
  "instruction_file": "mode_arbiter_neon.md",
  "reminder_interval": 0,
  "reminder_text": "[Mode Arbiter Reminder] Anchor on causal structure rather than lexical association..."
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
# Uninstall from Antigravity (removes ~/.gemini/config/mode-arbiter and cleans only the 'mode-arbiter' key in hooks.json)
./install.sh --agy --uninstall

# Uninstall from Codex
./install.sh --codex --uninstall

# Uninstall from both
./install.sh --all --uninstall
```

## License

MIT
