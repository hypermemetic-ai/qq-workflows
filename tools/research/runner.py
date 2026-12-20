"""Private Linux backend for T3 planning research. One JSON request per invocation.

T3 authenticates the planning phase, owner and project on every request.
The controller serializes operations on the owner directory. A user service
(--watch) owns each queued job and its bounded logs across server restarts.
Only the allocated worker (--execute) can start the offline command.
"""
import contextlib
import ctypes
import errno
import fcntl
import hashlib
import itertools
import json
import os
from pathlib import Path
import pwd
import re
import resource
import secrets
import select
import selectors
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

HOME = Path(pwd.getpwuid(os.geteuid()).pw_dir)
BASE = HOME / "tmp/workflows-research"
KEPT = HOME / ".local/share/workflows-research"
STUDIES = HOME / "tmp/studies"
ASSETS = HOME / "projects/3sen/assets"
BIN = HOME / ".local/bin"
RUNNER = ["/usr/bin/python3", "-IB", str(Path(__file__).resolve())]
OWNER = re.compile(r"wf-pilot-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
JOB = re.compile(r"[0-9a-f]{32}")
LIMIT = 2048 << 20
MAX_FILES = 50000
MAX_KEPT = 256
KEPT_LIMIT = 2048 << 20
PACKAGE_LIMIT = 16 << 30
PACKAGE_FILES = 100000
# Include filesystem block rounding, directories and inode overhead.
PACKAGE_MIB = (PACKAGE_LIMIT >> 20) + 1024
TAIL = 32768
ACTIVE = ("queued", "running")
DATA = set("""blend blend1 glb gltf bin fbx obj mtl stl ply dae usd usdz usda usdc
    mesh tex bvh npy npz safetensors onnx png jpg jpeg webp gif exr tiff bmp svg
    mp4 mov mkv webm wav ogg mp3 flac json jsonl csv tsv txt md toml yaml yml
    py rs wgsl motion rig anim cast dat sha256""".split())
COMPRESSED_DATA = (".mesh.z", ".tex.z", ".obj.gz", ".target.gz", ".motion.gz",
                   ".json.gz", ".json.zst")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private(path):
    path.mkdir(mode=0o700, exist_ok=True)
    s = path.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & 0o077,
            "Expected an owner-only directory")
    return path


@contextlib.contextmanager
def locked(path, mode=fcntl.LOCK_EX, *, missing_ok=False):
    with contextlib.ExitStack() as stack:
        try:
            fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            fcntl.flock(fd, mode)
            current = os.path.samestat(os.fstat(fd), path.lstat())
        except FileNotFoundError:
            if not missing_ok:
                raise
            current = False
        require(current or missing_ok, "Workspace changed")
        yield fd if current else None


def publish(path, data):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text())


def relative(path, root, *, hidden=False):
    p = Path(path)
    if p.is_absolute():
        p = p.relative_to(root)
    require(".." not in p.parts and len(p.parts) <= 64 and
            all(part.isprintable() and (hidden or not part.startswith(".")) for part in p.parts),
            "Unsafe path")
    return p


@contextlib.contextmanager
def opened(root, path, *, allow_hardlinks=False):
    """Walk by descriptor. Never follow a link or block on a FIFO, even on replacement."""
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.dup(root) if isinstance(root, int) else os.open("/", flags)
    try:
        if not isinstance(root, int):
            for part in root.relative_to("/").parts:
                child = os.open(part, flags | os.O_PATH, dir_fd=fd)
                os.close(fd)
                fd = child
        device = os.fstat(fd).st_dev
        for part in path.parts:
            child = os.open(part, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            s = os.fstat(fd)
            require(s.st_dev == device and (stat.S_ISDIR(s.st_mode) or
                    (stat.S_ISREG(s.st_mode) and (allow_hardlinks or s.st_nlink == 1))), "Expected local data")
        readable = os.open(f"/proc/self/fd/{fd}", os.O_RDONLY | os.O_NONBLOCK)
        os.close(fd)
        fd = readable
        yield fd
    finally:
        os.close(fd)


def check_name(name):
    require(name in ("tokenizer.json", "tokenizer_config.json") or not re.search(
        r"(?i)(credential|password|secret|token|id_(rsa|ed25519|dsa|ecdsa)|"
        r"auth\.json$|private.key|\.(pem|key|p12|pfx|kdbx)$)", name), "Sensitive filename")


def snapshot(fd, dest, budget, *, data_only=False, depth=0):
    s = os.fstat(fd)
    check_name(dest.name)
    budget[1] -= 1
    require(budget[1] >= 0 and depth <= 64, "Too many files or levels")
    if stat.S_ISDIR(s.st_mode):
        dest.mkdir()
        with os.scandir(fd) as entries:
            for entry in entries:
                name = relative(entry.name, None)
                with opened(fd, name) as child:
                    snapshot(child, dest / name, budget, data_only=data_only, depth=depth + 1)
        return
    if data_only and dest.suffix.lower()[1:] not in DATA:
        require(dest.name.lower().endswith(COMPRESSED_DATA), "Unsupported input type")
        check_name(dest.stem)  # Compression must not hide a sensitive name like auth.json.
    budget[0] -= s.st_size
    require(budget[0] >= 0, "Snapshot too large")
    write_file(fd, dest, s.st_size)


def write_file(fd, dest, remaining):
    with dest.open("xb") as out:
        while remaining:
            chunk = os.read(fd, min(remaining, 1 << 20))
            require(chunk, "Source changed during copy")
            out.write(chunk)
            remaining -= len(chunk)


def hold(lock, *args):
    # Keep the control lock until the helper exits even if the caller dies.
    result = subprocess.run([BIN / "qq-study-hold", *args], capture_output=True, text=True,
                            pass_fds=(lock,))
    require(result.returncode == 0, "Study hold " + args[0] + " failed")
    return result.stdout


def recover_hold(space, lock):
    journal = space / "control/hold"
    if not journal.exists():
        return
    record = read(journal)
    # An interruption can also occur between add and saving the ID, or
    # between release and removing the journal. Match only our unique claim.
    claim = record["owner"]
    require(re.fullmatch(re.escape(space.name) + r"-[a-f0-9]{32}", claim), "Invalid hold owner")
    for line in hold(lock, "list").splitlines():
        fields = line.split()
        if fields[1:3] == [claim, "until"]:
            token = fields[0]
            require(record.get("id", token) == token, "Study hold changed")
            hold(lock, "release", token)
    journal.unlink()


@contextlib.contextmanager
def study_hold(space, source, lock):
    journal = space / "control/hold"
    claim = space.name + "-" + secrets.token_hex(16)
    publish(journal, {"owner": claim})
    token = hold(lock, "add", "--owner", claim, "--until", "private snapshot finished", source).split()[0]
    try:
        publish(journal, {"owner": claim, "id": token})
        yield
    finally:
        hold(lock, "release", token)
        journal.unlink()


def workspace_tree(root, dest=None):
    """Measure or checkpoint a quiescent tree without dereferencing links.

    Don't transfer special files, extended attributes or privileged mode bits
    to the host. Bound sparse files and hard-link expansion before copying.
    """
    size = count = 0

    def visit(fd, dst, depth):
        nonlocal size, count
        require(depth <= 64, "Workspace too deep")
        with os.scandir(fd) as entries:
            for entry in entries:
                target = dst / entry.name if dst else None
                count += 1
                require(count <= MAX_FILES, "Too many workspace files")
                if entry.is_symlink():
                    link = os.readlink(entry.name, dir_fd=fd)
                    size += len(os.fsencode(link))
                    if target:
                        target.symlink_to(link)
                    continue
                with opened(fd, Path(entry.name), allow_hardlinks=True) as src:
                    info = os.fstat(src)
                    if stat.S_ISDIR(info.st_mode):
                        if target:
                            target.mkdir()
                        visit(src, target, depth + 1)
                    else:
                        size += info.st_size
                        require(size <= LIMIT, "Workspace limit exceeded")
                        if target:
                            write_file(src, target, info.st_size)
                            if info.st_mode & 0o111:
                                target.chmod(0o700)

    with opened(root, Path(".")) as fd:
        visit(fd, dest, 0)
    require(size <= LIMIT, "Workspace limit exceeded")
    return size, count


def input_source(root, checkout, raw):
    source = Path(raw)
    require(str(source) == raw, "Expected a canonical input path")
    trusted = root in (ASSETS.parent, checkout)
    if source.is_relative_to(STUDIES):
        require(trusted, "Study outside project")
        p = relative(source, STUDIES)
        require(len(p.parts) > 1 and
                re.match(r"^(?:ju|judogi|judoka|3sen|three-sen|character|wf-ju)-", p.parts[0]),
                "Expected a 3SEN character study")
        return STUDIES, p, True

    # Only resolve the established checkout alias. Never resolve a supplied
    # project or input to decide whether it has the alias's privileges.
    base = checkout if trusted else root
    if trusted and source.is_relative_to(ASSETS):
        p = relative(source, ASSETS.parent)
    elif trusted and source.is_relative_to(checkout / ASSETS.name):
        p = relative(source, checkout)
    else:
        p = relative(source, root)
    require(p.parts, "Select a specific input")
    # A parent project or a project nested in a protected tree must not
    # import it as ordinary project data, including via a directory copy.
    protected = [STUDIES] if trusted else [STUDIES, ASSETS, checkout / ASSETS.name]
    for tree in protected:
        require(not (base / p).is_relative_to(tree) and not tree.is_relative_to(base / p),
                "Input outside project")
    assets = trusted and p.parts[0] == ASSETS.name
    require(not assets or len(p.parts) > 1, "Select a specific asset")
    return base, p, assets


def copy_inputs(space, root, paths, lock):
    require(isinstance(paths, list) and 0 < len(paths) <= 256, "Expected 1 to 256 paths")
    try:
        checkout = ASSETS.parent.resolve(strict=True)
    except FileNotFoundError:
        require(root != ASSETS.parent, "Missing 3SEN checkout")
        checkout = ASSETS.parent  # Still reserve the alias for local-only projects.
    if root in (ASSETS.parent, checkout):
        require(checkout.is_dir(), "Missing 3SEN checkout")
    work = space / "work"
    size, count = workspace_tree(work)
    budget = [LIMIT - size, MAX_FILES - count - 1]
    stage = private(space / "control" / secrets.token_hex(16))
    folder = work / ("inputs-" + secrets.token_hex(6))
    result = []
    try:
        for raw in paths:
            base, p, data_only = input_source(root, checkout, raw)
            study = base == STUDIES
            # Keep relative references between explicitly selected files.
            name = Path("studies" if study else "project") / p
            parent = stage
            for part in name.parts[:-1]:
                check_name(part)
                parent /= part
                if not parent.exists():
                    budget[1] -= 1
                    require(budget[1] >= 0, "Too many input directories")
                    parent.mkdir()
            with study_hold(space, Path(raw), lock) if study else contextlib.nullcontext():
                with opened(base, p) as fd:
                    snapshot(fd, stage / name, budget, data_only=data_only, depth=len(name.parts) + 1)
            result.append(str(Path("/work") / folder.name / name))
        stage.rename(folder)
        return {"paths": result}
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def keep_file(space, fd, name, size):
    check_name(name)
    require(size <= KEPT_LIMIT, "Review file too large")
    review = private(private(KEPT) / space.name)
    with os.fdopen(fd, "rb", closefd=False) as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    os.lseek(fd, 0, os.SEEK_SET)
    dest = review / digest
    if dest.exists():
        saved, = private(dest).iterdir()
        info = saved.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_size == size, "Review file changed")
        return saved

    # Count legacy random directories too. Never evict evidence already
    # referenced by a conversation. Only the unpublished stage is disposable.
    stage = review / ".pending"
    if stage.exists():
        shutil.rmtree(stage)
    remaining = KEPT_LIMIT
    for count, directory in enumerate(review.iterdir(), 1):
        require(count < MAX_KEPT, "Too many retained review files")
        for saved in private(directory).iterdir():
            remaining -= saved.lstat().st_size
    require(size <= remaining, "Review storage limit exceeded")
    try:
        write_file(fd, private(stage) / name, size)
        stage.rename(dest)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return dest / name


def access_file(space, request):
    keep = request["action"] == "keep"
    raw = request["path"]
    mount = next((name for name in ("downloads", "packages")
                  if not keep and Path(raw).is_relative_to("/" + name)), "work")
    path = relative(raw, "/" + mount, hidden=True)
    with opened(space / mount, path) as fd:
        s = os.fstat(fd)
        result = {"path": str(Path("/" + mount) / path)}
        if keep:
            require(stat.S_ISREG(s.st_mode), "Select a single review file")
            saved = keep_file(space, fd, path.name, s.st_size)
            return {"path": str(saved), "bytes": s.st_size}
        if stat.S_ISDIR(s.st_mode):
            with os.scandir(fd) as entries:
                names = [e.name for e in itertools.islice(entries, 251)]
            return dict(result, entries=sorted(names[:250]), truncated=len(names) > 250)
        data = os.read(fd, TAIL)
        return dict(result, text=data.decode(errors="replace"), bytes=s.st_size,
                    truncated=len(data) < s.st_size)


class ArgCompare(ctypes.Structure):
    # libseccomp's struct scmp_arg_cmp
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int),
                ("datum_a", ctypes.c_uint64), ("datum_b", ctypes.c_uint64)]


def seccomp(fd, gpu=False):
    # A separate network namespace alone still permits filesystem sockets and
    # some host-wide transports. socketpair stays available for local IPC.
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ctypes.c_void_p
    ctx = ctypes.c_void_p(lib.seccomp_init(0x7fff0000))
    require(ctx, "No seccomp context")
    try:
        for name in """socket connect bind listen accept accept4 io_uring_setup
            io_uring_enter io_uring_register ptrace process_vm_readv process_vm_writev
            pidfd_getfd perf_event_open bpf userfaultfd keyctl add_key request_key
            mount umount2 pivot_root move_mount open_tree fsopen fsmount fsconfig
            mount_setattr setns unshare open_by_handle_at name_to_handle_at
            sched_setaffinity sched_setscheduler sched_setattr setpriority
            reboot kexec_load init_module finit_module delete_module syslog
            mknod mknodat fanotify_init quotactl swapon swapoff""".split():
            if gpu and name in ("bind", "listen", "accept", "accept4"):
                continue
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            if gpu and name == "socket":
                # CUDA listens on a private Unix seqpacket endpoint. Even
                # here connect stays denied, including filesystem sockets.
                for arg, val in enumerate((socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)):
                    unequal = ArgCompare(arg, 1, val, 0)  # SCMP_CMP_NE
                    require(nr >= 0 and not lib.seccomp_rule_add_array(
                        ctx, 0x50000 | errno.EPERM, nr, 1, ctypes.byref(unequal)),
                        "Cannot restrict GPU sockets")
                continue
            require(nr >= 0 and not lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0),
                    "Cannot filter " + name)
        require(not lib.seccomp_export_bpf(ctx, fd), "Cannot export seccomp filter")
        os.lseek(fd, 0, os.SEEK_SET)
    finally:
        lib.seccomp_release(ctx)


# Transfer the private, size-limited tmpfs to the supervisor. No writable
# host mount or control descriptor is passed to the research shell.
BOOTSTRAP = """
import os, socket
with socket.socket(fileno=0) as channel:
    fd = os.open('/work', os.O_DIRECTORY)
    socket.send_fds(channel, [b'W'], [fd])
    os.close(fd)
    command = channel.makefile('rb').read()
    if not command: raise SystemExit(125)
if os.open('/dev/null', os.O_RDONLY) != 0: raise SystemExit(125)
os.set_inheritable(0, True)
os.execv('/bin/bash', ['bash', '-c', command])
"""


def gpu_grant():
    grant = os.environ.get("SLOT_GPU_GRANT", "")
    require(re.fullmatch(r"A2000-\d+-\d+", grant) and
            os.getenv("SLOT_GPU_CARD") == os.getenv("SLOT_GPU_HELD") == "A2000",
            "No supported GPU grant")
    live = HOME / "tmp/locks/gpu/A2000/run" / (grant + ".live")
    require(live.read_text().strip() in ("share", "alone"), "GPU grant expired")
    info = Path("/proc/driver/nvidia/gpus")
    devices = list(info.glob("*/information"))
    require(len(devices) == 1 and re.search(r"Model:\s+NVIDIA RTX A2000\b", devices[0].read_text())
            and re.search(r"Device Minor:\s+0\b", devices[0].read_text()), "Unrecognized GPU mapping")
    return live


def sandbox(space, gpu, filter_fd, archive_fd=None):
    args = ["/usr/bin/bwrap", "--unshare-user", "--unshare-all", "--disable-userns",
            "--new-session", "--die-with-parent", "--cap-drop", "ALL", "--clearenv",
            "--hostname", "research", "--seccomp", str(filter_fd), "--proc", "/proc",
            "--dev", "/dev", "--size", str(LIMIT), "--tmpfs", "/work",
            "--symlink", "work", "/tmp"]
    if archive_fd is None:
        for name in ("downloads", "packages"):
            args.extend(["--ro-bind", str(space / name), "/" + name])
    else:
        args.extend(["--ro-bind-fd", str(archive_fd), "/archive"])
    env = {"HOME": "/work", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
           "TMPDIR": "/work", "PIP_NO_INDEX": "1",
           "CARGO_BUILD_JOBS": str(len(os.sched_getaffinity(0)))}
    paths = ["/usr/bin", "/usr/lib", "/usr/lib64", "/usr/libexec/gcc", "/usr/include",
             "/etc/ld.so.cache", "/etc/ssl/certs/ca-certificates.crt"]
    for item in ("python-wheels", "python3", "cmake*", "pkgconfig", "perl*", "fonts",
                 "gcc", "git-core", "ffmpeg", "blender"):
        paths.extend(map(str, Path("/usr/share").glob(item)))
    libraries = ["/usr/lib/mesa-diverted/x86_64-linux-gnu",
                 "/usr/lib/x86_64-linux-gnu/openblas-pthread"]
    if gpu:
        for node in ("/dev/nvidiactl", "/dev/nvidia0", "/dev/nvidia-uvm"):
            require(Path(node).is_char_device(), "Missing compute device")
            args.extend(["--dev-bind", node, node])
        pci, = Path("/proc/driver/nvidia/gpus").iterdir()
        paths.extend("/sys/bus/pci/devices/" + pci.name + "/" + attr for attr in
                     ("vendor", "device", "class", "subsystem_vendor", "subsystem_device", "numa_node"))
        paths.extend(["/sys/module/nvidia/initstate", "/sys/module/nvidia_uvm/initstate"])
        env["CUDA_VISIBLE_DEVICES"] = "0"
        libraries.insert(0, "/usr/lib/x86_64-linux-gnu/nvidia/current")
        paths.extend(["/usr/share/glvnd/egl_vendor.d/10_nvidia.json",
                      "/usr/share/vulkan/icd.d/nvidia_icd.json"])
    env["LD_LIBRARY_PATH"] = ":".join(path for path in libraries if Path(path).is_dir())
    for name in ("keys", "key-users", "kmsg", "kcore", "cmdline", "kallsyms", "sysrq-trigger"):
        args.extend(["--ro-bind", "/dev/null", "/proc/" + name])
    # CUDA names its threads via /proc/self/task. Mask host interfaces
    # individually so that the namespaced task tree remains usable.
    masks = ["sys", "bus", "irq", "fs", "tty", "asound", "acpi"]
    if not gpu:
        masks.append("driver")
    for name in masks:
        if Path("/proc", name).is_dir():
            args.extend(["--tmpfs", "/proc/" + name, "--remount-ro", "/proc/" + name])
    for path in paths:
        args.extend(["--ro-bind", path, path])
    for name in ("bin", "lib", "lib64"):
        args.extend(["--symlink", "usr/" + name, "/" + name])
    for key, value in env.items():
        args.extend(["--setenv", key, value])
    return args + ["--remount-ro", "/", "--chdir", "/work", "--",
                   "/usr/bin/python3", "-ISB", "-c", BOOTSTRAP if archive_fd is None else DECODER]


def allocation(managed, *, unpack=False):
    scope = Path("/sys/fs/cgroup" + Path("/proc/self/cgroup").read_text().strip().removeprefix("0::"))
    job = os.getenv("QQ_JOB_ID", "")
    require(JOB.fullmatch(job) and os.getenv("QQ_JOB_TMP") == f"/scratch/qq-job-1000/{job}"
            and Path(os.environ["QQ_JOB_TMP"]).is_dir() and
            re.fullmatch(r"slot-(?:slot|light)\d+-\d+-\d+\.scope|qq-job-[a-f0-9]{32}\.scope", scope.name)
            and (scope / "memory.max").read_text().strip().isdecimal(),
            "Missing protected job allocation")
    if unpack:
        record = read(HOME / ".local/state/qq-job-storage/active" / (job + ".json"))
        require(record["unit"] == scope.name and record["status"] == "running"
                and record["home_mib"] >= PACKAGE_MIB, "Missing package storage reservation")
    tasks = scope / "pids.max"
    cap = tasks.read_text().strip()
    if not managed and (cap == "max" or int(cap) > 256):
        tasks.write_text("256")
        cap = tasks.read_text().strip()
    require(cap.isdecimal() and int(cap) <= 512, "Missing task limit")
    for key, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_NOFILE, 1024),
                       (resource.RLIMIT_FSIZE, PACKAGE_LIMIT if unpack else LIMIT)):
        resource.setrlimit(key, (value, value))


# Only the isolated interpreter imports archive codecs. It sees one read-only
# file, no project, other downloads, packages, job controls or writable disk.
DECODER = r"""
import json, resource, shutil, stat, sys, tarfile, zipfile

resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
out = sys.stdout.buffer


def emit(name, kind, size=0, source=None):
    out.write(json.dumps([name, kind, size], ensure_ascii=False).encode() + b"\n")
    if source is not None:
        with source:
            shutil.copyfileobj(source, out, 256 << 10)


class StrictHeader(tarfile.TarInfo):
    @classmethod
    def fromtarfile(cls, archive):
        # By default tarfile accepts a bad header after a good member as EOF.
        try:
            return super().fromtarfile(archive)
        except tarfile.EOFHeaderError:
            raise
        except tarfile.HeaderError:
            raise ValueError


if zipfile.is_zipfile("/archive"):
    with zipfile.ZipFile("/archive") as archive:
        for entry in archive.infolist():
            mode = entry.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if entry.orig_filename != entry.filename or entry.flag_bits & 1:
                raise ValueError
            if entry.is_dir() and kind in (0, stat.S_IFDIR) and not entry.file_size:
                emit(entry.filename, "dir")
            elif not entry.is_dir() and kind in (0, stat.S_IFREG, stat.S_IFLNK):
                tag = "link" if kind == stat.S_IFLNK else "exec" if mode & 0o111 else "file"
                emit(entry.filename, tag, entry.file_size, archive.open(entry))
            else:
                raise ValueError
else:
    with tarfile.open("/archive", "r:*", stream=True, tarinfo=StrictHeader) as archive:
        for entry in archive:
            if entry.isdir() and not entry.size:
                emit(entry.name, "dir")
            elif entry.issym() and not entry.size:
                target = entry.linkname.encode()
                emit(entry.name, "link", len(target))
                out.write(target)
            elif entry.type in (tarfile.REGTYPE, tarfile.AREGTYPE) and entry.sparse is None:
                emit(entry.name, "exec" if entry.mode & 0o111 else "file",
                     entry.size, archive.extractfile(entry))
            else:
                raise ValueError
        # Consume bounded end padding and check the compression trailer.
        padding = archive.fileobj.read((1 << 20) + 1)
        if len(padding) > 1 << 20 or any(padding):
            raise ValueError
out.write(b"done\n")
"""


def package_usage(root):
    size = count = 0
    with os.scandir(root) as entries:
        for entry in entries:
            count += 1
            if entry.is_dir(follow_symlinks=False):
                child_size, children = package_usage(entry.path)
                size += child_size
                count += children
            else:
                size += entry.stat(follow_symlinks=False).st_size
    return size, count


def receive_package(stream, stage, remaining, slots):
    """Treat even a compromised decoder as an untrusted stream of bytes."""
    files = set()
    links = {}
    size, count = 0, 1  # include the package directory
    for _ in range(PACKAGE_FILES + 1):
        header = stream.readline(8193)
        if header == b"done\n":
            break
        require(header.endswith(b"\n") and len(header) <= 8192, "Invalid archive stream")
        record = json.loads(header)
        require(isinstance(record, list) and len(record) == 3, "Invalid package header")
        name, kind, length = record
        require(isinstance(name, str) and 0 < len(name.encode()) <= 2048 and "\\" not in name
                and not name.startswith("/") and not re.match(r"^[A-Za-z]:", name)
                and kind in ("dir", "file", "exec", "link")
                and type(length) is int and 0 <= length <= remaining - size,
                "Unsafe package entry or package size limit exceeded")
        path = relative(name, None, hidden=True)
        if not path.parts and kind == "dir" and length == 0:
            continue
        require(path.parts and path not in links, "Invalid package path")
        parent = stage
        for part in path.parts if kind == "dir" else path.parts[:-1]:
            parent /= part
            if not parent.is_dir():
                count += 1
                require(count <= slots, "Too many package entries")
                parent.mkdir()
        if kind == "dir":
            require(length == 0, "Invalid package directory")
            continue
        count += 1
        require(count <= slots, "Too many package entries")
        if kind == "link":
            require(0 < length <= 2048, "Invalid package link")
            raw = stream.read(length)
            require(len(raw) == length, "Truncated package link")
            target = raw.decode()
            require(target.isprintable() and not target.startswith("/") and "\\" not in target,
                    "Unsafe package link")
            # Only leading ../ segments can traverse parents. Never resolve a
            # path via a host symlink, even when the archive declares a chain.
            base = path.parent
            while target.startswith("../"):
                require(base.parts, "Package link escapes package")
                base = base.parent
                target = target[3:]
            links[path] = base / relative(target, None, hidden=True)
            continue
        size += length
        dest = stage / path
        with dest.open("xb") as out:
            while length:
                chunk = stream.read(min(length, 256 << 10))
                require(chunk, "Truncated package file")
                out.write(chunk)
                length -= len(chunk)
        if kind == "exec":
            dest.chmod(0o700)
        files.add(path)
    else:
        raise ValueError("Too many archive members")
    require(files and not stream.read(1), "Empty or malformed archive")
    # Create links last, flattened to regular files in this package. Nothing
    # is ever written through them. Refuse cycles, directory links and devices.
    for path, target in links.items():
        for _ in range(40):
            if target not in links:
                break
            target = links[target]
        require(target in files, "Invalid package link target")
        link = os.path.relpath(target, path.parent)
        size += len(link.encode())
        require(size <= remaining, "Package size limit exceeded")
        (stage / path).symlink_to(link)
    return dict(entries=count, bytes=size)


def unpack_package(space, job, spec):
    allocation(spec["managed"], unpack=True)
    name = spec["unpack"]
    packages = space / "packages"
    stage = job.parent / "unpacking"
    if stage.exists():
        shutil.rmtree(stage)
    used, count = package_usage(packages)
    end = time.monotonic() + 900

    def check_stop(*_):
        require(not (job / "stop").exists(), "Unpack cancelled")
        require(time.monotonic() < end, "Unpack timed out")

    with opened(space / "downloads", Path(name)) as fd, contextlib.ExitStack() as stack:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 8 << 30, "Invalid archive")
        bpf = os.memfd_create("filter")
        stack.callback(os.close, bpf)
        seccomp(bpf)
        private(stage)
        stack.callback(shutil.rmtree, stage, True)
        args = sandbox(space, False, bpf, fd)
        with subprocess.Popen(args, cwd="/", env={}, pass_fds=(bpf, fd), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            signal.signal(signal.SIGALRM, check_stop)
            signal.setitimer(signal.ITIMER_REAL, 1, 1)
            try:
                (job / "running").touch()
                check_stop()
                result = receive_package(proc.stdout, stage, PACKAGE_LIMIT - used, PACKAGE_FILES - count)
                require(proc.wait() == 0, "Archive decoder failed")
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                if proc.poll() is None:
                    proc.kill()
        check_stop()
        publish(job / "package", dict(result, path="/packages/" + name))
        stage.rename(packages / name)
    return 0


def run_in_workspace(space, job, spec):
    allocation(spec["managed"])
    grant = gpu_grant() if spec["gpu"] else None
    with contextlib.ExitStack() as stack:
        bpf = os.memfd_create("filter")
        stack.callback(os.close, bpf)
        seccomp(bpf, spec["gpu"])
        host, child = socket.socketpair()
        stack.enter_context(host)
        stack.enter_context(child)
        proc = subprocess.Popen(sandbox(space, spec["gpu"], bpf), pass_fds=(bpf,), stdin=child,
                                cwd="/", env={})
        child.close()
        try:
            host.settimeout(10)
            tag, fds, *_ = socket.recv_fds(host, 1, 1)
            require(tag == b"W" and len(fds) == 1, "Workspace isolation unavailable")
            stack.callback(os.close, fds[0])
            scratch = Path(f"/proc/self/fd/{fds[0]}")
            work = space / "work"
            workspace_tree(work, scratch)
            require(not (job / "stop").exists(), "Job stopped")
            if grant:
                gpu_grant()
            (job / "running").touch()
            host.sendall(spec["command"].encode())
            host.close()
            end = time.monotonic() + spec["timeoutSeconds"]
            while proc.poll() is None:
                if (job / "stop").exists():
                    return 143
                if grant and not grant.is_file():
                    raise ValueError("GPU grant expired")
                if time.monotonic() >= end:
                    print("Research command timed out", file=sys.stderr)
                    return 124
                try:
                    proc.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        # Only copy quiescent trees. Keep symlinks as data (venvs use them),
        # never follow them, and bound sparse files and hard-link expansion.
        stage = job / "next"
        try:
            workspace_tree(fds[0], private(stage))
            # Atomic exchange leaves the last complete workspace on interruption.
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.renameat2(-100, bytes(work), -100, bytes(stage), 2):
                raise OSError(ctypes.get_errno(), "Cannot save workspace")
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return proc.returncode


def managed():
    return bool(os.getenv("QQ_JOB_TMP") or os.getenv("SLOT") or
                re.search(r"/(?:slot-|qq-job-)[^/]+\.scope", Path("/proc/self/cgroup").read_text()))


def scheduled(command, gpu=False):
    env = dict(os.environ, SLOT_HOST="infer1", SLOT_LANE="heavy",
               SLOT_GPU="share" if gpu else "none", QQ_JOB_HOME_MIB=str(LIMIT >> 20),
               QQ_JOB_EPHEMERAL="1")
    return [BIN / "qq-job", "--", *command], env


def watch(job):
    spec = read(job / "request")
    args = [*RUNNER, "--execute", str(job)]
    args, env = (args, os.environ) if spec["managed"] else scheduled(args, spec["gpu"])
    if "unpack" in spec and not spec["managed"]:
        env["QQ_JOB_HOME_MIB"] = str(PACKAGE_MIB)
    logs = {"stdout": b"", "stderr": b""}
    state = "queued"
    with selectors.DefaultSelector() as streams, subprocess.Popen(
            args, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        for name in logs:
            streams.register(getattr(proc, name), selectors.EVENT_READ, name)
        last = 0
        dirty = False
        cancelled = False
        while streams.get_map() or proc.poll() is None:
            if (job / "stop").exists() and not cancelled:
                cancelled = True
                if "unpack" not in spec or not (job / "running").exists():
                    proc.terminate()
            for key, _ in streams.select(0.1):
                chunk = os.read(key.fd, 65536)
                if chunk:
                    logs[key.data] = (logs[key.data] + chunk)[-TAIL:]
                    dirty = True
                else:
                    streams.unregister(key.fileobj)
            if time.monotonic() - last > 0.25:
                last = time.monotonic()
                if state == "queued" and (job / "running").exists():
                    state = "running"
                    dirty = True
                if dirty:
                    save_status(job, state, logs, None)
                    dirty = False
        code = proc.wait()
        state = "cancelled" if cancelled else "succeeded" if code == 0 else "failed"
        save_status(job, state, logs, code)


def save_status(job, state, logs, code):
    publish(job / "status", dict(job=job.name, state=state, code=code,
                                 **{k: v.decode(errors="replace") for k, v in logs.items()}))


def worker(job, execute):
    with locked(job, fcntl.LOCK_SH):
        if execute:
            if (job / "stop").exists():
                return 125
            try:
                spec = read(job / "request")
                if "unpack" in spec:
                    return unpack_package(job.parent.parent, job, spec)
                return run_in_workspace(job.parent.parent, job, spec)
            except Exception as exc:
                print(f"Research unavailable: {str(exc)[:1024]}", file=sys.stderr)
                return 125
        (job / "ready").touch()
        try:
            watch(job)
        except Exception as exc:
            save_status(job, "failed", {"stdout": b"", "stderr": str(exc).encode()}, 125)
            raise
        finally:
            (job / "request").unlink(missing_ok=True)
    return 0


def status(job, stop=False):
    require(JOB.fullmatch(job.name) and job.is_dir(), "Unknown job")
    result = read(job / "status")
    if result["state"] in ACTIVE:
        if stop:
            (job / "stop").touch()
        try:
            with locked(job, fcntl.LOCK_EX | fcntl.LOCK_NB):
                result = read(job / "status")
                if result["state"] in ACTIVE:
                    (job / "stop").touch()
                    result.update(state="failed", code=125, stderr="Research supervisor interrupted")
                    publish(job / "status", result)
        except BlockingIOError:
            pass
    return result


def stop_job(job):
    end = time.monotonic() + 12
    while True:
        result = status(job, stop=True)
        if result["state"] not in ACTIVE:
            return result
        require(time.monotonic() < end, "Cancellation pending")
        time.sleep(0.1)


def launch(control, request):
    if request["action"] == "unpack":
        match = re.fullmatch(r"/downloads/([a-zA-Z0-9][a-zA-Z0-9._+-]{0,199})", request["path"])
        require(match and not match[1].endswith("."), "Expected /downloads/NAME")
        require(not (control.parent / "packages" / match[1]).exists(), "Package already installed")
        return start_job(control, dict(unpack=match[1], gpu=False, managed=managed()))
    command = request["command"]
    gpu = request.get("gpu", False)
    timeout = request.get("timeoutSeconds", 240 if gpu else 600)
    require(isinstance(command, str) and command.strip() and len(command.encode()) < 131072
            and "\0" not in command, "Expected a shell command under 128 KiB")
    require(type(gpu) is bool and type(timeout) in (float, int) and
            1 <= timeout <= (270 if gpu else 1800), "Invalid GPU flag or timeout")
    spec = dict(command=command, gpu=gpu, timeoutSeconds=timeout, managed=managed())
    return start_job(control, spec)


def start_job(control, spec):
    job = private(control / secrets.token_hex(16))
    publish(job / "request", spec)
    save_status(job, "queued", {"stdout": b"", "stderr": b""}, None)
    publish(control / "active", job.name)
    args = [*RUNNER, "--watch", str(job)]
    try:
        if spec["managed"]:
            subprocess.Popen(args, cwd=control, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.run(["/usr/bin/systemd-run", "--user", "--quiet", "--collect",
                            "--service-type=exec", "--unit=research-" + job.name,
                            "--property=RuntimeMaxSec=1h", "--property=UMask=0077",
                            "--working-directory=" + str(control), *args],
                           check=True, capture_output=True, timeout=10)
        end = time.monotonic() + 5
        while not (job / "ready").exists():
            require(time.monotonic() < end, "Research supervisor unavailable")
            time.sleep(0.025)
    except BaseException:
        (job / "stop").touch()
        raise
    return {"job": job.name}


def generation_token(fd):
    info = os.fstat(fd)
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_size == 34,
            "Unsafe workspace generation")
    token = json.loads(os.read(fd, info.st_size))
    require(isinstance(token, str) and JOB.fullmatch(token), "Invalid workspace generation")
    return token


def fetch_reader(fd):
    # Linux struct flock (64-bit off_t). Ask the kernel which reader
    # conflicts with a whole-file write lock, without taking that lock.
    layout = struct.Struct("@hhqqi0q")
    query = layout.pack(fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0)
    kind, _, start, length, pid = layout.unpack(fcntl.fcntl(fd, fcntl.F_GETLK, query))
    if kind == fcntl.F_UNLCK:
        return None
    require(kind == fcntl.F_RDLCK and length == 1 and start == pid > 1, "Unknown download lock")
    return pid


def stop_reader(fd, pid):
    handle = os.pidfd_open(pid)
    try:
        # The reader could have exited and its PID been recycled before
        # pidfd_open. Verify ownership again after pinning.
        if fetch_reader(fd) != pid:
            return
        poll = select.poll()
        poll.register(handle, select.POLLIN)
        signal.pidfd_send_signal(handle, signal.SIGTERM)
        if not poll.poll(1000):
            signal.pidfd_send_signal(handle, signal.SIGKILL)
            require(poll.poll(2000), "Download cancellation pending")
    finally:
        os.close(handle)


def stop_fetches(control):
    generation = control / "generation"
    closing = control / "closing"
    if generation.exists():
        generation.rename(closing)
    elif not closing.exists():  # A workspace created without init.
        publish(closing, secrets.token_hex(16))
    end = time.monotonic() + 12
    with opened(control, Path("closing")) as fd:
        token = generation_token(fd)
        while (pid := fetch_reader(fd)) is not None:
            require(time.monotonic() < end, "Download cancellation pending")
            with contextlib.suppress(ProcessLookupError):
                stop_reader(fd, pid)
    return token


def file_action(space, request):
    action = request["action"]
    control = space / "control"
    if action in ("copy", "keep"):
        with locked(control) as lock:
            require(read(control / "root") == request["root"] and not (control / "closing").exists(),
                    "Project changed or workspace closing")
            if action == "keep":
                return access_file(space, request)
            recover_hold(space, lock)
            return copy_inputs(space, Path(request["root"]), request["paths"], lock)
    require(action == "close", "Unknown file action")
    # A queued removal can outlive the controller that requested it.
    with locked(space, missing_ok=True) as current:
        if current is not None and (control / "closing").exists():
            with locked(control) as lock, opened(control, Path("closing")) as fd:
                if generation_token(fd) == request["closing"]:
                    recover_hold(space, lock)
                    shutil.rmtree(space)
    return {}


def files(space, request):
    if managed():
        return file_action(space, request)
    args, env = scheduled([*RUNNER, "--files"])
    if request["action"] == "close":
        del env["QQ_JOB_HOME_MIB"]
    result = subprocess.run(args, cwd=BASE, env=env, capture_output=True,
                            input=json.dumps(request).encode())
    require(result.stdout, "Scheduled file operation failed")
    data = json.loads(result.stdout)
    require(result.returncode == 0 and data.pop("ok"), data.get("error", "File operation failed"))
    return data


def dispatch(request):
    result = submit(request)
    if request["action"] != "unpack":
        return result
    # Keep the synchronous file API while allowing close to cancel the
    # scheduled job without waiting for a long decode under the space lock.
    job = BASE / request["owner"] / "control" / result["job"]
    while (current := status(job))["state"] in ACTIVE:
        time.sleep(0.2)
    require(current["state"] == "succeeded", current["stderr"] or "Unpack failed or cancelled")
    return read(job / "package")


def submit(request):
    owner = request["owner"]
    root = Path(request["root"])
    action = request["action"]
    require(OWNER.fullmatch(owner) and root.anchor == "/" and str(root) == request["root"] and
            root != Path("/") and ".." not in root.parts, "Invalid conversation or project")
    space = private(BASE) / owner
    if action in ("init", "copy", "run", "inspect") and not space.exists():
        private(space)
    with locked(space, missing_ok=True) as current:
        if current is None:
            require(action == "close", "Unknown workspace")
            return {}
        private(space)
        control = private(space / "control")
        require(action == "close" or not (control / "closing").exists(), "Workspace closing")
        binding = control / "root"
        if binding.exists():
            require(read(binding) == str(root), "Conversation belongs to another project")
        else:
            require(root.is_dir(), "Unknown project")
            publish(binding, str(root))
        for name in ("work", "downloads", "packages"):
            private(space / name)
        if action == "init":
            generation = control / "generation"
            if not generation.exists():
                publish(generation, secrets.token_hex(16))
            with opened(control, Path("generation")) as fd:
                return {"work": "/work", "downloads": "/downloads", "generation": generation_token(fd)}
        if action == "close":
            request = dict(request, closing=stop_fetches(control))
        if action in ("status", "cancel"):
            require(JOB.fullmatch(request["job"]), "Invalid job")
            job = control / request["job"]
            return status(job) if action == "status" else stop_job(job)
        if (control / "active").exists():
            job = control / read(control / "active")
            if action == "close":
                stop_job(job)
            else:
                require(status(job)["state"] not in ACTIVE, "A job is still active")
        if action in ("run", "unpack"):
            return launch(control, request)
        if action == "inspect":
            return access_file(space, request)
        if action != "close":
            require(action in ("copy", "keep"), "Unknown action")
            return files(space, request)
    return files(space, request)


def main():
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] in ("--watch", "--execute"):
        return worker(Path(sys.argv[2]), sys.argv[1] == "--execute")
    try:
        raw = sys.stdin.buffer.read(2 ** 21 + 1)
        require(len(raw) <= 2 ** 21, "Request too large")
        request = json.loads(raw)
        require(isinstance(request, dict) and OWNER.fullmatch(request.get("owner", "")),
                "Invalid conversation")
        if sys.argv[1:] == ["--files"]:
            result = file_action(BASE / request["owner"], request)
        else:
            result = dispatch(request)
        print(json.dumps(dict(ok=True, **result)))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)[:1024]}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
