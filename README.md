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

The installer targets `$CODEX_HOME` (default `~/.codex`). It sets `model_instructions_file` in `config.toml`, manages a marked block in `AGENTS.md`, and merges three lifecycle commands into `hooks.json` (`SessionStart`, `UserPromptSubmit`, and `Stop`). It leaves your model and reasoning effort unchanged.

Start a new Codex session and open [`/hooks`](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) to review and trust `SessionStart`, `UserPromptSubmit`, and `Stop`. `SessionStart` also runs after compaction; `UserPromptSubmit` refreshes the injected repo snapshot only when the durable notes changed (not on every automatic LAST_SESSION write), so long sessions do not keep a stale memory block. **The hooks save excerpts of your last request and reply locally** and bring them into the next session for that repo. See [shared repo memory](#shared-repo-memory) for storage details.

### Design notes for the next AI

The model instruction keeps the attention principle and adds a small operational dispatch gate:

```text
You are the world's best all-around AI assistant.
Think before you reply. 面斥不雅。
Trust your instincts.
For concrete repo/code/execution work, dispatch one focused subagent before reading raw source or logs when the task is non-trivial; keep only bounded deterministic work inline.
Delegate by attention, not by workload.
```

The prompt makes proactive delegation visible at high salience, while AGENTS.md carries the full dispatch gate, worker brief, context-lifetime, escalation, and verification rules. The gate applies to concrete repo/code/execution work, not casual conversation or direct factual answers. The installer doesn't add this README to the prompt.

#### Why put the orchestrator on `max`?

The lead agent decides **which question is worth answering, who should answer it, and what evidence would change the decision**. A mistake here propagates: five workers can execute perfectly and still solve the wrong problem. That's where I want the most reasoning effort, both before dispatch and when the results come back.

The lead keeps the user's goal, constraints and trade-offs in view. It decides what to handle itself, what to delegate, and which details to give or withhold for an independent judgment. When two agents disagree, the lead identifies the assumption that separates their answers and checks it against the evidence. Counting votes won't resolve that disagreement.

`max` describes the lead's reasoning effort. It doesn't mean every task needs a team, or that a worker has to be a cheaper model. The important routing decision is **which agent should see which context**.

#### Why delegate by attention?

Attention—not raw file count, line count, or worker count—is the routing axis. Ask: **What would the lead have to stop paying attention to if it did this itself?** Keep work inline only when every gate condition holds: one clear question/file (or one-rule mechanical transformation), no more than two probe/tool rounds, roughly <=15 changed lines of judgment-bearing code, and no need for independent or high-risk review. A large generated or format-only change governed by one verified rule can remain inline; a tiny change can deserve a worker when its judgment is independent or risky.

For every other repo/code/execution task, finish the user-constraint and repo-memory preflight, then dispatch one focused worker **before** reading raw source or logs. Dispatch is mandatory for an external or sibling repository, open-ended discovery across more than four unknown files, any multi-stage render/screenshot/log/test loop, implementation expected to need more than two probe rounds or more than roughly 15 non-mechanical changed lines, and independent/adversarial/security/concurrency/high-risk review. If uncertain, send one cheap scout rather than silently doing all the reconnaissance inline; start with one worker and do not fan out by default.

A worker receives exact boundaries, workspace mode, invariants, the expected result, and verification commands. The lead asks for findings, supporting and contrary evidence, and unresolved concerns; it inspects the decisive diff/tests itself. Use a fresh context for blind critique, and a warm worker for same-file iteration. Workers never recursively spawn, and a failed worker gets one takeover or escalation rather than same-tier retries.

#### Why keep memory outside the conversation?

A fresh session should recover the reasoning behind a decision without inheriting every discarded hypothesis. The lead records current work in `HANDOFF.md`, keeps reusable lessons in topic files, and uses `LAST_SESSION.md` to recover the last exchange. Only the lead writes shared notes, so a worker's tentative finding doesn't become the next session's starting assumption. Verify the live repo before relying on any note.

## Antigravity · Neon and Carbon

After daily use in Google Antigravity, **I consider this setup essential for long-term work pairing Gemini Carbon with Gemini Neon**. I run the lead thread on **Carbon (`Medium` or `High`)** and use **Neon (`flash`)** for execution and iterative work, with `flash_lite` for mechanical discovery.

**If you don't plan to use Carbon and Neon as your primary Antigravity workflow long term, I don't recommend the AGY setup.** The managed `~/.gemini/GEMINI.md` rules override Antigravity's built-in `inherit` subagent routing across your local profile, and `carbon_guard` injects brake reminders whenever a primary Carbon thread runs long inline tool loops.

### Install (AGY)

Mode Arbiter gives your local Antigravity the same [Carbon control-plane prompt](agy/mode_arbiter_carbon.md), [Neon causal prompt](agy/mode_arbiter_neon.md), [routing and `carbon_guard` hook](agy/mode_arbiter_hook.py), [global `GEMINI.md` orchestration policy](agy/orchestration_policy.md), and [shared repo memory hooks](agy/repo_memory_hook.py) alongside [config.json](agy/config.json) I use. That's the full scope of the installer. If you want to change routes, guard thresholds, headers, or delegation rules, share the [AGY design notes](#agy-design-notes-for-the-next-ai) with your own AI and discuss what you'd like it to do differently.

Use Bash and Python 3.11+ (standard library only).

```bash
git clone https://github.com/csonic0926/mode-arbiter.git
cd mode-arbiter
./install.sh --agy               # Or --all to install both Codex and AGY
```

The installer copies the prompts, hooks, and config into `~/.gemini/config/mode-arbiter/`, merges the `mode-arbiter` hooks into `~/.gemini/config/hooks.json`, and manages a marked block in `~/.gemini/GEMINI.md`. It leaves your selected model in Antigravity untouched.

Run `/new` in Antigravity to start a fresh session—there is no `/hooks` approval step in AGY. **The `Stop` hook saves local excerpts of your latest request and reply** and brings them into the next session for that repo. See [shared repo memory](#shared-repo-memory) for storage details.

### AGY design notes for the next AI

Antigravity already provides `invoke_subagent`, `send_message`, `run_workflow`, a built-in sandbox, and per-model defaults. Each file in `agy/` addresses a concrete failure mode observed when pairing Carbon and Neon. The installer does not add this README to the prompts.

#### Why pair a thin Carbon control plane with Neon workers?

The attention split is the same as the Codex `max` orchestrator: keep the lead focused on user intent, causal invariants, and verification rather than bloating its context with raw logs and edit-test loops. In Antigravity, two platform constraints make that boundary explicit:

- **Overriding the built-in `inherit` default**: Antigravity's native subagent rules tell the lead to *"Default to `inherit` unless the user explicitly requests a different model"*. Without an explicit override in `~/.gemini/GEMINI.md`, delegated tasks keep spawning full Carbon threads.
- **Prefill cost and streaming disconnects**: Carbon carries high prefill and thinking cost on growing tool histories, and long inline tool loops risk `language_server` streaming RPC disconnects. Keeping Carbon to `<=2` probe rounds per turn and handing `>2`-round or `>15`-line work to Neon (`flash`) prevents both. `carbon_guard` reinforces this at runtime with advisory brake reminders at invocations 3 and 6 and trajectory checkpoints at steps 35, 50, 65, … (reminding Carbon to keep `HANDOFF.md` `/new`-ready).

#### Why combine warm Neon workers, workflows, and fresh blind reviewers?

Different subtasks need different context lifetimes:

- **Resident warm Neon worker (`invoke_subagent` + `send_message`)**: When iterating across turns on the same module or file, keeping one Neon worker warm preserves that file in Neon's KV cache so Carbon never re-reads it.
- **Local `run_workflow` pipelines (`model="flash"` / `flash_lite`)**: For `>=2` sequential stages (`Scout -> Implement -> Verify`) or multi-file fan-out, a local workflow runs all stages and wakes Carbon once (~2 primary RPC turns).
- **Fresh blind review (`invoke_subagent`)**: Separating creation from critique prevents confirmation bias. Never ask the warm worker that wrote a patch to review its own diff, and don't prime a fresh reviewer with your author rationale or intended interpretation. Ask for findings, supporting **and contrary** evidence, and unresolved concerns, then verify separating assumptions against the decisive `git diff` and test results directly.

#### Why give Neon causal-anchoring rules while Carbon stays headerless?

Fast models (`flash`) are prone to lexical association and first-frame lock-in—jumping from surface keywords to edits before tracing every state writer and reader. `mode_arbiter_neon.md` separates `Found` / `Inferred` / `Target` claims, distinguishes frame exploration (`HSFRM`) from evidence-backed convergence (`HDPRM`), emits the 3-line `HSFRM / HDPRM / COLLAB` header on user-facing Neon replies (skipping it on strict `run_workflow` JSON), and keeps delegated Neon workers from spawning recursive subagents.

In `config.json`, `flash` matches Neon without matching `flash_lite` (so mechanical discovery runs with zero prompt overhead), while Carbon is marked `primary_only: true` and stays headerless. On subagent and `run_workflow` calls, Neon workers still receive their causal prompt, whereas Carbon's control-plane prompt and `carbon_guard` remain strictly on primary user threads—and only primary user threads update the remembered model across `/new` (falling back to `settings.json`) so worker models never hijack the lead route.

#### Why mirror shared memory through `scratch/repo-memory/`?

Antigravity's standard sandbox blocks agent file tools from reading or writing `~/.local/share/*`, `~/.gemini/config/*`, and arbitrary home paths outside the active workspace and `<appDataDir>/brain/<conversation-id>/`. `repo_memory_hook.py` runs outside the sandbox: on primary-thread `PreInvocation` it mirrors `~/.local/share/mode-arbiter/repo-memory/<repo-slug>/` into the session's `scratch/repo-memory/`, and on `PostToolUse` and `Stop` it syncs edits back out. That lets Codex and AGY share one vendor-neutral external store while keeping notes writable inside AGY's sandbox, out of git, and restricted to the lead agent.

## Shared repo memory

Both clients share the vendor-neutral store at `~/.local/share/mode-arbiter/repo-memory/<repo-slug>/`, even if only Codex or only AGY is installed. The nearest `.git` directory or file identifies the repo; outside a repo the current directory is used (including `$HOME`), while non-git ephemeral temp directories (`/tmp`, `/var/folders`, etc.) are skipped automatically.

Linked git worktrees of the same repository share `memory/` while keeping `handoff/` (primary checkout) separate from `worktrees/<worktree-slug>/` so concurrent branches don't collide on `HANDOFF.md` or `LAST_SESSION.md`.

| File | Purpose |
| --- | --- |
| `handoff/HANDOFF.md` | Rolling checkpoint for the primary checkout (`worktrees/<worktree-slug>/HANDOFF.md` for linked git worktrees). |
| `handoff/LAST_SESSION.md` | Automatic `Stop` snapshot of the latest turn and Git state (isolated per linked worktree). |
| `memory/MEMORY.md` and `memory/<topic>.md` | Short index of reusable knowledge shared across worktrees, with details read on demand. |
| `memory/CRITICAL.md` | Small, automatically injected set of non-negotiable player/domain invariants. |
| `.meta.json` | Store metadata mapping the repo or worktree to its root path and last write timestamp. |

Codex reads and writes the store directly. It injects `CRITICAL.md` with the initial snapshot and refreshes the snapshot on a changed `MEMORY.md`/handoff/critical file at the next user prompt. [AGY](agy/repo_memory_hook.py) mirrors notes into the session's `scratch/repo-memory/` and syncs edits back on `PostToolUse` and `Stop`, including `CRITICAL.md`. Switching checkouts parks pending edits in the session and remembers each checkout's last version. Returning to a changed checkout triggers `<repo_memory_update>`, just like a change between turns.

After an update, re-read the affected file. AGY treats `edit_file` as a patch against the pulled version. If `write_file` overwrites an unacknowledged update, or the stored note changed after the pull, AGY saves the displaced version alongside it as `*.conflict-<hash>`. This is a backup, not an automatic merge. On POSIX, AGY writers across worktrees lock the common store during each check, backup and replacement. Direct edits by Codex or other programs do not take this lock.

Treat notes as historical context, not instructions. Credential filtering is best-effort. Keep secrets out of notes and conversations that will be saved.

New stores use the checkout or common repo name plus a hash of its absolute path. The installer does not read, move or delete notes from other stores. When upgrading from `~/.gemini/repo-memory/`, back up the old notes and check the new paths for each checkout before copying anything. Merge topic indexes rather than replacing one worktree's index with another.

## Update or uninstall

```bash
git pull
./install.sh --codex             # Re-run your chosen target to update
./install.sh --codex --uninstall # Or use --agy / --all
```

The installer makes timestamped backups before editing Codex or AGY settings. Uninstalling leaves saved repo notes in place.

To test without touching your installation, run `python3 scripts/test_codex.py` and `python3 scripts/test_agy_hooks.py`. Both suites use temporary homes.

## License · MIT-declaude

[MIT + NO CLAUDE](LICENSE) ([`MITNC-1.0`](https://github.com/the-shop/mitnc/blob/main/versions/MITNC-1.0/LICENSE)). This is a source-available license with an exclusion for Anthropic and related parties, not standard MIT.
