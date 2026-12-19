#!/usr/bin/env python3
"""Preview or finish released local t3/ topics after their exact commits reach main."""
import argparse
from contextlib import closing, contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading


def git(*args, cwd=None, input=None, refusal=None):
    p = subprocess.run(["git", "--no-optional-locks", "--no-replace-objects", *args], cwd=cwd,
                       input=input.encode("utf-8") if input is not None else None, capture_output=True, timeout=45,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", errors="replace").strip() or refusal or f"git {args[0]} declined")
    return p.stdout.decode("utf-8", errors="surrogateescape")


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
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        projects = set()
        for project, root in conn.execute("SELECT project_id, workspace_root FROM projection_projects WHERE deleted_at IS NULL"):
            path = Path(root).resolve()
            if release and inside(path, release):
                raise ValueError("Checkout contains a registered project")
            if any(inside(path, worktree) for worktree in paths):
                projects.add(project)
        live = " WHERE deleted_at IS NULL AND archived_at IS NULL"
        threads = list(conn.execute("SELECT project_id, branch, worktree_path FROM projection_threads" + live))
        for project, payload in conn.execute("SELECT project_id, payload_json FROM orchestration_v2_projection_threads" + live):
            thread = json.loads(payload)
            threads.append((project, thread.get("branch"), thread.get("worktreePath")))
        for project, branch, path in threads:
            checkout = Path(path).resolve() if path else None
            if branch in topics and (project in projects or (checkout and any(inside(checkout, p) for p in paths))):
                raise ValueError(f"An open T3 thread uses {branch}")
            if release and checkout and inside(checkout, release):
                raise ValueError("An open T3 thread uses the checkout")


def raise_walk_error(error):
    raise error


def check_checkout(path, oid):
    if git("rev-parse", "HEAD", cwd=path).strip() != oid:
        raise ValueError("Released checkout moved")
    private_refs = git("for-each-ref", "--format=%(refname)", "refs/worktree", "refs/rewritten", "refs/bisect", cwd=path).splitlines()
    if private_refs:
        raise ValueError(f"Released checkout owns a private Git reference: {private_refs[0]}")
    for directory, children, files in os.walk(path, onerror=raise_walk_error):
        if Path(directory) != path and (".git" in children or ".git" in files):
            raise ValueError("Released checkout contains a nested Git repository")
    # A normal status can hide local edits when either of these index flags is set.
    entries = git("ls-files", "-v", "-z", cwd=path).split("\0")
    if any(e and (e[0].islower() or e.startswith("S ")) for e in entries):
        raise ValueError("Released checkout has hidden index entries")
    if git("status", "--porcelain", "--untracked-files=all", "--ignored", "--ignore-submodules=none", cwd=path):
        raise ValueError("Released checkout contains changed, untracked or ignored files")


def check_usage(topics, release):
    trees = worktrees()
    check_consumers(topics, trees, release)
    topic_refs = {"refs/heads/" + name for name in topics}
    for row in git("for-each-ref", "--format=%(refname)%09%(symref)%09%(upstream)").splitlines():
        ref, alias_target, upstream = row.split("\t")
        if ref in topic_refs and alias_target:
            raise ValueError(f"Topic name is a symbolic reference: {ref}")
        if alias_target in topic_refs or upstream in topic_refs:
            raise ValueError(f"Another reference still uses a requested topic: {ref}")
    matches = [t for t in trees if t.get("branch") in topic_refs]
    for tree in matches:
        if release is None or Path(tree["worktree"]).resolve() != release:
            raise ValueError(f"{tree['branch']} is checked out at {tree['worktree']}")
    if release:
        if len(matches) != 1 or "locked" in matches[0] or "prunable" in matches[0]:
            raise ValueError("Released path is not the named topic's unlocked checkout")
        check_checkout(release, next(iter(topics.values())))
    # Rebases, bisects and merge operations can depend on a branch while detached.
    for tree in trees:
        path = Path(tree["worktree"])
        if not path.is_dir():
            raise ValueError("A registered checkout is unavailable")
        admin = Path(git("rev-parse", "--absolute-git-dir", cwd=path).strip())
        if any((admin / marker).exists() for marker in ("rebase-merge", "rebase-apply", "BISECT_START", "sequencer")):
            raise ValueError(f"A Git operation may hold another branch in {path}")
        for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
            head = admin / marker
            if head.exists() and (tree.get("branch") in topic_refs | {"refs/heads/main", None}
                                  or not set(head.read_text().splitlines()).isdisjoint(topics.values())):
                raise ValueError(f"A Git operation still uses a requested branch or commit in {path}")


def remote_heads():
    return {ref: sha for sha, ref in (row.split("\t") for row in git("ls-remote", "--heads", "origin").splitlines())}


def standard_origin_mapping():
    mapping = [s for s in git("config", "--list").splitlines() if s.startswith("remote.origin.fetch=")]
    standard = "refs/heads/*:refs/remotes/origin/*"
    return mapping in (["remote.origin.fetch=" + standard], ["remote.origin.fetch=+" + standard])


def tracking_refs(topics, target):
    refs = {"refs/remotes/origin/" + name for name in topics}
    used = {}
    cached = {}
    for row in git("for-each-ref", "--format=%(refname)%09%(objectname)%09%(upstream)%09%(symref)").splitlines():
        ref, oid, upstream, alias = row.split("\t")
        if ref in refs:
            cached[ref] = oid, alias
        if ref.removeprefix("refs/heads/") not in topics:
            for dependency in (upstream, alias):
                if dependency in refs:
                    used[dependency] = ref
    if not cached:
        return {}, {}
    ordinary_mapping = standard_origin_mapping()
    integrated = set(git("for-each-ref", "--merged=" + target, "--format=%(refname)", "refs/remotes/origin").splitlines())
    eligible, kept = {}, {}
    for ref, (oid, alias) in cached.items():
        if not ordinary_mapping:
            kept[ref] = "custom origin fetch mapping"
        elif alias:
            kept[ref] = f"symbolic reference to {alias}"
        elif ref in used:
            kept[ref] = f"used by {used[ref]}"
        elif ref not in integrated:
            kept[ref] = "cached commit is outside origin/main"
        else:
            eligible[ref] = oid
    return eligible, kept


def report_kept(refs):
    for ref, reason in sorted(refs.items()):
        print(f"Kept {ref}: {reason}", flush=True)


def clean_retired_config(topics, absent):
    keys = git("config", "--local", "--name-only", "--list").splitlines()
    configured = {key.removeprefix("branch.").rpartition(".")[0] for key in keys if key.startswith("branch.")}
    for name in sorted(configured & absent):
        print(f"Kept config for {name}: the branch was already absent when this run started", flush=True)
    retired = (configured & topics.keys()) - absent
    if not retired:
        return

    # A ref can be recreated between the deletion and config cleanup. Let Git
    # reserve the absent names while editing config so a new branch keeps its settings.
    with subprocess.Popen(["git", "update-ref", "--stdin"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as txn:
        watchdog = threading.Timer(45, txn.kill)
        watchdog.start()
        try:
            checks = [f"verify refs/heads/{name} {'0' * len(topics[name])}" for name in retired]
            txn.stdin.write("\n".join(["start", *checks, "prepare", ""]).encode("utf-8"))
            txn.stdin.flush()
            if txn.stdout.readline().strip() != b"start: ok" or txn.stdout.readline().strip() != b"prepare: ok":
                raise ValueError("Refs retired; kept branch config because the absent names could not be reserved")
            watchdog.cancel()
            for name in sorted(retired):
                git("config", "--local", "--remove-section", "branch." + name)
            _, error = txn.communicate(b"commit\n", timeout=45)
            if txn.returncode:
                raise ValueError(error.decode("utf-8", errors="replace").strip() or "Branch config reservation ended unexpectedly")
        finally:
            watchdog.cancel()
            if txn.poll() is None:
                txn.kill()
                txn.wait()


@contextmanager
def finish_lock(common):
    # Serialize invocations on this clone. Other tools need the workspace owner's lease.
    with (common / "workflows-finish.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Another finish operation may be active; retry after it exits") from error
        yield


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", metavar="BRANCH=FULL_SHA", nargs="+")
    parser.add_argument("--apply", action="store_true", help="fast-forward shared main and retire these local topics")
    parser.add_argument("--release-checkout", type=Path, help="an explicitly released disposable checkout you own exclusively, for one topic")
    args = parser.parse_args()
    for variable in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                     "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE"):
        if os.environ.get(variable):
            raise ValueError(f"{variable} overrides checkout evidence. Run from the shared main checkout without it.")
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    grafts = common / "info/grafts"
    if grafts.exists() and any(line.strip() and not line.lstrip().startswith(b"#") for line in grafts.read_bytes().splitlines()):
        raise ValueError("Local Git grafts override commit ancestry")
    with finish_lock(common) if args.apply else nullcontext():
        finish(args)


def finish(args):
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
    if release:
        original = Path(os.path.abspath(args.release_checkout))
        for owned in (t3 / "worktrees", Path.home() / "tmp/studies"):
            if inside(original, owned) or inside(release, owned.resolve()) or inside(owned.resolve(), release):
                raise ValueError("Use the owning service to release a managed worktree or study")
    if release and len(topics) != 1:
        raise ValueError("Release one owned checkout at a time")
    heads = remote_heads()
    main_ref = "refs/heads/main"
    target = heads[main_ref]
    old_main = git("rev-parse", main_ref).strip()
    if old_main != target:
        # Preview needs the same commit graph as apply. Fetch objects without moving refs.
        git("fetch", "--no-write-fetch-head", "--refmap=", "--no-prune", "--no-prune-tags", "--no-auto-maintenance", "--no-tags", "--no-recurse-submodules", "origin", main_ref)
        if git("status", "--porcelain", "--untracked-files=normal"):
            raise ValueError("Shared main has local edits")
    git("merge-base", "--is-ancestor", old_main, target, refusal="Shared main cannot fast-forward to origin/main")
    present = dict(line.split("\t") for line in git("for-each-ref", "--format=%(refname)%09%(objectname)", "refs/heads").splitlines())
    for name, oid in topics.items():
        git("merge-base", "--is-ancestor", oid, target,
            refusal=f"Reviewed commit {oid} for {name} has not landed on origin/main")
    if args.apply:
        print(f"Confirmed {len(topics)} reviewed topic tip(s) on origin/main at {target}", flush=True)
    for name, oid in topics.items():
        ref = "refs/heads/" + name
        if ref in heads:
            raise ValueError(f"Kept {name}: the branch still exists on origin")
        if ref in present and present[ref] != oid:
            raise ValueError(f"Kept {name}: its local tip moved from {oid} to {present[ref]}")
    absent = set(topics) - {ref.removeprefix("refs/heads/") for ref in present}
    if release and not release.exists():
        release = None  # A previous run may have released it before retiring the ref.
    check_usage(topics, release)
    stale, kept = tracking_refs(topics, target)
    if not args.apply:
        report_kept(kept)
        print(f"{len(topics) - len(absent)} eligible local topics, {len(absent)} already absent, {len(stale)} unused cached origin refs")
        return
    if old_main != target:
        if git("symbolic-ref", "HEAD").strip() != main_ref or git("rev-parse", main_ref).strip() != old_main:
            raise ValueError("Shared checkout moved during preflight")
        git("merge", "--ff-only", "--no-overwrite-ignore", target)
        print(f"Advanced shared main to {target}", flush=True)
    latest_heads = remote_heads()
    if latest_heads.get(main_ref) != target or any("refs/heads/" + name in latest_heads for name in topics):
        raise ValueError("Remote branches changed during preflight. Retry with the same receipts.")
    check_usage(topics, release)
    if release:
        # The caller owns the released checkout. Check its files again after scanning other consumers.
        check_checkout(release, next(iter(topics.values())))
        git("worktree", "remove", "--", str(release))
        print(f"Released checkout {release}", flush=True)
    commands = ["start", f"verify {main_ref} {target}"]
    # Keep the usual local view of origin/main current without applying arbitrary fetch mappings.
    if standard_origin_mapping():
        tracking_main = "refs/remotes/origin/main"
        for line in git("for-each-ref", "--merged=" + target, "--format=%(refname)%09%(objectname)%09%(symref)", tracking_main).splitlines():
            ref, oid, alias = line.split("\t")
            if ref == tracking_main and not alias and oid != target:
                commands.append(f"update {ref} {target} {oid}")
    for name, oid in topics.items():
        ref = "refs/heads/" + name
        commands.append(f"verify {ref} {'0' * len(oid)}" if name in absent else f"delete {ref} {oid}")
    eligible, kept = tracking_refs(topics, target)
    for ref, oid in eligible.items():
        if stale.get(ref) == oid:
            commands.append(f"delete {ref} {oid}")
        else:
            kept[ref] = "reference changed after preflight"
    report_kept(kept)
    check_usage(topics, None)
    git("update-ref", "--no-deref", "--stdin", input="\n".join([*commands, "prepare", "commit", ""]))
    print(f"Verified main {target}, retired {len(topics) - len(absent)} local topics, {len(absent)} already absent", flush=True)
    clean_retired_config(topics, absent)
    remaining = set(git("for-each-ref", "--format=%(refname)", "refs/heads").splitlines())
    for name in topics:
        if "refs/heads/" + name in remaining:
            raise ValueError(f"{name} was recreated during cleanup; kept the new branch")
    if release and release.exists():
        raise ValueError("Released checkout path was recreated during cleanup")


if __name__ == "__main__":
    try:
        run()
    except (KeyError, ValueError, OSError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
