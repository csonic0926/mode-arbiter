#!/usr/bin/env python3
"""Antigravity (agy) PreInvocation hook for model-scoped Mode Arbiter injection."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
STATE_DIR = HERE / ".state"
STATE_TTL_SECONDS = 14 * 24 * 3600

DEACTIVATION_NOTICE = (
    "Mode Arbiter was active for an earlier model in this conversation and is now "
    "deactivated for the current model. Resume your default behavior and omit the "
    "HSFRM / HDPRM / COLLAB mode header."
)

SETTINGS_MODEL_RE = re.compile(
    r"changed setting `Model Selection` from .+ to ([^\n.]+)", re.IGNORECASE
)


def debug_log(msg: str) -> None:
    if os.environ.get("MODE_ARBITER_DEBUG") == "1":
        print(f"[mode-arbiter] {msg}", file=sys.stderr)


def emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def inject_system_message(text: str) -> dict[str, Any]:
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": text,
                }
            }
        ]
    }


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {
            "target_models": ["neon"],
            "instruction_file": "mode_arbiter_neon.md",
            "reminder_interval": 0,
            "reminder_text": "",
        }
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def resolve_effective_model(payload: dict[str, Any], prev_model: str) -> str:
    raw = str(payload.get("modelName") or "").strip()
    last_input = str(payload.get("lastUserInput") or "")

    # If the user just changed Model Selection in the UI/CLI, capture it when modelName is unset/auto.
    if not raw or raw.lower() == "auto":
        match = SETTINGS_MODEL_RE.search(last_input)
        if match:
            selected = match.group(1).strip()
            return "default" if selected.lower() in ("auto", "none") else selected
        return prev_model or raw
    return raw


def match_instruction_file(model_name: str, config: dict[str, Any]) -> str | None:
    if not model_name:
        return None
    lowered = model_name.lower()

    # Optional multi-route format: [{"models": ["neon"], "instruction_file": "..."}]
    routes = config.get("routes")
    if isinstance(routes, list):
        for route in routes:
            if not isinstance(route, dict):
                continue
            patterns = route.get("models") or []
            inst = route.get("instruction_file")
            if inst and _matches_any(lowered, patterns):
                return str(inst)
        return None

    patterns = config.get("target_models") or []
    if _matches_any(lowered, patterns):
        return str(config.get("instruction_file") or "mode_arbiter_neon.md")
    return None


def _matches_any(lowered_model: str, patterns: list[Any]) -> bool:
    if lowered_model == "auto":
        return any(str(p).strip().lower() in ("*", "all") for p in patterns)
    for raw_pat in patterns:
        pat = str(raw_pat).strip().lower()
        if not pat:
            continue
        if pat in ("*", "all") or pat in lowered_model:
            return True
    return False


def state_path_for(conversation_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", conversation_id) or "default"
    return STATE_DIR / f"{safe_id}.json"


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = int(time.time())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    _prune_old_states()


def _prune_old_states() -> None:
    now = time.time()
    try:
        for item in STATE_DIR.glob("*.json"):
            if now - item.stat().st_mtime > STATE_TTL_SECONDS:
                item.unlink(missing_ok=True)
    except Exception:
        pass


def hash_input(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def handle_invocation(payload: dict[str, Any]) -> dict[str, Any]:
    config = load_config()
    conv_id = str(payload.get("conversationId") or "default")
    spath = state_path_for(conv_id)
    state = load_state(spath)

    model_name = resolve_effective_model(payload, str(state.get("last_model") or ""))
    matched_file = match_instruction_file(model_name, config)
    last_input = str(payload.get("lastUserInput") or "")
    input_hash = hash_input(last_input)

    was_active = bool(state.get("active"))
    prev_file = str(state.get("active_instruction") or "")

    if not matched_file:
        # Non-target model (e.g., Carbon): stay completely silent unless transitioning off an active session.
        if was_active and model_name and model_name.lower() != "auto":
            save_state(
                spath,
                {
                    "active": False,
                    "active_instruction": "",
                    "last_model": model_name,
                    "last_input_hash": input_hash,
                    "user_turns_since_inject": 0,
                },
            )
            debug_log(f"deactivating for model={model_name} conv={conv_id}")
            return inject_system_message(DEACTIVATION_NOTICE)
        return {}

    inst_path = HERE / matched_file
    if not inst_path.exists():
        debug_log(f"instruction file missing: {inst_path}")
        return {}

    # First time hitting target model in this session (or switched to a different target instruction file).
    if not was_active or prev_file != matched_file:
        instruction_text = inst_path.read_text(encoding="utf-8").strip()
        if not instruction_text:
            return {}
        save_state(
            spath,
            {
                "active": True,
                "active_instruction": matched_file,
                "last_model": model_name,
                "last_input_hash": input_hash,
                "user_turns_since_inject": 0,
            },
        )
        debug_log(f"injected {matched_file} for model={model_name} conv={conv_id}")
        return inject_system_message(instruction_text)

    # Already active in this conversation: check if a new user turn started (ignore mid-turn tool steps).
    if input_hash == state.get("last_input_hash"):
        return {}

    turns = int(state.get("user_turns_since_inject") or 0) + 1
    state.update(
        {
            "last_model": model_name,
            "last_input_hash": input_hash,
            "user_turns_since_inject": turns,
        }
    )
    save_state(spath, state)

    interval = int(config.get("reminder_interval") or 0)
    reminder_text = str(config.get("reminder_text") or "").strip()
    if interval > 0 and reminder_text and (turns % interval == 0):
        debug_log(f"injected periodic reminder at turn={turns} conv={conv_id}")
        return inject_system_message(reminder_text)

    return {}


def main() -> None:
    try:
        raw_stdin = sys.stdin.read()
        payload = json.loads(raw_stdin) if raw_stdin.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        result = handle_invocation(payload)
        emit(result)
    except Exception as exc:
        debug_log(f"fail-open error: {exc}")
        emit({})


if __name__ == "__main__":
    main()
