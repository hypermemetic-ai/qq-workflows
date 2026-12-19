#!/usr/bin/env python3
"""Preview or finish released local t3/ topics after their exact commits reach main."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys


def git(*args, cwd=None, input=None):
    p = subprocess.run(["git", "--no-optional-locks", *args], cwd=cwd, input=input,
                       text=True, capture_output=True, timeout=45,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if p.returncode:
        raise ValueError(p.stderr.strip() or f"git {args[0]} declined")
    return p.stdout


def worktrees():
    trees = []
    for record in git("worktree", "list", "--porcelain", "-z").strip("\0").split("\0\0"):
        tree = {}
        for field in record.split("\0"):
            key, _, value = field.partition(" ")
            tree[key] = value
        trees.append(tree)
    return trees


def inside(path, directory):
    return path == directory or directory in path.parents


def check_consumers(topics, trees, release):
    # In T3, an open thread can own a branch even after its directory disappeared.
    home = Path(os.environ.get("T3CODE_HOME", Path.home() / ".t3"))
    db = home / "userdata/statev2.sqlite"
    if not db.is_file():
        if home.exists() or "T3CODE_HOME" in os.environ:
            raise ValueError("Cannot check T3 consumers")
        return
    paths = {Path(t["worktree"]).resolve() for t in trees}
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        projects = set()
        for project, root in conn.execute("SELECT project_id, workspace_root FROM projection_projects WHERE deleted_at IS NULL"):
            path = Path(root).resolve()
            if release and inside(path, release):
                raise ValueError("Checkout contains a registered project")
            if path in paths:
                projects.add(project)
        live = " WHERE deleted_at IS NULL AND archived_at IS NULL"
        threads = list(conn.execute("SELECT project_id, branch, worktree_path FROM projection_threads" + live))
        for project, payload in conn.execute("SELECT project_id, payload_json FROM orchestration_v2_projection_threads" + live):
            thread = json.loads(payload)
            threads.append((project, thread.get("branch"), thread.get("worktreePath")))
        for project, branch, path in threads:
            checkout = Path(path).resolve() if path else None
            if branch in topics and (project in projects or checkout in paths):
                raise ValueError(f"An open T3 thread uses {branch}")
            if release and checkout and inside(checkout, release):
                raise ValueError("An open T3 thread uses the checkout")


def raise_walk_error(error):
    raise error


def check_checkout(path, oid):
    if git("rev-parse", "HEAD", cwd=path).strip() != oid:
        raise ValueError("Released checkout moved")
    if git("status", "--porcelain", "--untracked-files=all", "--ignored", "--ignore-submodules=none", cwd=path):
        raise ValueError("Released checkout contains changed, untracked or ignored files")
    for directory, children, files in os.walk(path, onerror=raise_walk_error):
        if Path(directory) != path and (".git" in children or ".git" in files):
            raise ValueError("Released checkout contains a nested Git repository")
    # A normal status can hide local edits when either of these index flags is set.
    entries = git("ls-files", "-v", "-z", cwd=path).split("\0")
    if any(e and (e[0].islower() or e.startswith("S ")) for e in entries):
        raise ValueError("Released checkout has hidden index entries")


def check_usage(topics, release):
    trees = worktrees()
    attached = {t.get("branch", "").removeprefix("refs/heads/"): t for t in trees if "branch" in t}
    check_consumers(topics, trees, release)
    for row in git("for-each-ref", "--format=%(upstream)", "refs/heads").splitlines():
        if row.startswith("refs/heads/") and row.removeprefix("refs/heads/") in topics:
            raise ValueError(f"A local branch still tracks {row}")
    for name in topics:
        tree = attached.get(name)
        if tree and (release is None or Path(tree["worktree"]).resolve() != release):
            raise ValueError(f"{name} is checked out")
    if release:
        name, oid = next(iter(topics.items()))
        tree = attached.get(name)
        if not tree or "locked" in tree or "prunable" in tree or Path(tree["worktree"]).resolve() != release:
            raise ValueError("Released path is not the named topic's unlocked checkout")
        check_checkout(release, oid)
    # Rebases, bisects and merge operations can depend on a branch while detached.
    for tree in trees:
        path = Path(tree["worktree"])
        if not path.is_dir():
            raise ValueError("A registered checkout is unavailable")
        admin = Path(git("rev-parse", "--absolute-git-dir", cwd=path).strip())
        if any((admin / marker).exists() for marker in ("rebase-merge", "rebase-apply", "BISECT_START", "MERGE_HEAD", "sequencer", "CHERRY_PICK_HEAD", "REVERT_HEAD")):
            raise ValueError(f"A Git operation is in progress in {path}")


def remote_heads():
    return {ref: sha for sha, ref in (row.split("\t") for row in git("ls-remote", "--heads", "origin").splitlines())}


def stale_tracking_refs(topics, target):
    mapping = [s for s in git("config", "--list").splitlines() if s.startswith("remote.origin.fetch=")]
    standard = "refs/heads/*:refs/remotes/origin/*"
    if mapping not in (["remote.origin.fetch=" + standard], ["remote.origin.fetch=+" + standard]):
        return {}
    tracked_by_others = set()
    for line in git("for-each-ref", "--format=%(refname:short)%09%(upstream)", "refs/heads").splitlines():
        name, upstream = line.split("\t")
        if name not in topics:
            tracked_by_others.add(upstream)
    stale = {}
    for line in git("for-each-ref", "--merged=" + target, "--format=%(refname)%09%(objectname)%09%(symref)", "refs/remotes/origin").splitlines():
        ref, oid, symbolic = line.split("\t")
        if not symbolic and ref.removeprefix("refs/remotes/origin/") in topics and ref not in tracked_by_others:
            stale[ref] = oid
    return stale


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", metavar="BRANCH=FULL_SHA", nargs="+")
    parser.add_argument("--apply", action="store_true", help="fast-forward shared main and retire these local topics")
    parser.add_argument("--release-checkout", type=Path, help="an explicitly released disposable checkout you own exclusively, for one topic")
    args = parser.parse_args()
    if git("symbolic-ref", "--short", "HEAD").strip() != "main":
        raise ValueError("Run from the shared main checkout")
    topics = {}
    for receipt in args.receipts:
        name, sep, sha = receipt.partition("=")
        if not sep or not name.startswith("t3/") or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha) or name in topics:
            raise ValueError("Expected a unique t3/ topic and its full commit SHA")
        git("check-ref-format", "refs/heads/" + name)
        topics[name] = sha
    release = args.release_checkout.resolve() if args.release_checkout else None
    t3 = Path(os.environ.get("T3CODE_HOME", Path.home() / ".t3")).resolve()
    if release and (inside(release, t3 / "worktrees") or inside(release, (Path.home() / "tmp/studies").resolve())):
        raise ValueError("Use the owning service to release a managed worktree or study")
    if release and len(topics) != 1:
        raise ValueError("Release one owned checkout at a time")
    heads = remote_heads()
    main_ref = "refs/heads/main"
    target = heads[main_ref]
    old_main = git("rev-parse", main_ref).strip()
    if args.apply and old_main != target:
        git("fetch", "--no-tags", "--no-recurse-submodules", "origin", main_ref)
    git("merge-base", "--is-ancestor", old_main, target)
    present = dict(line.split("\t") for line in git("for-each-ref", "--format=%(refname)%09%(objectname)", "refs/heads").splitlines())
    for name, oid in topics.items():
        ref = "refs/heads/" + name
        if ref in heads or present.get(ref, oid) != oid:
            raise ValueError(f"{name} still exists on origin or has moved")
        git("merge-base", "--is-ancestor", oid, target)
    absent = set(topics) - {ref.removeprefix("refs/heads/") for ref in present}
    if release and not release.exists():
        release = None  # A previous run may have released it before retiring the ref.
    check_usage(topics, release)
    stale = stale_tracking_refs(topics, target)
    if not args.apply:
        print(f"{len(topics) - len(absent)} eligible local topics, {len(absent)} already absent, {len(stale)} unused cached origin refs")
        return
    if old_main != target:
        if git("status", "--porcelain", "--untracked-files=normal"):
            raise ValueError("Shared main has local edits")
        git("merge", "--ff-only", "--no-overwrite-ignore", target)
    latest_heads = remote_heads()
    if latest_heads.get(main_ref) != target or any("refs/heads/" + name in latest_heads for name in topics):
        raise ValueError("Remote branches changed during preflight. Retry with the same receipts.")
    check_usage(topics, release)
    if release:
        git("worktree", "remove", "--", str(release))
    check_usage(topics, None)
    commands = ["start", f"verify {main_ref} {target}"]
    for name, oid in topics.items():
        ref = "refs/heads/" + name
        commands.append(f"verify {ref} {'0' * len(oid)}" if name in absent else f"delete {ref} {oid}")
    for ref, oid in stale_tracking_refs(topics, target).items():
        if stale.get(ref) == oid:
            commands.append(f"delete {ref} {oid}")
    git("update-ref", "--no-deref", "--stdin", input="\n".join([*commands, "prepare", "commit", ""]))
    # update-ref compares commit IDs atomically. Remove only retired names' local
    # branch configuration, as git branch -d would. A retry can finish this step.
    keys = git("config", "--local", "--name-only", "--list").splitlines()
    for name in topics:
        if git("for-each-ref", "--format=%(refname)", "refs/heads/" + name).strip():
            continue
        if any(key.startswith("branch." + name + ".") and "." not in key[len("branch." + name + "."):] for key in keys):
            git("config", "--local", "--remove-section", "branch." + name)
    print(f"Verified main {target}, retired {len(topics) - len(absent)} local topics, {len(absent)} already absent")


if __name__ == "__main__":
    try:
        run()
    except (KeyError, ValueError, OSError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
