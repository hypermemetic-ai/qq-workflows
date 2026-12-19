#!/usr/bin/env python3
"""Installer/role integration tests. Each subprocess sees only a disposable home."""
import copy
from contextlib import closing
from datetime import UTC, datetime, timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/install-t3-astra.py"
spec = importlib.util.spec_from_file_location("astra_install", SCRIPT)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
ENV = installer.INFER1
WF = installer.WORKFLOWS
GAME = installer.THREE_SEN
USAGE = "mcp:818c1ace-aff5-47df-9117-f7f3c3720aef"
OLD_SELECTION = {"instanceId": "claudeAgent", "model": "old"}
BASE_ARGS = r"""-c 'developer_instructions="Keep owner text"' --enable=shell -c 'root="C:\\two words"'"""


def read(path):
    return json.loads(path.read_bytes())


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf8")


class InstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "test user's home"
        self.t3 = self.home / ".t3"
        self.data = self.t3 / "userdata"
        self.private = self.t3 / "astra-planner"
        self.data.mkdir(parents=True)
        self.checkout = Path(tmp.name) / "source"
        self.profile = self.checkout / "profiles/t3-astra"
        shutil.copytree(ROOT / "profiles/t3-astra", self.profile,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (self.profile / "other").mkdir(exist_ok=True)
        (self.profile / "other/file").write_bytes(b"fixture peer-owned profile member")
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home),
                    "T3CODE_HOME": str(self.t3), "CODEX_HOME": str(self.home / ".codex"),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        (self.home / ".codex").mkdir()
        self.env.pop(installer.OVERRIDE, None)
        for category in ("cache", "state", "config", "data"):
            self.env[f"XDG_{category.upper()}_HOME"] = str(self.home / category)
        self.git("init", "-q")
        self.commit()
        self.settings = self.data / "settings.json"
        self.manifest = self.private / "install.json"
        self.registry = self.private / "migrations.json"
        self.lock = self.home / ".local/state/codex-route/lock"
        (self.data / "environment-id").write_text(ENV)
        self.initial = {
            "defaultModelSelection": OLD_SELECTION,
            "providerInstances": {
                "codex": {"driver": "codex", "displayName": "Personal",
                          "config": {"launchArgs": BASE_ARGS, "binaryPath": "fixture"}},
                "codexComp": {"driver": "codex", "enabled": False},
                "claudeAgent": {"driver": "claudeAgent", "config": {"launchArgs": "--keep"}}},
            "projectSettingsOverrides": {
                WF: {"defaultModelSelection": None, "futureKey": True},
                "other": {"defaultModelSelection": OLD_SELECTION}},
            "textGenerationModelSelection": OLD_SELECTION}
        write(self.settings, self.initial)
        self.dbpath = self.data / "statev2.sqlite"
        with closing(sqlite3.connect(self.dbpath)) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE projection_projects(project_id TEXT PRIMARY KEY, deleted_at TEXT);
                CREATE TABLE orchestration_events(sequence INTEGER PRIMARY KEY AUTOINCREMENT, aggregate_kind TEXT,
                    application_event_version INTEGER, event_type TEXT, stream_id TEXT);
                CREATE TABLE orchestration_v2_projection_threads(thread_id TEXT PRIMARY KEY, project_id TEXT,
                    created_at TEXT, payload_json TEXT, deleted_at TEXT);
            """)
            db.executemany("INSERT INTO projection_projects VALUES (?,NULL)", [(WF,), (GAME,), ("other",)])
            db.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@localhost",
                                        "-C", self.checkout, *args], env=self.env, text=True).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture profile")

    def command(self, *args):
        return [sys.executable, "-I", "-B", str(SCRIPT), "--source-checkout", str(self.checkout), *args]

    def invoke(self, *args, code=0, env=None):
        result = subprocess.run(self.command(*args), env=self.env if env is None else env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, msg=result.stdout + result.stderr)
        return result.stdout + result.stderr

    def loaded(self):
        sha = read(self.manifest)["files"]["gate.md"]
        return [arg for name in read(self.manifest)["instances"] for arg in ("--loaded", name + "=" + sha)]

    def release(self):
        self.invoke()
        self.invoke("--activate", WF, *self.loaded())

    def snapshot(self):
        def file_info(p):
            if p.is_symlink():
                return ("link", os.readlink(p), p.lstat().st_mtime_ns)
            if p.is_file():
                return ("file", hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            return ("dir",)
        return {str(p.relative_to(self.home)): file_info(p) for p in self.home.rglob("*")}

    def add_thread(self, thread, *, born=None, project=WF, instance="codex", model="gpt-6.3-astra",
                   effort="high", lineage=None, delegated=None, db=None, event=True):
        if db is None:
            with closing(sqlite3.connect(self.dbpath)) as db:
                self.add_thread(thread, born=born, project=project, instance=instance, model=model, effort=effort,
                                lineage=lineage, delegated=delegated, db=db, event=event)
                db.commit()
            return
        born = born or datetime.now(UTC).isoformat()
        meta = {"id": thread, "projectId": project, "createdAt": born, "providerInstanceId": instance,
                "modelSelection": {"instanceId": instance, "model": model,
                                   "options": [{"id": "reasoningEffort", "value": effort}]},
                "lineage": {"parentThreadId": None, "relationshipToParent": None, "rootThreadId": thread}
                if lineage is None else lineage}
        if delegated is not None:
            meta["delegatedFrom"] = delegated
        db.execute("INSERT OR REPLACE INTO orchestration_v2_projection_threads VALUES (?,?,?,?,NULL)",
                   (thread, project, born, json.dumps(meta)))
        if event:
            db.execute("INSERT INTO orchestration_events(aggregate_kind, application_event_version, event_type, stream_id) "
                       "VALUES ('thread',2,'thread.created',?)", (thread,))

    def role(self, thread):
        process = subprocess.run([sys.executable, "-I", "-B", self.private / "profile/role.py"],
                                 env={**self.env, "T3CODE_THREAD_ID": thread}, capture_output=True, text=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr)
        return process.stdout

    def test_two_stage_install_scoped_defaults_idempotence_and_rollback(self):
        before = self.snapshot()
        self.invoke("--check", code=1)
        self.assertEqual(self.snapshot(), before)
        self.invoke("--activate", WF, code=2)
        self.assertFalse(self.manifest.exists())
        self.invoke()
        manifest = read(self.manifest)
        self.assertEqual(manifest["revision"], self.git("rev-parse", "HEAD"))
        self.assertEqual(manifest["projects"], {})
        self.assertEqual(manifest["scope"], sorted((WF, GAME)))
        actual = read(self.settings)
        self.assertEqual(actual["projectSettingsOverrides"], self.initial["projectSettingsOverrides"])
        for name in manifest["files"]:
            path = self.private / "profile" / name
            self.assertEqual(path.read_bytes(), (self.profile / name).read_bytes())
            if os.name != "nt":
                self.assertEqual(path.readlink(), self.private / "revisions" / manifest["revision"] / name)
        for name in manifest["instances"]:
            raw = actual["providerInstances"][name]["config"]["launchArgs"]
            self.assertEqual(list(installer.dev_values(raw))[-1].count("must never use spawn_agent"), 1)
        raw = actual["providerInstances"]["codex"]["config"]["launchArgs"]
        self.assertTrue(raw.startswith(BASE_ARGS + " "))
        self.assertTrue(list(installer.dev_values(raw))[-1].startswith("Keep owner text\n\n"))
        self.invoke("--activate", WF, "--loaded", "codex=wrong", code=2)
        self.invoke("--activate", GAME, *self.loaded(), code=2)
        self.invoke("--activate", "other", *self.loaded(), code=2)
        self.invoke("--activate", WF, "--activate", WF, *self.loaded())
        self.invoke("--activate", GAME, *self.loaded())
        installed = self.snapshot()
        for args in ((), ("--check",), ("--activate", WF, *self.loaded())):
            self.invoke(*args)
            self.assertEqual(self.snapshot(), installed)
        actual = read(self.settings)
        for pid in (WF, GAME):
            self.assertEqual(actual["projectSettingsOverrides"][pid]["defaultModelSelection"], installer.DEFAULT)
        self.assertEqual(actual["defaultModelSelection"], OLD_SELECTION)
        self.assertEqual(actual["projectSettingsOverrides"]["other"], self.initial["projectSettingsOverrides"]["other"])
        self.assertEqual(actual["providerInstances"]["claudeAgent"], self.initial["providerInstances"]["claudeAgent"])
        (self.private / "profile/owner-note").write_text("keep")
        self.invoke("--rollback")
        self.assertEqual(read(self.settings), self.initial)
        self.assertEqual(list((self.private / "profile").iterdir()), [self.private / "profile/owner-note"])
        self.assertFalse(self.manifest.exists())
        self.assertTrue(self.registry.is_file())
        self.invoke("--rollback")
        self.invoke("--check", code=1)

    def test_preserve_later_changes_and_detect_replaced_ownership(self):
        self.release()
        value = read(self.settings)
        codex = value["providerInstances"]["codex"]
        codex["config"]["launchArgs"] += " --enable=new"
        codex["config"]["shadowHomePath"] = "new-route"
        codex["displayName"] = "company"
        value["projectSettingsOverrides"][WF]["defaultModelSelection"] = OLD_SELECTION
        value["providerInstances"]["codexComp"]["ownerNote"] = "mine"
        write(self.settings, value)
        before = self.snapshot()
        self.invoke("--check", code=1)
        self.invoke(code=2)
        self.assertEqual(self.snapshot(), before)
        self.invoke("--rollback")
        final = read(self.settings)
        self.assertEqual(final["providerInstances"]["codex"]["config"],
                         {"launchArgs": BASE_ARGS + " --enable=new", "shadowHomePath": "new-route", "binaryPath": "fixture"})
        self.assertEqual(final["providerInstances"]["codexComp"]["ownerNote"], "mine")
        self.assertEqual(final["projectSettingsOverrides"][WF]["defaultModelSelection"], OLD_SELECTION)

    def test_gate_drift_and_effective_overrides(self):
        self.invoke()
        raw = read(self.settings)["providerInstances"]["codex"]["config"]["launchArgs"]
        settings = read(self.settings)
        settings["providerInstances"]["codex"]["environment"] = [
            {"name": installer.OVERRIDE, "value": raw, "sensitive": False}]
        write(self.settings, settings)
        self.invoke("--check")
        for shadow in ["--enable user", "-c developer_instructions=elsewhere"]:
            if os.name != "nt":
                self.invoke("--check", code=1, env={**self.env, installer.OVERRIDE: shadow})
            settings["providerInstances"]["codex"]["environment"][0]["value"] = shadow
            write(self.settings, settings)
            before = self.snapshot()
            self.assertIn(installer.OVERRIDE, self.invoke(code=2))
            self.assertEqual(self.snapshot(), before)
        settings["providerInstances"]["codex"].pop("environment")
        settings["providerInstances"]["codex"]["config"]["launchArgs"] = "--enable replaced"
        write(self.settings, settings)
        self.assertIn("owned launch argument changed", self.invoke(code=2))
        self.invoke("--rollback")
        self.assertEqual(read(self.settings)["providerInstances"]["codex"]["config"]["launchArgs"], "--enable replaced")

    def test_conflicts_before_exposing_any_settings(self):
        self.private.mkdir()
        (self.private / "profile").mkdir()
        conflict = self.private / "profile/gate.md"
        conflict.write_text("owned elsewhere")
        original = self.settings.read_bytes()
        self.assertIn("conflicting profile path", self.invoke(code=2))
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(conflict.read_text(), "owned elsewhere")
        self.assertFalse(self.manifest.exists())
        conflict.unlink()
        invalid = copy.deepcopy(self.initial)
        invalid["providerInstances"]["codex"]["config"]["launchArgs"] = "--config"
        write(self.settings, invalid)
        self.invoke(code=2)
        self.assertFalse((self.private / "profile/role.py").exists())

    def test_rollback_keeps_preexisting_empty_directories_and_settings_containers(self):
        del self.initial["projectSettingsOverrides"]
        write(self.settings, self.initial)
        existing = self.private / "profile/other"
        existing.mkdir(parents=True)
        self.invoke()
        # The operator previously had no override map and added one after staging.
        settings = read(self.settings)
        settings["projectSettingsOverrides"] = {}
        write(self.settings, settings)
        self.invoke("--activate", WF, *self.loaded())
        self.invoke("--rollback")
        self.assertEqual(list(existing.iterdir()), [])
        self.assertEqual(read(self.settings), {**self.initial, "projectSettingsOverrides": {}})

    def test_unconfigured_builtin_and_later_profile_conflicts(self):
        del self.initial["providerInstances"]["codex"]
        write(self.settings, self.initial)
        self.invoke()
        self.invoke("--check")
        raw = read(self.settings)["providerInstances"]["codex"]["config"]["launchArgs"]
        settings = read(self.settings)
        settings["providerInstances"]["codex"]["config"]["launchArgs"] = raw + " -c developer_instructions=new"
        write(self.settings, settings)
        self.assertIn("shadow", self.invoke(code=2))
        self.invoke("--rollback")
        final = read(self.settings)
        self.assertEqual(final["providerInstances"]["codex"]["config"]["launchArgs"].strip(),
                         "-c developer_instructions=new")
        write(self.settings, self.initial)
        self.invoke()
        self.invoke("--rollback")
        self.assertEqual(read(self.settings), self.initial)

    def test_copy_digest_detects_and_preserves_a_changed_windows_profile_file(self):
        self.invoke()
        manifest = read(self.manifest)
        dest = self.home / "copy-test"
        shutil.copytree(self.private / "revisions", dest / "revisions")
        with patch.object(installer, "LINK_PROFILE", False):
            installer.deploy_files(dest, None, manifest)
            self.assertFalse((dest / "profile/role.py").is_symlink())
            installer.profile_changes(dest, manifest, manifest)
            (dest / "profile/other/file").write_text("operator's edit")
            with self.assertRaisesRegex(ValueError, "conflicting profile path"):
                installer.profile_changes(dest, manifest, manifest)
            installer.deploy_files(dest, manifest, None)
            self.assertEqual((dest / "profile/other/file").read_text(), "operator's edit")
            self.assertFalse((dest / "profile/role.py").exists())

    def test_token_quoting_and_config_spellings(self):
        vector = r"""a\ b '' "two\$words" c:\work\one -c 'developer_instructions="keep"'"""
        self.assertEqual([word for word, _, _ in installer.tokens(vector)],
                         ["a b", "", "two$words", r"c:\work\one", "-c", 'developer_instructions="keep"'])
        for flag in ("-c ", "-c=", "-c", "--config ", "--config="):
            self.assertEqual(list(installer.dev_values(flag + """'developer_instructions="keep two words"'""")),
                             ["keep two words"])
        for value in ("", "a'b", 'c:\\folder $ ` "ä"', "line\none", "🚚"):
            import shlex
            self.assertEqual([w for w, _, _ in installer.tokens(shlex.quote(value))], [value])

    @unittest.skipUnless(os.environ.get("T3_CODE_SOURCE") and os.environ.get("ASTRA_TEST_CODEX"),
                         "set T3_CODE_SOURCE and ASTRA_TEST_CODEX to also run both reference binaries")
    def test_upstream_t3_tokenizer_to_real_codex_visible_prompt(self):
        settings = read(self.settings)
        raw = r"""--config 'developer_instructions="first owner line\nsecond: \"quote\""' -c 'foo="C:\\two words"'"""
        settings["providerInstances"]["codex"]["config"]["launchArgs"] = raw
        write(self.settings, settings)
        self.invoke()
        installed = read(self.settings)["providerInstances"]["codex"]["config"]["launchArgs"]
        module = (Path(os.environ["T3_CODE_SOURCE"]) / "packages/shared/src/cliArgs.ts").as_uri()
        js = "const {tokenizeCliArgs} = await import(process.argv[1]); console.log(JSON.stringify(tokenizeCliArgs(process.argv[2])))"
        words = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", js, module, installed],
                                                   env=self.env, cwd=self.home, text=True))
        self.assertEqual(words, [w for w, _, _ in installer.tokens(installed)])
        prompt = subprocess.run([os.environ["ASTRA_TEST_CODEX"], "debug", "prompt-input", *words, "Hello"],
                                env=self.env, cwd=self.home, capture_output=True, text=True, timeout=30)
        self.assertEqual(prompt.returncode, 0, prompt.stderr[-1200:])
        gate = (self.private / "profile/gate.md").read_bytes().decode()
        expected = 'first owner line\nsecond: "quote"\n\n' + gate
        self.assertIn(json.dumps(expected, ensure_ascii=False)[1:-1], prompt.stdout)

    def test_prior_home_instructions_survive_and_revision_upgrades_are_pinned(self):
        home = self.home / "effective home"
        home.mkdir()
        (home / "config.toml").write_text('developer_instructions = "prior direct-home instruction"')
        initial = copy.deepcopy(self.initial)
        cfg = initial["providerInstances"]["codex"]["config"]
        cfg["homePath"] = str(home)
        del cfg["launchArgs"]
        write(self.settings, initial)
        self.invoke()
        settings = read(self.settings)
        new_raw = settings["providerInstances"]["codex"]["config"]["launchArgs"]
        self.assertTrue(list(installer.dev_values(new_raw))[-1].startswith("prior direct-home instruction\n\n"))
        old = read(self.manifest)
        (self.profile / "other/file").write_text("new")
        (self.profile / "extra").write_text("more")
        self.commit()
        self.assertEqual((self.private / "profile/other/file").read_bytes(), b"fixture peer-owned profile member")
        self.invoke("--check", code=1)
        self.invoke()
        new = read(self.manifest)
        self.assertNotEqual(new["revision"], old["revision"])
        self.assertEqual(new["boundary"], old["boundary"])
        self.assertEqual((self.private / "profile/other/file").read_text(), "new")
        self.invoke("--rollback")
        self.assertEqual(read(self.settings), initial)

    def test_restage_drops_an_instance_removed_from_t3(self):
        self.release()
        settings = read(self.settings)
        del settings["providerInstances"]["codexComp"]
        write(self.settings, settings)
        (self.profile / "extra").write_text("worker on a new model")
        self.commit()
        out = self.invoke()
        self.assertIn("codexComp: removed from T3 settings", out)
        manifest = read(self.manifest)
        self.assertEqual(manifest["instances"], ["codex"])
        self.assertNotIn("codexComp", manifest["launch"])
        self.assertEqual(sorted(manifest["projects"]), [WF])
        self.assertEqual((self.private / "profile/extra").read_text(), "worker on a new model")
        self.assertNotIn("codexComp", read(self.settings)["providerInstances"])
        self.invoke("--check")

    @unittest.skipIf(os.name == "nt", "codex-route uses flock on infer1")
    def test_route_switch_races_install_and_rollback(self):
        import fcntl
        import select
        witness = """
import fcntl, os, runpy, sys
flock = fcntl.flock
def observed(fd, mode):
    print(os.fstat(fd.fileno()).st_ino, mode, flush=True)
    flock(fd, mode)
fcntl.flock = observed
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        self.lock.parent.mkdir(parents=True)
        for args, marker in [((), "company"), (("--rollback",), "personal")]:
            with self.lock.open("a+b") as route:
                fcntl.flock(route.fileno(), fcntl.LOCK_EX)
                proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", witness, str(SCRIPT),
                                         "--source-checkout", str(self.checkout), *args],
                                        env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    self.assertTrue(select.select([proc.stdout], [], [], 10)[0], "installer did not take route lock")
                    self.assertEqual(proc.stdout.readline().decode().strip(),
                                     f"{self.lock.stat().st_ino} {fcntl.LOCK_EX}")
                    self.assertIsNone(proc.poll())
                    settings = read(self.settings)
                    instance = settings["providerInstances"]["codex"]
                    instance["config"]["shadowHomePath"] = marker
                    instance["displayName"] = marker
                    installer.atomic(self.settings, installer.json_bytes(settings))
                    fcntl.flock(route.fileno(), fcntl.LOCK_UN)
                    stdout, stderr = proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, 0, (stdout, stderr))
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
            final = read(self.settings)["providerInstances"]["codex"]
            self.assertEqual(final["config"]["shadowHomePath"], marker)
            self.assertEqual(final["displayName"], marker)
            self.assertEqual("astra-planner/profile/role.py" in final["config"]["launchArgs"], not args)
            backups = [read(p) for p in (self.private / "backups").glob("*/settings.json")]
            self.assertTrue(any(v["providerInstances"]["codex"]["displayName"] == marker for v in backups))

    def test_boundary_concurrent_creation_missing_projection_and_fence(self):
        self.add_thread("existing")
        with closing(sqlite3.connect(self.dbpath)) as db:
            db.execute("INSERT INTO orchestration_events(aggregate_kind, application_event_version,event_type,stream_id) "
                       "VALUES('thread',2,'thread.created','missing-projection')")
            db.commit()
            self.add_thread("racing", db=db)  # T3 has begun creation but not committed it
            self.release()  # WAL reader sees only the earlier high-water mark
            db.commit()
        cutoff = read(self.manifest)["boundary"]["at"]
        late = (datetime.fromisoformat(cutoff) + timedelta(seconds=1)).isoformat()
        self.add_thread("missing-projection", born=late, event=False)
        self.add_thread("tie", born=cutoff)
        self.add_thread("new", born=late)
        self.add_thread("no-event", event=False)
        for thread in ("existing", "racing", "missing-projection", "tie", "no-event", "missing"):
            self.assertTrue(self.role(thread).startswith("ordinary:"), thread)
        self.assertIn("eligible post-cutover", self.role("new"))
        for state, result in (("rehearse", "planner rehearse"), ("live", "planner live"),
                              ("unmigrated", "ordinary:")):
            self.invoke("--migration", "existing", state)
            self.assertTrue(self.role("existing").startswith(result))
        self.invoke("--fence-successor", "future")
        self.add_thread("future", born=late)
        self.assertIn("fenced", self.role("future"))
        with closing(sqlite3.connect(self.dbpath)) as db:
            db.execute("INSERT INTO orchestration_events(aggregate_kind,application_event_version,event_type,stream_id) "
                       "VALUES('thread',2,'run.created','future')")
            db.commit()
        self.assertIn("already started", self.invoke("--fence-successor", "future", code=2))
        self.invoke("--migration", "future", "live")
        self.assertIn("explicit migration", self.role("future"))
        self.invoke("--migration", "future", "unmigrated")
        self.assertTrue(self.role("future").startswith("ordinary:"))

    def test_identity_lineage_usage_effort_and_reselection(self):
        self.release()
        self.add_thread("primary")
        self.assertIn("planner live", self.role("primary"))
        self.add_thread("company", instance="codexComp")
        if os.name != "nt":
            self.assertIn("planner live", self.role("company"))
        self.add_thread("low", effort="low")
        self.assertIn("planner live", self.role("low"))
        for model, role in (("gpt-6.2-sol", "ordinary:"), ("gpt-6.3-astra", "planner live")):
            self.add_thread("primary", model=model, event=False)
            self.assertTrue(self.role("primary").startswith(role))
        self.add_thread("different-instance", instance="codexOther")
        self.add_thread("unrelated", project="other")
        self.add_thread("unreleased", project=GAME)
        for kind in ("subagent", "fork"):
            self.add_thread(kind, lineage={"parentThreadId": "primary", "relationshipToParent": kind,
                                           "rootThreadId": "primary"})
        self.add_thread("linked", delegated={"environmentId": "remote", "threadId": "parent"})
        self.add_thread("incomplete", lineage={"parentThreadId": None})
        self.add_thread(USAGE)
        self.invoke("--migration", USAGE, "live")
        self.assertIn("excluded usage", self.role(USAGE))
        for thread in ("", "different-instance", "unrelated", "unreleased", "subagent", "fork", "linked", "incomplete"):
            self.assertTrue(self.role(thread).startswith("ordinary:"), thread)
        self.add_thread("primary")  # conflicting second creation
        self.assertIn("ambiguous", self.role("primary"))
        (self.data / "environment-id").write_text("different")
        self.assertIn("environment mismatch", self.role("low"))

    def test_every_project_by_default_with_one_escape_hatch(self):
        with closing(sqlite3.connect(self.dbpath)) as db:
            db.execute("INSERT INTO projection_projects VALUES ('hatch',NULL)")
            db.commit()
        self.invoke()
        self.invoke("--all-projects", "--exclude", "hatch", code=2)  # no project released yet
        self.invoke("--activate", WF, *self.loaded())
        self.add_thread("older", project="other")
        self.invoke("--all-projects", code=2)
        self.invoke("--all-projects", "--exclude", "unknown", code=2)
        self.invoke("--exclude", "hatch", code=2)
        self.invoke("--all-projects", "--exclude", "hatch")
        settings = read(self.settings)
        self.assertEqual(settings["defaultModelSelection"], installer.DEFAULT)
        self.assertEqual(settings["projectSettingsOverrides"]["other"]["defaultModelSelection"], OLD_SELECTION)
        self.add_thread("newer", project="other")
        self.add_thread("game", project=GAME)
        self.add_thread("workflow")
        self.add_thread("escape", project="hatch")
        self.add_thread("child", project="other", lineage={"parentThreadId": "newer", "relationshipToParent": "subagent",
                                                           "rootThreadId": "newer"})
        for thread in ("newer", "game", "workflow"):
            self.assertIn("planner live: eligible post-cutover primary", self.role(thread), thread)
        self.assertIn("ordinary: excluded project", self.role("escape"))
        self.assertIn("pre-cutover", self.role("older"))
        self.assertIn("ordinary: child", self.role("child"))
        before = self.snapshot()
        self.invoke("--check")
        self.invoke("--all-projects", "--exclude", "hatch")
        self.invoke()
        self.assertEqual(self.snapshot(), before)
        self.invoke("--rollback")
        settings = read(self.settings)
        self.assertEqual(settings["defaultModelSelection"], OLD_SELECTION)
        self.assertEqual(settings["projectSettingsOverrides"], self.initial["projectSettingsOverrides"])
        self.assertFalse(self.manifest.exists())

    def test_escape_hatch_rollback_keeps_an_operator_default(self):
        self.release()
        self.invoke("--all-projects", "--exclude", "other")
        settings = read(self.settings)
        settings["defaultModelSelection"] = {"instanceId": "claudeAgent", "model": "chosen later"}
        write(self.settings, settings)
        self.invoke("--check")
        self.invoke("--rollback")
        self.assertEqual(read(self.settings)["defaultModelSelection"]["model"], "chosen later")

    def test_migrate_owned_opus_defaults_without_reactivating_old_planner(self):
        self.release()
        self.invoke("--all-projects", "--exclude", "other")
        manifest = read(self.manifest)
        settings = read(self.settings)
        old = {"instanceId": "claudeAgent", "model": "claude-opus-5-5",
               "options": [{"id": "effort", "value": "xhigh"}]}
        manifest.pop("ordinaryLeads")
        manifest["plannerDefault"] = settings["defaultModelSelection"] = old
        settings["projectSettingsOverrides"][WF]["defaultModelSelection"] = old
        write(self.settings, settings)
        write(self.manifest, manifest)
        self.invoke()
        self.invoke("--check")
        settings = read(self.settings)
        self.assertEqual(settings["defaultModelSelection"], installer.DEFAULT)
        self.assertEqual(settings["projectSettingsOverrides"][WF]["defaultModelSelection"], installer.DEFAULT)
        self.add_thread("previous-astra")
        self.assertEqual("ordinary: planner mode inactive", self.role("previous-astra").strip())
        self.assertTrue((self.private / "profile/WORKER.md").is_file())
        self.invoke("--rollback")
        self.assertEqual(read(self.settings), self.initial)

    def test_upgrade_installed_high_defaults_and_restore_original_selections(self):
        self.release()
        self.invoke("--all-projects", "--exclude", "other")
        manifest = read(self.manifest)
        del manifest["plannerDefault"]
        write(self.manifest, manifest)
        settings = read(self.settings)
        settings["defaultModelSelection"] = installer.LEGACY_DEFAULT
        settings["projectSettingsOverrides"][WF]["defaultModelSelection"] = installer.LEGACY_DEFAULT
        write(self.settings, settings)

        self.invoke()
        self.invoke("--check")
        settings = read(self.settings)
        expected = [{"id": "reasoningEffort", "value": "xhigh"}]
        self.assertEqual(settings["defaultModelSelection"]["options"], expected)
        self.assertEqual(settings["projectSettingsOverrides"][WF]["defaultModelSelection"]["options"], expected)
        self.assertEqual(read(self.manifest)["all"]["boundary"], manifest["all"]["boundary"])
        self.invoke("--rollback")
        self.assertEqual(read(self.settings), self.initial)

    def test_interruption_replays_once_preserving_intervening_route_and_migration(self):
        self.release()
        self.add_thread("successor")
        self.invoke("--fence-successor", "successor")
        self.assertIn("fenced", self.role("successor"))
        # Simulate the process dying immediately after the atomic settings replace.
        before = read(self.settings)
        old = read(self.manifest)
        after = copy.deepcopy(before)
        new = copy.deepcopy(old)
        installer.plan_defaults(after, old, new, [GAME])
        write(self.private / "pending.json", {"environmentId": ENV, "old": old, "new": new,
                                              "before": before, "after": after})
        after["providerInstances"]["codex"]["config"]["shadowHomePath"] = "route changed"
        write(self.settings, after)
        self.assertIn("installation in progress", self.role("successor"))
        self.invoke("--check", code=1)
        self.invoke()
        self.assertIn(GAME, read(self.manifest)["projects"])
        self.assertEqual(read(self.settings)["providerInstances"]["codex"]["config"]["shadowHomePath"], "route changed")
        self.assertIn("fenced", self.role("successor"))
        self.invoke("--check")

    def test_rollback_can_abandon_a_conflicting_partial_activation(self):
        self.release()
        before = read(self.settings)
        after = copy.deepcopy(before)
        old = read(self.manifest)
        new = copy.deepcopy(old)
        installer.plan_defaults(after, old, new, [GAME])
        write(self.private / "pending.json", {"environmentId": ENV, "old": old, "new": new,
                                              "before": before, "after": after})
        current = copy.deepcopy(before)
        current["projectSettingsOverrides"][GAME] = {"defaultModelSelection": OLD_SELECTION}
        write(self.settings, current)
        self.invoke(code=2)
        self.invoke("--rollback")
        expected = copy.deepcopy(self.initial)
        expected["projectSettingsOverrides"][GAME] = {"defaultModelSelection": OLD_SELECTION}
        self.assertEqual(read(self.settings), expected)
        self.assertFalse(self.manifest.exists())
        self.assertFalse((self.private / "pending.json").exists())

    @unittest.skipIf(os.name == "nt", "Linux deployed link and codex-route lock")
    def test_rollback_preserves_changed_link_target_and_check_creates_no_wal_files(self):
        self.release()
        # Closing the last read-write connection removes the idle WAL sidecars.
        with closing(sqlite3.connect(self.dbpath)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        before = self.snapshot()
        self.invoke("--check")
        self.assertEqual(self.snapshot(), before)
        path = self.private / "profile/other/file"
        path.write_text("new operator content")
        self.invoke("--check", code=1)
        self.invoke("--rollback")
        self.assertTrue(path.is_symlink())
        self.assertEqual(path.read_text(), "new operator content")
        self.assertEqual(read(self.settings), self.initial)

    @unittest.skipIf(os.name == "nt", "Linux publication lock")
    def test_primary_first_turn_waits_for_install_publication(self):
        import fcntl
        self.release()
        self.add_thread("racing-primary")
        pending = self.private / "pending.json"
        with self.lock.open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            pending.write_text("{}")
            with subprocess.Popen([sys.executable, "-I", "-B", self.private / "profile/role.py"],
                                  env={**self.env, "T3CODE_THREAD_ID": "racing-primary"},
                                  stdout=subprocess.PIPE, text=True) as first:
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        first.wait(timeout=0.2)
                    pending.unlink()
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    out, _ = first.communicate(timeout=5)
                    self.assertIn("planner live", out)
                finally:
                    if first.poll() is None:
                        first.kill()

    def test_missing_registry_is_ordinary_and_never_recreated_by_check_or_install(self):
        self.release()
        self.add_thread("primary")
        self.registry.unlink()
        self.assertTrue(self.role("primary").startswith("ordinary:"))
        self.invoke("--check", code=1)
        self.invoke(code=2)
        self.assertFalse(self.registry.exists())


if __name__ == "__main__":
    unittest.main()
