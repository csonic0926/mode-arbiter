#!/usr/bin/env python3
"""End-to-end subprocess test suite for agy Mode Arbiter hooks and installer."""
from __future__ import annotations

import json
import os
import runpy
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "scripts" / "install.py"

ALLOWED_TOP_KEYS = {"injectSteps", "terminationBehavior"}
ALLOWED_STEP_KEYS = {"systemMessage"}
ALLOWED_SYSMSG_KEYS = {"systemMessage", "metadata"}
ALLOWED_META_KEYS = {"user_markdown"}


def assert_valid_pre_invocation_schema(result: Any) -> dict[str, Any]:
    assert isinstance(result, dict), f"Result must be JSON object, got {type(result)}"
    unknown_top = set(result.keys()) - ALLOWED_TOP_KEYS
    assert not unknown_top, f"Unknown top-level keys in PreInvocationHookResult: {unknown_top}"

    if "injectSteps" in result:
        steps = result["injectSteps"]
        assert isinstance(steps, list), "injectSteps must be a list"
        for idx, step in enumerate(steps):
            assert isinstance(step, dict), f"injectSteps[{idx}] must be dict"
            assert set(step.keys()) <= ALLOWED_STEP_KEYS and "systemMessage" in step, (
                f"Invalid step keys at injectSteps[{idx}]: {step.keys()}"
            )
            sm = step["systemMessage"]
            assert isinstance(sm, dict), f"injectSteps[{idx}].systemMessage must be dict"
            unknown_sm = set(sm.keys()) - ALLOWED_SYSMSG_KEYS
            assert not unknown_sm, f"Unknown systemMessage keys: {unknown_sm}"
            assert isinstance(sm.get("systemMessage"), str) and sm["systemMessage"].strip(), (
                f"injectSteps[{idx}].systemMessage.systemMessage must be non-empty str"
            )
            if "metadata" in sm:
                meta = sm["metadata"]
                assert isinstance(meta, dict), "metadata must be dict"
                unknown_meta = set(meta.keys()) - ALLOWED_META_KEYS
                assert not unknown_meta, f"Unknown metadata keys: {unknown_meta}"
                assert isinstance(meta.get("user_markdown"), str) and meta["user_markdown"].strip(), (
                    "metadata.user_markdown must be non-empty str"
                )
    return result


def install_into_temp_home(tmp_home: Path, extra_args: list[str] | None = None) -> Path:
    cmd = [sys.executable, str(INSTALLER), "--agy", "--home", str(tmp_home)]
    if extra_args:
        cmd.extend(extra_args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    hook_path = tmp_home / ".gemini" / "config" / "mode-arbiter" / "mode_arbiter_hook.py"
    assert hook_path.is_file(), f"Hook not installed: {proc.stdout}\n{proc.stderr}"
    return hook_path


def run_hook(
    hook_path: Path,
    payload: dict[str, Any] | str,
    home_override: Path,
) -> dict[str, Any]:
    raw_in = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    env = dict(os.environ)
    env["MODE_ARBITER_HOME"] = str(home_override)
    proc = subprocess.run(
        [sys.executable, str(hook_path)],
        input=raw_in,
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    assert proc.stdout.strip(), f"Expected JSON stdout, got empty (stderr={proc.stderr})"
    parsed = json.loads(proc.stdout)
    if isinstance(payload, dict) and payload.get("hookEventName") == "Stop":
        assert parsed == {"decision": "stop"}
        return parsed
    return assert_valid_pre_invocation_schema(parsed)


def test_flash_vs_flash_lite_matching() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp_home = Path(td)
        hook = install_into_temp_home(tmp_home)
        art_base = tmp_home / ".gemini" / "antigravity-cli" / "brain"

        # 1a. flash & gemini-4-flash & neon -> inject mode_arbiter_neon.md
        for idx, model in enumerate(["flash", "gemini-4-flash", "Gemini 4 Neon (High)"]):
            cid = f"neon-{idx}"
            res = run_hook(
                hook,
                {
                    "conversationId": cid,
                    "modelName": model,
                    "invocationNum": 0,
                    "initialNumSteps": 0,
                    "artifactDirectoryPath": str(art_base / cid),
                    "lastUserInput": "<USER_REQUEST>hello</USER_REQUEST>",
                },
                tmp_home,
            )
            steps = res.get("injectSteps") or []
            assert len(steps) == 1, f"Expected 1 step for {model}, got {res}"
            text = steps[0]["systemMessage"]["systemMessage"]
            assert "<HSFRM_HDPRM_reasoning>" in text, f"Expected neon prompt for {model}"

        # 1b. flash_lite / flash_lite_preview / gemini-4-flash-lite / Flash Lite -> strictly {} (zero injection)
        for idx, model in enumerate(
            [
                "flash_lite",
                "flash_lite_preview",
                "gemini_4_flash_lite_exp",
                "gemini-4-flash-lite",
                "gemini-2.5-flash-lite-preview",
                "Gemini 4 Flash Lite",
            ]
        ):
            cid = f"lite-{idx}"
            res = run_hook(
                hook,
                {
                    "conversationId": cid,
                    "modelName": model,
                    "invocationNum": 0,
                    "initialNumSteps": 0,
                    "artifactDirectoryPath": str(art_base / cid),
                    "lastUserInput": "<USER_REQUEST>hello</USER_REQUEST>",
                },
                tmp_home,
            )
            assert res == {}, f"Expected {{}} for {model}, got {res}"


def test_cross_new_model_persistence_and_app_data_isolation() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp_home = Path(td)
        hook = install_into_temp_home(tmp_home)

        app_main = tmp_home / ".gemini" / "antigravity-cli"
        app_alt = tmp_home / ".gemini" / "antigravity-cli-alt"
        app_settings = tmp_home / ".gemini" / "antigravity-cli-settings"

        # Conv 1 in app_main switches to Carbon via <USER_SETTINGS_CHANGE> while modelName="auto"
        res1 = run_hook(
            hook,
            {
                "conversationId": "conv-main-1",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_main / "brain" / "conv-main-1"),
                "lastUserInput": (
                    "<USER_REQUEST>Design architecture</USER_REQUEST>\n"
                    "<USER_SETTINGS_CHANGE>The user changed setting `Model Selection` "
                    "from None to Gemini 4 Carbon (Medium). No need to comment.</USER_SETTINGS_CHANGE>"
                ),
            },
            tmp_home,
        )
        assert len(res1.get("injectSteps") or []) == 1
        assert "<carbon_thin_control_plane>" in res1["injectSteps"][0]["systemMessage"]["systemMessage"]

        # A Flash subagent running inside app_main must NOT overwrite app_main's cached primary model!
        res_sub = run_hook(
            hook,
            {
                "conversationId": "conv-sub-flash",
                "modelName": "flash",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_main / "brain" / "conv-sub-flash"),
                "lastUserInput": "[Message] sender=conv-main-1 Please inspect foo.py",
            },
            tmp_home,
        )
        assert len(res_sub.get("injectSteps") or []) == 1
        assert "<HSFRM_HDPRM_reasoning>" in res_sub["injectSteps"][0]["systemMessage"]["systemMessage"]

        # A run_workflow child agent (main-style prompt, NO [Message] sender=..., NO <USER_REQUEST> envelope,
        # even if its prose mentions literal <USER_REQUEST> tags and transcript uses USER_EXPLICIT)
        # must NOT overwrite app_main's cached Carbon model!
        wf_conv = "conv-workflow-flash"
        wf_tdir = app_main / "brain" / wf_conv / ".system_generated" / "logs"
        wf_tdir.mkdir(parents=True, exist_ok=True)
        wf_transcript = wf_tdir / "transcript.jsonl"
        wf_prompt = "Audit how hooks parse <USER_REQUEST>example</USER_REQUEST> tags and return JSON."
        wf_transcript.write_text(
            json.dumps({"source": "USER_EXPLICIT", "content": wf_prompt}) + "\n",
            encoding="utf-8",
        )
        res_wf_flash = run_hook(
            hook,
            {
                "conversationId": wf_conv,
                "modelName": "flash",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_main / "brain" / wf_conv),
                "transcriptPath": str(wf_transcript),
                "lastUserInput": wf_prompt,
            },
            tmp_home,
        )
        assert len(res_wf_flash.get("injectSteps") or []) == 1
        assert "<HSFRM_HDPRM_reasoning>" in res_wf_flash["injectSteps"][0]["systemMessage"]["systemMessage"]

        # A run_workflow child agent running on Carbon/pro must stay completely silent (no control plane, no carbon_guard)
        for inv in (0, 3, 6):
            res_wf_pro = run_hook(
                hook,
                {
                    "conversationId": "conv-workflow-pro",
                    "modelName": "Gemini 4 Carbon (Medium)",
                    "invocationNum": inv,
                    "initialNumSteps": 45,
                    "artifactDirectoryPath": str(app_main / "brain" / "conv-workflow-pro"),
                    "lastUserInput": "Run deep audit on state transitions and finish with JSON.",
                },
                tmp_home,
            )
            assert res_wf_pro == {}, f"run_workflow Carbon child must stay silent at inv={inv}, got {res_wf_pro}"

        # repo_memory_hook must also skip run_workflow child agents
        mem_hook = tmp_home / ".gemini" / "config" / "mode-arbiter" / "repo_memory_hook.py"
        res_wf_mem = run_hook(
            mem_hook,
            {
                "hookEventName": "PreInvocation",
                "conversationId": wf_conv,
                "cwd": str(ROOT),
                "invocationNum": 0,
                "artifactDirectoryPath": str(app_main / "brain" / wf_conv),
                "transcriptPath": str(wf_transcript),
                "lastUserInput": wf_prompt,
            },
            tmp_home,
        )
        assert res_wf_mem == {}, f"repo_memory_hook must ignore run_workflow child, got {res_wf_mem}"

        # Conv 2 in app_main simulates `/new`: fresh conversationId, modelName="auto", NO settings change tag
        res2 = run_hook(
            hook,
            {
                "conversationId": "conv-main-2-after-new",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_main / "brain" / "conv-main-2-after-new"),
                "lastUserInput": "<USER_REQUEST>Next task after /new</USER_REQUEST>",
            },
            tmp_home,
        )
        assert len(res2.get("injectSteps") or []) == 1, f"Expected Carbon after /new, got {res2}"
        assert "<carbon_thin_control_plane>" in res2["injectSteps"][0]["systemMessage"]["systemMessage"]

        # Conv 3 in app_alt must be completely isolated from app_main
        res_alt = run_hook(
            hook,
            {
                "conversationId": "conv-alt-1",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_alt / "brain" / "conv-alt-1"),
                "lastUserInput": "<USER_REQUEST>Fresh alt profile</USER_REQUEST>",
            },
            tmp_home,
        )
        assert res_alt == {}, f"Expected isolated app_alt to return {{}}, got {res_alt}"

        # Conv 4 in app_settings falls back to <app_data_dir>/settings.json
        app_settings.mkdir(parents=True, exist_ok=True)
        settings_file = app_settings / "settings.json"
        settings_file.write_text(
            json.dumps({"modelSelection": "Gemini 4 Carbon (Medium)"}),
            encoding="utf-8",
        )
        # Backdate settings.json mtime by 60s so subsequent explicit clear is strictly newer
        old_mtime = settings_file.stat().st_mtime - 60.0
        os.utime(settings_file, (old_mtime, old_mtime))

        res_set = run_hook(
            hook,
            {
                "conversationId": "conv-settings-1",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_settings / "brain" / "conv-settings-1"),
                "lastUserInput": "<USER_REQUEST>From settings.json</USER_REQUEST>",
            },
            tmp_home,
        )
        assert len(res_set.get("injectSteps") or []) == 1
        assert "<carbon_thin_control_plane>" in res_set["injectSteps"][0]["systemMessage"]["systemMessage"]

        # User explicitly clears Model Selection to None/Auto -> must NOT resurrect older settings.json on /new!
        res_clear = run_hook(
            hook,
            {
                "conversationId": "conv-settings-1",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 2,
                "artifactDirectoryPath": str(app_settings / "brain" / "conv-settings-1"),
                "lastUserInput": (
                    "<USER_REQUEST>Back to auto</USER_REQUEST>\n"
                    "<USER_SETTINGS_CHANGE>The user changed setting `Model Selection` "
                    "from Gemini 4 Carbon (Medium) to None. No need to comment.</USER_SETTINGS_CHANGE>"
                ),
            },
            tmp_home,
        )
        assert len(res_clear.get("injectSteps") or []) == 1
        assert "deactivated" in res_clear["injectSteps"][0]["systemMessage"]["systemMessage"].lower()

        res_after_clear = run_hook(
            hook,
            {
                "conversationId": "conv-settings-2-after-clear",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_settings / "brain" / "conv-settings-2-after-clear"),
                "lastUserInput": "<USER_REQUEST>Fresh /new after clearing to None</USER_REQUEST>",
            },
            tmp_home,
        )
        assert res_after_clear == {}, (
            f"Explicit clear to None/Auto must not be overridden by older settings.json, got {res_after_clear}"
        )

        # Updating settings.json AFTER the clear (newer mtime) should take effect again
        new_mtime = settings_file.stat().st_mtime + 120.0
        os.utime(settings_file, (new_mtime, new_mtime))
        res_newer_settings = run_hook(
            hook,
            {
                "conversationId": "conv-settings-3-newer",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_settings / "brain" / "conv-settings-3-newer"),
                "lastUserInput": "<USER_REQUEST>After editing settings.json</USER_REQUEST>",
            },
            tmp_home,
        )
        assert len(res_newer_settings.get("injectSteps") or []) == 1
        assert "<carbon_thin_control_plane>" in res_newer_settings["injectSteps"][0]["systemMessage"]["systemMessage"]

        # Unrelated UI settings like {"ui": {"name": "carbon-dark"}} must NOT match Carbon!
        app_ui_noise = tmp_home / ".gemini" / "antigravity-cli-ui-noise"
        app_ui_noise.mkdir(parents=True, exist_ok=True)
        (app_ui_noise / "settings.json").write_text(
            json.dumps({"ui": {"name": "carbon-dark"}}),
            encoding="utf-8",
        )
        res_ui_noise = run_hook(
            hook,
            {
                "conversationId": "conv-ui-noise-1",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_ui_noise / "brain" / "conv-ui-noise-1"),
                "lastUserInput": "<USER_REQUEST>Should ignore UI theme name</USER_REQUEST>",
            },
            tmp_home,
        )
        assert res_ui_noise == {}, (
            f"Unrelated ui.name='carbon-dark' must not match Carbon, got {res_ui_noise}"
        )
        # Nested modelSelection.name SHOULD still match
        (app_ui_noise / "settings.json").write_text(
            json.dumps({"ui": {"name": "default"}, "modelSelection": {"name": "Gemini 4 Carbon (Medium)"}}),
            encoding="utf-8",
        )
        res_nested_model = run_hook(
            hook,
            {
                "conversationId": "conv-ui-noise-2",
                "modelName": "auto",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(app_ui_noise / "brain" / "conv-ui-noise-2"),
                "lastUserInput": "<USER_REQUEST>Nested modelSelection.name</USER_REQUEST>",
            },
            tmp_home,
        )
        assert len(res_nested_model.get("injectSteps") or []) == 1
        assert "<carbon_thin_control_plane>" in res_nested_model["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_carbon_inline_loop_brake_and_subagent_exemption() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp_home = Path(td)
        hook = install_into_temp_home(tmp_home)
        art_base = tmp_home / ".gemini" / "antigravity-cli" / "brain"

        conv_id = "conv-carbon-loop"
        turn1_input = "<USER_REQUEST>Tune UI constants</USER_REQUEST>"

        # invocationNum = 0 -> injects mode_arbiter_carbon.md ONLY (no loop brake)
        r0 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 0,
                "initialNumSteps": 5,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": turn1_input,
            },
            tmp_home,
        )
        assert len(r0.get("injectSteps") or []) == 1
        assert "<carbon_thin_control_plane>" in r0["injectSteps"][0]["systemMessage"]["systemMessage"]

        # invocationNum = 1, 2 -> silent
        for inv in (1, 2):
            ri = run_hook(
                hook,
                {
                    "conversationId": conv_id,
                    "modelName": "Gemini 4 Carbon (Medium)",
                    "invocationNum": inv,
                    "initialNumSteps": 5,
                    "artifactDirectoryPath": str(art_base / conv_id),
                    "lastUserInput": turn1_input,
                },
                tmp_home,
            )
            assert ri == {}, f"Expected {{}} at inv={inv}, got {ri}"

        # invocationNum = 3 -> soft brake ONCE
        r3 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 3,
                "initialNumSteps": 5,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": turn1_input,
            },
            tmp_home,
        )
        assert len(r3.get("injectSteps") or []) == 1
        m3 = r3["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "Carbon Stability Brake" in m3 and "flash" in m3

        # invocationNum = 4, 5 -> silent (no spam)
        for inv in (4, 5):
            ri = run_hook(
                hook,
                {
                    "conversationId": conv_id,
                    "modelName": "Gemini 4 Carbon (Medium)",
                    "invocationNum": inv,
                    "initialNumSteps": 5,
                    "artifactDirectoryPath": str(art_base / conv_id),
                    "lastUserInput": turn1_input,
                },
                tmp_home,
            )
            assert ri == {}, f"Expected {{}} at inv={inv}, got {ri}"

        # invocationNum = 6 -> hard/final brake ONCE
        r6 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 6,
                "initialNumSteps": 5,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": turn1_input,
            },
            tmp_home,
        )
        assert len(r6.get("injectSteps") or []) == 1
        m6 = r6["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "HARD BRAKE" in m6

        # invocationNum = 7 -> silent
        r7 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 7,
                "initialNumSteps": 5,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": turn1_input,
            },
            tmp_home,
        )
        assert r7 == {}, f"Expected {{}} at inv=7, got {r7}"

        # Subagent transcript with `[Message] ... sender=...` even on Carbon must NEVER trigger
        sub_conv = "conv-carbon-subagent"
        sub_dir = art_base / sub_conv / ".system_generated" / "logs"
        sub_dir.mkdir(parents=True, exist_ok=True)
        sub_transcript = sub_dir / "transcript.jsonl"
        sub_transcript.write_text(
            json.dumps(
                {
                    "source": "SYSTEM",
                    "content": "[Message] sender=conv-carbon-loop Audit state machine invariants",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        for inv in (0, 1, 3, 6):
            rs = run_hook(
                hook,
                {
                    "conversationId": sub_conv,
                    "modelName": "Gemini 4 Carbon (Medium)",
                    "invocationNum": inv,
                    "initialNumSteps": 42,
                    "artifactDirectoryPath": str(art_base / sub_conv),
                    "transcriptPath": str(sub_transcript),
                    "lastUserInput": "[Message] sender=conv-carbon-loop Audit state machine invariants",
                },
                tmp_home,
            )
            assert rs == {}, f"Carbon subagent must stay silent at inv={inv}, got {rs}"


def test_carbon_trajectory_step_checkpoints() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp_home = Path(td)
        hook = install_into_temp_home(tmp_home)
        art_base = tmp_home / ".gemini" / "antigravity-cli" / "brain"
        conv_id = "conv-carbon-steps"

        # Step 36, inv=0 on first Carbon turn -> combined [mode_arbiter_carbon.md, step checkpoint]
        r36 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 0,
                "initialNumSteps": 36,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": "<USER_REQUEST>Turn at step 36</USER_REQUEST>",
            },
            tmp_home,
        )
        steps = r36.get("injectSteps") or []
        assert len(steps) == 2, f"Expected 2 combined steps at step 36, got {r36}"
        assert "<carbon_thin_control_plane>" in steps[0]["systemMessage"]["systemMessage"]
        ckpt = steps[1]["systemMessage"]
        assert "step 36" in ckpt["systemMessage"] and "HANDOFF.md" in ckpt["systemMessage"]
        assert "user_markdown" in ckpt.get("metadata", {})
        assert "step 36" in ckpt["metadata"]["user_markdown"]

        # Step 38, inv=0 -> same bucket (35) -> must NOT repeat
        r38 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 0,
                "initialNumSteps": 38,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": "<USER_REQUEST>Turn at step 38</USER_REQUEST>",
            },
            tmp_home,
        )
        assert r38 == {}, f"Expected {{}} at step 38 (bucket 35 already warned), got {r38}"

        # Step 49, inv=0 -> still bucket 35 -> silent
        r49 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 0,
                "initialNumSteps": 49,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": "<USER_REQUEST>Turn at step 49</USER_REQUEST>",
            },
            tmp_home,
        )
        assert r49 == {}, f"Expected {{}} at step 49, got {r49}"

        # Step 50, inv=0 -> next bucket (50) -> triggers once
        r50 = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 0,
                "initialNumSteps": 50,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": "<USER_REQUEST>Turn at step 50</USER_REQUEST>",
            },
            tmp_home,
        )
        steps50 = r50.get("injectSteps") or []
        assert len(steps50) == 1, f"Expected 1 checkpoint step at step 50, got {r50}"
        assert "step 50" in steps50[0]["systemMessage"]["metadata"]["user_markdown"]

        # Step 65, inv=1 (mid-turn) -> must NOT fire checkpoint mid-turn
        r65_mid = run_hook(
            hook,
            {
                "conversationId": conv_id,
                "modelName": "Gemini 4 Carbon (Medium)",
                "invocationNum": 1,
                "initialNumSteps": 65,
                "artifactDirectoryPath": str(art_base / conv_id),
                "lastUserInput": "<USER_REQUEST>Turn at step 50</USER_REQUEST>",
            },
            tmp_home,
        )
        assert r65_mid == {}, f"Checkpoint must not trigger on inv=1, got {r65_mid}"


def test_installer_legacy_upgrade_and_fail_open() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp_home = Path(td)
        cfg_dir = tmp_home / ".gemini" / "config" / "mode-arbiter"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        # Seed legacy config.json
        legacy_cfg_text = (
            json.dumps(
                {
                    "target_models": ["neon"],
                    "instruction_file": "mode_arbiter_neon.md",
                    "reminder_interval": 4,
                    "repo_memory": {
                        "enabled": True,
                        "mode": "auto",
                        "skip_home": False,
                    },
                },
                indent=2,
            )
            + "\n"
        )
        (cfg_dir / "config.json").write_text(legacy_cfg_text, encoding="utf-8")

        # 1. Upgrade from legacy config -> canonical agy/config.json + backup + migration warning
        proc1 = subprocess.run(
            [sys.executable, str(INSTALLER), "--agy", "--home", str(tmp_home)],
            capture_output=True,
            text=True,
            check=True,
        )
        combined1 = proc1.stdout + proc1.stderr
        assert "not migrated" in combined1 and "~/.local/share/mode-arbiter/repo-memory" in combined1, (
            f"Expected repo_memory.mode migration notice, got: {combined1}"
        )

        hook = cfg_dir / "mode_arbiter_hook.py"
        assert (cfg_dir / "mode_arbiter_carbon.md").is_file()
        assert (cfg_dir / "mode_arbiter_neon.md").is_file()
        assert bool(hook.stat().st_mode & stat.S_IXUSR), "Hook must be executable"

        canonical_cfg = (ROOT / "agy" / "config.json").read_text(encoding="utf-8")
        assert (cfg_dir / "config.json").read_text(encoding="utf-8") == canonical_cfg

        backups1 = sorted(cfg_dir.glob("config.json.bak-*"))
        assert len(backups1) == 1, f"Expected 1 config.json backup on upgrade, got {backups1}"
        assert backups1[0].read_text(encoding="utf-8") == legacy_cfg_text

        # 2. Re-running --agy with identical content must be idempotent (zero new .bak-* files)
        all_baks_before = sorted((tmp_home / ".gemini").rglob("*.bak-*"))
        subprocess.run(
            [sys.executable, str(INSTALLER), "--agy", "--home", str(tmp_home)],
            capture_output=True,
            text=True,
            check=True,
        )
        all_baks_after = sorted((tmp_home / ".gemini").rglob("*.bak-*"))
        assert all_baks_after == all_baks_before, (
            f"Idempotent reinstall must not create extra backups: {all_baks_after}"
        )

        # 3. Removed customization flags must fail with exit code 2 without mutating --home
        fresh_home = tmp_home / "untouched-home"
        fresh_home.mkdir()
        for removed_flags in (
            ["--agy", "--no-memory"],
            ["--agy", "--no-orchestration"],
            ["--agy", "--models", "neon"],
            ["--agy", "--reminder-interval", "4"],
            ["--agy", "--skip-home"],
        ):
            bad_cli = subprocess.run(
                [sys.executable, str(INSTALLER), "--home", str(fresh_home), *removed_flags],
                capture_output=True,
                text=True,
            )
            assert bad_cli.returncode == 2, (
                f"Expected exit code 2 for {removed_flags}, got {bad_cli.returncode}"
            )
        assert not (fresh_home / ".gemini").exists(), (
            f"Rejected CLI flags must not create ~/.gemini under {fresh_home}"
        )

        # 4. Legacy target_models-only config in mode_arbiter_hook.py must fail open cleanly
        (cfg_dir / "config.json").write_text(
            json.dumps({"target_models": ["neon"], "instruction_file": "mode_arbiter_neon.md"})
            + "\n",
            encoding="utf-8",
        )
        legacy_hook_res = run_hook(
            hook,
            {
                "conversationId": "conv-legacy-target-models",
                "modelName": "flash",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(tmp_home / ".gemini" / "antigravity-cli" / "brain" / "conv-legacy"),
                "lastUserInput": "<USER_REQUEST>hello</USER_REQUEST>",
            },
            tmp_home,
        )
        assert legacy_hook_res == {}, (
            f"Expected legacy target_models-only config to fail open {{}}, got {legacy_hook_res}"
        )

        # 5. Uninstall preserves .bak-* files while removing managed files cleanly
        subprocess.run(
            [sys.executable, str(INSTALLER), "--agy", "--uninstall", "--home", str(tmp_home)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert not (cfg_dir / "config.json").exists()
        assert not hook.exists()
        assert backups1[0].exists(), "Uninstall must preserve existing .bak-* backups"

        # Restore canonical config in an isolated clean home: run BOTH hooks, check zero initial backups,
        # check fail-open, and verify uninstall completely removes mode-arbiter dir AND fresh GEMINI.md
        clean_home = tmp_home / "clean-fail-open"
        clean_home.mkdir()
        clean_hook = install_into_temp_home(clean_home)
        assert list((clean_home / ".gemini").rglob("*.bak-*")) == [], (
            "Fresh install must create zero .bak-* files"
        )
        clean_mem_hook = clean_hook.with_name("repo_memory_hook.py")
        clean_art = clean_home / ".gemini" / "antigravity-cli" / "brain" / "conv-clean"
        run_hook(
            clean_hook,
            {
                "conversationId": "conv-clean",
                "modelName": "flash",
                "invocationNum": 0,
                "initialNumSteps": 0,
                "artifactDirectoryPath": str(clean_art),
                "lastUserInput": "<USER_REQUEST>Run mode hook</USER_REQUEST>",
            },
            clean_home,
        )
        run_hook(
            clean_mem_hook,
            {
                "hookEventName": "PreInvocation",
                "conversationId": "conv-clean",
                "cwd": str(ROOT),
                "invocationNum": 0,
                "artifactDirectoryPath": str(clean_art),
                "lastUserInput": "<USER_REQUEST>Run memory hook</USER_REQUEST>",
            },
            clean_home,
        )
        bad = run_hook(clean_hook, "{not valid json", clean_home)
        assert bad == {}, f"Expected fail-open {{}}, got {bad}"
        subprocess.run(
            [sys.executable, str(INSTALLER), "--agy", "--uninstall", "--home", str(clean_home)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert not (clean_home / ".gemini" / "config" / "mode-arbiter").exists(), (
            "Uninstall after running both hooks must remove mode-arbiter directory"
        )
        assert not (clean_home / ".gemini" / "GEMINI.md").exists(), (
            "Uninstall must remove fresh-created GEMINI.md rather than leaving a 0-byte file"
        )

        # Verify GEMINI.md preserves unrelated user content layout when removing marked block
        custom_home = tmp_home / "custom-gemini-md"
        (custom_home / ".gemini").mkdir(parents=True)
        (custom_home / ".gemini" / "GEMINI.md").write_text("  # Existing Rule\n", encoding="utf-8")
        install_into_temp_home(custom_home)
        subprocess.run(
            [sys.executable, str(INSTALLER), "--agy", "--uninstall", "--home", str(custom_home)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert (custom_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8") == "  # Existing Rule\n"


def test_memory_revisit_respects_prior_checkout() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td).resolve()
        hook = install_into_temp_home(home).with_name("repo_memory_hook.py")
        art = home / "session"
        mirror = art / "scratch/repo-memory"
        a, b = home / "A", home / "B"
        a.mkdir()
        b.mkdir()

        def visit(repo: Path, invocation: int = 0) -> str:
            payload = {"conversationId": "switch", "cwd": str(repo), "invocationNum": invocation,
                       "artifactDirectoryPath": str(art), "lastUserInput": "<USER_REQUEST>go</USER_REQUEST>"}
            res = run_hook(hook, payload, home)
            return res["injectSteps"][0]["systemMessage"]["systemMessage"] if res else ""

        def write_handoff(text: str) -> None:
            path = mirror / "HANDOFF.md"
            path.write_text(text)
            run_hook(hook, {"hookEventName": "PostToolUse", "cwd": str(a),
                            "artifactDirectoryPath": str(art),
                            "toolCall": {"name": "write_file", "args": {"Path": str(path)}}}, home)

        visit(a)
        write_handoff("A1")
        store = next((home / ".local/share/mode-arbiter/repo-memory").glob("A-*"))
        handoff = store / "handoff/HANDOFF.md"
        visit(b)
        handoff.write_text("A2 from Codex")
        msg = visit(a)
        assert "<repo_memory_update>" in msg and "HANDOFF.md" in msg, msg
        assert (mirror / "HANDOFF.md").read_text() == "A2 from Codex"

        # Revisiting again must neither nag nor acknowledge the still-unseen A2.
        assert not visit(b)
        assert not visit(a)
        write_handoff("A3")
        assert handoff.read_text() == "A3"
        assert [p.read_text() for p in handoff.parent.glob("HANDOFF.md.conflict-*")] == ["A2 from Codex"]

        # A non-git temp folder has no store. A write via a remembered scratch
        # path in that context must not later be published to A.
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            assert not visit(Path(temp))
            assert not (mirror / "HANDOFF.md").exists()
            (mirror / "HANDOFF.md").write_text("temporary note")
            assert not visit(a, 1)
            assert (mirror / "HANDOFF.md").read_text() == "A3"

        # Switch mid-turn before a pending write has flushed. Never show A's pending edits in B.
        topic = mirror / "new.md"
        topic.write_text("local draft")
        visit(b, 1)
        assert not topic.exists()
        canonical = store / "memory/new.md"
        canonical.parent.mkdir(exist_ok=True)
        canonical.write_text("external topic")
        assert "new.md" in visit(a, 2)
        assert topic.read_text() == "local draft"
        run_hook(hook, {"hookEventName": "Stop", "cwd": str(a), "artifactDirectoryPath": str(art)}, home)
        assert canonical.read_text() == "local draft"
        assert [p.read_text() for p in canonical.parent.glob("new.md.conflict-*")] == ["external topic"]


def test_memory_concurrent_worktree_pushes() -> None:
    if os.name != "posix":
        return
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"HOME": td, "MODE_ARBITER_HOME": td}):
        home = Path(td).resolve()
        hook = install_into_temp_home(home).with_name("repo_memory_hook.py")
        main, wt = home / "main", home / "feature"
        subprocess.run(["git", "init", "-q", "--separate-git-dir", str(home / "data.git"), str(main)],
                       check=True)
        subprocess.run(["git", "-C", str(main), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        "commit", "-qm", "init", "--allow-empty", "--no-gpg-sign"], check=True)
        subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "--detach", str(wt)], check=True)
        memory = runpy.run_path(str(hook))
        durable, handoff = memory["resolve_storage_dirs"](main)
        wt_durable, wt_handoff = memory["resolve_storage_dirs"](wt)
        assert durable == wt_durable and handoff != wt_handoff
        durable.mkdir(parents=True)
        target = durable / "topic.md"
        target.write_text("original")
        pushes = []
        for repo, text in [(main, "first"), (wt, "second")]:
            art = home / f"session-{repo.name}"
            payload = {"conversationId": repo.name, "cwd": str(repo), "artifactDirectoryPath": str(art),
                       "lastUserInput": "<USER_REQUEST>write</USER_REQUEST>"}
            run_hook(hook, payload, home)
            path = art / "scratch/repo-memory/topic.md"
            assert path.read_text() == "original"
            path.write_text(text)
            pushes.append(dict(payload, hookEventName="PostToolUse",
                               toolCall={"name": "write_file", "args": {"Path": str(path)}}))

        # Schedule the other writer *between* the first writer's canonical read and replace.
        # Non-blocking flock in the child lets us retry a serialized push without sleeps.
        compete = """
import fcntl, json, sys
import repo_memory_hook as hook
lock = fcntl.flock
fcntl.flock = lambda fd, op: lock(fd, op | fcntl.LOCK_NB)
try:
    hook.dispatch(json.load(sys.stdin))
except BlockingIOError:
    sys.exit(75)
"""
        read = Path.read_bytes
        attempts = []

        def interleave(path: Path) -> bytes:
            data = read(path)
            if path == target:
                proc = subprocess.run([sys.executable, "-c", compete], cwd=hook.parent,
                                      input=json.dumps(pushes[1]), text=True, timeout=10)
                attempts.append(proc.returncode)
            return data

        with patch.object(Path, "read_bytes", interleave):
            memory["dispatch"](pushes[0])
        assert attempts == [75], f"Second checkout was not serialized: {attempts}"
        run_hook(hook, pushes[1], home)
        assert target.read_text() == "second"
        assert [p.read_text() for p in durable.glob("topic.md.conflict-*")] == ["first"]


def test_memory_symlink_checkout_key_consistency() -> None:
    if os.name != "posix":
        return
    with tempfile.TemporaryDirectory() as td:
        home = Path(td).resolve()
        hook = install_into_temp_home(home).with_name("repo_memory_hook.py")
        real_repo = home / "real-repo"
        (real_repo / ".git").mkdir(parents=True)
        link_repo = home / "link-repo"
        link_repo.symlink_to(real_repo)

        art = home / "sym-session"
        mirror = art / "scratch/repo-memory"
        res1 = run_hook(
            hook,
            {
                "conversationId": "sym",
                "cwd": str(link_repo),
                "invocationNum": 0,
                "artifactDirectoryPath": str(art),
                "lastUserInput": "<USER_REQUEST>start via symlink</USER_REQUEST>",
            },
            home,
        )
        assert "<repo_memory>" in res1["injectSteps"][0]["systemMessage"]["systemMessage"]

        mem_file = mirror / "MEMORY.md"
        mem_file.write_text("Synced across symlink and realpath\n", encoding="utf-8")
        run_hook(
            hook,
            {
                "hookEventName": "PostToolUse",
                "conversationId": "sym",
                "cwd": str(real_repo),
                "artifactDirectoryPath": str(art),
                "toolCall": {"name": "write_file", "args": {"Path": str(mem_file)}},
            },
            home,
        )
        store = next((home / ".local/share/mode-arbiter/repo-memory").glob("real-repo-*"))
        assert (store / "memory/MEMORY.md").read_text(encoding="utf-8") == "Synced across symlink and realpath\n"

        res2 = run_hook(
            hook,
            {
                "conversationId": "sym",
                "cwd": str(real_repo),
                "invocationNum": 0,
                "artifactDirectoryPath": str(art),
                "lastUserInput": "<USER_REQUEST>continue via realpath</USER_REQUEST>",
            },
            home,
        )
        assert res2 == {}, f"Expected no duplicate injection across symlink/realpath, got {res2}"


def main() -> None:
    tests = [
        test_flash_vs_flash_lite_matching,
        test_cross_new_model_persistence_and_app_data_isolation,
        test_carbon_inline_loop_brake_and_subagent_exemption,
        test_carbon_trajectory_step_checkpoints,
        test_installer_legacy_upgrade_and_fail_open,
        test_memory_revisit_respects_prior_checkout,
        test_memory_concurrent_worktree_pushes,
        test_memory_symlink_checkout_key_consistency,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"\nAll {len(tests)} test suites passed.")


if __name__ == "__main__":
    main()
