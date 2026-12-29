#!/usr/bin/env python3
"""Install or uninstall Mode Arbiter for OpenAI Codex and/or Google Antigravity (agy)."""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

# Removal only: identify unmodified files from the last pre-Astra release.
# Never scan other skills or delete a user's customized copy.
RETIRED_PROMPT_SHA256 = "c6f8c3c5ad1675f42d9573dd21d74b74b2aee6ebf7fe9ab195f47cf1ae78ea6f"
RETIRED_SKILL_SHA256 = {
    "codex-continuation-phase-gate": "d555263da666509a55901b783b757d970b29ba3f9be09c53e3297e3d5ee9113e",
    "codex-conversation-mode": "6ab84006dee8a5ef6caa8b385e71b4c9b1ff0db82ee62427811c7cdd946b67f8",
    "codex-dialogue-state-compression": "8c5c8d5d10ea0d0a1a6f772b5d24990f9400519b1a05a7bb0cbb4eca12f6226f",
    "codex-user-intent-task-calibration": "01f29f2b773c806b2351388d780acf6dda734a2288af428bb961005965db108a",
}
CODEX_BEGIN = "<!-- BEGIN MODE-ARBITER CODEX -->"
CODEX_END = "<!-- END MODE-ARBITER CODEX -->"
CODEX_BLOCK_RE = re.compile(rf"{CODEX_BEGIN}.*?{CODEX_END}\n?", re.DOTALL)
BRIDGE_EXAMPLE = "python3 -E -s ~/.codex/mode-arbiter/bridge.py"
BRIDGE_COMMAND = r""".+? -E -s .+?/bridge\.py['"]?"""
CODEX_HOOK_EVENTS = ("SessionStart", "UserPromptSubmit", "Stop")
CODEX_CONTEXT_LIMITS = {"SessionStart": 6000, "UserPromptSubmit": 6000}

AGY_HOOK_KEY = "mode-arbiter"
AGY_HOOK_COMMAND = "python3 ~/.gemini/config/mode-arbiter/mode_arbiter_hook.py"
AGY_MEMORY_HOOK_COMMAND = "python3 ~/.gemini/config/mode-arbiter/repo_memory_hook.py"
ORCH_BEGIN = "<!-- BEGIN MODE-ARBITER ORCHESTRATION -->"
ORCH_END = "<!-- END MODE-ARBITER ORCHESTRATION -->"
ORCH_BLOCK_RE = re.compile(
    rf"{re.escape(ORCH_BEGIN)}.*?{re.escape(ORCH_END)}\n?",
    re.DOTALL,
)


def timestamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def ensure_executable(path: Path) -> None:
    mode = path.stat().st_mode
    needed = mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    if mode != needed:
        path.chmod(needed)


def backup_file(path: Path) -> Path:
    backup = path.with_name(f"{path.name}.bak-{timestamp()}")
    shutil.copy2(path, backup)
    print(f"backed up {path} -> {backup}")
    return backup


# ---------------------------------------------------------------------------
# Codex installer / uninstaller
# ---------------------------------------------------------------------------


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def update_text(path: Path, text: str) -> None:
    if read_text(path) == text:
        return
    if path.exists():
        backup_file(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"updated {path}")


def codex_config(text: str, prompt: Path, uninstall: bool, *, pre_astra: bool) -> str:
    """Edit only the root setting. Never append it inside the last TOML table."""
    import tomllib

    key = "model_instructions_file"
    config = tomllib.loads(text)
    managed = (str(prompt), "~/.codex/instructions/mode_arbiter_codex.md")
    # The old installer appended this exact line at EOF, sometimes inside a
    # profile or project table. Only repair that footprint on a legacy upgrade.
    trailer = f'{key} = "{managed[1]}"\n'
    if pre_astra and key not in config and text.endswith("\n" + trailer):
        text = text[:-len(trailer)]
        config = tomllib.loads(text)
    old = config.get(key)
    if uninstall and old not in managed:
        return text
    line = f"{key} = {json.dumps(str(prompt), ensure_ascii=False)}\n"
    if old is None:
        return line + text

    # Keep a displaced user setting in place, commented out, for uninstall.
    previous = "# mode-arbiter previous: "
    match = re.search(r"(?m)^[ \t]*model_instructions_file[ \t]*=.*(?:\n|$)", text)
    if not match:
        raise ValueError(f"Cannot safely update {key}; use a single unquoted key.")
    before, after = text[:match.start()], text[match.end():]
    if uninstall:
        del config[key]
        line = ""
        if after.startswith(previous):
            saved = after[len(previous):].partition("\n")[0]
            restored = tomllib.loads(saved)
            if set(restored) == {key}:
                config.update(restored)
                after = after[len(previous):]
    elif old == str(prompt):
        return text
    else:
        config[key] = str(prompt)
        if old not in managed:
            line += previous + match.group()
    updated = before + line + after
    if tomllib.loads(updated) != config:
        raise ValueError(f"Refusing to change other TOML settings while editing {key}.")
    return updated


def _legacy_codex_hook(command: str) -> bool:
    """Recognize the standalone Python hook, not wrappers or references to it."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        python, ignore_env, no_user_site, script = lexer
    except ValueError:
        return False
    return (
        re.fullmatch(r"python3(?:\.\d+)?", Path(python).name) is not None
        and (ignore_env, no_user_site) == ("-E", "-s")
        and script.startswith(("/", "~/"))
        and script.endswith("/.local/share/codex-repo-memory/bridge.py")
    )


def codex_hooks(text: str, command: str, previous: str | None, enabled: bool) -> str:
    """Merge our memory lifecycle handlers, leaving other events and groups alone."""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("Expected an object with a 'hooks' map in Codex hooks.json.")
    hooks = data.get("hooks", {})
    changed = False
    for event in CODEX_HOOK_EVENTS:
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"Expected a list for Codex {event} hooks.")
        found = False
        for group in list(groups):
            scoped = bool(group.get("matcher"))
            handlers = group["hooks"]
            for handler in list(handlers):
                cmd = handler.get("command")
                if handler.get("type") != "command" or not isinstance(cmd, str):
                    continue
                # Never adopt a scoped legacy hook. An exact reference to our
                # own installed runtime, though, must not be duplicated or orphaned.
                if scoped and cmd != command:
                    continue
                if cmd not in (command, previous) and not (enabled and _legacy_codex_hook(cmd)):
                    continue
                if enabled and not scoped and not found:
                    changed |= cmd != command
                    handler["command"] = command
                    limit = CODEX_CONTEXT_LIMITS.get(event)
                    if limit is not None and handler.get("additionalContextLimit") != limit:
                        handler["additionalContextLimit"] = limit
                        changed = True
                    found = True
                else:
                    handlers.remove(handler)
                    changed = True
                    if not handlers:
                        groups.remove(group)
        if enabled and not found:
            handler = {"type": "command", "command": command, "timeout": 15}
            if event in CODEX_CONTEXT_LIMITS:
                handler["additionalContextLimit"] = CODEX_CONTEXT_LIMITS[event]
            groups.append({"hooks": [handler]})
            changed = True
        if groups:
            hooks[event] = groups
        elif changed:
            hooks.pop(event, None)
    if not changed:
        return text
    data["hooks"] = hooks
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def remove_stock_file(path: Path, *digests: str) -> None:
    if path.resolve() != path:  # Never follow a linked skill or directory to delete its source.
        return
    if path.is_file() and file_digest(path) in digests:
        path.unlink()
        print(f"removed {path}")
        if not any(path.parent.iterdir()):
            path.parent.rmdir()


def configure_codex(codex: Path, *, uninstall: bool) -> None:
    prompt = codex / "instructions" / "mode_arbiter_codex.md"
    agents = codex / "AGENTS.md"
    config = codex / "config.toml"
    hooks = codex / "hooks.json"
    runtime = codex / "mode-arbiter"
    command = shlex.join([sys.executable, "-E", "-s", str(runtime / "bridge.py")])
    template = (ROOT / "codex" / "AGENTS.md").read_text(encoding="utf-8").strip()
    policy = read_text(agents)
    block = CODEX_BLOCK_RE.search(policy)

    # Adopt an exact, previously hand-installed Astra pair (only paths may differ).
    # Its hook command must be replaced, not registered twice.
    previous = None
    if not block and not uninstall:
        manual = re.escape(template).replace(re.escape(BRIDGE_EXAMPLE), BRIDGE_COMMAND)
        block = re.search(rf"^{manual}$\n?", policy, re.MULTILINE)
    if block:
        old = re.search(
            rf'^({BRIDGE_COMMAND}) "/absolute/path/to/target/repo"$', block.group(), re.MULTILINE
        )
        if old:
            previous = old.group(1)
    if uninstall:
        policy = CODEX_BLOCK_RE.sub("", policy)
    else:
        body = template.replace(BRIDGE_EXAMPLE, command)
        managed = f"{CODEX_BEGIN}\n{body}\n{CODEX_END}\n"
        if block:
            policy = policy[:block.start()] + managed + policy[block.end():]
        else:
            sep = "\n" if policy and not policy.endswith("\n") else ""
            policy += sep + managed

    # Validate both config formats before touching any files.
    pre_astra = prompt.is_file() and file_digest(prompt) == RETIRED_PROMPT_SHA256
    toml_text = codex_config(read_text(config), prompt, uninstall, pre_astra=pre_astra)
    hook_text = codex_hooks(read_text(hooks), command, previous, enabled=not uninstall)
    if pre_astra:
        for name, digest in RETIRED_SKILL_SHA256.items():
            remove_stock_file(codex / "skills" / name / "SKILL.md", digest)

    if uninstall:
        remove_stock_file(prompt, file_digest(ROOT / prompt.name), RETIRED_PROMPT_SHA256)
    else:
        update_text(prompt, (ROOT / prompt.name).read_text(encoding="utf-8"))
    for source in (ROOT / "codex" / "bridge.py", ROOT / "agy" / "repo_memory_hook.py"):
        if uninstall:
            remove_stock_file(runtime / source.name, file_digest(source))
        else:
            update_text(runtime / source.name, source.read_text(encoding="utf-8"))
    if uninstall:
        pycache = runtime / "__pycache__"
        if pycache.is_dir() and not pycache.is_symlink():
            shutil.rmtree(pycache)
            print(f"removed {pycache}")
        if runtime.is_dir() and not runtime.is_symlink() and not any(runtime.iterdir()):
            runtime.rmdir()
            print(f"removed {runtime}")
    update_text(hooks, hook_text)
    update_text(agents, policy)
    update_text(config, toml_text)
    if not uninstall:
        print("Review the SessionStart, UserPromptSubmit and Stop commands in Codex with /hooks.")


# ---------------------------------------------------------------------------
# Antigravity (agy) installer / uninstaller
# ---------------------------------------------------------------------------


def agy_paths(home: Path) -> tuple[Path, Path, Path, Path]:
    gemini_dir = home / ".gemini"
    gemini_config = gemini_dir / "config"
    return (
        gemini_config,
        gemini_config / "mode-arbiter",
        gemini_config / "hooks.json",
        gemini_dir / "GEMINI.md",
    )


def install_agy_orchestration_policy(gemini_md_path: Path) -> None:
    policy_body = (ROOT / "agy" / "orchestration_policy.md").read_text(encoding="utf-8").strip()
    managed_block = f"{ORCH_BEGIN}\n{policy_body}\n{ORCH_END}\n"

    gemini_md_path.parent.mkdir(parents=True, exist_ok=True)
    existing = gemini_md_path.read_text(encoding="utf-8") if gemini_md_path.exists() else ""

    if not existing.strip():
        gemini_md_path.write_text(managed_block, encoding="utf-8")
        print(f"wrote orchestration policy to {gemini_md_path}")
        return

    # Upgrade an unmarked exact copy cleanly without duplicating it
    if existing.strip() == policy_body:
        gemini_md_path.write_text(managed_block, encoding="utf-8")
        print(f"wrapped orchestration policy markers in {gemini_md_path}")
        return

    if ORCH_BLOCK_RE.search(existing):
        updated = ORCH_BLOCK_RE.sub(lambda _: managed_block, existing, count=1)
        if updated == existing:
            print(f"orchestration policy already up to date in {gemini_md_path}")
            return
        backup_file(gemini_md_path)
        gemini_md_path.write_text(updated, encoding="utf-8")
        print(f"updated orchestration policy block in {gemini_md_path}")
        return

    backup_file(gemini_md_path)
    sep = "" if existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    gemini_md_path.write_text(existing + sep + managed_block, encoding="utf-8")
    print(f"appended orchestration policy block to {gemini_md_path}")


def _remove_orch_block(existing: str) -> str:
    match = ORCH_BLOCK_RE.search(existing)
    if not match:
        return existing
    before = existing[:match.start()]
    after = existing[match.end():]
    if not before.strip() and not after.strip():
        return ""
    if not before.strip():
        return after.lstrip("\n")
    if not after.strip():
        return before.rstrip("\n") + "\n"
    sep = "\n" if (before.endswith("\n") or after.startswith("\n")) else ""
    if before.endswith("\n\n") or after.startswith("\n"):
        sep = "\n\n"
    return before.rstrip("\n") + sep + after.lstrip("\n")


def uninstall_agy_orchestration_policy(gemini_md_path: Path) -> None:
    if not gemini_md_path.exists():
        return
    existing = gemini_md_path.read_text(encoding="utf-8")
    if not existing.strip():
        return

    policy_body = (ROOT / "agy" / "orchestration_policy.md").read_text(encoding="utf-8").strip()
    if ORCH_BLOCK_RE.search(existing):
        backup_file(gemini_md_path)
        updated = _remove_orch_block(existing)
        if not updated.strip():
            gemini_md_path.unlink()
            print(f"removed {gemini_md_path}")
        else:
            gemini_md_path.write_text(updated, encoding="utf-8")
            print(f"removed orchestration policy block from {gemini_md_path}")
    elif existing.strip() == policy_body:
        backup_file(gemini_md_path)
        gemini_md_path.unlink()
        print(f"removed {gemini_md_path}")


def install_agy(home: Path) -> None:
    gemini_config, target_dir, hooks_path, gemini_md_path = agy_paths(home)
    gemini_config.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    managed_files = (
        ("mode_arbiter_neon.md", False),
        ("mode_arbiter_carbon.md", False),
        ("mode_arbiter_hook.py", True),
        ("repo_memory_hook.py", True),
    )
    for filename, executable in managed_files:
        dst = target_dir / filename
        if dst.is_symlink():
            dst.unlink()
        update_text(dst, (ROOT / "agy" / filename).read_text(encoding="utf-8"))
        if executable:
            ensure_executable(dst)

    dst_cfg_path = target_dir / "config.json"
    if dst_cfg_path.is_symlink():
        dst_cfg_path.unlink()
    if dst_cfg_path.exists() and not (home / ".gemini" / "repo-memory").exists():
        try:
            existing_cfg = json.loads(dst_cfg_path.read_text(encoding="utf-8"))
        except Exception:
            existing_cfg = None
        if isinstance(existing_cfg, dict):
            existing_mem = existing_cfg.get("repo_memory")
            if isinstance(existing_mem, dict):
                old_mode = existing_mem.get("mode")
                if old_mode and old_mode != "standalone":
                    print(
                        "Repo memory now uses ~/.local/share/mode-arbiter/repo-memory only. "
                        "Notes elsewhere are not migrated; see README."
                    )

    canonical_cfg = (ROOT / "agy" / "config.json").read_text(encoding="utf-8")
    update_text(dst_cfg_path, canonical_cfg)

    # Non-destructively merge into ~/.gemini/config/hooks.json
    hooks_data: dict[str, Any] = {}
    if hooks_path.exists():
        raw_hooks = hooks_path.read_text(encoding="utf-8").strip()
        if raw_hooks:
            parsed = json.loads(raw_hooks)
            if not isinstance(parsed, dict):
                raise ValueError(f"{hooks_path} must contain a top-level JSON object.")
            hooks_data = parsed

    hooks_data[AGY_HOOK_KEY] = {
        "enabled": True,
        "PreInvocation": [
            {
                "type": "command",
                "command": AGY_HOOK_COMMAND,
                "timeout": 10,
            },
            {
                "type": "command",
                "command": AGY_MEMORY_HOOK_COMMAND,
                "timeout": 10,
            },
        ],
        "PostToolUse": [
            {
                "matcher": "write_file|edit_file",
                "hooks": [
                    {
                        "type": "command",
                        "command": AGY_MEMORY_HOOK_COMMAND,
                        "timeout": 10,
                    }
                ],
            }
        ],
        "Stop": [
            {
                "type": "command",
                "command": AGY_MEMORY_HOOK_COMMAND,
                "timeout": 10,
            }
        ],
    }
    update_text(hooks_path, json.dumps(hooks_data, indent=2, ensure_ascii=False) + "\n")

    install_agy_orchestration_policy(gemini_md_path)


def uninstall_agy(home: Path) -> None:
    _, target_dir, hooks_path, gemini_md_path = agy_paths(home)
    managed_names = (
        "mode_arbiter_neon.md",
        "mode_arbiter_carbon.md",
        "mode_arbiter_hook.py",
        "repo_memory_hook.py",
        "config.json",
    )
    if target_dir.exists():
        for name in managed_names:
            path = target_dir / name
            if path.is_file() or path.is_symlink():
                path.unlink()
                print(f"removed {path}")
        for runtime_dir_name in (".state", ".memory_state", "__pycache__"):
            runtime_dir = target_dir / runtime_dir_name
            if runtime_dir.is_dir() and not runtime_dir.is_symlink():
                shutil.rmtree(runtime_dir)
                print(f"removed {runtime_dir}")
        if not any(target_dir.iterdir()):
            target_dir.rmdir()
            print(f"removed {target_dir}")

    if hooks_path.exists():
        raw_hooks = hooks_path.read_text(encoding="utf-8").strip()
        if raw_hooks:
            try:
                hooks_data = json.loads(raw_hooks)
            except Exception:
                hooks_data = None
            if isinstance(hooks_data, dict) and AGY_HOOK_KEY in hooks_data:
                backup_file(hooks_path)
                del hooks_data[AGY_HOOK_KEY]
                hooks_path.write_text(
                    json.dumps(hooks_data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                print(f"removed '{AGY_HOOK_KEY}' from {hooks_path}")

    uninstall_agy_orchestration_policy(gemini_md_path)
    repo_mem_dir = home / ".local" / "share" / "mode-arbiter" / "repo-memory"
    if repo_mem_dir.exists():
        print(f"preserved saved repo handoff memories in {repo_mem_dir}")


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def prompt_target_interactively() -> set[str]:
    print("Select platform target:")
    print("  [1] OpenAI Codex · GPT-6.3 Astra ($CODEX_HOME or ~/.codex)")
    print("  [2] Google Antigravity / AGY (~/.gemini)")
    print("  [3] Both")
    choice = input("Enter choice [1/2/3]: ").strip().lower()
    if choice in ("1", "codex"):
        return {"codex"}
    if choice in ("2", "agy", "antigravity"):
        return {"agy"}
    if choice in ("3", "all", "both"):
        return {"codex", "agy"}
    print(f"Unrecognized choice: {choice!r}", file=sys.stderr)
    sys.exit(2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install or uninstall Mode Arbiter for Codex and/or Antigravity (AGY)."
    )
    parser.add_argument(
        "--codex",
        action="store_true",
        help="Install the GPT-6.3 Astra setup for OpenAI Codex ($CODEX_HOME or ~/.codex)",
    )
    parser.add_argument(
        "--agy",
        action="store_true",
        help="Install the Neon / Carbon setup for Google Antigravity / AGY (~/.gemini)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Target both Codex and Antigravity (AGY)",
    )
    parser.add_argument(
        "--target",
        choices=["codex", "agy", "all"],
        help="Explicit target selector (equivalent to --codex / --agy / --all)",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove installed Mode Arbiter files and config entries for the selected target(s)",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help=argparse.SUPPRESS,  # Used for isolated testing
    )
    return parser


def resolve_targets(args: argparse.Namespace, parser: argparse.ArgumentParser) -> set[str]:
    targets: set[str] = set()
    if args.codex:
        targets.add("codex")
    if args.agy:
        targets.add("agy")
    if args.all or args.target == "all":
        targets.update({"codex", "agy"})
    elif args.target:
        targets.add(args.target)

    if not targets:
        if sys.stdin.isatty():
            return prompt_target_interactively()
        parser.print_help(sys.stderr)
        print(
            "\nError: specify at least one target (--codex, --agy, or --all) in non-interactive mode.",
            file=sys.stderr,
        )
        sys.exit(2)
    return targets


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    targets = resolve_targets(args, parser)
    home = (args.home or Path(os.path.expanduser("~"))).resolve()

    if "codex" in targets:
        if sys.version_info < (3, 11):
            parser.error("The Codex installer requires Python 3.11+ to safely update config.toml.")
        codex = home / ".codex"
        if args.home is None and os.environ.get("CODEX_HOME"):
            codex = Path(os.environ["CODEX_HOME"]).expanduser().resolve()
        configure_codex(codex, uninstall=args.uninstall)

    if args.uninstall:
        if "agy" in targets:
            uninstall_agy(home)
        print("\nUninstall complete.")
        return

    if (home / ".gemini" / "repo-memory").exists():
        print(
            "Repo memory now uses ~/.local/share/mode-arbiter/repo-memory only. "
            "Notes in ~/.gemini/repo-memory are not migrated; see README."
        )
    if "agy" in targets:
        install_agy(home)

    notes: list[str] = []
    if "codex" in targets:
        notes.append("Restart Codex or open a new Codex session.")
    if "agy" in targets:
        notes.append("Run /new in Antigravity to start a fresh session.")
    print("\nDone. " + " ".join(notes))


if __name__ == "__main__":
    main()
