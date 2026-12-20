"""Offline tests using HTTP wire responses and no live network sockets."""

from contextlib import contextmanager
from email.message import Message
import errno
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "research"))
import fetch
import runner

OWNER = "wf-pilot-12345678-1234-4321-8123-0123456789ab"
REQUEST = {"owner": OWNER, "url": "https://docs.example.org/guide.txt", "generation": "a" * 32}
PUBLIC = "93.184.216.34"


def addresses(*ips):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]


def redirect(location):
    return (b"HTTP/1.1 302 Found\r\nSet-Cookie: session=secret\r\nLocation: "
            + location.encode() + b"\r\n\r\n")


class FetchTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP")))
        self.home = Path(tmp)
        self.files = self.home / "tmp" / "workflows-research" / OWNER / "downloads"
        self.files.mkdir(parents=True, mode=0o700)
        for directory in self.files.parents[:3]:
            directory.chmod(0o700)
        control = self.files.parent / "control"
        control.mkdir(mode=0o700)
        runner.publish(control / "generation", REQUEST["generation"])
        self.enterContext(patch.object(fetch, "HOME", self.home))
        self.enterContext(patch.object(fetch, "SPACE_RESERVE", 0))
        self.resolve = self.enterContext(patch("socket.getaddrinfo", return_value=addresses(PUBLIC)))
        self.socket = self.enterContext(patch("socket.socket"))
        self.socket.return_value.__enter__.return_value.bind.side_effect = OSError(errno.EADDRNOTAVAIL, "")
        self.wrap = self.enterContext(patch("ssl.SSLContext.wrap_socket", autospec=True))

    def replies(self, *responses):
        sockets = []
        for raw in responses:
            tls = MagicMock()
            tls.makefile.return_value = io.BytesIO(raw)
            sockets.append(tls)
        self.wrap.side_effect = sockets
        return sockets

    def test_https_pinning_redirect_headers_and_digest(self):
        self.resolve.side_effect = [addresses(PUBLIC), addresses("1.1.1.1")]
        first, second = self.replies(
            redirect("https://cdn.example.org/file?Signature=example#anchor"),
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n")
        digest = hashlib.sha256(b"abcde").hexdigest()
        with patch.dict(os.environ, HTTPS_PROXY="https://localhost", SSLKEYLOGFILE="secret"):
            result = fetch.fetch({**REQUEST, "sha256": digest.upper()})
        self.assertEqual(result, dict(ok=True, path="/downloads/guide.txt", bytes=5,
                                      sha256=digest, text="abcde"))
        self.assertEqual([c.args[0] for c in self.resolve.call_args_list],
                         ["docs.example.org.", "cdn.example.org."])
        self.assertEqual([c.args[0] for c in self.socket.return_value.connect.call_args_list],
                         [(PUBLIC, 443), ("1.1.1.1", 443)])
        for call, tls, host, path in zip(self.wrap.call_args_list, (first, second),
                                        ("docs.example.org", "cdn.example.org"),
                                        ("/guide.txt", "/file?Signature=example"), strict=True):
            self.assertEqual(call.kwargs["server_hostname"], host)
            self.assertEqual(call.args[0].verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(call.args[0].check_hostname)
            self.assertIsNone(call.args[0].keylog_filename)
            tls.sendall.assert_called_once()
            self.assertEqual(tls.sendall.call_args.args[0].decode().split("\r\n"), [
                f"GET {path} HTTP/1.1", f"Host: {host}", "Accept-Encoding: identity",
                "Connection: close", "User-Agent: T3-Research/1", "", ""])
        saved = self.files / "guide.txt"
        self.assertEqual(saved.read_bytes(), b"abcde")
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(saved.stat().st_nlink, 1)

    def test_archive_is_opaque_and_direct_url_stays_intact(self):
        data = b"PK\x03\x04\x00binary"
        wire = b"HTTP/1.1 200 OK\r\n\r\n" + data
        repo, direct = self.replies(wire, wire)
        url = "https://github.com/org/project"
        for path, filename in [(url + ".git/", "project.tar.gz"),
                               (url + "/archive/refs/heads/dev.zip", "dev.zip")]:
            result = fetch.fetch({**REQUEST, "url": path})
            self.assertEqual((self.files / filename).read_bytes(), data)
            self.assertNotIn("text", result)
        self.assertIn(b"GET /org/project/tar.gz/HEAD HTTP/1.1\r\nHost: codeload.github.com",
                      repo.sendall.call_args.args[0])
        self.assertIn(b"GET /org/project/archive/refs/heads/dev.zip HTTP/1.1\r\nHost: github.com",
                      direct.sendall.call_args.args[0])

    def test_bounded_utf8_preview_and_relative_redirect(self):
        self.replies(redirect("/doc"), b"HTTP/1.1 200 OK\r\n\r\n" + "AΣΣ".encode())
        with patch.object(fetch, "PREVIEW_BYTES", 4):
            result = fetch.fetch({**REQUEST, "name": "notes"})
        self.assertEqual(result["text"], "AΣ")
        self.assertEqual(result["bytes"], 5)
        self.assertEqual(result["path"], "/downloads/notes")

    def test_invalid_requests_fail_before_io(self):
        cases = [dict(owner=OWNER + "/.."), dict(headers={}), dict(method="POST"),
                 dict(sha256=""), dict(sha256="g" * 64), dict(url=None),
                 dict(generation=""), dict(generation=None), dict(generation="../control")]
        with self.assertRaises(fetch.Refused):
            fetch.fetch(dict(owner=OWNER, url=REQUEST["url"]))
        cases += [dict(name=n) for n in ["", ".", "..", "../a", "/absolute", "a/b", ".env",
                                        "a\nb", "a\\b", "a" * 201, "-x", None]]
        cases += [dict(url=u) for u in ["file:///etc/passwd", "http://docs.example.org/",
                                        "https://user:secret@docs.example.org/",
                                        "https://docs.example.org/?access%5Ftoken=example",
                                        "https://docs.example.org/?X-Amz-Credential=example",
                                        "https://docs.example.org:2222/", "https://host/",
                                        "https://localhost/", "https://app.local/",
                                        "https://bad%00host.com/", "https://example.org/\r\nX:foo",
                                        "https://example.org\\@example.net/"]]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(fetch.Refused):
                fetch.fetch({**REQUEST, **change})
        self.resolve.assert_not_called()
        self.socket.assert_not_called()

    def test_nonpublic_literals_and_mixed_dns_denied_before_connect(self):
        for host in ["127.0.0.1", "127.1", "2130706433", "0x7f000001", "10.0.0.1",
                     "169.254.169.254", "168.63.129.16", "100.64.0.1", "0.0.0.0",
                     "192.168.0.1", "224.0.0.1", "192.88.99.1", "[::1]", "[::]",
                     "[fe80::1%25eth0]", "[fc00::1]", "[::ffff:127.0.0.1]",
                     "[64:ff9b::7f00:1]", "[2002:7f00:1::]", "[ff02::1]"]:
            with self.subTest(host=host), self.assertRaises(fetch.Refused):
                fetch.fetch({**REQUEST, "url": "https://" + host + "/"})
        self.resolve.assert_not_called()
        self.resolve.return_value = addresses(PUBLIC, "10.0.0.1")
        with self.assertRaises(fetch.Refused):
            fetch.fetch(REQUEST)
        self.socket.assert_not_called()

    def test_globally_numbered_local_interface_denied(self):
        self.socket.return_value.__enter__.return_value.bind.side_effect = None
        with self.assertRaisesRegex(fetch.Refused, "Local"):
            fetch.fetch(REQUEST)
        self.socket.return_value.connect.assert_not_called()

    def test_public_ipv6_and_multiple_buffers(self):
        host = "2606:4700:4700::1111"
        data = b"x" * (512 * 1024 + 1)
        tls, = self.replies(b"HTTP/1.1 200 OK\r\n\r\n" + data)
        result = fetch.fetch({**REQUEST, "url": f"https://[{host}]/model"})
        self.resolve.assert_not_called()
        self.socket.return_value.connect.assert_called_once_with((host, 443))
        self.assertEqual(self.wrap.call_args.kwargs["server_hostname"], host)
        self.assertIn(f"Host: [{host}]".encode(), tls.sendall.call_args.args[0])
        self.assertEqual(result["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(result["text"], "x" * fetch.PREVIEW_BYTES)
        self.assertEqual((self.files / "model").read_bytes(), data)

    def test_tls_and_http_failure_do_not_publish(self):
        self.wrap.side_effect = ssl.SSLCertVerificationError()
        with self.assertRaises(ssl.SSLCertVerificationError):
            fetch.fetch(REQUEST)
        self.replies(b"HTTP/1.1 403 Forbidden\r\n\r\nprivate")
        with self.assertRaisesRegex(fetch.Refused, "HTTP 403"):
            fetch.fetch(REQUEST)
        self.assertEqual(list(self.files.iterdir()), [])

    def test_rebinding_and_redirect_limits(self):
        self.resolve.side_effect = [addresses(PUBLIC), addresses("127.0.0.1")]
        self.replies(redirect("/second"))
        with self.assertRaisesRegex(fetch.Refused, "Non-public"):
            fetch.fetch(REQUEST)
        self.socket.return_value.connect.assert_called_once_with((PUBLIC, 443))
        self.resolve.side_effect = None
        for url in ["//169.254.169.254/", "http://example.org", "https://user@docs.example.org/"]:
            self.replies(redirect(url))
            with self.assertRaises(fetch.Refused):
                fetch.fetch(REQUEST)
        self.replies(*[redirect("/") for _ in range(fetch.MAX_REDIRECTS + 1)])
        with self.assertRaisesRegex(fetch.Refused, "redirects"):
            fetch.fetch(REQUEST)
        self.assertEqual(list(self.files.iterdir()), [])

    def test_quota_checksum_and_truncation_leave_no_entries(self):
        for headers, body, expected in [
            (b"Content-Length: 5", b"", "size limit"),
            (b"Transfer-Encoding: chunked", b"5\r\nabcde\r\n0\r\n\r\n", "size limit"),
            (b"", b"abcde", "size limit"),
            (b"Content-Length: 4", b"abc", "Incomplete"),
            (b"Content-Length: 2\r\nContent-Length: 2", b"ab", "framing"),
            (b"Content-Length: 4", b"abcd", "SHA-256"),
        ]:
            self.replies(b"HTTP/1.1 200 OK\r\n" + headers + b"\r\n\r\n" + body)
            with self.subTest(headers=headers), patch.object(fetch, "MAX_BYTES", 4):
                with self.assertRaisesRegex(fetch.Refused, expected):
                    fetch.fetch({**REQUEST, "sha256": "0" * 64})
            self.assertEqual(list(self.files.iterdir()), [])
        self.replies(b"HTTP/1.1 200 OK\r\n\r\nabc")
        space = MagicMock(f_bavail=0, f_frsize=4096)
        with patch("os.fstatvfs", return_value=space), self.assertRaisesRegex(fetch.Refused, "storage"):
            fetch.fetch(REQUEST)
        self.assertEqual(list(self.files.iterdir()), [])

    def test_directory_and_destination_links_and_racing_writer(self):
        target = self.home / "existing"
        target.write_bytes(b"original")
        dest = self.files / "guide.txt"
        dest.symlink_to(target)
        with self.assertRaises(fetch.Refused):
            fetch.fetch(REQUEST)
        dest.unlink()
        dest.hardlink_to(target)
        with self.assertRaises(fetch.Refused):
            fetch.fetch(REQUEST)
        dest.unlink()
        self.files.rmdir()
        self.files.symlink_to(self.home)
        with self.assertRaises(OSError):
            fetch.fetch(REQUEST)
        self.files.unlink()
        self.files.mkdir(mode=0o755)
        self.files.chmod(0o755)
        with self.assertRaises(fetch.Refused):
            fetch.fetch(REQUEST)
        self.resolve.assert_not_called()
        self.files.chmod(0o700)
        self.replies(b"HTTP/1.1 200 OK\r\n\r\nabc")
        with patch("os.fsync", side_effect=lambda fd: dest.write_bytes(b"winner")):
            with self.assertRaises(FileExistsError):
                fetch.fetch(REQUEST)
        self.assertEqual(dest.read_bytes(), b"winner")
        self.assertEqual(target.read_bytes(), b"original")

    def test_stop_before_publication(self):
        for sig in (signal.SIGTERM, signal.SIGALRM):
            old = signal.signal(sig, fetch.stop)
            try:
                self.replies(b"HTTP/1.1 200 OK\r\n\r\npartial")
                with patch("os.fsync", side_effect=lambda fd: signal.raise_signal(sig)):
                    with self.assertRaisesRegex(fetch.Refused, "cancelled|timed out"):
                        fetch.fetch(REQUEST)
                self.assertEqual(list(self.files.iterdir()), [])
            finally:
                signal.signal(sig, old)

    def test_workspace_budget_includes_parallel_transfers(self):
        started = threading.Event()
        release = threading.Event()
        results = []

        def blocked():
            with fetch.downloads_dir(OWNER, REQUEST["generation"]) as directory:
                with fetch.reserve_download(directory, 3):
                    started.set()
                    results.append(release.wait(5))

        (self.files / "before").write_bytes(b"ab")
        with patch.object(fetch, "WORKSPACE_BYTES", 7):
            thread = threading.Thread(target=blocked)
            thread.start()
            try:
                self.assertTrue(started.wait(5))
                for headers in (b"Content-Length: 3\r\n", b""):
                    self.replies(b"HTTP/1.1 200 OK\r\n" + headers + b"\r\nabc")
                    with self.assertRaisesRegex(fetch.Refused, "budget"):
                        fetch.fetch(REQUEST)
                self.replies(b"HTTP/1.1 200 OK\r\n\r\nab")
                self.assertEqual(fetch.fetch(REQUEST)["bytes"], 2)
            finally:
                release.set()
                thread.join(5)
            self.assertEqual(results, [True])
            # A dead process can leave a marker, but cannot retain its lock.
            pending = self.files.parent / "reservations"
            (pending / "stale").write_bytes(b"")
            self.replies(b"HTTP/1.1 200 OK\r\n\r\nabc")
            self.assertEqual(fetch.fetch(dict(REQUEST, name="last"))["bytes"], 3)
            self.assertEqual(list(pending.iterdir()), [])
            self.replies(b"HTTP/1.1 200 OK\r\n\r\nx")
            with self.assertRaisesRegex(fetch.Refused, "budget"):
                fetch.fetch(dict(REQUEST, name="overflow"))
        with patch.object(fetch, "WORKSPACE_FILES", 3):
            self.replies(b"HTTP/1.1 200 OK\r\n\r\n")
            with self.assertRaisesRegex(fetch.Refused, "budget"):
                fetch.fetch(dict(REQUEST, name="empty"))

    def test_cli_rejects_invalid_input_without_echo(self):
        for raw in [b"invalid", b"a" * 32769, json.dumps({**REQUEST, "url": "https://secret@x.com"}).encode()]:
            run = subprocess.run([sys.executable, "-IB", fetch.__file__], input=raw,
                                 capture_output=True, check=True, timeout=5)
            self.assertEqual(run.stderr, b"")
            self.assertNotIn(b"secret", run.stdout)
            self.assertEqual(json.loads(run.stdout)["ok"], False)


@contextmanager
def stalled_download(url):
    class Response:
        headers = Message()

        def readinto(self, buffer):
            if not hasattr(self, "partial"):
                self.partial = True
                buffer[:4] = b"part"
                return 4
            reader, writer = os.pipe()
            try:
                print("stalled", flush=True)
                return len(os.read(reader, 1))
            finally:
                os.close(reader)
                os.close(writer)

    yield Response()


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP"))))
        (self.home / "tmp").mkdir(mode=0o700)
        self.enterContext(patch.object(fetch, "HOME", self.home))
        self.enterContext(patch.object(runner, "BASE", self.home / "tmp/workflows-research"))
        self.enterContext(patch.object(runner, "managed", return_value=True))
        self.space = runner.BASE / OWNER
        self.request = dict(REQUEST, generation=self.call("init")["generation"])

    def call(self, action):
        return runner.dispatch(dict(action=action, root=str(self.home), owner=OWNER))

    def stalled(self):
        proc = self.enterContext(subprocess.Popen(
            [sys.executable, "-IB", __file__, "--stall", str(self.home)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        self.addCleanup(proc.kill)
        proc.stdin.write(json.dumps(self.request))
        proc.stdin.close()
        self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
        self.assertEqual(proc.stdout.readline().strip(), "stalled")
        return proc

    def test_close_waits_for_all_stalled_transfers(self):
        children = [self.stalled(), self.stalled()]
        remove = shutil.rmtree

        def check_stopped(path):
            self.assertEqual(path, self.space)
            self.assertTrue(all(child.poll() is not None for child in children))
            self.assertEqual(list((path / "downloads").iterdir()), [])
            remove(path)

        with patch.object(shutil, "rmtree", side_effect=check_stopped):
            self.call("close")
        self.assertFalse(self.space.exists())
        for child in children:
            self.assertEqual(json.loads(child.stdout.read()), {"ok": False, "error": "Download cancelled."})
        self.call("close")

    def test_reopen_refuses_queued_and_half_registered_downloads_before_network(self):
        old = self.request["generation"]
        self.assertEqual(self.call("init")["generation"], old)
        lock = fcntl.lockf

        def reopen_before_lock(*args):
            self.call("close")
            self.call("init")
            lock(*args)

        with patch.object(fetch, "download") as download:
            with patch.object(fcntl, "lockf", side_effect=reopen_before_lock), self.assertRaises(OSError):
                fetch.fetch(self.request)
            new = self.call("init")["generation"]
            self.assertNotEqual(old, new)
            with self.assertRaisesRegex(fetch.Refused, "generation"):
                fetch.fetch(self.request)
            download.assert_not_called()
        runner.file_action(self.space, dict(action="close", closing=old))
        with fetch.downloads_dir(OWNER, new) as fd:
            self.assertEqual(os.listdir(fd), [])

    def test_changed_lock_owner_is_never_signalled(self):
        with patch.object(runner, "fetch_reader", side_effect=[os.getpid(), None, None]), \
                patch.object(signal, "pidfd_send_signal") as send:
            self.call("close")
            send.assert_not_called()

    def test_private_control_required_before_network(self):
        control = self.space / "control"
        with patch.object(fetch, "download") as download:
            control.chmod(0o755)
            with self.assertRaises(fetch.Refused):
                fetch.fetch(self.request)
            control.chmod(0o700)
            generation = control / "generation"
            saved = generation.rename(self.home / "saved")
            generation.symlink_to(saved)
            with self.assertRaises(OSError):
                fetch.fetch(self.request)
            download.assert_not_called()

    def test_failed_cancellation_preserves_workspace_and_can_retry(self):
        child = self.stalled()
        with patch.object(os, "pidfd_open", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.call("close")
        self.assertTrue(self.space.exists())
        self.assertIsNone(child.poll())
        with self.assertRaises(ValueError):
            self.call("init")
        child.send_signal(signal.SIGSTOP)
        self.assertTrue(os.WIFSTOPPED(os.waitpid(child.pid, os.WUNTRACED)[1]))
        self.call("close")
        self.assertEqual(child.poll(), -signal.SIGKILL)
        self.assertFalse(self.space.exists())


if __name__ == "__main__":
    if sys.argv[1:2] == ["--stall"]:
        fetch.HOME = Path(sys.argv[2])
        fetch.SPACE_RESERVE = 0
        fetch.download = stalled_download
        print(json.dumps(fetch.main()))
    else:
        unittest.main()
