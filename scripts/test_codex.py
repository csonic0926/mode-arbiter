#!/usr/bin/env python3
"""Exercise actual installed Codex settings, commands and AGY interoperability."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import install
from test_agy_hooks import INSTALLER, ROOT, run_hook


class CodexInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="user's home ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), MODE_ARBITER_HOME=str(self.home),
                        CODEX_HOME=str(self.home / "other-profile"))
        self.config = self.codex / "config.toml"
        self.agents = self.codex / "AGENTS.md"
        self.hooks = self.codex / "hooks.json"
        self.prompt = self.codex / "instructions" / "mode_arbiter_codex.md"

    def install(self, *args: str, target="--codex"):
        return subprocess.check_output([sys.executable, str(INSTALLER), "--home", str(self.home), target, *args],
                                       text=True, env=self.env)

    def command(self, event: str) -> str:
        return json.loads(self.hooks.read_text())["hooks"][event][-1]["hooks"][0]["command"]

    def invoke(self, event: str, cwd: Path, **kwargs) -> dict:
        payload = {"hook_event_name": event, "cwd": str(cwd), **kwargs}
        output = subprocess.check_output(shlex.split(self.command(event)), env=self.env,
                                         input=json.dumps(payload), cwd=cwd, text=True)
        return json.loads(output)

    def test_install_reinstall_restore(self):
        settings = (
            'model = "my-model"\nmodel_reasoning_effort = "medium"\n'
            "model_instructions_file = 'personal.md' # my own prompt\n"
            '[profiles.dev]\nmodel_instructions_file = "dev.md"\n'
        )
        other = {"description": "local", "hooks": {
            "SessionStart": [{"matcher": "resume", "hooks": [{"type": "command", "command": "one"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "two"}]}],
        }}
        self.hooks.write_text(json.dumps(other))
        self.config.write_text(settings)
        self.agents.write_text("# My rules\n")
        self.install()
        files = (self.config, self.agents, self.hooks, self.prompt)
        first = [path.read_bytes() for path in files]
        self.install()
        self.assertEqual(first, [path.read_bytes() for path in files])
        self.assertFalse((self.home / "other-profile").exists())
        self.assertFalse((self.codex / "skills").exists())
        self.assertEqual(self.prompt.read_bytes(), (ROOT / self.prompt.name).read_bytes())
        prompt_text = self.prompt.read_text()
        self.assertIn("dispatch one focused subagent", prompt_text)
        self.assertIn("bounded deterministic work inline", prompt_text)
        expected = tomllib.loads(settings)
        expected["model_instructions_file"] = str(self.prompt)
        self.assertEqual(tomllib.loads(self.config.read_text()), expected)
        agents_text = self.agents.read_text()
        self.assertIn("# My rules", agents_text)
        self.assertEqual(agents_text.count("# Delegation by attention"), 1)
        self.assertEqual(agents_text.count("## Dispatch gate"), 1)
        self.assertEqual(agents_text.count("## Brief and context"), 1)
        self.assertEqual(agents_text.count("## Orchestration safety"), 1)
        self.assertIn("Dispatch is mandatory", agents_text)
        self.assertIn("never recursively spawn", agents_text)
        self.assertEqual(self.command("SessionStart"), self.command("Stop"))
        self.assertIn(self.command("Stop"), self.agents.read_text())
        self.assertTrue(list(self.codex.glob("AGENTS.md.bak-*")))
        self.install("--uninstall")
        self.assertEqual(self.config.read_text(), settings)
        self.assertEqual(self.agents.read_text(), "# My rules\n")
        self.assertEqual(json.loads(self.hooks.read_text()), other)
        self.assertFalse(self.prompt.exists())

    def test_top_level_setting_preserves_profile_and_later_edits(self):
        self.config.write_text('[profiles.dev]\nmodel_instructions_file = "elsewhere"\n')
        self.install()
        config = tomllib.loads(self.config.read_text())
        self.assertEqual(config["model_instructions_file"], str(self.prompt))
        self.assertEqual(config["profiles"]["dev"]["model_instructions_file"], "elsewhere")
        self.config.write_text('model_instructions_file = "new-choice.md"\n')
        self.install("--uninstall")
        self.assertIn("new-choice.md", self.config.read_text())

    def test_upgrade_removes_only_unchanged_stock_files(self):
        self.prompt.parent.mkdir()
        self.prompt.write_text("previous release")
        # The earlier installer sometimes appended its root option under the last table.
        self.config.write_text(
            '[profiles.test]\nmodel = "my-model"\n\n'
            'model_instructions_file = "~/.codex/instructions/mode_arbiter_codex.md"\n'
        )
        skills = self.codex / "skills"
        for name in ("stock", "modified"):
            (skills / name).mkdir(parents=True)
            (skills / name / "SKILL.md").write_text(name)
        stock = skills / "stock" / "SKILL.md"
        extra = stock.with_name("notes.md")
        extra.write_text("local")
        digest = install.file_digest(stock)
        with patch.multiple(install, RETIRED_PROMPT_SHA256=install.file_digest(self.prompt),
                            RETIRED_SKILL_SHA256={"stock": digest, "modified": digest}), patch("builtins.print"):
            install.configure_codex(self.codex, uninstall=False)
        self.assertFalse(stock.exists())
        self.assertEqual((skills / "modified" / "SKILL.md").read_text(), "modified")
        self.assertEqual(extra.read_text(), "local")
        self.assertEqual(self.prompt.read_bytes(), (ROOT / self.prompt.name).read_bytes())
        self.assertEqual(tomllib.loads(self.config.read_text())["profiles"]["test"], {"model": "my-model"})

    def test_preserve_explicit_profile_if_not_upgrading(self):
        self.prompt.parent.mkdir()
        self.prompt.write_bytes((ROOT / self.prompt.name).read_bytes())
        personal = (
            '[profiles.test]\nmodel = "my-model"\n\n'
            'model_instructions_file = "~/.codex/instructions/mode_arbiter_codex.md"\n'
        )
        self.config.write_text(personal)
        self.install()
        self.assertEqual(tomllib.loads(self.config.read_text())["profiles"], tomllib.loads(personal)["profiles"])

    def test_adopt_unmarked_pair_without_duplicate_hooks(self):
        old = "python3 -E -s /previous/location/bridge.py"
        policy = "# Before\n" + (ROOT / "codex" / "AGENTS.md").read_text() + "# After\n"
        self.agents.write_text(policy.replace("python3 -E -s ~/.codex/mode-arbiter/bridge.py", old))
        self.hooks.write_text(json.dumps({"hooks": {
            event: [{"hooks": [{"type": "command", "command": old}]}]
            for event in ("SessionStart", "Stop")
        }}))
        self.install(target="--all")
        self.assertNotIn(old, self.hooks.read_text())
        self.assertTrue(self.agents.read_text().startswith("# Before\n"))
        self.assertTrue(self.agents.read_text().endswith("# After\n"))
        self.assertEqual(self.agents.read_text().count("# Delegation by attention"), 1)
        self.assertEqual(self.hooks.read_text().count("bridge.py"), 3)

    def test_does_not_silently_enable_memory_when_opt_out_requested(self):
        proc = subprocess.run([sys.executable, str(INSTALLER), "--home", str(self.home),
                               "--codex", "--no-memory"], env=self.env, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(self.hooks.exists())
        self.assertFalse(self.config.exists())

    def test_legacy_hook_upgrade_preserves_scoped_and_unrelated_commands(self):
        old = self.home / ".local/share/codex-repo-memory/bridge.py"
        legacy = shlex.join(["/usr/bin/python3.13", "-E", "-s", str(old)])
        custom = [
            {"matcher": "resume", "hooks": [{"type": "command", "command": legacy}]},
            {"hooks": [{"type": "command", "command": cmd} for cmd in (
                f"hook-audit --check {shlex.quote(str(old))}", f"wrapper {legacy}", f"{legacy} --custom",
                "python3 -E -s /opt/local-tools/codex-repo-memory/bridge.py",
            )]},
        ]
        global_hook = {"hooks": [{"type": "command", "command": legacy}]}
        before = {"hooks": {"SessionStart": [*custom, global_hook, global_hook]}}
        self.hooks.write_text(json.dumps(before))
        self.install("--uninstall")
        self.assertEqual(json.loads(self.hooks.read_text()), before)
        self.install()
        groups = json.loads(self.hooks.read_text())["hooks"]["SessionStart"]
        self.assertEqual(groups[:-1], custom)
        self.assertEqual(groups[-1], {"hooks": [{"type": "command", "command": self.command("Stop"), "additionalContextLimit": 6000}]})
        # A matcher manually added to our own runtime must not cause duplicate
        # calls on reinstall or leave a hook to a deleted script on uninstall.
        hooks = json.loads(self.hooks.read_text())
        hooks["hooks"]["SessionStart"][-1]["matcher"] = "resume"
        self.hooks.write_text(json.dumps(hooks))
        self.install()
        upgraded = json.loads(self.hooks.read_text())["hooks"]["SessionStart"]
        self.assertEqual(upgraded[:-1], custom)
        self.assertNotIn("matcher", upgraded[-1])
        self.install("--uninstall")
        self.assertEqual(json.loads(self.hooks.read_text()), {"hooks": {"SessionStart": custom}})

    def test_legacy_store_notice_once_per_install_without_migration(self):
        note = self.home / ".gemini/repo-memory/old/memory/MEMORY.md"
        note.parent.mkdir(parents=True)
        note.write_text("keep this here")
        cfg = self.home / ".gemini/config/mode-arbiter/config.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({"repo_memory": {"mode": "auto"}}))
        for target in ("--codex", "--agy", "--all"):
            with self.subTest(target=target):
                output = self.install(target=target)
                self.assertEqual(output.count("not migrated"), 1)
                self.assertIn("~/.gemini/repo-memory", output)
                self.assertIn("~/.local/share/mode-arbiter/repo-memory", output)
                self.assertEqual(note.read_text(), "keep this here")
                self.assertFalse((self.home / ".local/share/mode-arbiter/repo-memory").exists())

    def test_manual_lookup_honors_skip_and_disabled_memory(self):
        self.install()
        cmd = shlex.split(self.command("SessionStart"))
        config = self.codex / "mode-arbiter/config.json"
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            for cwd, enabled in ((Path(temp), True), (self.home, False)):
                with self.subTest(cwd=cwd):
                    config.write_text(json.dumps({"repo_memory": {"enabled": enabled}}))
                    self.assertEqual(self.invoke("SessionStart", cwd), {})
                    lookup = subprocess.check_output([*cmd, str(cwd)], env=self.env, text=True)
                    self.assertIn("Do not read or write repo notes", lookup)
                    self.assertNotIn("directory:", lookup)

    def test_image_only_turn_replaces_last_request_but_synthetic_context_does_not(self):
        self.install()
        transcript = self.home / "log.jsonl"

        def event(text, **kwargs):
            return {"type": "event_msg", "payload": {"type": "user_message", "message": text, **kwargs}}

        def response(*blocks):
            return {"type": "response_item", "payload": {"type": "message", "role": "user", "content": blocks}}

        synthetic = {"type": "input_text", "text": "<environment_context>ignore</environment_context>"}
        image = {"type": "input_image", "image_url": "private-image-data"}
        for turn, expected in (
            (event("", images=["private-image-data"]), "[image only]"),
            (event("", local_images=["private-image-data"]), "[image only]"),
            (response(image), "[image only]"),
            (response(image, synthetic, {"type": "input_text", "text": "Caption"}), "Caption"),
            (response(synthetic), "Earlier request"),
        ):
            with self.subTest(turn=turn):
                records = [event("Earlier request"), turn, response(synthetic), event("<turn_aborted>")]
                transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
                self.invoke("Stop", self.home, transcript_path=str(transcript), last_assistant_message="Outcome.")
                ctx = self.invoke("SessionStart", self.home)["hookSpecificOutput"]["additionalContext"]
                self.assertIn(f"Last Request: {expected}\n", ctx)
                self.assertNotIn("private-image-data", ctx)

    def test_confirmation_reply_keeps_only_answers(self):
        self.install()
        transcript = self.home / "choices.jsonl"
        reply = ("<send_user_message_question_reply>\n" + json.dumps([
            {"answer": "Install both", "question": "internal question", "questionItemId": "q1"},
            {"answer": "Do not commit", "questionItemId": "q2"},
        ]) + "\n</send_user_message_question_reply>")
        for record in [
            {"type": "event_msg", "payload": {"type": "user_message", "message": reply}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
             "content": [{"type": "input_text", "text": reply}]}},
        ]:
            transcript.write_text(json.dumps(record) + "\n")
            self.invoke("Stop", self.home, transcript_path=str(transcript), last_assistant_message="Done")
            ctx = self.invoke("SessionStart", self.home)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("Last Request: Install both\nDo not commit\n- Last Outcome:", ctx)
            self.assertNotIn("questionItemId", ctx)

    def test_isolated_new_repos(self):
        self.install()
        one, two = self.home / "foo.bar", self.home / "foo-bar"
        one.mkdir()
        two.mkdir()
        self.invoke("Stop", one, last_assistant_message="only in first")
        self.assertIn("only in first", str(self.invoke("SessionStart", one)))
        self.assertNotIn("only in first", str(self.invoke("SessionStart", two)))

    def test_codex_response_item_user_prompt_and_ephemeral_skip(self):
        self.install(target="--all")
        repo = self.home / "proj-prompt"
        repo.mkdir()
        (repo / ".git").mkdir()

        transcript = self.home / "rollout-0180.jsonl"
        records = [
            {"type": "session_meta", "payload": {"source": "vscode"}},
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "# AGENTS.md instructions\n<INSTRUCTIONS>ignore</INSTRUCTIONS>"},
                        {"type": "input_text", "text": "<environment_context><cwd>/tmp</cwd></environment_context>"},
                    ],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Review repo memory layout"}],
                },
            },
        ]
        transcript.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

        self.invoke("Stop", repo, transcript_path=str(transcript), last_assistant_message="Reviewed layout.")
        lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(repo)],
                                         env=self.env, text=True)
        store = Path(next(line.split("directory: ", 1)[1] for line in lookup.splitlines()
                          if line.startswith("Rolling HANDOFF"))).parent
        last_text = (store / "handoff/LAST_SESSION.md").read_text()
        self.assertIn("Last Request: Review repo memory layout", last_text)
        self.assertNotIn("AGENTS.md instructions", last_text)
        self.assertNotIn("environment_context", last_text)
        meta = json.loads((store / ".meta.json").read_text())
        self.assertEqual(meta["repo_root"], str(repo.resolve()))

        # Subagent session_meta source must be ignored
        sub_transcript = self.home / "rollout-sub.jsonl"
        sub_transcript.write_text(json.dumps({"type": "session_meta", "payload": {"source": "subagent"}}) + "\n")
        self.invoke("Stop", repo, transcript_path=str(sub_transcript), last_assistant_message="Worker output")
        self.assertNotIn("Worker output", (store / "handoff/LAST_SESSION.md").read_text())

        # Ephemeral non-git /tmp dir is skipped, while git repo in /tmp and $HOME are not skipped
        hook = self.home / ".gemini/config/mode-arbiter/repo_memory_hook.py"
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="ma-ephem-") as td:
            ephem_dir = Path(td)
            self.assertEqual(self.invoke("SessionStart", ephem_dir), {})
            self.invoke("Stop", ephem_dir, last_assistant_message="should not persist")
            agy_res = run_hook(
                hook,
                {
                    "hookEventName": "PreInvocation",
                    "conversationId": "ephem-test",
                    "cwd": str(ephem_dir),
                    "invocationNum": 0,
                    "artifactDirectoryPath": str(self.home / "ephem-art"),
                    "lastUserInput": "<USER_REQUEST>hi</USER_REQUEST>",
                },
                self.home,
            )
            self.assertEqual(agy_res, {})

            git_tmp = ephem_dir / "real-repo"
            git_tmp.mkdir()
            (git_tmp / ".git").mkdir()
            self.assertIn("Rolling HANDOFF", self.invoke("SessionStart", git_tmp)["hookSpecificOutput"]["additionalContext"])

        self.assertIn("Rolling HANDOFF", self.invoke("SessionStart", self.home)["hookSpecificOutput"]["additionalContext"])

    def test_git_worktree_sharing_and_isolation(self):
        self.install(target="--all")
        main_repo = self.home / "main-repo"
        (main_repo / ".git/worktrees/feat").mkdir(parents=True)
        (main_repo / ".git/worktrees/feat/commondir").write_text("../..\n", encoding="utf-8")

        wt = self.home / "main-repo-feat"
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {main_repo / '.git/worktrees/feat'}\n", encoding="utf-8")

        main_lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(main_repo)],
                                              env=self.env, text=True)
        wt_lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(wt)],
                                            env=self.env, text=True)
        main_mem = Path(next(line.split("directory: ", 1)[1] for line in main_lookup.splitlines()
                             if line.startswith("Durable MEMORY")))
        wt_mem = Path(next(line.split("directory: ", 1)[1] for line in wt_lookup.splitlines()
                           if line.startswith("Durable MEMORY")))
        main_handoff = Path(next(line.split("directory: ", 1)[1] for line in main_lookup.splitlines()
                                 if line.startswith("Rolling HANDOFF")))
        wt_handoff = Path(next(line.split("directory: ", 1)[1] for line in wt_lookup.splitlines()
                               if line.startswith("Rolling HANDOFF")))

        self.assertEqual(main_mem, wt_mem)
        self.assertEqual(main_handoff, main_mem.parent / "handoff")
        wt_hash8 = hashlib.sha256(os.fsencode(wt.resolve())).hexdigest()[:8]
        self.assertEqual(wt_handoff, main_mem.parent / "worktrees" / f"main-repo-feat-{wt_hash8}")
        self.assertIn(f"(worktree of {main_repo.resolve()})", wt_lookup)

        # Read-only lookup must not create .meta.json
        self.assertFalse((main_mem.parent / ".meta.json").exists())

        # Shared memory/MEMORY.md + isolated handoff/ vs worktrees/...
        main_mem.mkdir(parents=True)
        (main_mem / "MEMORY.md").write_text("Shared repo convention.", encoding="utf-8")
        main_handoff.mkdir(parents=True)
        (main_handoff / "HANDOFF.md").write_text("Main checkout progress.", encoding="utf-8")
        self.invoke("Stop", wt, last_assistant_message="Worktree finished step 1.")
        wt_handoff.joinpath("HANDOFF.md").write_text("Worktree branch progress.", encoding="utf-8")

        self.assertTrue((main_mem.parent / ".meta.json").is_file())
        wt_meta = json.loads((wt_handoff / ".meta.json").read_text())
        self.assertEqual(wt_meta["worktree_root"], str(wt.resolve()))
        self.assertEqual(wt_meta["common_repo_root"], str(main_repo.resolve()))

        wt_ctx = self.invoke("SessionStart", wt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Shared repo convention.", wt_ctx)
        self.assertIn("Worktree branch progress.", wt_ctx)
        self.assertNotIn("Main checkout progress.", wt_ctx)

        hook = self.home / ".gemini/config/mode-arbiter/repo_memory_hook.py"
        art = self.home / "wt-session"
        msg = run_hook(
            hook,
            {
                "hookEventName": "PreInvocation",
                "conversationId": "wt-conv",
                "cwd": str(wt),
                "invocationNum": 0,
                "artifactDirectoryPath": str(art),
                "lastUserInput": "<USER_REQUEST>Work in worktree</USER_REQUEST>",
            },
            self.home,
        )["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn(f"Common Repo Root: `{main_repo.resolve()}`", msg)
        self.assertIn("Shared repo convention.", msg)
        self.assertIn("Worktree branch progress.", msg)
        self.assertNotIn("Main checkout progress.", msg)

    def test_cross_turn_silent_overwrite_protection(self):
        self.install(target="--all")
        repo = self.home / "concurrent-repo"
        repo.mkdir()
        (repo / ".git").mkdir()

        lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(repo)],
                                         env=self.env, text=True)
        handoff_dir = Path(next(line.split("directory: ", 1)[1] for line in lookup.splitlines()
                                if line.startswith("Rolling HANDOFF")))
        handoff_file = handoff_dir / "HANDOFF.md"
        h1 = b"H1: initial checkpoint\n"
        h2 = b"H2: codex updated checkpoint\n"
        h3 = b"H3: blind agy write\n"
        h4 = b"H4: codex second update\n"
        h5 = b"H5: patched agy edit\n"

        handoff_dir.mkdir(parents=True)
        handoff_file.write_bytes(h1)

        hook = self.home / ".gemini/config/mode-arbiter/repo_memory_hook.py"
        art = self.home / "agy-concurrent-session"
        mirror = art / "scratch/repo-memory"
        base_payload = {
            "cwd": str(repo),
            "conversationId": "conv-concurrent",
            "artifactDirectoryPath": str(art),
            "lastUserInput": "<USER_REQUEST>Continue work</USER_REQUEST>",
        }

        # Turn 1 PreInvocation pulls H1
        r1 = run_hook(hook, dict(base_payload, hookEventName="PreInvocation", invocationNum=0), self.home)
        self.assertIn("H1: initial checkpoint", r1["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Codex updates canonical to H2 between turns
        handoff_file.write_bytes(h2)

        # Turn 2 PreInvocation pulls H2 and emits <repo_memory_update>
        r2 = run_hook(hook, dict(base_payload, hookEventName="PreInvocation", invocationNum=0), self.home)
        upd2 = r2["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("<repo_memory_update>", upd2)
        self.assertIn("`HANDOFF.md`", upd2)
        self.assertEqual((mirror / "HANDOFF.md").read_bytes(), h2)

        # Sub-case A: AGY blindly overwrites with write_file (H3) -> conflict snapshot of H2 preserved
        (mirror / "HANDOFF.md").write_bytes(h3)
        run_hook(
            hook,
            dict(
                base_payload,
                hookEventName="PostToolUse",
                toolCall={"name": "write_file", "args": {"Path": str(mirror / "HANDOFF.md")}},
            ),
            self.home,
        )
        self.assertEqual(handoff_file.read_bytes(), h3)
        h2_hash12 = hashlib.sha256(h2).hexdigest()[:12]
        self.assertEqual((handoff_dir / f"HANDOFF.md.conflict-{h2_hash12}").read_bytes(), h2)

        # Sub-case B: Codex updates canonical to H4, Turn 3 pulls H4, AGY uses edit_file (H5) -> no conflict
        handoff_file.write_bytes(h4)
        r3 = run_hook(hook, dict(base_payload, hookEventName="PreInvocation", invocationNum=0), self.home)
        self.assertIn("<repo_memory_update>", r3["injectSteps"][0]["systemMessage"]["systemMessage"])
        (mirror / "HANDOFF.md").write_bytes(h5)
        run_hook(
            hook,
            dict(
                base_payload,
                hookEventName="PostToolUse",
                toolCall={"name": "edit_file", "args": {"Path": str(mirror / "HANDOFF.md")}},
            ),
            self.home,
        )
        self.assertEqual(handoff_file.read_bytes(), h5)
        h4_hash12 = hashlib.sha256(h4).hexdigest()[:12]
        self.assertFalse((handoff_dir / f"HANDOFF.md.conflict-{h4_hash12}").exists())

        # Sub-case C: Local unsynced mirror edit + external canonical update reports skipped warning cleanly
        (mirror / "HANDOFF.md").write_bytes(b"H6-local-unsynced\n")
        handoff_file.write_bytes(b"H6-external-canonical\n")
        r4 = run_hook(hook, dict(base_payload, hookEventName="PreInvocation", invocationNum=0), self.home)
        upd4 = r4["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("<repo_memory_update>", upd4)
        self.assertIn("local unsynced mirror copy kept", upd4)
        self.assertEqual((mirror / "HANDOFF.md").read_bytes(), b"H6-local-unsynced\n")

    def test_multi_repo_switch_only_paths_and_large_transcript_and_legacy_hooks(self):
        self.install(target="--all")
        repo_a = self.home / "repo-a"
        repo_b = self.home / "repo-b"
        for repo, ho_text in ((repo_a, "Repo A handoff\n"), (repo_b, "Repo B handoff\n")):
            (repo / ".git").mkdir(parents=True)
            lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(repo)],
                                             env=self.env, text=True)
            ho_dir = Path(next(line.split("directory: ", 1)[1] for line in lookup.splitlines()
                               if line.startswith("Rolling HANDOFF")))
            ho_dir.mkdir(parents=True)
            (ho_dir / "HANDOFF.md").write_text(ho_text, encoding="utf-8")
            (ho_dir.parent / "memory").mkdir(parents=True, exist_ok=True)
            (ho_dir.parent / "memory/MEMORY.md").write_text(f"{repo.name} memory\n", encoding="utf-8")

        hook = self.home / ".gemini/config/mode-arbiter/repo_memory_hook.py"
        art = self.home / "switch-session"
        mirror = art / "scratch/repo-memory"
        # Turn 1: repoA -> Turn 2: repoB -> Turn 3: back to repoA (must NOT emit false <repo_memory_update>)
        r_a1 = run_hook(hook, {"hookEventName": "PreInvocation", "conversationId": "sw",
                               "cwd": str(repo_a), "invocationNum": 0, "artifactDirectoryPath": str(art),
                               "lastUserInput": "<USER_REQUEST>A1</USER_REQUEST>"}, self.home)
        self.assertIn("Repo A handoff", r_a1["injectSteps"][0]["systemMessage"]["systemMessage"])
        r_b = run_hook(hook, {"hookEventName": "PreInvocation", "conversationId": "sw",
                              "cwd": str(repo_b), "invocationNum": 0, "artifactDirectoryPath": str(art),
                              "lastUserInput": "<USER_REQUEST>B1</USER_REQUEST>"}, self.home)
        self.assertIn("Repo B handoff", r_b["injectSteps"][0]["systemMessage"]["systemMessage"])
        r_a2 = run_hook(hook, {"hookEventName": "PreInvocation", "conversationId": "sw",
                               "cwd": str(repo_a), "invocationNum": 0, "artifactDirectoryPath": str(art),
                               "lastUserInput": "<USER_REQUEST>A2</USER_REQUEST>"}, self.home)
        self.assertEqual(r_a2, {})
        manifest = json.loads((mirror / ".manifest.json").read_text())
        ho_entry = manifest["files"]["HANDOFF.md"]
        self.assertEqual(ho_entry["seen_sha256"], ho_entry["sha256"])

        # only_paths scoping on PostToolUse: edit both HANDOFF.md & MEMORY.md, push only HANDOFF.md
        lookup_a = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(repo_a)],
                                           env=self.env, text=True)
        store_a = Path(next(line.split("directory: ", 1)[1] for line in lookup_a.splitlines()
                            if line.startswith("Rolling HANDOFF"))).parent
        (mirror / "HANDOFF.md").write_text("Repo A handoff updated\n", encoding="utf-8")
        (mirror / "MEMORY.md").write_text("Repo A memory deferred\n", encoding="utf-8")
        run_hook(hook, {"hookEventName": "PostToolUse", "conversationId": "sw", "cwd": str(repo_a),
                        "artifactDirectoryPath": str(art),
                        "toolCall": {"name": "write_file", "args": {"Path": str(mirror / "HANDOFF.md")}}},
                 self.home)
        self.assertEqual((store_a / "handoff/HANDOFF.md").read_text(), "Repo A handoff updated\n")
        self.assertEqual((store_a / "memory/MEMORY.md").read_text(), "repo-a memory\n")
        run_hook(hook, {"hookEventName": "Stop", "conversationId": "sw", "cwd": str(repo_a),
                        "artifactDirectoryPath": str(art), "lastUserInput": "<USER_REQUEST>A2</USER_REQUEST>"},
                 self.home)
        self.assertEqual((store_a / "memory/MEMORY.md").read_text(), "Repo A memory deferred\n")

        # >4 MB transcript seek + session_meta in first 16 lines + string content + synthetic event_msg
        big_log = self.home / "big-rollout.jsonl"
        filler = json.dumps({"type": "event_msg", "payload": {"type": "token_count", "pad": "x" * 2048}}) + "\n"
        with big_log.open("w", encoding="utf-8") as fh:
            fh.write("\n")
            fh.write(json.dumps({"type": "session_meta", "payload": {"source": "cli"}}) + "\n")
            for _ in range(2150):
                fh.write(filler)
            fh.write(json.dumps({"type": "response_item", "payload": {
                "type": "message", "role": "user", "content": "Tail string prompt"
            }}) + "\n")
            fh.write(json.dumps({"type": "event_msg", "payload": {
                "type": "user_message", "message": "<environment_context>ignore</environment_context>"
            }}) + "\n")
        self.invoke("Stop", repo_a, transcript_path=str(big_log), last_assistant_message="Big log handled.")
        self.assertIn("Last Request: Tail string prompt", (store_a / "handoff/LAST_SESSION.md").read_text())

        big_sub = self.home / "big-sub.jsonl"
        with big_sub.open("w", encoding="utf-8") as fh:
            fh.write("\n\n")
            fh.write(json.dumps({"type": "session_meta", "payload": {"source": {"subagent": "review"}}}) + "\n")
            for _ in range(2150):
                fh.write(filler)
        self.invoke("Stop", repo_a, transcript_path=str(big_sub), last_assistant_message="Subagent ignored.")
        self.assertNotIn("Subagent ignored.", (store_a / "handoff/LAST_SESSION.md").read_text())

        # Legacy /codex-repo-memory/bridge.py hooks in hooks.json replaced even without AGENTS.md match
        legacy_cmd = "/opt/homebrew/bin/python3 -E -s /Users/example/.local/share/codex-repo-memory/bridge.py"
        self.agents.write_text("# Custom user instructions only\n", encoding="utf-8")
        self.hooks.write_text(json.dumps({"hooks": {
            ev: [{"hooks": [{"type": "command", "command": legacy_cmd, "timeout": 15}]}]
            for ev in ("SessionStart", "Stop")
        }}))
        self.install()
        self.assertNotIn("codex-repo-memory", self.hooks.read_text())
        self.assertEqual(self.hooks.read_text().count("bridge.py"), 3)

    def test_prompt_refreshes_changed_memory_and_compaction_session_start(self):
        self.install()
        repo = self.home / "refresh-repo"
        (repo / ".git").mkdir(parents=True)
        session = "refresh-session"

        start = self.invoke("SessionStart", repo, session_id=session)
        self.assertEqual(start["hookSpecificOutput"]["hookEventName"], "SessionStart")
        # The unchanged prompt is deduplicated after SessionStart. Stop's rolling
        # LAST_SESSION rewrite is intentionally not treated as a durable change.
        self.assertEqual(self.invoke("UserPromptSubmit", repo, session_id=session, prompt="continue"), {})
        self.invoke("Stop", repo, session_id=session, last_assistant_message="turn ended")
        self.assertEqual(self.invoke("UserPromptSubmit", repo, session_id=session, prompt="after stop"), {})

        lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(repo)],
                                         env=self.env, text=True)
        durable = Path(next(line.split("directory: ", 1)[1] for line in lookup.splitlines()
                            if line.startswith("Durable MEMORY")))
        critical = durable / "CRITICAL.md"
        durable.mkdir(parents=True, exist_ok=True)
        critical.write_text("# Critical invariants\nNever advertise an action without a public forecast.\n",
                            encoding="utf-8")

        refreshed = self.invoke("UserPromptSubmit", repo, session_id=session, prompt="next turn")
        output = refreshed["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertIn("Never advertise an action", output["additionalContext"])
        self.assertIn("CRITICAL.md", output["additionalContext"])
        self.assertEqual(self.invoke("UserPromptSubmit", repo, session_id=session, prompt="again"), {})

        compacted = self.invoke("SessionStart", repo, session_id=session, source="compact")
        self.assertEqual(compacted["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("Never advertise an action", compacted["hookSpecificOutput"]["additionalContext"])

        self.assertFalse((self.codex / "mode-arbiter/.context-state").exists())
        self.assertTrue((self.home / ".local/share/mode-arbiter/codex-context-state").is_dir())

    def test_shared_memory_round_trip(self):
        self.install(target="--all")
        repo = self.home / "demo"
        subdir = repo / "src"
        subdir.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(subdir)],
                                         env=self.env, text=True)
        store = Path(next(line.split("directory: ", 1)[1] for line in lookup.splitlines()
                          if line.startswith("Rolling HANDOFF"))).parent
        self.assertEqual(store.parent, self.home / ".local/share/mode-arbiter/repo-memory")
        last = store / "handoff/LAST_SESSION.md"
        start = self.invoke("SessionStart", subdir)["hookSpecificOutput"]
        self.assertEqual(start["hookEventName"], "SessionStart")
        self.assertEqual(lookup.strip(), start["additionalContext"])
        self.assertIn(str(last.parent), lookup)
        self.assertIn(str(store / "memory"), lookup)
        self.assertEqual(self.invoke("SessionStart", repo, agent_type="worker"), {})

        transcript = self.home / "log.jsonl"
        transcript.write_text(json.dumps({"type": "event_msg", "payload": {
            "type": "user_message", "message": "fix checkout API_TOKEN=private-value"
        }}) + "\n")
        self.invoke("Stop", subdir, transcript_path=str(transcript),
                    last_assistant_message='Checkout fixed. password="a hidden value"')
        snapshot = last.read_text()
        self.assertIn("fix checkout", snapshot)
        self.assertIn("Checkout fixed.", snapshot)
        self.assertNotIn("private-value", snapshot)
        self.assertNotIn("hidden", snapshot)
        self.invoke("Stop", repo, agent_id="worker", last_assistant_message="ignore me")
        self.assertEqual(last.read_text(), snapshot)

        hook = self.home / ".gemini/config/mode-arbiter/repo_memory_hook.py"
        art = self.home / "session"
        payload = {"cwd": str(repo), "conversationId": "test", "artifactDirectoryPath": str(art),
                   "lastUserInput": "<USER_REQUEST>AGY request</USER_REQUEST>"}
        critical = store / "memory/CRITICAL.md"
        critical.parent.mkdir(parents=True, exist_ok=True)
        critical.write_text("# Critical invariants\nNever hide the current decision constraint.\n", encoding="utf-8")
        msg = run_hook(hook, payload, self.home)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Checkout fixed.", msg)
        self.assertIn("Never hide the current decision constraint.", msg)
        mirror = art / "scratch/repo-memory"
        (mirror / "MEMORY.md").write_text("Use the test fixture.")
        (mirror / "HANDOFF.md").write_text("Next: test receipts.")
        run_hook(hook, dict(payload, hookEventName="PostToolUse"), self.home)
        self.assertEqual((store / "memory/MEMORY.md").read_text(), "Use the test fixture.")
        last.with_name("HANDOFF.md").write_text("Concurrent edit.")
        (mirror / "HANDOFF.md").write_text("Next: test receipts. Verify tax.")
        run_hook(hook, dict(payload, hookEventName="Stop"), self.home)
        self.assertEqual(next(last.parent.glob("HANDOFF.md.conflict-*")).read_text(), "Concurrent edit.")
        self.install("--uninstall", target="--agy")
        context = self.invoke("SessionStart", subdir)["hookSpecificOutput"]["additionalContext"]
        for detail in ("Use the test fixture.", "Next: test receipts.", "AGY request"):
            self.assertIn(detail, context)
        self.install("--uninstall")
        self.assertTrue(last.exists())
        self.assertFalse((self.codex / "mode-arbiter").exists())
        self.assertEqual(subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"]), b"")

    def test_uninstall_cleans_pycache_and_malformed_content_guard(self):
        self.install()
        repo = self.home / "malformed-repo"
        (repo / ".git").mkdir(parents=True)
        self.invoke("SessionStart", repo)
        self.assertTrue((self.codex / "mode-arbiter/__pycache__").is_dir())

        transcript = self.home / "malformed.jsonl"
        rows = [
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": 123}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": True}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": {"text": "bad"}}},
        ]
        transcript.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        self.invoke("Stop", repo, transcript_path=str(transcript), last_assistant_message="Handled safely.")

        lookup = subprocess.check_output([*shlex.split(self.command("SessionStart")), str(repo)],
                                         env=self.env, text=True)
        store = Path(next(line.split("directory: ", 1)[1] for line in lookup.splitlines()
                          if line.startswith("Rolling HANDOFF"))).parent
        last_text = (store / "handoff/LAST_SESSION.md").read_text()
        self.assertIn("Handled safely.", last_text)
        self.assertIn("- Last Request: \n", last_text)

        self.install("--uninstall")
        self.assertFalse((self.codex / "mode-arbiter").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
