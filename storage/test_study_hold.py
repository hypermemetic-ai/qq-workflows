import contextlib
import fcntl
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study_hold as holds


class StudyHold(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve() / "studies"
        self.lock = root.parent / "archive.lock"
        self.lock.touch()
        self.root = root
        self.a, self.b, self.c = (root / s for s in ("reader", "relay", "source"))
        for d in (self.a, self.b, self.c):
            d.mkdir(parents=True)
        self.file = self.c / "input"
        self.file.write_text("read only")
        self.path = self.a / "start"
        self.path.symlink_to(self.b / "route")
        (self.b / "route").symlink_to("../source/input")
        self.enterContext(patch.multiple(holds, ROOT=root, LOCK=self.lock, LOCK_OWNER=os.getuid()))

    def command(self, *args, fails=False):
        out = io.StringIO()
        with patch.object(sys, "argv", ["study-hold", *map(str, args)]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            if fails:
                with self.assertRaises(SystemExit) as error:
                    holds.main()
                self.assertEqual(error.exception.code, 2)
            else:
                holds.main()
        return out.getvalue()

    def hold(self, source=None):
        return self.command("add", "--owner", "reader", "--until", "replacement", source or self.path).split()[0]

    def test_trace_includes_directories_before_parent_steps(self):
        self.assertEqual(self.command("plan", self.path).splitlines(), ["reader","relay","source"])
        self.assertEqual(self.command("plan", self.b/".."/"source"/"input").splitlines(), ["relay","source"])
        self.assertFalse((self.root/holds.INDEX).exists())

    def test_independent_claims_and_release(self):
        first = self.hold()
        second = self.hold()
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.command("list").splitlines()), 2)
        for d in (self.a, self.b, self.c):
            self.assertEqual((d/(".study-hold-"+first)).stat().st_nlink, 2)
        self.command("release", first)
        self.command("release", first, fails=True)
        self.assertIn(second, self.command("check", second))
        self.command("release", second)
        self.assertFalse(self.command("list"))
        self.assertEqual(self.path.read_text(), "read only")

    def test_busy_missing_and_wrong_lock(self):
        with self.lock.open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("busy", self.command("list", fails=True))
        with patch.object(holds, "LOCK_OWNER", -1):
            self.command("list", fails=True)
        self.lock.unlink()
        self.command("list", fails=True)
        self.assertFalse(self.lock.exists())
        self.lock.symlink_to(self.file)
        self.command("list", fails=True)

    def test_recovery_archive_and_escape(self):
        pending = self.root.parent / holds.PENDING / self.b.name
        pending.mkdir(parents=True)
        self.assertIn("recovery pending", self.command("plan", self.path, fails=True))
        pending.rmdir()
        link = self.root / "archived"
        link.symlink_to(self.c)
        self.command("plan", link, fails=True)
        for dest in (self.root.parent, "../..", self.path):
            self.path.unlink()
            self.path.symlink_to(dest)
            self.command("plan", self.path, fails=True)

    def test_replaced_link_is_never_unlinked(self):
        key = self.hold()
        marker = self.c / (".study-hold-"+key)
        marker.unlink()
        marker.symlink_to(self.file)
        self.command("release", key, fails=True)
        self.assertTrue(marker.is_symlink())
        self.assertTrue((self.a/marker.name).exists())
        self.assertEqual(self.file.read_text(), "read only")

    def test_extra_link_and_altered_record(self):
        key = self.hold()
        marker = self.a / (".study-hold-"+key)
        extra = self.a / "copy"
        os.link(marker, extra)
        self.command("release", key, fails=True)
        extra.unlink()
        marker.chmod(0o600)
        marker.write_text("changed")
        self.command("release", key, fails=True)
        self.assertTrue(marker.exists())

    def test_retargeted_input_keeps_its_old_claim(self):
        key = self.hold()
        self.path.unlink()
        self.path.symlink_to(self.root / "relay")
        self.command("check", key, fails=True)
        self.command("release", key)
        self.assertTrue(self.path.is_symlink())

    def test_partial_create_rolls_back_only_new_notes(self):
        keep = self.hold(self.file)
        link = os.link
        def busy(a, b, **kwargs):
            if b.parent == self.c:
                raise FileExistsError("conflict")
            link(a, b, **kwargs)
        with patch.object(os, "link", busy):
            self.command("add", "--owner", "test", "--until", "end", self.path, fails=True)
        self.assertEqual(self.command("list").split()[0], keep)
        self.assertEqual(len(list(self.a.glob(".study-hold-*"))), 0)

    def test_replaced_directory_prevents_release(self):
        key = self.hold()
        self.a.rename(self.root/"old")
        self.a.mkdir()
        self.command("release", key, fails=True)
        self.assertTrue((self.b/(".study-hold-"+key)).exists())


if __name__ == "__main__":
    unittest.main()
