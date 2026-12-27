#!/usr/bin/env python3
"""Antigravity (agy) PreInvocation hook for model-scoped Mode Arbiter & Carbon Guard."""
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

DEFAULT_ROUTES: list[dict[str, Any]] = [
    {
        "models": ["neon", "flash"],
        "instruction_file": "mode_arbiter_neon.md",
    },
    {
        "models": ["carbon", "pro"],
        "instruction_file": "mode_arbiter_carbon.md",
        "primary_only": True,
    },
]

DEFAULT_CARBON_GUARD: dict[str, Any] = {
    "enabled": True,
    "max_inline_invocations": 3,
    "hard_inline_invocations": 6,
    "step_warn_threshold": 35,
    "step_warn_interval": 15,
}

CARBON_MODEL_PATTERNS = ["carbon", "pro"]

SETTINGS_MODEL_RE = re.compile(
    r"changed setting `Model Selection` from .+? to ([^\n<]+?)(?:\.(?:\s|$)|</|$)",
    re.IGNORECASE,
)

FLASH_NOT_LITE_RE = re.compile(r"flash(?![-_\s]*lite(?:\b|_))", re.IGNORECASE)

INTERACTIVE_ENVELOPE_RE = re.compile(
    r"^\s*(?:<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>\s*)*"
    r"(?:<USER_REQUEST>.*?</USER_REQUEST>|<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>)",
    re.DOTALL,
)


def debug_log(msg: str) -> None:
    if os.environ.get("MODE_ARBITER_DEBUG") == "1":
        print(f"[mode-arbiter] {msg}", file=sys.stderr)


def emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def home_dir() -> Path:
    override = os.environ.get("MODE_ARBITER_HOME")
    if override:
        return Path(override).resolve()
    return Path(os.path.expanduser("~")).resolve()


def make_system_step(text: str, user_markdown: str | None = None) -> dict[str, Any]:
    inner: dict[str, Any] = {"systemMessage": text}
    if user_markdown:
        inner["metadata"] = {"user_markdown": user_markdown}
    return {"systemMessage": inner}


def inject_steps(steps: list[dict[str, Any]]) -> dict[str, Any]:
    if not steps:
        return {}
    return {"injectSteps": steps}


def load_config() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "routes": DEFAULT_ROUTES,
        "carbon_guard": dict(DEFAULT_CARBON_GUARD),
        "reminder_interval": 0,
        "reminder_text": "",
    }
    if not CONFIG_PATH.exists():
        return defaults
    raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return defaults
    merged_guard = dict(DEFAULT_CARBON_GUARD)
    if isinstance(raw.get("carbon_guard"), dict):
        merged_guard.update(raw["carbon_guard"])
    raw["carbon_guard"] = merged_guard
    return raw


def _has_interactive_user_envelope(text: str) -> bool:
    """Return True only when text starts with a real agy interactive user envelope."""
    return bool(text and INTERACTIVE_ENVELOPE_RE.match(text))


def is_primary_user_conversation(payload: dict[str, Any]) -> bool:
    """Return True for interactive user sessions; False for subagents & run_workflow children."""
    tpath_raw = str(payload.get("transcriptPath") or "").strip()
    if tpath_raw:
        tpath = Path(tpath_raw)
        if tpath.is_file():
            try:
                with tpath.open("r", encoding="utf-8", errors="replace") as fh:
                    for idx, line in enumerate(fh):
                        if idx >= 12:
                            break
                        line = line.strip()
                        if not line:
                            continue
                        obj = json.loads(line)
                        src = str(obj.get("source") or "")
                        content = str(obj.get("content") or "")
                        if src == "USER_EXPLICIT":
                            return _has_interactive_user_envelope(content)
                        if src == "SYSTEM":
                            if "[Message]" in content and "sender=" in content:
                                return False
            except Exception:
                pass

    last_input = str(payload.get("lastUserInput") or "").strip()
    if not last_input:
        return False
    if "[Message]" in last_input and "sender=" in last_input and not _has_interactive_user_envelope(last_input):
        return False
    return _has_interactive_user_envelope(last_input)


def derive_app_data_dir(payload: dict[str, Any]) -> Path:
    """Derive current agy app_data_dir from artifactDirectoryPath / transcriptPath."""
    explicit = str(payload.get("appDataDir") or "").strip()
    if explicit:
        return Path(os.path.abspath(os.path.expanduser(explicit)))

    for key in ("artifactDirectoryPath", "transcriptPath"):
        raw = str(payload.get(key) or "").strip()
        if not raw:
            continue
        path = Path(os.path.abspath(os.path.expanduser(raw)))
        for candidate in (path, *path.parents):
            if candidate.name == "brain" and candidate.parent != candidate:
                return candidate.parent

    return home_dir() / ".gemini" / "antigravity-cli"


def app_data_slug(app_data_dir: Path) -> str:
    norm = os.path.abspath(str(app_data_dir))
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(norm).name) or "default"
    digest = hashlib.sha256(norm.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{base}_{digest}"


def last_model_path_for(app_data_dir: Path) -> Path:
    return STATE_DIR / f"_last_model_{app_data_slug(app_data_dir)}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def save_last_model(app_data_dir: Path, model_name: str) -> None:
    try:
        _atomic_write_json(
            last_model_path_for(app_data_dir),
            {
                "model": model_name,
                "app_data_dir": str(app_data_dir),
                "updated_at": time.time(),
            },
        )
    except Exception as exc:
        debug_log(f"save_last_model failed: {exc}")


def load_last_model(app_data_dir: Path) -> tuple[str, float]:
    path = last_model_path_for(app_data_dir)
    if not path.is_file():
        return "", 0.0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            model = str(data.get("model") or "").strip()
            updated_at = float(data.get("updated_at") or 0.0)
            if model.lower() in ("auto", "none", "default"):
                model = ""
            return model, updated_at
    except Exception:
        pass
    return "", 0.0


def _extract_model_value(obj: Any, allow_generic: bool = False) -> str:
    if isinstance(obj, str):
        val = obj.strip()
        if val and val.lower() not in ("auto", "none", "default"):
            return val
        return ""
    if isinstance(obj, dict):
        for key in ("modelSelection", "modelName", "selectedModel", "defaultModel", "model"):
            if key in obj:
                found = _extract_model_value(obj[key], allow_generic=True)
                if found:
                    return found
        if allow_generic:
            for key in ("name", "selected"):
                if key in obj:
                    found = _extract_model_value(obj[key], allow_generic=True)
                    if found:
                        return found
        for container in ("general", "agent", "ui", "preferences"):
            sub = obj.get(container)
            if isinstance(sub, dict):
                found = _extract_model_value(sub, allow_generic=False)
                if found:
                    return found
    return ""


def read_model_from_settings(app_data_dir: Path) -> tuple[str, float]:
    settings_path = app_data_dir / "settings.json"
    if not settings_path.is_file():
        return "", 0.0
    try:
        mtime = float(settings_path.stat().st_mtime)
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        model = _extract_model_value(data)
        if model:
            return model, mtime
    except Exception:
        pass
    return "", 0.0


def resolve_effective_model(
    payload: dict[str, Any], prev_model: str, is_primary: bool = True
) -> str:
    app_data_dir = derive_app_data_dir(payload)
    raw = str(payload.get("modelName") or "").strip()
    last_input = str(payload.get("lastUserInput") or "")

    # Explicit non-auto model name from the host.
    if raw and raw.lower() != "auto":
        if is_primary:
            save_last_model(app_data_dir, raw)
        return raw

    # Capture UI/CLI Model Selection change tags when modelName is unset/auto.
    matches = SETTINGS_MODEL_RE.findall(last_input)
    if matches:
        selected = matches[-1].strip()
        resolved = "default" if selected.lower() in ("auto", "none") else selected
        if is_primary:
            save_last_model(app_data_dir, "" if resolved == "default" else resolved)
        return resolved

    if prev_model and prev_model.lower() != "auto":
        return prev_model

    # Fresh conversation (/new) with auto/empty modelName: fall back to settings.json or per-app_data_dir cache.
    settings_model, settings_mtime = read_model_from_settings(app_data_dir)
    cached_model, cached_ts = load_last_model(app_data_dir)
    if cached_ts > 0 and cached_ts >= settings_mtime:
        return cached_model or raw
    if settings_model:
        return settings_model
    if cached_model:
        return cached_model

    return raw


def _matches_any(lowered_model: str, patterns: list[Any]) -> bool:
    if lowered_model == "auto":
        return any(str(p).strip().lower() in ("*", "all") for p in patterns)
    norm_model = lowered_model.replace("_", "-")
    for raw_pat in patterns:
        pat = str(raw_pat).strip().lower()
        if not pat:
            continue
        if pat in ("*", "all"):
            return True
        if pat == "flash":
            if FLASH_NOT_LITE_RE.search(norm_model):
                return True
            continue
        if pat in lowered_model or pat.replace("_", "-") in norm_model:
            return True
    return False


def match_instruction_file(
    model_name: str, config: dict[str, Any], is_primary: bool = True
) -> str | None:
    if not model_name:
        return None
    lowered = model_name.lower()

    routes = config.get("routes")
    if isinstance(routes, list):
        for route in routes:
            if not isinstance(route, dict):
                continue
            if route.get("primary_only") and not is_primary:
                continue
            patterns = route.get("models") or []
            inst = route.get("instruction_file")
            if inst and _matches_any(lowered, patterns):
                return str(inst)
    return None


def is_carbon_model(model_name: str, config: dict[str, Any]) -> bool:
    if not model_name or model_name.lower() == "auto":
        return False
    guard_cfg = config.get("carbon_guard")
    patterns = (
        guard_cfg.get("models")
        if isinstance(guard_cfg, dict) and isinstance(guard_cfg.get("models"), list)
        else CARBON_MODEL_PATTERNS
    )
    return _matches_any(model_name.lower(), list(patterns))


def state_path_for(conversation_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", conversation_id) or "default"
    return STATE_DIR / f"{safe_id}.json"


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = int(time.time())
    _atomic_write_json(path, state)
    _prune_old_states()


def _prune_old_states() -> None:
    now = time.time()
    try:
        for item in STATE_DIR.glob("*.json"):
            if item.name.startswith("_last_model_"):
                continue
            if now - item.stat().st_mtime > STATE_TTL_SECONDS:
                item.unlink(missing_ok=True)
    except Exception:
        pass


def hash_input(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def build_inline_loop_warning(inv_num: int, is_hard: bool) -> dict[str, Any]:
    if is_hard:
        msg = (
            f"[Carbon Stability HARD BRAKE — invocation #{inv_num}] You have executed "
            f"too many consecutive inline tool calls in Carbon this turn, creating severe "
            f"language_server streaming RPC disconnect risk. STOP inline read/edit loops "
            f"immediately: delegate all remaining edits and checks to a Neon worker "
            f"(`invoke_subagent(TypeName=\"self\", Model=\"flash\", ...)` or `send_message` "
            f"to your warm Neon worker) or `run_workflow` (`model=\"flash\"`), or wrap up now."
        )
    else:
        msg = (
            f"[Carbon Stability Brake — invocation #{inv_num}] Multiple consecutive inline "
            f"tool calls detected on the Carbon control plane (streaming disconnect risk). "
            f"Stop inline read/edit loops now and delegate remaining implementation/verification "
            f"to `invoke_subagent(..., Model=\"flash\")`, `send_message` to an existing warm "
            f"Neon worker, or `run_workflow` (`model=\"flash\"`)."
        )
    return make_system_step(msg)


def build_step_checkpoint_warning(initial_steps: int) -> dict[str, Any]:
    sys_msg = (
        f"[Carbon Stability Checkpoint] Trajectory has reached step {initial_steps} "
        f"(high streaming-disconnect risk zone for Carbon). Keep this turn thin "
        f"(delegate remaining file edits/checks to Neon `flash`) and update "
        f"`<scratch>/repo-memory/HANDOFF.md` before finishing so the user can run `/new` safely."
    )
    user_md = (
        f"> ⚡ **Carbon Stability Checkpoint** — Trajectory 已達 step {initial_steps}"
        f"（接近 Carbon 斷流高風險區）。完成本輪後建議先確認 `HANDOFF.md` 已更新，"
        f"再執行 `/new` 或 `/compact`。"
    )
    return make_system_step(sys_msg, user_markdown=user_md)


def handle_invocation(payload: dict[str, Any]) -> dict[str, Any]:
    config = load_config()
    conv_id = str(payload.get("conversationId") or "default")
    spath = state_path_for(conv_id)
    state = load_state(spath)

    is_primary = is_primary_user_conversation(payload)
    model_name = resolve_effective_model(
        payload, str(state.get("last_model") or ""), is_primary=is_primary
    )
    matched_file = match_instruction_file(model_name, config, is_primary=is_primary)
    carbon_active = is_carbon_model(model_name, config)

    last_input = str(payload.get("lastUserInput") or "")
    input_hash = hash_input(last_input)
    inv_num = int(payload.get("invocationNum") or 0)
    initial_steps = int(payload.get("initialNumSteps") or 0)

    was_active = bool(state.get("active"))
    prev_file = str(state.get("active_instruction") or "")
    is_new_turn = input_hash != state.get("last_input_hash")

    steps_to_inject: list[dict[str, Any]] = []
    state_dirty = False

    if inv_num == 0 and int(state.get("turn_guard_stage") or 0) != 0:
        state["turn_guard_stage"] = 0
        state_dirty = True

    if is_new_turn:
        state["turn_guard_stage"] = 0

    # 1. Model-scoped instruction route (activate / switch / deactivate / periodic reminder)
    if not matched_file:
        if was_active and model_name and model_name.lower() != "auto":
            state.update(
                {
                    "active": False,
                    "active_instruction": "",
                    "last_model": model_name,
                    "last_input_hash": input_hash,
                    "user_turns_since_inject": 0,
                }
            )
            state_dirty = True
            debug_log(f"deactivating for model={model_name} conv={conv_id}")
            steps_to_inject.append(make_system_step(DEACTIVATION_NOTICE))
    else:
        inst_path = HERE / matched_file
        if not inst_path.exists():
            debug_log(f"instruction file missing: {inst_path}")
        elif not was_active or prev_file != matched_file:
            instruction_text = inst_path.read_text(encoding="utf-8").strip()
            if instruction_text:
                state.update(
                    {
                        "active": True,
                        "active_instruction": matched_file,
                        "last_model": model_name,
                        "last_input_hash": input_hash,
                        "user_turns_since_inject": 0,
                    }
                )
                state_dirty = True
                debug_log(f"injected {matched_file} for model={model_name} conv={conv_id}")
                steps_to_inject.append(make_system_step(instruction_text))
        elif is_new_turn:
            turns = int(state.get("user_turns_since_inject") or 0) + 1
            state.update(
                {
                    "last_model": model_name,
                    "last_input_hash": input_hash,
                    "user_turns_since_inject": turns,
                }
            )
            state_dirty = True

            interval = int(config.get("reminder_interval") or 0)
            reminder_text = str(config.get("reminder_text") or "").strip()
            if (
                interval > 0
                and reminder_text
                and (turns % interval == 0)
                and not carbon_active
            ):
                debug_log(f"injected periodic reminder at turn={turns} conv={conv_id}")
                steps_to_inject.append(make_system_step(reminder_text))

    # 2. Carbon primary-conversation stability guard (never triggers on subagents or non-Carbon)
    guard_cfg = config.get("carbon_guard") or {}
    if guard_cfg.get("enabled", True) and is_primary and carbon_active:
        if state.get("last_input_hash") != input_hash:
            state["last_input_hash"] = input_hash
            state["last_model"] = model_name
            state["turn_guard_stage"] = 0
            state_dirty = True

        # B. Long trajectory step checkpoint (new turn only, bucketed at threshold + k*interval)
        step_threshold = int(guard_cfg.get("step_warn_threshold") or 0)
        step_interval = max(1, int(guard_cfg.get("step_warn_interval") or 15))
        if inv_num == 0 and step_threshold > 0 and initial_steps >= step_threshold:
            bucket = step_threshold + ((initial_steps - step_threshold) // step_interval) * step_interval
            last_bucket = int(state.get("last_step_warn_bucket") or 0)
            if bucket > last_bucket:
                state["last_step_warn_bucket"] = bucket
                state_dirty = True
                debug_log(
                    f"carbon_guard step checkpoint steps={initial_steps} bucket={bucket} conv={conv_id}"
                )
                steps_to_inject.append(build_step_checkpoint_warning(initial_steps))

        # A. Mid-turn inline loop brake (once at max_inline, final warning at hard_inline)
        max_inline = int(guard_cfg.get("max_inline_invocations") or 0)
        hard_inline = int(guard_cfg.get("hard_inline_invocations") or 0)
        stage = int(state.get("turn_guard_stage") or 0)
        if hard_inline > 0 and inv_num >= hard_inline and stage < 2:
            state["turn_guard_stage"] = 2
            state_dirty = True
            debug_log(f"carbon_guard hard brake inv={inv_num} conv={conv_id}")
            steps_to_inject.append(build_inline_loop_warning(inv_num, is_hard=True))
        elif max_inline > 0 and inv_num >= max_inline and stage < 1:
            state["turn_guard_stage"] = 1
            state_dirty = True
            debug_log(f"carbon_guard soft brake inv={inv_num} conv={conv_id}")
            steps_to_inject.append(build_inline_loop_warning(inv_num, is_hard=False))

    if state_dirty:
        save_state(spath, state)

    return inject_steps(steps_to_inject)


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
