#!/usr/bin/env python3
"""Exercise actual installed Codex settings, commands and AGY interoperability."""
from __future__ import annotations

import json
import os
import re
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
        subprocess.run([sys.executable, str(INSTALLER), "--home", str(self.home), target, *args],
                       text=True, env=self.env, stdout=subprocess.PIPE, check=True)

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
        self.assertEqual(len(self.prompt.read_text().splitlines()), 4)
        expected = tomllib.loads(settings)
        expected["model_instructions_file"] = str(self.prompt)
        self.assertEqual(tomllib.loads(self.config.read_text()), expected)
        self.assertIn("# My rules", self.agents.read_text())
        self.assertEqual(self.agents.read_text().count("# Delegation by attention"), 1)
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
        self.assertEqual(self.hooks.read_text().count("bridge.py"), 2)

    def test_does_not_silently_enable_memory_when_opt_out_requested(self):
        proc = subprocess.run([sys.executable, str(INSTALLER), "--home", str(self.home),
                               "--codex", "--no-memory"], env=self.env, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(self.hooks.exists())
        self.assertFalse(self.config.exists())

    def test_legacy_store_and_isolated_new_repos(self):
        self.install()
        old = self.home / "previous"
        old.mkdir()
        store = self.home / ".gemini/repo-memory" / re.sub("[^A-Za-z0-9]", "-", str(old))
        (store / "memory").mkdir(parents=True)
        (store / "memory/MEMORY.md").write_text("Existing standalone notes")
        context = self.invoke("SessionStart", old)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Existing standalone notes", context)
        one, two = self.home / "foo.bar", self.home / "foo-bar"
        one.mkdir()
        two.mkdir()
        self.invoke("Stop", one, last_assistant_message="only in first")
        self.assertIn("only in first", str(self.invoke("SessionStart", one)))
        self.assertNotIn("only in first", str(self.invoke("SessionStart", two)))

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
        self.assertEqual(store.parent, self.home / ".gemini/repo-memory")
        last = store / "agy-handoff/LAST_SESSION.md"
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
        msg = run_hook(hook, payload, self.home)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Checkout fixed.", msg)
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
        self.assertEqual(subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"]), b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
