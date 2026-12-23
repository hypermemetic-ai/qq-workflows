from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/finish-topics.py"


class FinishTopicsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.remote = self.root / "origin.git"
        self.repo = self.root / "main"
        self.topic = self.root / "topic"
        self.t3 = self.root / "t3"
        self.env = {**os.environ, "T3CODE_HOME": str(self.t3), "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
        db = self.t3 / "userdata/statev2.sqlite"
        db.parent.mkdir(parents=True)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.executescript("""
                CREATE TABLE projection_projects (project_id,workspace_root,deleted_at,archived_at);
                CREATE TABLE projection_threads (thread_id,project_id,branch,worktree_path,deleted_at,archived_at);
                CREATE TABLE orchestration_v2_projection_threads (thread_id,project_id,payload_json,deleted_at,archived_at);
            """)
            conn.execute("INSERT INTO projection_projects VALUES ('test',?,NULL,NULL)", (str(self.repo),))
        self.git(self.root, "init", "--bare", "-q", "-b", "main", str(self.remote))
        self.git(self.root, "init", "-q", "-b", "main", str(self.repo))
        self.git(self.repo, "config", "user.name", "Fixture")
        self.git(self.repo, "config", "user.email", "fixture@example.invalid")
        (self.repo / ".gitignore").write_text("local-note\n")
        self.git(self.repo, "add", ".gitignore")
        self.git(self.repo, "commit", "-qm", "initial")
        self.git(self.repo, "remote", "add", "origin", str(self.remote))
        self.git(self.repo, "push", "-qu", "origin", "main")
        self.git(self.repo, "worktree", "add", "-qb", "t3/item", str(self.topic))
        (self.topic / "item").write_text("finished\n")
        self.git(self.topic, "add", "item")
        self.git(self.topic, "commit", "-qm", "change")
        self.sha = self.git(self.topic, "rev-parse", "HEAD")
        self.receipt = "t3/item=" + self.sha

    def git(self, cwd, *args):
        return subprocess.check_output(["git", "-C", str(cwd), *args], env=self.env, text=True).strip()

    def finish(self, *args, ok=True, reason=None):
        run = subprocess.run([sys.executable, "-IB", str(SCRIPT), *args], cwd=self.repo,
                             env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode == 0, ok, run.stderr)
        if reason:
            self.assertIn(reason, run.stderr)
        return run.stdout

    def test_landing_and_retry(self):
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False)
        self.assertTrue(self.topic.exists())
        self.git(self.topic, "push", "origin", "HEAD:refs/heads/main")
        self.git(self.topic, "push", "-u", "origin", "t3/item")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False)
        self.git(self.repo, "push", "origin", "--delete", "t3/item")
        self.git(self.repo, "update-ref", "refs/remotes/origin/t3/item", self.sha)
        self.finish(self.receipt, ok=False)  # attached unless explicitly released
        self.finish("--release-checkout", str(self.topic), self.receipt)
        self.assertNotEqual(self.git(self.repo, "rev-parse", "HEAD"), self.sha)
        (self.topic / "local-note").write_text("only copy")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False)
        self.assertTrue((self.topic / "local-note").exists())
        (self.topic / "local-note").unlink()
        self.git(self.topic, "update-index", "--assume-unchanged", "item")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False)
        self.git(self.topic, "update-index", "--no-assume-unchanged", "item")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertFalse(self.topic.exists())
        self.assertEqual(self.git(self.repo, "branch", "--list", "t3/item"), "")
        self.assertFalse(self.git(self.repo, "branch", "-r", "--list", "origin/t3/item"))
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), self.sha)
        self.assertFalse("branch.t3/item." in self.git(self.repo, "config", "--local", "--list"))
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)

    def test_fetch_for_invalid_receipt_leaves_custom_refmap_untouched(self):
        private = self.git(self.repo, "commit-tree", self.git(self.repo, "rev-parse", "HEAD^{tree}"),
                           "-p", "main", "-m", "private work")
        self.git(self.repo, "update-ref", "refs/heads/private", private)
        self.git(self.repo, "config", "--replace-all", "remote.origin.fetch", "+refs/heads/main:refs/heads/private")
        self.git(self.repo, "config", "fetch.prune", "true")
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        before = self.git(self.repo, "show-ref")
        self.finish("--apply", "t3/item=" + private, ok=False, reason="has not landed")
        self.assertEqual(self.git(self.repo, "show-ref"), before)

    def test_rejects_legacy_grafts(self):
        graft = self.repo / ".git/info/grafts"
        graft.write_text(self.git(self.repo, "rev-parse", "main") + "\n")
        self.finish("--apply", self.receipt, ok=False, reason="grafts")
        self.assertTrue(self.topic.is_dir())

    def test_study_hold_prevents_release_even_in_an_empty_directory(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        hold = self.topic / ".study-hold-fixture"
        hold.mkdir()
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason="study hold")
        self.assertTrue(hold.is_dir())

    def test_checkout_under_symlinked_managed_root(self):
        managed = self.root / "managed"
        managed.mkdir()
        try:
            (self.t3 / "worktrees").symlink_to(managed, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"directory symlinks unavailable: {error}")
        target = managed / "placed"
        self.git(self.repo, "worktree", "move", str(self.topic), str(target))
        self.git(target, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.finish("--apply", "--release-checkout", str(target), self.receipt, ok=False, reason="owning service")
        self.assertTrue(target.is_dir())

    def test_duplicate_checkout_is_detected_before_any_release(self):
        second = self.root / "second"
        self.git(self.repo, "worktree", "add", "--force", str(second), "t3/item")
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.finish("--apply", "--release-checkout", str(second), self.receipt, ok=False, reason="is checked out")
        self.assertTrue(self.topic.is_dir())
        self.assertTrue(second.is_dir())

    def test_retry_preserves_unowned_configuration(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "update-ref", "-d", "refs/heads/t3/item", self.sha)
        self.git(self.repo, "config", "branch.t3/item.description", "reserved name")
        self.assertIn("Kept config", self.finish("--apply", self.receipt))
        self.assertEqual(self.git(self.repo, "config", "--get", "branch.t3/item.description"), "reserved name")

    def test_dependent_tracking_ref_is_reported_and_retry_can_clear_it(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "update-ref", "refs/remotes/origin/t3/item", self.sha)
        self.git(self.repo, "branch", "consumer")
        self.git(self.repo, "branch", "--set-upstream-to=origin/t3/item", "consumer")
        self.assertIn("used by refs/heads/consumer", self.finish("--apply", self.receipt))
        self.assertEqual(self.git(self.repo, "rev-parse", "refs/remotes/origin/t3/item"), self.sha)
        self.git(self.repo, "branch", "--unset-upstream", "consumer")
        self.finish("--apply", self.receipt)
        self.assertFalse(self.git(self.repo, "branch", "-r", "--list", "origin/t3/item"))

    def test_recreated_branch_keeps_new_configuration(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "config", "branch.t3/item.description", "original")
        hook = self.repo / ".git/hooks/reference-transaction"
        hook.write_bytes(b"""#!/bin/sh
test "$1" = committed || exit 0
while read -r old new ref; do
    if test "$ref" = refs/heads/t3/item && test "$new" = 0000000000000000000000000000000000000000 && test "$old" != "$new"; then
        git branch t3/item main && git config branch.t3/item.description 'new owner'
    fi
done
exit 0
""")
        hook.chmod(0o755)
        self.finish("--apply", self.receipt, ok=False, reason="could not be reserved")
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), self.sha)
        self.assertEqual(self.git(self.repo, "config", "--get", "branch.t3/item.description"), "new owner")

    def test_recreated_unborn_alias_keeps_its_own_config(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "config", "branch.t3/item.description", "original")
        hook = self.repo / ".git/hooks/reference-transaction"
        hook.write_bytes(b"""#!/bin/sh
test "$1" = committed || exit 0
while read -r old new ref; do
    if test "$ref" = refs/heads/t3/item && test "$new" = 0000000000000000000000000000000000000000 && test "$old" != "$new"; then
        git symbolic-ref refs/heads/t3/item refs/heads/unborn && git config branch.t3/item.description 'new owner'
    fi
done
exit 0
""")
        hook.chmod(0o755)
        self.finish("--apply", self.receipt, ok=False)
        self.assertEqual(self.git(self.repo, "symbolic-ref", "refs/heads/t3/item"), "refs/heads/unborn")
        self.assertEqual(self.git(self.repo, "config", "--get", "branch.t3/item.description"), "new owner")

    def test_concurrent_finish_is_reported_and_keeps_checkout(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        with (self.repo / ".git/workflows-finish.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason="finish operation")
            self.assertTrue(self.topic.is_dir())
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertFalse(self.topic.is_dir())

    def test_other_worktree_private_alias_and_local_upstream_are_consumers(self):
        other = self.root / "other"
        self.git(self.repo, "worktree", "add", "-qb", "other", str(other))
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(other, "symbolic-ref", "refs/worktree/saved", "refs/heads/t3/item")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason="refs/worktree/saved")
        self.assertEqual(self.git(other, "rev-parse", "refs/worktree/saved"), self.sha)
        self.git(other, "symbolic-ref", "--delete", "refs/worktree/saved")
        self.git(self.repo, "config", "extensions.worktreeConfig", "true")
        self.git(other, "config", "--worktree", "branch.other.remote", ".")
        self.git(other, "config", "--worktree", "branch.other.merge", "refs/heads/t3/item")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason="uses a requested topic")
        self.assertEqual(self.git(other, "rev-parse", "@{u}"), self.sha)
        self.git(other, "config", "--worktree", "branch.other.remote", "origin")
        self.git(self.repo, "update-ref", "refs/remotes/origin/t3/item", self.sha)
        output = self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertIn("used by refs/heads/other", output)
        self.assertEqual(self.git(other, "rev-parse", "@{u}"), self.sha)

    def test_another_remote_owns_overlapping_tracking_destinations(self):
        old = self.git(self.repo, "rev-parse", "main")
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "update-ref", "refs/remotes/origin/main", old)
        self.git(self.repo, "update-ref", "refs/remotes/origin/t3/item", self.sha)
        self.git(self.repo, "remote", "add", "archive.one", str(self.remote))
        self.git(self.repo, "config", "--add", "remote.archive.one.fetch", "+refs/heads/*:refs/remotes/origin/t3/*")
        self.git(self.repo, "config", "--add", "remote.archive.one.fetch", "refs/heads/old:refs/remotes/origin/main")
        output = self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertIn("overlapping fetch mapping for archive.one", output)
        self.assertEqual(self.git(self.repo, "rev-parse", "refs/remotes/origin/main"), old)
        self.assertEqual(self.git(self.repo, "rev-parse", "refs/remotes/origin/t3/item"), self.sha)

    def test_config_write_failure_releases_prepared_ref_locks(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "config", "branch.t3/item.description", "old notes")
        lock = self.repo / ".git/config.lock"
        lock.touch()
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False)
        self.assertFalse((self.repo / ".git/refs/heads/t3/item.lock").exists())
        lock.unlink()
        self.assertIn("Kept config", self.finish("--apply", self.receipt))
        self.assertEqual(self.git(self.repo, "config", "--get", "branch.t3/item.description"), "old notes")

    def test_unborn_symbolic_topic_is_never_reported_absent(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "symbolic-ref", "refs/heads/t3/item", "refs/heads/unborn")
        self.finish("--apply", self.receipt, ok=False, reason="name exists")
        self.assertEqual(self.git(self.repo, "symbolic-ref", "refs/heads/t3/item"), "refs/heads/unborn")

    def test_squash_merge_setting_cannot_leave_main_behind(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "config", "branch.main.mergeOptions", "--squash")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), self.sha)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")

    def test_reset_history_is_preserved_until_durably_named(self):
        self.git(self.topic, "commit", "--allow-empty", "-qm", "local experiment")
        saved = self.git(self.topic, "rev-parse", "HEAD")
        self.git(self.topic, "reset", "--hard", self.sha)
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason=saved)
        self.assertTrue(self.topic.is_dir())
        self.assertIn(saved, self.git(self.topic, "reflog", "show", "--format=%H").splitlines())
        self.git(self.repo, "tag", "saved-experiment", saved)
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertEqual(self.git(self.repo, "rev-parse", "saved-experiment"), saved)

    def test_local_history_replacement_is_not_a_landing(self):
        self.git(self.repo, "worktree", "remove", str(self.topic))
        imported = self.git(self.repo, "commit-tree", self.git(self.repo, "rev-parse", "main^{tree}"),
                            "-m", "imported independent commit")
        self.git(self.repo, "update-ref", "refs/heads/t3/item", imported, self.sha)
        self.git(self.repo, "replace", "--graft", "main", imported)
        self.git(self.repo, "merge-base", "--is-ancestor", imported, "main")
        self.finish("--apply", "t3/item=" + imported, ok=False, reason="has not landed")
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), imported)

    def test_unrelated_paused_merge_keeps_its_state_without_blocking_cleanup(self):
        other = self.root / "other"
        self.git(self.repo, "worktree", "add", "-qb", "other", str(other))
        other_tip = self.git(other, "commit-tree", self.git(other, "rev-parse", "HEAD^{tree}"),
                             "-p", "HEAD", "-m", "unrelated work")
        self.git(other, "merge", "--no-ff", "--no-commit", other_tip)
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertEqual(self.git(other, "rev-parse", "MERGE_HEAD"), other_tip)

    def test_other_symbolic_ref_keeps_topic(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "symbolic-ref", "refs/heads/retained-alias", "refs/heads/t3/item")
        self.finish("--apply", self.receipt, ok=False, reason="still uses")
        self.assertEqual(self.git(self.repo, "rev-parse", "retained-alias"), self.sha)

    def test_foreign_index_cannot_override_checkout_evidence(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.env["GIT_INDEX_FILE"] = str(self.repo / ".git/index")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason="GIT_INDEX_FILE")
        self.assertTrue(self.topic.is_dir())

    def test_checkout_private_ref_survives_cleanup(self):
        saved = self.git(self.topic, "commit-tree", self.git(self.topic, "rev-parse", "HEAD^{tree}"),
                         "-p", "HEAD", "-m", "local experiment")
        self.git(self.topic, "update-ref", "refs/worktree/saved", saved)
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False, reason="private Git reference")
        self.assertEqual(self.git(self.topic, "rev-parse", "refs/worktree/saved"), saved)
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), self.sha)

    def test_project_root_at_subdirectory_preserves_open_thread_branch(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        nested = self.repo / "component"
        nested.mkdir()
        with closing(sqlite3.connect(self.t3 / "userdata/statev2.sqlite")) as conn, conn:
            conn.execute("INSERT INTO projection_projects VALUES ('nested',?,NULL,NULL)", (str(nested),))
            conn.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('reader','nested',?,NULL,NULL)",
                         (json.dumps({"branch": "t3/item"}),))
        self.finish("--apply", self.receipt, ok=False)
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), self.sha)

    def test_preview_with_new_remote_commits_preserves_local_refs(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        publisher = self.root / "publisher"
        self.git(self.root, "clone", "-q", str(self.remote), str(publisher))
        self.git(publisher, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "--allow-empty", "-qm", "next landing")
        self.git(publisher, "push", "-q")
        before = self.git(self.repo, "show-ref")
        (self.repo / "local-edit").write_text("unfinished")
        self.finish("--release-checkout", str(self.topic), self.receipt, ok=False)
        (self.repo / "local-edit").unlink()
        self.finish("--release-checkout", str(self.topic), self.receipt)
        self.assertEqual(self.git(self.repo, "show-ref"), before)
        self.assertTrue(self.topic.is_dir())
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertEqual(self.git(self.repo, "rev-parse", "origin/main"), self.git(publisher, "rev-parse", "main"))

    def test_retry_after_checkout_release_and_interrupted_ref_transaction(self):
        self.git(self.topic, "push", "-q", "origin", "HEAD:refs/heads/main")
        lock = self.repo / ".git/refs/heads/t3/item.lock"
        lock.touch()
        output = self.finish("--apply", "--release-checkout", str(self.topic), self.receipt, ok=False)
        self.assertIn("Released checkout", output)
        self.assertFalse(self.topic.exists())
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), self.sha)
        lock.unlink()
        self.finish("--apply", "--release-checkout", str(self.topic), self.receipt)
        self.assertEqual(self.git(self.repo, "branch", "--list", "t3/item"), "")
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), self.sha)

    def test_changed_or_bound_branch_blocks_whole_batch(self):
        self.git(self.topic, "push", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "branch", "t3/other", self.sha)
        old = self.git(self.repo, "rev-parse", "HEAD")
        self.finish("--apply", self.receipt, "t3/other=" + old, ok=False)
        db = self.t3 / "userdata/statev2.sqlite"
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('reader','test',?,NULL,NULL)",
                         (json.dumps({"branch": "t3/other"}),))
        self.finish("--apply", self.receipt, "t3/other=" + self.sha, ok=False)
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), self.sha)
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/other"), self.sha)


if __name__ == "__main__":
    unittest.main()
