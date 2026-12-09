#!/usr/bin/env python3
"""Install or uninstall Mode Arbiter for OpenAI Codex and/or Google Antigravity (agy)."""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

CODEX_SKILLS = [
    "codex-user-intent-task-calibration",
    "codex-dialogue-state-compression",
    "codex-conversation-mode",
    "codex-continuation-phase-gate",
]
CODEX_MODEL_INSTRUCTIONS_VALUE = "~/.codex/instructions/mode_arbiter_codex.md"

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
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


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


def codex_paths(home: Path) -> tuple[Path, Path, Path, Path]:
    codex_dir = home / ".codex"
    return (
        codex_dir,
        codex_dir / "instructions",
        codex_dir / "skills",
        codex_dir / "config.toml",
    )


def install_codex(home: Path) -> None:
    codex_dir, instructions_dir, skills_dir, config_path = codex_paths(home)
    copy_file(ROOT / "mode_arbiter_codex.md", instructions_dir / "mode_arbiter_codex.md")
    for skill in CODEX_SKILLS:
        copy_file(ROOT / "skills" / skill / "SKILL.md", skills_dir / skill / "SKILL.md")

    codex_dir.mkdir(parents=True, exist_ok=True)
    if config_path.exists():
        backup_file(config_path)
        text = config_path.read_text(encoding="utf-8")
    else:
        text = ""

    line = f'model_instructions_file = "{CODEX_MODEL_INSTRUCTIONS_VALUE}"'
    pattern = re.compile(r'(?m)^\s*model_instructions_file\s*=\s*"[^"]*"\s*$')
    if pattern.search(text):
        text = pattern.sub(line, text)
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        if text:
            text += "\n"
        text += line + "\n"

    config_path.write_text(text, encoding="utf-8")
    print(f"updated {config_path}")


def uninstall_codex(home: Path) -> None:
    _, instructions_dir, skills_dir, config_path = codex_paths(home)
    inst_file = instructions_dir / "mode_arbiter_codex.md"
    if inst_file.exists():
        inst_file.unlink()
        print(f"removed {inst_file}")

    for skill in CODEX_SKILLS:
        skill_dir = skills_dir / skill
        if skill_dir.exists():
            shutil.rmtree(skill_dir)
            print(f"removed {skill_dir}")

    if config_path.exists():
        text = config_path.read_text(encoding="utf-8")
        pattern = re.compile(
            r'(?m)^\s*model_instructions_file\s*=\s*"~/.codex/instructions/mode_arbiter_codex\.md"\s*\n?'
        )
        if pattern.search(text):
            backup_file(config_path)
            new_text = pattern.sub("", text)
            config_path.write_text(new_text, encoding="utf-8")
            print(f"cleaned {config_path}")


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
    memory_mode: str | None = None,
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
    if enable_memory is not None:
        mem_cfg["enabled"] = enable_memory
    if memory_mode is not None:
        mem_cfg["mode"] = memory_mode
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
        f"repo_memory={mem_cfg.get('enabled')}/{mem_cfg.get('mode')}, "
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
    print("  [1] OpenAI Codex (~/.codex)")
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
        help="Target OpenAI Codex (~/.codex)",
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
        help="For --agy: model substring pattern(s) to activate Mode Arbiter on (default: neon; use '*' for all models)",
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
        "--no-memory",
        action="store_true",
        help="For --agy: disable the cross-session per-repo memory & /new handoff hook",
    )
    parser.add_argument(
        "--memory-mode",
        choices=["auto", "claude", "standalone"],
        help="For --agy: durable MEMORY.md storage ('auto' shares ~/.claude/projects/<slug>/memory when ~/.claude exists; 'standalone' uses ~/.gemini/repo-memory)",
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

    if args.uninstall:
        if "codex" in targets:
            uninstall_codex(home)
        if "agy" in targets:
            uninstall_agy(home)
        print("\nUninstall complete.")
        return

    if "codex" in targets:
        install_codex(home)
    if "agy" in targets:
        install_agy(
            home,
            models=parse_models_arg(args.models),
            reminder_interval=args.reminder_interval,
            include_orchestration=not args.no_orchestration,
            enable_memory=False if args.no_memory else (True if args.memory_mode else None),
            memory_mode=args.memory_mode,
            skip_home=args.skip_home,
        )

    notes: list[str] = []
    if "codex" in targets:
        notes.append("Restart Codex or open a new Codex session.")
    if "agy" in targets:
        notes.append(
            "Global GEMINI.md rules and hooks apply immediately; run /new inside any repo to start with lean cross-session memory."
        )
    print("\nDone. " + " ".join(notes))


if __name__ == "__main__":
    main()
