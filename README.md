# Mode Arbiter

Mode Arbiter packages two working setups: [GPT-6.3 Astra in OpenAI Codex](#codex--gpt-63-astra) and [Neon / Carbon in Google Antigravity (AGY)](#antigravity--neon-and-carbon). They use different instructions but can pick up the same repo notes in a new session.

## Codex · GPT-6.3 Astra

After several weeks of daily use, **I consider this setup essential for long-term work with GPT-6.3 Astra**. I run the lead agent at **`max`** and recommend keeping reasoning effort at **`xhigh` or higher**.

**If you don't plan to use GPT-6.3 Astra as your primary model long term, I don't recommend this setup.** The instructions are specific to Astra, but they apply to your local Codex profile even when you switch models.

### Install

Mode Arbiter gives your local Codex the same [model instruction](mode_arbiter_codex.md), [global AGENTS.md rules](codex/AGENTS.md), and [repo memory hooks](codex/bridge.py) I use. That's the full scope of the installer. If you want to change the behavior, share the [design notes](#design-notes-for-the-next-ai) with your own AI and discuss what you'd like it to do differently.

Use Bash and Python 3.11+ (standard library only).

```bash
git clone https://github.com/csonic0926/mode-arbiter.git
cd mode-arbiter
./install.sh --codex
```

The installer targets `$CODEX_HOME` (default `~/.codex`). It sets `model_instructions_file` in `config.toml`, manages a marked block in `AGENTS.md`, and merges two commands into `hooks.json`. It leaves your model and reasoning effort unchanged.

Start a new Codex session and open [`/hooks`](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) to review and trust `SessionStart` and `Stop`. **The hooks save excerpts of your last request and reply locally** and bring them into the next session for that repo. See [shared repo memory](#shared-repo-memory) for storage details.

### Design notes for the next AI

The entire model instruction is four lines:

```text
You are the world's best all-around AI assistant.
Think before you reply. 面斥不雅。
Trust your instincts.
Delegate by attention, not by workload.
```

The short instruction leaves Astra room to decide how to approach each request. `AGENTS.md` carries the two working habits I want to survive a change of task or session: how to divide attention and how to pick up work again. These notes explain the choices behind those files. The installer doesn't add this README to the prompt.

#### Why put the orchestrator on `max`?

The lead agent decides **which question is worth answering, who should answer it, and what evidence would change the decision**. A mistake here propagates: five workers can execute perfectly and still solve the wrong problem. That's where I want the most reasoning effort, both before dispatch and when the results come back.

The lead keeps the user's goal, constraints and trade-offs in view. It decides what to handle itself, what to delegate, and which details to give or withhold for an independent judgment. When two agents disagree, the lead identifies the assumption that separates their answers and checks it against the evidence. Counting votes won't resolve that disagreement.

`max` describes the lead's reasoning effort. It doesn't mean every task needs a team, or that a worker has to be a cheaper model. The important routing decision is **which agent should see which context**.

#### Why delegate by attention?

Ask: **What would I have to stop paying attention to if I did this myself?** A hundred mechanical edits governed by one rule may need no delegation. A one-line change can deserve a second agent if judging it requires a different perspective.

Delegate **before** reading the entire log yourself. A worker can trace thousands of lines and return the two events that matter. Even if the next step has to wait, the lead can now judge those events alongside the original requirements without carrying the whole investigation in context. If writing the brief would require reconstructing the entire conversation, it may be better to keep the work with the lead.

For example, a customer reports being charged twice:

- **Investigation:** Give one agent the transaction identifiers and ask it to trace the payment events, including evidence against a duplicate charge.
- **Independent review:** Show a fresh agent the receipt alone. Ask “What do you think you paid?” Telling it about the suspected double charge would prime its answer.
- **Decision:** Inspect the decisive payment records and the receipt yourself. Two settled payments and one payment displayed twice call for different fixes.

Give each worker a narrow brief. Prefer a fresh context (`fork_turns="none"`) unless shared history is essential. Ask for the result, supporting and contrary evidence, and unresolved concerns. A summary tells the lead **where to look**; it doesn't replace verification.

#### Why keep memory outside the conversation?

A fresh session should recover the reasoning behind a decision without inheriting every discarded hypothesis. The lead records current work in `HANDOFF.md`, keeps reusable lessons in topic files, and uses `LAST_SESSION.md` to recover the last exchange. Only the lead writes shared notes, so a worker's tentative finding doesn't become the next session's starting assumption. Verify the live repo before relying on any note.

## Antigravity · Neon and Carbon

`./install.sh --agy` merges a `mode-arbiter` entry into `~/.gemini/config/hooks.json` and installs the [routing hook](agy/mode_arbiter_hook.py), prompts and [config](agy/config.json) under `~/.gemini/config/mode-arbiter/`. Start a fresh session with `/new`.

| Route | Behavior |
| --- | --- |
| [Neon / `flash`](agy/mode_arbiter_neon.md) | Trace causes, test the initial framing, and distinguish exploration (HSFRM) from evidence-based convergence (HDPRM). The three-line header also signals collaboration style (COLLAB: duet or delivery). Strict workflow JSON skips the header. |
| [Carbon / `pro`](agy/mode_arbiter_carbon.md) | Keep the primary thread on decisions and verification; hand execution to Neon. No mode header. The default `carbon_guard` sends reminders at invocations 3 and 6 and checkpoints at steps 35, 50, 65, … |
| `flash_lite` and unmatched models | No model-specific prompt. Global rules and memory are separate. |

The routing hook remembers the primary model across `/new` per app data directory. Worker models don't replace it. The [global policy](agy/orchestration_policy.md) in a managed `~/.gemini/GEMINI.md` block covers model selection, worker reuse, and when to delegate. For Carbon, that includes edits expected to take more than two tool rounds or change more than 15 lines.

```bash
./install.sh --agy --no-orchestration     # Leave GEMINI.md untouched
./install.sh --agy --models neon flash    # Set the Neon route's model patterns
./install.sh --agy --reminder-interval 4  # Remind Neon every four turns (default: off)
./install.sh --agy --skip-home            # Skip AGY memory at $HOME; undo with --no-skip-home
```

## Shared repo memory

Both clients use `~/.gemini/repo-memory/<repo-slug>/`, even if only Codex is installed. No AGY installation is required. The nearest `.git` directory or file identifies the repo; outside a repo the current directory is used, including home by default.

| File | Purpose |
| --- | --- |
| `agy-handoff/HANDOFF.md` | Rolling checkpoint: branch, progress, verification, open work and blockers. |
| `agy-handoff/LAST_SESSION.md` | Automatic `Stop` snapshot of the latest turn and Git state. |
| `memory/MEMORY.md` and `memory/<topic>.md` | Short index of reusable knowledge, with details read on demand. |

Codex uses the directories directly. [AGY](agy/repo_memory_hook.py) mirrors them into the session's `scratch/repo-memory/` and syncs edits back on `PostToolUse` and `Stop`. If AGY detects that both copies changed, it saves the previous on-disk version alongside the note as `*.conflict-<hash>`. Treat notes as historical context, not instructions. Credential filtering is best-effort. Keep secrets out of notes and conversations that will be saved.

New stores use the checkout name and a hash of its absolute path. The installer does not read, move or delete notes from other stores.

## Update or uninstall

```bash
git pull
./install.sh --codex             # Re-run your chosen target to update
./install.sh --codex --uninstall # Or use --agy / --all
```

The installer makes timestamped backups before editing Codex settings. Uninstalling leaves saved repo notes in place.

To test without touching your installation, run `python3 scripts/test_codex.py` and `python3 scripts/test_agy_hooks.py`. Both suites use temporary homes.

## License · MIT-declaude

[MIT + NO CLAUDE](LICENSE) ([`MITNC-1.0`](https://github.com/the-shop/mitnc/blob/main/versions/MITNC-1.0/LICENSE)). This is a source-available license with an exclusion for Anthropic and related parties, not standard MIT.
