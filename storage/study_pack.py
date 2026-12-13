#!/usr/bin/env python3
"""Save named, finished trial packs together, or recover their native files."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile


def inventory(packs):
    """Only flat, independent inputs. Never traverse a linked study or a kit."""
    files = {}
    names = set()
    for pack in packs:
        if (not pack.name or ".." in pack.parts or pack.absolute() != pack.resolve(strict=True)
                or not pack.is_dir() or pack.name in names):
            raise ValueError(f"expected a distinct, unlinked pack directory: {pack}")
        names.add(pack.name)
        children = sorted(pack.iterdir())
        if not children:
            raise ValueError(f"empty pack: {pack}")
        for path in children:
            s = path.lstat()
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                raise ValueError(f"expected a single-link regular file: {path}")
            files[f"{pack.name}/{path.name}"] = (
                path, s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
            )
    if not files:
        raise ValueError("no packs supplied")
    return files


def encode(files, output):
    # Nearby packs can share long runs even when a change shifts their offsets.
    cmd = ["zstd", "-q", "--single-thread", "--long=27", "-1", "-c"]
    sums = {}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=output) as proc:
        with proc.stdin, tarfile.open(fileobj=proc.stdin, mode="w|") as tar:
            for name, (path, device, inode, size, *_) in files.items():
                member = tarfile.TarInfo(name)
                member.size, member.mode = size, 0o600
                with open(path, "rb", opener=no_links) as f:
                    actual = os.fstat(f.fileno())
                    if (device, inode) != (actual.st_dev, actual.st_ino):
                        raise ValueError(f"input replaced: {path}")
                    tar.addfile(member, f)
                    f.seek(0)
                    sums[name] = hashlib.file_digest(f, "sha256").hexdigest()
            data = json.dumps(sums, sort_keys=True).encode()
            member = tarfile.TarInfo("sha256.json")
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    check(proc)
    return sums


def no_links(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def check(proc):
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, proc.args)


def decode(archive, destination=None):
    """Stream both verification and recovery. Extract no links or archive paths."""
    sums = {}
    manifest = None
    with subprocess.Popen(["zstd", "-qdc", "--", archive], stdout=subprocess.PIPE) as proc:
        with proc.stdout, tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                name = member.name
                if not member.isreg() or name in sums or manifest is not None:
                    raise ValueError(f"unexpected archive entry: {name}")
                with tar.extractfile(member) as src:
                    if name == "sha256.json":
                        manifest = json.load(src)
                        continue
                    parts = name.split("/")
                    if len(parts) != 2 or any(v in ("", ".", "..") for v in parts):
                        raise ValueError(f"invalid pack member: {name}")
                    if destination is None:
                        sha = hashlib.file_digest(src, "sha256")
                    else:
                        sha = hashlib.sha256()
                        path = destination.joinpath(*parts)
                        path.parent.mkdir(mode=0o700, exist_ok=True)
                        with path.open("xb") as out:
                            while block := src.read(1024 * 1024):
                                sha.update(block)
                                out.write(block)
                    sums[name] = sha.hexdigest()
            # Consume the frame checksum even when tar reached its end markers.
            while proc.stdout.read(1024 * 1024):
                pass
    check(proc)
    if not sums or manifest != sums:
        raise ValueError("archive does not match its SHA-256 manifest")
    return sums


def save(archive, packs):
    packs = list(packs)
    files = inventory(packs)
    if os.path.lexists(archive) or any(archive.parent.resolve() == p.resolve() for p in packs):
        raise ValueError(f"choose a new archive outside the input packs: {archive}")
    with tempfile.NamedTemporaryFile(dir=archive.parent) as tmp:
        sums = encode(files, tmp)
        os.fsync(tmp.fileno())
        if decode(tmp.name) != sums or inventory(packs) != files:
            raise ValueError("inputs changed during save")
        os.link(tmp.name, archive)  # Publish only verified bytes. Never replace a file.
    directory = os.open(archive.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return sum(row[3] for row in files.values()), archive.stat().st_size


def restore(archive, destination):
    destination.mkdir(mode=0o700)
    try:
        return decode(archive, destination)
    except BaseException:
        shutil.rmtree(destination)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    add = sub.add_parser("save")
    add.add_argument("archive", type=Path)
    add.add_argument("packs", type=Path, nargs="+")
    get = sub.add_parser("restore")
    get.add_argument("archive", type=Path)
    get.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.action == "save":
        raw, stored = save(args.archive, args.packs)
        print(f"Verified {len(args.packs)} packs, {raw} source bytes, {stored} archived bytes. Sources retained.")
    else:
        print(f"Verified {len(restore(args.archive, args.directory))} restored files.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError, tarfile.TarError, subprocess.SubprocessError) as exc:
        sys.exit(f"study-pack: {exc}")
