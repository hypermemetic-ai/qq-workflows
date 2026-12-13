#!/usr/bin/env python3
"""Keep named inputs at their original study paths across supported archive moves."""
import argparse
from collections import deque
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

ROOT = Path.home() / "tmp/studies"
LOCK = Path("/run/qq-studies-archive.lock")
LOCK_OWNER = 0
INDEX = ".study-holds"
PENDING = ".studies-archive-hold"


def require(test, message):
    if not test:
        raise ValueError(message)


@contextmanager
def archive_lock():
    # Use the wrappers' inode. Never create an alternate lock, even after a reboot.
    fd = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        entry = os.fstat(fd)
        require(stat.S_ISREG(entry.st_mode) and entry.st_uid == LOCK_OWNER and entry.st_nlink == 1,
                "unexpected archive lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("archive busy, retry later") from exc
        require(os.path.samestat(entry, LOCK.lstat()), "archive lock replaced")
        yield
    finally:
        os.close(fd)


def directory(path):
    entry = path.lstat()
    require(stat.S_ISDIR(entry.st_mode) and entry.st_uid == os.getuid()
            and entry.st_dev == ROOT.stat().st_dev and path.resolve(strict=True) == path,
            f"expected a local owned directory without links: {path}")
    return [entry.st_dev, entry.st_ino]


def identity(name):
    require(name and not name.startswith(".") and "/" not in name and name.isprintable(),
            f"invalid study name {name!r}")
    pending = ROOT.parent / PENDING / name
    try:
        pending.lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError(f"archive recovery pending for {name}")
    return directory(ROOT / name)


def trace(inputs):
    """Keep intermediate directories, including those crossed before a '..'."""
    directory(ROOT)
    roots = {}
    for source in inputs:
        pending = deque(Path(source).relative_to(ROOT).parts)
        here = ROOT
        hops = 0
        while pending:
            part = pending.popleft()
            if part == "..":
                require(here != ROOT, f"path leaves the studies tree: {source}")
                here = here.parent
                continue
            if here == ROOT:
                roots[part] = identity(part)
            here = here / part
            entry = here.lstat()
            if stat.S_ISLNK(entry.st_mode):
                hops += 1
                require(hops <= 40, f"link loop or too many links: {source}")
                link = here.readlink()
                here = here.parent
                if link.is_absolute():
                    link = link.relative_to(ROOT)
                    here = ROOT
                pending.extendleft(reversed(link.parts))
            elif pending:
                require(stat.S_ISDIR(entry.st_mode), f"not a directory: {here}")
            else:
                require(stat.S_ISREG(entry.st_mode) or stat.S_ISDIR(entry.st_mode),
                        f"expected a file or directory: {here}")
        require(here != ROOT and here.samefile(source), f"input changed or invalid: {source}")
    return roots


def token(payload):
    return hashlib.sha256(payload).hexdigest()[:20]


def pairs(folder, record):
    for i, (name, expected) in enumerate(record["roots"].items()):
        require(identity(name) == expected, f"replaced study: {name}")
        yield folder / str(i), ROOT / name / (".study-hold-" + folder.name)


def verify(folder):
    require(re.fullmatch("[0-9a-f]{20}", folder.name), "invalid hold id")
    directory(ROOT / INDEX)
    directory(folder)
    head = folder / "0"
    entry = head.lstat()
    require(stat.S_ISREG(entry.st_mode) and entry.st_size <= 65536, "invalid hold record")
    data = head.read_bytes()
    require(token(data) == folder.name, "hold record changed")
    record = json.loads(data)
    notes = list(pairs(folder, record))
    require({a for a, b in notes} == set(folder.iterdir()), "unexpected or missing notes")
    for anchor, marker in notes:
        st = anchor.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 2
                and os.path.samestat(st, marker.lstat()) and anchor.read_bytes() == data,
                f"unverified hold: {marker}")
    return record, notes


def add(record):
    data = (json.dumps(record, sort_keys=True) + "\n").encode()
    require(len(data) <= 65536, "split this input list into smaller holds")
    index = ROOT / INDEX
    index.mkdir(mode=0o700, exist_ok=True)
    directory(index)
    folder = index / token(data)
    folder.mkdir(mode=0o700)
    created = []
    try:
        # Each pair alone excludes its study from selection and from the mover's
        # single/group external-link checks. The hidden sibling is never selected.
        for anchor, marker in pairs(folder, json.loads(data)):
            with anchor.open("xb") as f:
                st = os.fstat(f.fileno())
                created.append((anchor, st))
                os.fchmod(f.fileno(), 0o400)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.link(anchor, marker, follow_symlinks=False)
            created.append((marker, st))
        verify(folder)
        require(trace(record["inputs"]) == record["roots"], "input changed during hold")
    except BaseException:
        for path, st in reversed(created):
            if os.path.samestat(path.lstat(), st):
                path.unlink()
        folder.rmdir()
        raise
    return folder


def show(folder, record):
    print(folder.name, record["owner"], "until", record["until"], *record["roots"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Run on infer1. Pass the paths the reader opens, before resolving links. "
        "Each add prints an independent ID. Record it with the reader, check it on handoff "
        "and release it when no longer needed. This only excludes archive moves."
    ))
    actions = parser.add_subparsers(dest="action", required=True)
    for command in ("plan", "add"):
        p = actions.add_parser(command, help="trace study roots" if command == "plan"
                               else "hold all studies traversed by these paths")
        p.add_argument("inputs", nargs="+", type=Path, help="actual file or study directory")
        if command == "add":
            p.add_argument("--owner", required=True, help="consumer of these paths")
            p.add_argument("--until", required=True, help="condition for release")
    actions.add_parser("list", help="show active holds and release conditions")
    for command in ("check", "release"):
        actions.add_parser(command, help="verify one hold and its inputs" if command == "check"
                           else "remove just this hold's verified notes").add_argument("id")

    args = parser.parse_args()
    try:
        require(os.getuid() != 0, "run as the study owner")
        directory(ROOT)
        if args.action == "plan":
            print(*trace([p.absolute() for p in args.inputs]), sep="\n")
            return
        with archive_lock():
            index = ROOT / INDEX
            if args.action == "add":
                inputs = [str(p.absolute()) for p in args.inputs]
                record = dict(inputs=inputs, roots=trace(inputs), owner=args.owner, until=args.until,
                              claim=secrets.token_hex(16))
                require(all(s.strip() and s.isprintable() for s in (args.owner, args.until)),
                        "supply a consumer and release condition")
                folder = add(record)
                show(folder, record)
            elif args.action == "list":
                if os.path.lexists(index):
                    directory(index)
                    errors = []
                    for folder in sorted(index.iterdir()):
                        try:
                            show(folder, verify(folder)[0])
                        except (ValueError, OSError) as exc:
                            errors.append(f"{folder.name}: {exc}")
                    require(not errors, "\n".join(errors))
            else:
                require(re.fullmatch("[0-9a-f]{20}", args.id), "invalid hold id")
                folder = index / args.id
                record, notes = verify(folder)
                if args.action == "check":
                    require(trace(record["inputs"]) == record["roots"], "inputs changed, review hold")
                    show(folder, record)
                else:
                    # The consumer may already have removed its inputs. Release
                    # by the original verified pairs, never by tracing new paths.
                    for anchor, marker in reversed(notes):
                        marker.unlink()
                        anchor.unlink()
                    folder.rmdir()
                    print("released", args.id)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(f"{exc}. Hold state unconfirmed. Check before relying on it.")


if __name__ == "__main__":
    main()
