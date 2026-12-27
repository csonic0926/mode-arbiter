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


def copy_file(src: Path, dst: Path, executable: bool = False) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    if executable:
        mode = dst.stat().st_mode
        dst.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"installed {dst}")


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


def codex_hooks(text: str, command: str, previous: str | None, enabled: bool) -> str:
    """Merge just our two command handlers, leaving other events and groups alone."""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("Expected an object with a 'hooks' map in Codex hooks.json.")
    hooks = data.get("hooks", {})
    changed = False
    for event in ("SessionStart", "Stop"):
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"Expected a list for Codex {event} hooks.")
        found = False
        for group in list(groups):
            handlers = group["hooks"]
            for handler in list(handlers):
                cmd = handler.get("command")
                if handler.get("type") != "command" or not cmd or cmd not in (command, previous):
                    continue
                if enabled and not found:
                    changed |= cmd != command
                    handler["command"] = command
                    found = True
                else:
                    handlers.remove(handler)
                    changed = True
                    if not handlers:
                        groups.remove(group)
        if enabled and not found:
            groups.append({"hooks": [{"type": "command", "command": command, "timeout": 15}]})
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
    update_text(hooks, hook_text)
    update_text(agents, policy)
    update_text(config, toml_text)
    if not uninstall:
        print("Review the SessionStart and Stop commands in Codex with /hooks.")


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


def parse_models_arg(raw_models: list[str] | None) -> list[str] | None:
    if not raw_models:
        return None
    models: list[str] = []
    for item in raw_models:
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned:
                models.append(cleaned)
    return models or None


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


def uninstall_agy_orchestration_policy(gemini_md_path: Path) -> None:
    if not gemini_md_path.exists():
        return
    existing = gemini_md_path.read_text(encoding="utf-8")
    if not existing.strip():
        return

    policy_body = (ROOT / "agy" / "orchestration_policy.md").read_text(encoding="utf-8").strip()
    if ORCH_BLOCK_RE.search(existing):
        backup_file(gemini_md_path)
        cleaned = ORCH_BLOCK_RE.sub("", existing).strip()
        gemini_md_path.write_text((cleaned + "\n") if cleaned else "", encoding="utf-8")
        print(f"removed orchestration policy block from {gemini_md_path}")
    elif existing.strip() == policy_body:
        backup_file(gemini_md_path)
        gemini_md_path.write_text("", encoding="utf-8")
        print(f"cleared orchestration policy from {gemini_md_path}")


def install_agy(
    home: Path,
    models: list[str] | None = None,
    reminder_interval: int | None = None,
    include_orchestration: bool = True,
    enable_memory: bool | None = None,
    skip_home: bool | None = None,
) -> None:
    gemini_config, target_dir, hooks_path, gemini_md_path = agy_paths(home)
    gemini_config.mkdir(parents=True, exist_ok=True)
    target_dir.mkdir(parents=True, exist_ok=True)

    copy_file(
        ROOT / "agy" / "mode_arbiter_neon.md",
        target_dir / "mode_arbiter_neon.md",
    )
    copy_file(
        ROOT / "agy" / "mode_arbiter_carbon.md",
        target_dir / "mode_arbiter_carbon.md",
    )
    copy_file(
        ROOT / "agy" / "mode_arbiter_hook.py",
        target_dir / "mode_arbiter_hook.py",
        executable=True,
    )
    copy_file(
        ROOT / "agy" / "repo_memory_hook.py",
        target_dir / "repo_memory_hook.py",
        executable=True,
    )

    # Merge config.json (including nested carbon_guard & repo_memory defaults) so existing
    # user tweaks survive `git pull && ./install.sh --agy`, while legacy default configs
    # (`target_models: ["neon"]` without `routes`) upgrade smoothly to dual Neon+Carbon routes.
    template_cfg: dict[str, Any] = json.loads(
        (ROOT / "agy" / "config.json").read_text(encoding="utf-8")
    )
    default_routes = list(template_cfg.get("routes") or [])
    default_guard_cfg = dict(template_cfg.get("carbon_guard") or {})
    default_mem_cfg = dict(template_cfg.get("repo_memory") or {})

    dst_cfg_path = target_dir / "config.json"
    if dst_cfg_path.exists():
        try:
            existing_cfg = json.loads(dst_cfg_path.read_text(encoding="utf-8"))
            if isinstance(existing_cfg, dict):
                has_routes = isinstance(existing_cfg.get("routes"), list)
                is_legacy_default = (
                    not has_routes
                    and existing_cfg.get("target_models") == ["neon"]
                    and existing_cfg.get("instruction_file", "mode_arbiter_neon.md")
                    == "mode_arbiter_neon.md"
                )
                existing_guard = existing_cfg.get("carbon_guard")
                existing_mem = existing_cfg.get("repo_memory")

                template_cfg.update(existing_cfg)

                if is_legacy_default:
                    template_cfg.pop("target_models", None)
                    template_cfg.pop("instruction_file", None)
                    template_cfg["routes"] = default_routes
                elif not has_routes and "target_models" in existing_cfg:
                    # Preserve custom non-default legacy target_models configurations.
                    template_cfg.pop("routes", None)

                merged_guard = dict(default_guard_cfg)
                if isinstance(existing_guard, dict):
                    merged_guard.update(existing_guard)
                template_cfg["carbon_guard"] = merged_guard

                merged_mem = dict(default_mem_cfg)
                if isinstance(existing_mem, dict):
                    merged_mem.update(existing_mem)
                template_cfg["repo_memory"] = merged_mem
        except Exception:
            pass

    if models is not None:
        if any(m.lower() in ("*", "all") for m in models):
            template_cfg.pop("routes", None)
            template_cfg["target_models"] = models
            template_cfg["instruction_file"] = "mode_arbiter_neon.md"
        elif isinstance(template_cfg.get("routes"), list):
            updated_neon = False
            for route in template_cfg["routes"]:
                if isinstance(route, dict) and route.get("instruction_file") == "mode_arbiter_neon.md":
                    route["models"] = models
                    updated_neon = True
                    break
            if not updated_neon:
                template_cfg["routes"].insert(
                    0, {"models": models, "instruction_file": "mode_arbiter_neon.md"}
                )
        else:
            template_cfg["target_models"] = models
    if reminder_interval is not None:
        template_cfg["reminder_interval"] = max(0, reminder_interval)

    guard_cfg = dict(template_cfg.get("carbon_guard") or default_guard_cfg)
    template_cfg["carbon_guard"] = guard_cfg

    mem_cfg = dict(template_cfg.get("repo_memory") or default_mem_cfg)
    old_mode = mem_cfg.pop("mode", None)
    if old_mode and old_mode != "standalone":
        print("Repo memory now uses ~/.gemini/repo-memory only. Notes elsewhere are not migrated; see README.")
    if enable_memory is not None:
        mem_cfg["enabled"] = enable_memory
    if skip_home is not None:
        mem_cfg["skip_home"] = skip_home
    template_cfg["repo_memory"] = mem_cfg

    dst_cfg_path.write_text(
        json.dumps(template_cfg, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    routing_summary = (
        f"routes={[r.get('models') for r in template_cfg['routes'] if isinstance(r, dict)]}"
        if isinstance(template_cfg.get("routes"), list)
        else f"target_models={template_cfg.get('target_models')}"
    )
    print(
        f"wrote {dst_cfg_path} "
        f"({routing_summary}, "
        f"carbon_guard={guard_cfg.get('enabled')}, "
        f"reminder_interval={template_cfg.get('reminder_interval')}, "
        f"repo_memory={mem_cfg.get('enabled')}, "
        f"skip_home={mem_cfg.get('skip_home')})"
    )

    # Non-destructively merge into ~/.gemini/config/hooks.json
    hooks_data: dict[str, Any] = {}
    if hooks_path.exists():
        backup_file(hooks_path)
        raw_hooks = hooks_path.read_text(encoding="utf-8").strip()
        if raw_hooks:
            parsed = json.loads(raw_hooks)
            if not isinstance(parsed, dict):
                raise ValueError(f"{hooks_path} must contain a top-level JSON object.")
            hooks_data = parsed

    pre_handlers: list[dict[str, Any]] = [
        {
            "type": "command",
            "command": AGY_HOOK_COMMAND,
            "timeout": 10,
        }
    ]
    hook_entry: dict[str, Any] = {
        "enabled": True,
        "PreInvocation": pre_handlers,
    }

    if mem_cfg.get("enabled", True):
        pre_handlers.append(
            {
                "type": "command",
                "command": AGY_MEMORY_HOOK_COMMAND,
                "timeout": 10,
            }
        )
        hook_entry["PostToolUse"] = [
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
        ]
        hook_entry["Stop"] = [
            {
                "type": "command",
                "command": AGY_MEMORY_HOOK_COMMAND,
                "timeout": 10,
            }
        ]

    hooks_data[AGY_HOOK_KEY] = hook_entry
    hooks_path.write_text(
        json.dumps(hooks_data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"updated {hooks_path} (hook key: '{AGY_HOOK_KEY}')")

    if include_orchestration:
        install_agy_orchestration_policy(gemini_md_path)


def uninstall_agy(home: Path) -> None:
    gemini_config, target_dir, hooks_path, gemini_md_path = agy_paths(home)
    if target_dir.exists():
        shutil.rmtree(target_dir)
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
    repo_mem_dir = home / ".gemini" / "repo-memory"
    if repo_mem_dir.exists():
        print(f"preserved saved repo handoff memories in {repo_mem_dir}")


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def prompt_target_interactively() -> set[str]:
    print("Select platform target:")
    print("  [1] OpenAI Codex · GPT-6.3 Astra ($CODEX_HOME or ~/.codex)")
    print("  [2] Google Antigravity / agy (~/.gemini)")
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
        description="Install or uninstall Mode Arbiter for Codex and/or Antigravity (agy)."
    )
    parser.add_argument(
        "--codex",
        action="store_true",
        help="Install the GPT-6.3 Astra setup for OpenAI Codex ($CODEX_HOME or ~/.codex)",
    )
    parser.add_argument(
        "--agy",
        action="store_true",
        help="Target Google Antigravity / agy (~/.gemini)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Target both Codex and Antigravity (agy)",
    )
    parser.add_argument(
        "--target",
        choices=["codex", "agy", "all"],
        help="Explicit target selector (equivalent to --codex / --agy / --all)",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        help="For --agy: override the Neon route (default: neon flash; use '*' for all models)",
    )
    parser.add_argument(
        "--reminder-interval",
        type=int,
        help="For --agy: inject a short causal reminder every N user turns (default: 0 = off)",
    )
    parser.add_argument(
        "--no-orchestration",
        action="store_true",
        help="For --agy: skip installing the Subagent & Repo Memory Policy block into ~/.gemini/GEMINI.md",
    )
    parser.add_argument(
        "--memory",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="For --agy: enable or disable per-repo memory hooks (default: on for new installs)",
    )
    parser.add_argument(
        "--skip-home",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="For --agy: skip (~) or include (--no-skip-home, default) repo memory when cwd is $HOME",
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
        if args.memory is False and not args.uninstall:
            parser.error("The Codex setup includes repo memory. --no-memory is for --agy only.")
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

    if "agy" in targets:
        install_agy(
            home,
            models=parse_models_arg(args.models),
            reminder_interval=args.reminder_interval,
            include_orchestration=not args.no_orchestration,
            enable_memory=args.memory,
            skip_home=args.skip_home,
        )

    notes: list[str] = []
    if "codex" in targets:
        notes.append("Restart Codex or open a new Codex session.")
    if "agy" in targets:
        notes.append("Run /new in Antigravity to start a fresh session.")
    print("\nDone. " + " ".join(notes))


if __name__ == "__main__":
    main()
