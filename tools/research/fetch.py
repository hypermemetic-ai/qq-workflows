"""Fetch one public artifact into a planning workspace already authorized by T3."""

import codecs
import errno
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import signal
import socket
import ssl
import stat
import sys
from contextlib import ExitStack, closing, contextmanager
from urllib.parse import parse_qsl, urljoin, urlsplit

HOME = Path(pwd.getpwuid(os.geteuid()).pw_dir)
OWNER = re.compile(r"wf-pilot-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,199}")
MAX_BYTES = 8 << 30
WORKSPACE_BYTES = 16 << 30
WORKSPACE_FILES = 1024
SPACE_RESERVE = 32 << 30
PREVIEW_BYTES = 8192
MAX_REDIRECTS = 8
DEADLINE = 1800


class Refused(Exception):
    """Only these messages may be returned to the caller."""


def check_url_chars(url):
    # urllib strips some control characters during parsing and joining.
    if not re.fullmatch(r"[!-~]{1,16384}", url) or "\\" in url:
        raise Refused("Expected a percent-encoded HTTPS URL.")


def parse_url(url):
    check_url_chars(url)
    parts = urlsplit(url)
    host = parts.hostname or ""
    authority = f"[{host}]" if ":" in host else host
    if (parts.scheme != "https" or not host or "%" in host
            or parts.netloc.lower() not in (authority, authority + ":443")):
        raise Refused("Only public HTTPS on port 443 without user information is allowed.")
    return parts


def request_fields(data):
    if (not isinstance(data, dict) or not {"url", "owner", "generation"} <= data.keys()
            or data.keys() - {"url", "owner", "generation", "name", "sha256"}
            or not all(isinstance(value, str) for value in data.values())
            or not re.fullmatch("[0-9a-f]{32}", data["generation"])
            or not OWNER.fullmatch(data["owner"])):
        raise Refused("Invalid download request or owner.")
    expected = data.get("sha256")
    if expected is not None and not re.fullmatch("[a-fA-F0-9]{64}", expected):
        raise Refused("Invalid SHA-256.")
    url = data["url"]
    parts = parse_url(url)
    # Public release services can mint signed CDN redirects themselves. Do
    # not accept caller-supplied credentials in common query parameters.
    for key, _ in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower().replace("-", "_") in {
            "access_token", "api_key", "apikey", "auth", "authorization", "cookie",
            "client_secret", "key", "password", "private_token", "sig", "signature", "token", "x_amz_credential",
            "x_amz_signature", "x_goog_credential", "x_goog_signature",
        }:
            raise Refused("Use a public URL without credentials.")
    default = parts.path.rsplit("/", 1)[-1] or "download"
    repo = re.fullmatch(r"/([a-zA-Z0-9-]+)/([a-zA-Z0-9_.-]+)/?", parts.path)
    if parts.hostname == "github.com" and repo and not parts.query:
        org, project = repo.groups()
        project = project.removesuffix(".git")
        url = f"https://codeload.github.com/{org}/{project}/tar.gz/HEAD"
        default = project + ".tar.gz"
    name = data.get("name", default)
    if not NAME.fullmatch(name) or name.endswith("."):
        raise Refused("Supply a simple filename of up to 200 ASCII characters.")
    return data["owner"], url, name, expected


def public_addresses(host):
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        labels = host.split(".")
        if (len(host) > 253 or len(labels) < 2 or not labels[-1].isalpha()
                or labels[-1] in {"local", "localhost", "lan", "internal", "home", "arpa", "onion"}
                or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s)
                       for s in labels)):
            raise Refused("Expected a public DNS name.")
        # Absolute DNS names avoid resolver search suffixes. Reject mixed replies.
        records = socket.getaddrinfo(host + ".", 443, type=socket.SOCK_STREAM)
        addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses:
        raise Refused("No public address found.")
    for ip in addresses:
        # is_global alone includes multicast, transition mechanisms and some
        # special-use ranges. Also exclude the Azure platform virtual address.
        if (not ip.is_global or ip.is_multicast or ip.is_reserved
                or ip in ipaddress.ip_network("192.0.0.0/24")
                or ip in ipaddress.ip_network("192.88.99.0/24")
                or str(ip) == "168.63.129.16"
                or (ip.version == 6 and (ip not in ipaddress.ip_network("2000::/3")
                                         or ip in ipaddress.ip_network("2001::/23")
                                         or ip.sixtofour or ip.scope_id))):
            raise Refused("Non-public address denied.")
    return addresses


def connect_public(ip):
    family = socket.AF_INET if ip.version == 4 else socket.AF_INET6
    # A globally routed IP can belong to this machine. Probe without listening
    # or sending traffic. Only EADDRNOTAVAIL establishes that it is nonlocal.
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((str(ip), 0))
        except OSError as error:
            if error.errno != errno.EADDRNOTAVAIL:
                raise
        else:
            raise Refused("Local destination denied.")
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(30)
        sock.connect((str(ip), 443))
        return sock
    except BaseException:
        sock.close()
        raise


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Only numeric socket addresses reach connect. TLS and Host still use
        # the original authority. Never consult proxy, cookie or netrc settings.
        for ip in public_addresses(self.host):
            try:
                sock = connect_public(ip)
            except OSError:
                continue
            with sock:
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
            return
        raise Refused("Could not connect to the public host.")


@contextmanager
def download(url):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile="/etc/ssl/certs/ca-certificates.crt")
    for _ in range(MAX_REDIRECTS + 1):
        parts = parse_url(url)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        with closing(PublicHTTPS(parts.hostname, port=443, context=context)) as conn:
            conn.request("GET", target, headers={"Connection": "close", "User-Agent": "T3-Research/1"})
            with conn.getresponse() as response:
                if response.status == 200:
                    yield response
                    return
                if response.status not in (301, 302, 303, 307, 308):
                    raise Refused(f"Download returned HTTP {response.status}.")
                locations = response.headers.get_all("Location", [])
                if len(locations) != 1:
                    raise Refused("Invalid redirect.")
                check_url_chars(locations[0])
                url = urljoin(url, locations[0])
    raise Refused("Too many redirects.")


@contextmanager
def downloads_dir(owner, generation):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        def directory(parent, name, mask=None):
            child = os.open(name, flags, dir_fd=parent)
            stack.callback(os.close, child)
            if mask is not None:
                info = os.fstat(child)
                if info.st_uid != os.geteuid() or info.st_dev != device or info.st_mode & mask:
                    raise Refused("Unsafe workspace directory.")
            return child

        fd = directory(None, "/")
        for part in HOME.parts[1:]:
            fd = directory(fd, part)
        device = os.fstat(fd).st_dev
        for part in ("tmp", "workflows-research"):
            fd = directory(fd, part, 0o022)
        space = directory(fd, owner, 0o077)
        control = directory(space, "control", 0o077)
        lease = os.open("generation", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=control)
        stack.callback(os.close, lease)
        info = os.fstat(lease)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_dev != device or info.st_nlink != 1):
            raise Refused("Unsafe workspace generation.")
        # Close renames this inode before looking for readers. Register
        # first, then verify we didn't open it just before revocation.
        # Lock a byte at our PID so an ordinary file lock can't be mistaken
        # for a download. Record locks can extend beyond EOF.
        fcntl.lockf(lease, fcntl.LOCK_SH | fcntl.LOCK_NB, 1, os.getpid())
        current = os.stat("generation", dir_fd=control, follow_symlinks=False)
        expected = json.dumps(generation).encode()
        if not os.path.samestat(info, current) or os.read(lease, len(expected) + 1) != expected:
            raise Refused("Workspace generation changed.")
        yield directory(space, "downloads", 0o077)


def check_space(directory, needed):
    info = os.fstatvfs(directory)
    if info.f_bavail * info.f_frsize < SPACE_RESERVE + needed:
        raise Refused("Insufficient storage for download.")


def preview(prefix, total):
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(prefix, final=total == len(prefix))
    except UnicodeDecodeError:
        return None
    if text and all(c.isprintable() or c in "\r\n\t\f\u00a0" for c in text):
        return text


@contextmanager
def reserve_download(directory, size):
    """Count published files and live transfers, including anonymous partials.

    Lock only during admission. A killed fetch loses both its unnamed inode
    and its marker lock. The next admission reclaims any stale markers.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with closing_fd(os.open("..", flags, dir_fd=directory)) as space:
        try:
            os.mkdir("reservations", 0o700, dir_fd=space)
        except FileExistsError:
            pass
        pending = os.open("reservations", flags, dir_fd=space)
    with closing_fd(pending):
        info = os.fstat(pending)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise Refused("Unsafe reservation directory.")
        fcntl.flock(pending, fcntl.LOCK_EX)
        remaining = WORKSPACE_BYTES
        slots = WORKSPACE_FILES
        for entry in os.listdir(pending):
            with closing_fd(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                    dir_fd=pending)) as marker:
                try:
                    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    remaining -= int(os.read(marker, 32))
                    slots -= 1
                else:
                    os.unlink(entry, dir_fd=pending)
        with os.scandir(directory) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    raise Refused("Unsafe download entry.")
                remaining -= info.st_size
                slots -= 1
                if slots <= 0:
                    break
        # Unknown-length bodies must stop at the reserved amount even if
        # another fetch completes or starts while the response streams.
        limit = size if size is not None else min(MAX_BYTES, remaining)
        if slots <= 0 or remaining <= 0 or limit > remaining:
            raise Refused("Workspace download budget exceeded.")
        name = secrets.token_hex(16)
        with closing_fd(os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600,
                                dir_fd=pending)) as marker:
            try:
                fcntl.flock(marker, fcntl.LOCK_EX)
                data = str(limit).encode()
                if os.write(marker, data) != len(data):
                    raise Refused("Could not reserve download space.")
                fcntl.flock(pending, fcntl.LOCK_UN)
                yield limit
            finally:
                fcntl.flock(pending, fcntl.LOCK_EX)
                os.unlink(name, dir_fd=pending)


@contextmanager
def closing_fd(fd):
    try:
        yield fd
    finally:
        os.close(fd)


def store(response, directory, name, expected):
    lengths = response.headers.get_all("Content-Length", [])
    transfers = response.headers.get_all("Transfer-Encoding", [])
    if (len(lengths) > 1 or (lengths and not re.fullmatch("[0-9]+", lengths[0]))
            or (transfers and (lengths or len(transfers) != 1 or not response.chunked))):
        raise Refused("Invalid HTTP framing.")
    size = int(lengths[0]) if lengths else None
    if size is not None and size > MAX_BYTES:
        raise Refused("Download exceeds size limit.")
    check_space(directory, size or 0)
    digest = hashlib.sha256()
    prefix = bytearray()
    total = 0
    buffer = memoryview(bytearray(256 << 10))
    # An unnamed inode vanishes on any exit, including SIGKILL. Publish once
    # with linkat via our own descriptor, which fails if any entry exists.
    with reserve_download(directory, size) as limit, os.fdopen(
            os.open(".", os.O_WRONLY | os.O_TMPFILE, 0o600, dir_fd=directory), "wb") as out:
        fd = out.fileno()
        while n := response.readinto(buffer[:limit - total + 1]):
            total += n
            if total > limit:
                raise Refused("Download exceeds size limit." if limit == MAX_BYTES
                              else "Workspace download budget exceeded.")
            check_space(directory, n)
            chunk = buffer[:n]
            out.write(chunk)
            digest.update(chunk)
            prefix.extend(chunk[:PREVIEW_BYTES - len(prefix)])
        if size is not None and total != size:
            raise Refused("Incomplete download.")
        actual = digest.hexdigest()
        if expected and actual != expected.lower():
            raise Refused("SHA-256 mismatch.")
        out.flush()
        os.fsync(fd)
        os.link(f"/proc/self/fd/{fd}", name, dst_dir_fd=directory)
    result = {"ok": True, "path": "/downloads/" + name, "bytes": total, "sha256": actual}
    text = preview(prefix, total)
    if text:
        result["text"] = text
    return result


def fetch(data):
    owner, url, name, expected = request_fields(data)
    with downloads_dir(owner, data["generation"]) as directory:
        try:
            os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise Refused("Download name already exists.")
        check_space(directory, 0)
        with download(url) as response:
            return store(response, directory, name, expected)


def stop(signum, frame):
    raise Refused("Download timed out." if signum == signal.SIGALRM else "Download cancelled.")


def main():
    os.environ.clear()
    for sig in (signal.SIGALRM, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    signal.alarm(DEADLINE)
    try:
        raw = sys.stdin.buffer.read(32769)
        if len(raw) > 32768:
            raise Refused("Request too large.")
        return fetch(json.loads(raw.decode("utf-8")))
    except Refused as error:
        return {"ok": False, "error": str(error)}
    except FileExistsError:
        return {"ok": False, "error": "Download name already exists."}
    except ssl.SSLError:
        return {"ok": False, "error": "TLS verification or handshake failed."}
    except (ValueError, RecursionError):
        return {"ok": False, "error": "Invalid request or response."}
    except (OSError, http.client.HTTPException):
        return {"ok": False, "error": "Workspace or HTTPS transfer unavailable."}
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    print(json.dumps(main()))
