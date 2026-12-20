"""Fetch one public artifact into a planning workspace already authorized by T3."""

import codecs
import errno
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import signal
import socket
import ssl
import sys
from contextlib import closing, contextmanager
from urllib.parse import parse_qsl, urljoin, urlsplit

HOME = Path(pwd.getpwuid(os.geteuid()).pw_dir)
OWNER = re.compile(r"wf-pilot-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,199}")
MAX_BYTES = 8 << 30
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
    if (not isinstance(data, dict) or not {"url", "owner"} <= data.keys()
            or data.keys() - {"url", "owner", "name", "sha256"}
            or not all(isinstance(value, str) for value in data.values())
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
def downloads_dir(owner):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in HOME.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        device = os.fstat(fd).st_dev
        for part in ("tmp", "workflows-research", owner, "downloads"):
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            mask = 0o077 if part in (owner, "downloads") else 0o022
            if info.st_uid != os.geteuid() or info.st_dev != device or info.st_mode & mask:
                raise Refused("Unsafe workspace directory.")
        yield fd
    finally:
        os.close(fd)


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
    fd = os.open(".", os.O_WRONLY | os.O_TMPFILE, 0o600, dir_fd=directory)
    with os.fdopen(fd, "wb") as out:
        while n := response.readinto(buffer[:MAX_BYTES - total + 1]):
            total += n
            if total > MAX_BYTES:
                raise Refused("Download exceeds size limit.")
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
    with downloads_dir(owner) as directory:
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
