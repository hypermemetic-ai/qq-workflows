#!/usr/bin/env python3
"""Private Workflows publisher. T3 holds its workspace lease until this process exits.

Install alongside finish-topics.py and a private t3-project.json containing
projectId, workspaceRoot, t3Home and repository. T3 runs python3 -IB from shared
main with T3CODE_HOME set. Only the final stdout line is the JSON receipt.
"""
import argparse
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys

# Install the reviewed pair and enrollment together, outside every checkout.
HERE = Path(__file__).resolve().parent
REPOSITORY = "hypermemetic-ai/qq-workflows"


def report(code, reason):
    print(json.dumps({"outcome": {0: "retired", 75: "deferred", 1: "kept"}[code], "reason": reason}))
    sys.exit(code)


def enrollment():
    try:
        return json.loads((HERE / "t3-project.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Missing or invalid T3 enrollment") from error


spec = importlib.util.spec_from_file_location("finish_topics", HERE / "finish-topics.py")
landing = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(landing)
except (ImportError, OSError, SyntaxError):
    report(1, "Cannot load the installed Workflows landing library")
git = landing.git


@contextmanager
def server_epoch(home):
    token = os.environ.pop("T3CODE_WORKFLOWS_EPOCH", "")
    if not token or len(token) > 256:
        raise ValueError("Publisher requires an invocation from the enrolled T3 server")
    path = home / "userdata/workflows-publisher.lock"
    # The server creates a stable inode. Both ends lock it before reading or
    # changing the epoch. Replacing the file would split the lock.
    if path.is_symlink():
        raise ValueError("Publisher fence is a symbolic link")
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "r+b", buffering=0) as fence:
        entry = os.fstat(fence.fileno())
        if not stat.S_ISREG(entry.st_mode):
            raise ValueError("Publisher fence is not a regular file")
        if os.name != "nt" and (entry.st_uid != os.geteuid() or entry.st_mode & 0o077):
            raise ValueError("Publisher fence must be private to the service account")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fence.fileno(), msvcrt.LK_NBLCK, 1)
                os.set_handle_inheritable(msvcrt.get_osfhandle(fence.fileno()), True)
            else:
                import fcntl
                fcntl.flock(fence, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise landing.Deferred("Another publisher or server startup holds the fence") from error
        if fence.read(257).strip() != token.encode("utf-8"):
            raise landing.Deferred("The T3 server epoch changed before publication")
        landing.publisher_fence_fd = fence.fileno()
        try:
            yield
        finally:
            landing.publisher_fence_fd = None
            # Closing our own descriptor lets a surviving Git subprocess finish
            # before a replacement server can acquire the same lock.


class Publisher:
    def __init__(self, args):
        self.path = args.release_checkout
        self.owner = args.t3_owner
        self.branch = args.receipts[0].partition("=")[0]
        self.root = Path.cwd()
        self.home = Path(os.environ["T3CODE_HOME"])
        self.enrollment = enrollment()
        self.project = self.enrollment["projectId"]
        if not self.owner.strip() or not isinstance(self.project, str) or not self.project.strip():
            raise ValueError("Missing publisher identity")
        if (self.enrollment["repository"] != REPOSITORY or self.enrollment["workspaceRoot"] != str(self.root)
                or self.enrollment["t3Home"] != str(self.home) or self.home != self.home.resolve()
                or self.path.parent.parent != self.home / "worktrees" or self.path != self.path.resolve()):
            raise ValueError("Expected the enrolled shared main and canonical T3 worktree path")

    def check_identity(self):
        if enrollment() != self.enrollment:
            raise ValueError("T3 enrollment changed")
        common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()
        if common != self.root / ".git" or Path(git("rev-parse", "--show-toplevel").strip()) != self.root:
            raise ValueError("Expected the enrolled Git common directory")
        origins = git("remote", "get-url", "--all", "origin").splitlines()
        accepted = {prefix + REPOSITORY + suffix for prefix in
                    ("https://github.com/", "git@github.com:", "ssh://git@github.com/") for suffix in ("", ".git")}
        if len(origins) != 1 or origins[0] not in accepted:
            raise ValueError("Origin does not match the enrolled Workflows repository")

    def check_project(self, conn):
        row = conn.execute("SELECT workspace_root FROM projection_projects WHERE project_id = ? "
                           "AND deleted_at IS NULL AND archived_at IS NULL", (self.project,)).fetchall()
        if row != [(str(self.root),)]:
            raise ValueError("T3 project no longer matches the enrolled shared main")

    def check_workspace(self, trees, release, expected_main):
        self.check_identity()
        mains = [t for t in trees if t.get("branch") == "refs/heads/main"]
        if (len(mains) != 1 or Path(mains[0]["worktree"]) != self.root or mains[0]["HEAD"] != expected_main
                or git("symbolic-ref", "--no-recurse", "HEAD").strip() != "refs/heads/main"):
            raise ValueError("Shared main is not the unique enrolled checkout at the verified tip")
        landing.check_index(self.root)
        if git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
            raise landing.Deferred("Shared main has local edits")
        if self.path.resolve() != self.path:
            raise ValueError("Managed checkout path changed")
        if release is None:
            if os.path.lexists(self.path):
                raise ValueError("Managed checkout path was reused")
            return
        if release != self.path or not (release / ".git").is_file() or (release / ".git").is_symlink():
            raise ValueError("Managed path is no longer a linked checkout")
        common = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=release).strip()
        top = git("rev-parse", "--show-toplevel", cwd=release).strip()
        if Path(common).resolve() != self.root / ".git" or Path(top) != release:
            raise ValueError("Managed checkout belongs to another repository")
        registered = [t for t in trees if Path(t["worktree"]) == release]
        expected = "refs/heads/" + self.branch
        if (len(registered) != 1 or registered[0].get("branch") != expected
                or git("symbolic-ref", "--no-recurse", "HEAD", cwd=release).strip() != expected):
            raise ValueError("Managed checkout registration or branch changed")
        if "locked" in registered[0]:
            raise landing.Deferred("Managed checkout is locked")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("Expected --apply, one absolute checkout, its T3 owner and one exact topic receipt")


def publish():
    parser = Parser(allow_abbrev=False, add_help=False)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument("--release-checkout", type=Path, required=True)
    parser.add_argument("--t3-owner", required=True)
    parser.add_argument("receipts", nargs=1)
    args = parser.parse_args()
    publisher = Publisher(args)
    with server_epoch(publisher.home):
        landing.run(args, publisher)


def main():
    try:
        publish()
    except landing.GitError as error:
        # stderr may contain remote diagnostics, hook output or local file contents.
        if error.command in ("check-ref-format", "symbolic-ref", "merge-base", "remote"):
            return 1, f"Git could not verify the enrolled repository or branch evidence ({error.command})"
        return 75, f"Git could not complete {error.command}. Check the remote, checkout and locks."
    except landing.Deferred as error:
        return 75, str(error)
    except (OSError, sqlite3.OperationalError, subprocess.TimeoutExpired):
        return 75, "Cannot access publisher files, T3 state or Git. Retry when available."
    except ValueError as error:
        return 1, str(error)
    except (KeyError, TypeError, AttributeError, RuntimeError, sqlite3.Error):
        return 1, "Invalid or missing T3 enrollment, ownership or Git evidence"
    return 0, "Verified the reviewed commit on origin/main and confirmed local retirement"


if __name__ == "__main__":
    report(*main())
