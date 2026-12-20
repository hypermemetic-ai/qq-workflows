#!/usr/bin/env python3
"""Installer behavior tests use private fixtures and never touch live homes."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    "installer", Path(__file__).resolve().parent.parent / "scripts/install-t3-openspec.py")
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="t3-openspec-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude/.credentials.json").write_text('{"fixture":"credential-never-read"}\n')
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        environment.start()
        self.addCleanup(environment.stop)
        self.checkout = self.root / "checkout with spaces"
        self.t3 = self.root / "t3"
        self.profile = self.t3 / "claude-architect"
        self.binary = self.root / "claude"
        self.binary.write_text("#!/bin/sh\nexit 0\n")
        self.binary.chmod(0o700)
        custom = self.checkout / "skills" / installer.CUSTOM_SKILL
        custom.mkdir(parents=True)
        (custom / "SKILL.md").write_text("# Architect\n")
        (self.checkout / "docs").mkdir()
        (self.checkout / "docs/t3-architect-instructions.md").write_text("")

    def argv(self):
        return ["--source-checkout", str(self.checkout), "--t3-home", str(self.t3),
                "--claude-binary", str(self.binary)]

    def invoke(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as errors:
            code = installer.main(self.argv() + list(extra))
        return code, output.getvalue(), errors.getvalue()

    def snapshot(self, root):
        if not root.exists():
            return {}
        return {str(path.relative_to(root)): ("link", os.readlink(path)) if path.is_symlink()
                else ("file", path.read_bytes()) if path.is_file() else ("directory", None)
                for path in root.rglob("*")}

    def settings_path(self):
        return self.t3 / "userdata/settings.json"

    def settings(self):
        return json.loads(self.settings_path().read_text())

    def write_settings(self, value):
        self.settings_path().parent.mkdir(parents=True, exist_ok=True)
        self.settings_path().write_text(json.dumps(value))

    def owned_args(self):
        return f"--add-dir {self.profile} --append-system-prompt-file {self.profile / 'instructions.md'}"

    def install_legacy_codex(self):
        """Reproduce the state left by the retired Codex profile installer."""
        codex = self.t3 / "codex"
        (codex / "skills").mkdir(parents=True)
        (codex / "AGENTS.md").write_text("# kept Codex history\n")
        (codex / ".t3-openspec-architect.json").write_text(json.dumps(
            {"owner": installer.OWNER, "version": 1, "codexHome": str(codex)}))
        owned = {"homePath": str(codex), "setupMode": "existing", "binaryPath": "/bin/codex"}
        self.write_settings({
            "defaultThreadEnvMode": "worktree",
            "providers": {"codex": dict(owned)},
            "providerInstances": {"codex": {"driver": "codex", "displayName": "OpenSpec Architect",
                                            "enabled": True, "config": dict(owned)}}})
        return codex

    def test_fresh_install_links_helpers_without_creating_provider_settings(self):
        home_before = self.snapshot(self.home)
        checkout_before = self.snapshot(self.checkout)
        code, output, error = self.invoke()
        self.assertEqual((code, error), (0, ""))
        self.assertNotIn("credential-never-read", output)
        self.assertEqual(self.snapshot(self.home), home_before)
        self.assertEqual(self.snapshot(self.checkout), checkout_before)
        self.assertEqual([p.name for p in (self.profile / ".claude/skills").iterdir()], [installer.CUSTOM_SKILL])
        self.assertEqual((self.profile / ".claude/skills" / installer.CUSTOM_SKILL).resolve(),
                         (self.checkout / "skills" / installer.CUSTOM_SKILL).resolve())
        self.assertEqual(os.readlink(self.profile / "instructions.md"),
                         str(self.checkout / "docs/t3-architect-instructions.md"))
        self.assertEqual((self.profile / "instructions.md").read_bytes(), b"")
        self.assertFalse((self.t3 / "codex").exists())
        self.assertFalse(self.settings_path().exists())

    def test_profile_sources_cannot_reinstall_instructions(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "docs/t3-architect-instructions.md").read_bytes(), b"")
        skill = (root / "skills" / installer.CUSTOM_SKILL / "SKILL.md").read_text()
        self.assertIn("disable-model-invocation: true", skill)

    def test_leaves_existing_extra_skill_links_alone_even_when_their_targets_retire(self):
        extra = self.profile / ".claude/skills/openspec-explore"
        extra.parent.mkdir(parents=True)
        target = self.root / "retired"
        extra.symlink_to(target)
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--check")[0], 0)
        self.assertEqual(extra.readlink(), target)

    def test_keeps_the_existing_claude_display_name(self):
        for name in ("Example (East)", "Custom (West)", "OpenSpec Architect"):
            with self.subTest(name=name):
                self.write_settings({"providerInstances": {"claudeAgent": {"displayName": name}}})
                self.assertEqual(self.invoke()[0], 0)
                self.assertEqual(self.settings()["providerInstances"]["claudeAgent"]["displayName"], name)
                self.assertEqual(self.invoke("--check")[0], 0)

    def test_verifier_rejects_stale_flags_and_requires_no_specific_skill_or_model(self):
        verifier = Path(__file__).resolve().parents[1] / "scripts/verify-t3-openspec.mjs"
        self.write_settings({"providerInstances": {"claudeAgent": {"config": {
            "binaryPath": str(self.binary), "launchArgs": self.owned_args()}}}})
        cmd = ["node", verifier, "--t3-home", self.t3, self.checkout]
        reply = {"type": "control_response", "response": {"request_id": "verify-init",
                 "subtype": "success", "response": {"account": {}, "commands": []}}}
        self.binary.write_text("#!/bin/sh\ncase \"$*\" in *--model*|*--add-dir*|*--append*) exit 1;; esac\n"
                               "read -r request\necho '" + json.dumps(reply) + "'\n")
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("launch arguments", result.stderr)
        self.assertEqual(self.invoke()[0], 0)
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_preserves_existing_codex_profile_and_history(self):
        codex = self.install_legacy_codex()
        settings = self.settings_path().read_bytes()
        before = self.snapshot(codex)
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.settings_path().read_bytes(), settings)
        self.assertEqual(self.snapshot(codex), before)

    def test_codex_stays_enabled_or_disabled_as_found(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                codex = {"driver": "codex", "displayName": "Codex (Pro)", "enabled": enabled,
                         "config": {"binaryPath": "/opt/bin/codex"}}
                self.write_settings({"providerInstances": {"codex": dict(codex, config=dict(codex["config"]))}})
                self.assertEqual(self.invoke()[0], 0)
                self.assertEqual(self.settings()["providerInstances"]["codex"], codex)

    def test_preserves_unrelated_settings_and_codex_configuration_outside_the_legacy_home(self):
        existing = {"theme": "dark", "projects": [{"path": "/keep/project"}],
                    "providers": {"codex": {"homePath": "/user/codex"}, "cursor": {"x": 1}},
                    "providerInstances": {"codex": {"driver": "codex", "config": {"homePath": "/user/codex"}},
                                          "other": {"driver": "cursor", "enabled": True, "config": {"custom": 2}}}}
        existing["providerInstances"]["claudeAgent"] = {"config": {"launchArgs": self.owned_args()}}
        self.write_settings(existing)
        self.assertEqual(self.invoke()[0], 0)
        after = self.settings()
        self.assertEqual(after["projects"], existing["projects"])
        self.assertEqual(after["theme"], "dark")
        self.assertEqual(after["providers"], existing["providers"])
        self.assertEqual(after["providerInstances"]["other"], existing["providerInstances"]["other"])
        self.assertEqual(after["providerInstances"]["codex"], existing["providerInstances"]["codex"])
        manifests = list((self.t3 / "backups").glob("*/manifest.json"))
        self.assertEqual(len(manifests), 1)
        mapping = json.loads(manifests[0].read_text())
        backup_name = next(name for name, original in mapping.items() if original == str(self.settings_path()))
        self.assertEqual(json.loads((manifests[0].parent / backup_name).read_text()), existing)
        self.assertEqual(stat.S_IMODE(manifests[0].parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((manifests[0].parent / backup_name).stat().st_mode), 0o600)

    def test_migration_removes_owned_args_only_including_project_overrides(self):
        other = "--add-dir /elsewhere --append-system-prompt-file=/custom --name 'two words'"
        config = {"launchArgs": other + " " + self.owned_args(), "homePath": "/custom/claude"}
        existing = {
            "defaultModelSelection": {"model": "selected"},
            "textGenerationModelSelection": {"model": "selected-text"},
            "defaultRuntimeMode": "approval-required",
            "storageCleanup": {"worktreeOnMerge": False},
            "providers": {"claudeAgent": {"launchArgs": self.owned_args()}},
            "providerInstances": {"east": {"driver": "claudeAgent", "enabled": False, "config": config},
                                  "codex": {"config": {"launchArgs": self.owned_args()}}},
            "projectSettingsOverrides": {"art": {"providerInstances": {
                "east": {"config": {"launchArgs": self.owned_args()}},
                "claudeAgent": {"config": {"launchArgs": "--chrome " + self.owned_args()}}}}}}
        self.write_settings(existing)
        self.assertEqual(self.invoke("--check")[0], 1)
        self.assertEqual(self.settings(), existing)
        self.assertEqual(self.invoke()[0], 0)
        config["launchArgs"] = other
        existing["providers"]["claudeAgent"] = {}
        overrides = existing["projectSettingsOverrides"]["art"]["providerInstances"]
        overrides["east"]["config"] = {}
        overrides["claudeAgent"]["config"] = {"launchArgs": "--chrome"}
        self.assertEqual(self.settings(), existing)
        self.assertEqual(self.invoke("--check")[0], 0)
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.settings(), existing)

    def test_malformed_launch_args_leave_settings_and_links_untouched(self):
        self.write_settings({"providerInstances": {"claudeAgent": {"config": {
            "launchArgs": '--note "unclosed ' + self.owned_args()}}}})
        before = self.snapshot(self.root)
        self.assertEqual(self.invoke()[0], 2)
        self.assertEqual(self.snapshot(self.root), before)

    def test_settings_only_migrates_copied_install_without_replacing_files(self):
        self.profile.mkdir(parents=True)
        (self.profile / "instructions.md").write_text("old copy")
        (self.profile / ".claude/skills" / installer.CUSTOM_SKILL).mkdir(parents=True)
        before = self.snapshot(self.profile)
        self.write_settings({"providerInstances":{"claudeAgent":{"config":{"launchArgs":self.owned_args()}}}})
        self.assertEqual(self.invoke("--settings-only", "--check")[0], 1)
        self.assertEqual(self.invoke("--settings-only")[0], 0)
        self.assertEqual(self.settings()["providerInstances"]["claudeAgent"]["config"], {})
        self.assertEqual(self.invoke("--settings-only", "--check")[0], 0)
        self.assertEqual(self.snapshot(self.profile), before)

    def test_idempotent_install_and_read_only_check(self):
        before = self.snapshot(self.root)
        self.assertEqual(self.invoke("--check")[0], 1)
        self.assertEqual(self.snapshot(self.root), before)
        self.assertEqual(self.invoke()[0], 0)
        installed = self.snapshot(self.root)
        times = {str(path): path.lstat().st_mtime_ns for path in self.t3.rglob("*")}
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--check")[0], 0)
        self.assertEqual(self.snapshot(self.root), installed)
        self.assertEqual({str(path): path.lstat().st_mtime_ns for path in self.t3.rglob("*")}, times)

    def test_linked_instructions_follow_source_edits_without_reinstalling(self):
        self.assertEqual(self.invoke()[0], 0)
        (self.checkout / "docs/t3-architect-instructions.md").write_text("# T3\nRevised routing.\n")
        self.assertEqual(self.invoke("--check")[0], 0)
        self.assertIn("Revised routing.", (self.profile / "instructions.md").read_text())

    def test_replaces_owned_copied_instructions_with_link_and_backs_up_copy(self):
        self.assertEqual(self.invoke()[0], 0)
        instructions = self.profile / "instructions.md"
        instructions.unlink()
        instructions.write_text("# copied by an earlier install\n")
        self.assertEqual(self.invoke("--check")[0], 1)
        self.assertEqual(self.invoke()[0], 0)
        self.assertTrue(instructions.is_symlink())
        manifest = next((self.t3 / "backups").glob("*/manifest.json"))
        mapping = json.loads(manifest.read_text())
        filename = next(key for key, value in mapping.items() if value == str(instructions))
        self.assertEqual((manifest.parent / filename).read_text(), "# copied by an earlier install\n")
        self.assertEqual(self.invoke("--check")[0], 0)

    def test_refuses_conflicting_instructions_link_without_mutation(self):
        self.assertEqual(self.invoke()[0], 0)
        instructions = self.profile / "instructions.md"
        instructions.unlink()
        instructions.symlink_to(self.root / "elsewhere.md")
        before = self.snapshot(self.root)
        code, _, errors = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("refusing conflicting link", errors)
        self.assertEqual(self.snapshot(self.root), before)

    def test_refuses_conflicting_links_and_skill_directories_without_mutation(self):
        for kind in ("symlink", "directory", "file"):
            with self.subTest(kind=kind):
                destination = self.profile / ".claude/skills" / installer.CUSTOM_SKILL
                destination.parent.mkdir(parents=True, exist_ok=True)
                if kind == "symlink":
                    destination.symlink_to(self.root / "missing")
                elif kind == "directory":
                    destination.mkdir()
                else:
                    destination.write_text("unknown")
                before = self.snapshot(self.root)
                self.assertEqual(self.invoke()[0], 2)
                self.assertEqual(self.snapshot(self.root), before)
                if destination.is_dir() and not destination.is_symlink():
                    destination.rmdir()
                else:
                    destination.unlink()

    def test_refuses_settings_symlink_and_bad_json_without_mutation(self):
        userdata = self.t3 / "userdata"
        userdata.mkdir(parents=True)
        settings = userdata / "settings.json"
        settings.symlink_to(self.root / "outside")
        before = self.snapshot(self.root)
        self.assertEqual(self.invoke()[0], 2)
        self.assertEqual(self.snapshot(self.root), before)
        settings.unlink()
        settings.write_text('["not an object"]')
        before = self.snapshot(self.root)
        self.assertEqual(self.invoke()[0], 2)
        self.assertEqual(self.snapshot(self.root), before)

    def test_refuses_unsafe_profile_locations(self):
        before = self.snapshot(self.root)
        self.assertEqual(self.invoke("--t3-home", str(self.checkout / "state"))[0], 2)
        self.assertEqual(self.invoke("--profile", str(self.checkout / "profile"))[0], 2)
        self.assertEqual(self.invoke("--profile", str(self.home / ".claude/architect"))[0], 2)
        self.assertEqual(self.snapshot(self.root), before)

    def test_refuses_unowned_profile_files_and_markers_without_mutation(self):
        self.profile.mkdir(parents=True)
        (self.profile / "instructions.md").write_text("unknown user-owned file\n")
        before = self.snapshot(self.root)
        code, _, errors = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("refusing unowned profile file", errors)
        self.assertEqual(self.snapshot(self.root), before)
        (self.profile / ".t3-openspec-architect.json").write_text('{"owner": "someone-else"}')
        before = self.snapshot(self.root)
        code, _, errors = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("refusing unknown ownership marker", errors)
        self.assertEqual(self.snapshot(self.root), before)

    def test_missing_claude_binary_fails_without_writing(self):
        self.binary.unlink()
        before = self.snapshot(self.root)
        code, _, errors = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("Claude Code executable missing", errors)
        self.assertEqual(self.snapshot(self.root), before)


class LaunchArgsTests(unittest.TestCase):
    owned = {"add-dir": "/p", "append-system-prompt-file": "/p/instructions.md"}
    def test_removes_duplicate_and_inline_owned_arguments_only(self):
        for existing in ("", "--add-dir /p", "--add-dir=/p --add-dir /p",
                         "--append-system-prompt-file '/p/instructions.md' --add-dir /p",
                         '--append-system-prompt-file="/p/instructions.md"'):
            with self.subTest(existing=existing):
                self.assertEqual(installer.launch_args(existing, self.owned), "")

    def test_preserves_unrelated_quoted_arguments_and_windows_paths(self):
        args = r'--name "two words" --add-dir D:\elsewhere --note "--add-dir /p"'
        self.assertEqual(installer.launch_args(args + " --add-dir /p", self.owned), args)
        owned = {"add-dir": r"C:\User Files\profile"}
        self.assertEqual(installer.launch_args(args + r' --add-dir "C:\User Files\profile"', owned), args)


if __name__ == "__main__":
    unittest.main()
