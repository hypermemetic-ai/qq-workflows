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
        with sqlite3.connect(db) as conn:
            conn.executescript("""
                CREATE TABLE projection_projects (project_id,workspace_root,deleted_at);
                CREATE TABLE projection_threads (project_id,branch,worktree_path,deleted_at,archived_at);
                CREATE TABLE orchestration_v2_projection_threads (project_id,payload_json,deleted_at,archived_at);
            """)
            conn.execute("INSERT INTO projection_projects VALUES ('test',?,NULL)", (str(self.repo),))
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

    def finish(self, *args, ok=True):
        run = subprocess.run([sys.executable, "-IB", str(SCRIPT), *args], cwd=self.repo,
                             env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode == 0, ok, run.stderr)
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

    def test_changed_or_bound_branch_blocks_whole_batch(self):
        self.git(self.topic, "push", "origin", "HEAD:refs/heads/main")
        self.git(self.repo, "worktree", "remove", str(self.topic))
        self.git(self.repo, "branch", "t3/other", self.sha)
        old = self.git(self.repo, "rev-parse", "HEAD")
        self.finish("--apply", self.receipt, "t3/other=" + old, ok=False)
        db = self.t3 / "userdata/statev2.sqlite"
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('test',?,NULL,NULL)",
                         (json.dumps({"branch": "t3/other"}),))
        self.finish("--apply", self.receipt, "t3/other=" + self.sha, ok=False)
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/item"), self.sha)
        self.assertEqual(self.git(self.repo, "rev-parse", "t3/other"), self.sha)


if __name__ == "__main__":
    unittest.main()
