import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study_pack as pack


@unittest.skipUnless(shutil.which('zstd'), 'needs zstd')
class Batch(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.arc = self.root / 'set.tar.zst'
        self.out = self.root / 'restored'
        self.packs = [self.root / x for x in ('first', 'second try')]
        for i, d in enumerate(self.packs):
            d.mkdir()
            (d/'body').write_bytes(b'x' * i + b'common' * 50000 + bytes([i]))
            (d/'empty').touch()

    def test_recover_without_sources(self):
        expected = {p.relative_to(self.root): p.read_bytes() for d in self.packs for p in d.iterdir()}
        size, stored = pack.save(self.arc, self.packs)
        self.assertLess(stored, size)
        for name, data in expected.items():
            self.assertEqual((self.root/name).read_bytes(), data)
        for p in self.packs:
            shutil.rmtree(p)
        pack.restore(self.arc, self.out)
        self.assertEqual(expected, {p.relative_to(self.out): p.read_bytes() for p in self.out.glob('*/*')})

    def test_no_overwrites(self):
        pack.save(self.arc, self.packs)
        orig = self.arc.read_bytes()
        self.assertRaises(ValueError, pack.save, self.arc, self.packs)
        self.assertRaises(FileExistsError, pack.restore, self.arc, self.packs[0])
        self.assertEqual(self.arc.read_bytes(), orig)

    def test_linked_nested_and_ambiguous_inputs(self):
        d = self.packs[0]
        for name in ('child', 'link', 'outside', 'hard'):
            q = d / name
            if name == 'child':
                q.mkdir()
            elif name == 'hard':
                os.link(d/'body', q)
            else:
                q.symlink_to('body' if name == 'link' else self.packs[1]/'body')
            self.assertRaises(ValueError, pack.save, self.arc, [d])
            q.rmdir() if name == 'child' else q.unlink()
        alias = self.root/'alias'
        alias.symlink_to(d)
        for inputs in ([alias], [d, d], []):
            self.assertRaises(ValueError, pack.save, self.arc, inputs)
        self.assertRaises(ValueError, pack.save, d/'out', [d])
        self.assertFalse(self.arc.exists())

    def test_changed_before_publish(self):
        original = pack.decode
        def changed(src):
            result = original(src)
            (self.packs[1]/'late').touch()
            return result
        with patch.object(pack, 'decode', changed):
            self.assertRaises(ValueError, pack.save, self.arc, self.packs)
        self.assertFalse(self.arc.exists())
        self.assertTrue((self.packs[1]/'late').exists())

    def test_bad_checksum_at_end_of_frame(self):
        pack.save(self.arc, self.packs)
        self.arc.write_bytes(self.arc.read_bytes()[:-2])
        self.assertRaises((tarfile.TarError, subprocess.CalledProcessError, ValueError),
                          pack.restore, self.arc, self.out)
        self.assertFalse(self.out.exists())

    def test_invalid_members_and_missing_hashes(self):
        for name in ('../escape', '/abs', 'name', 'a/b/c', 'a/f'):
            raw = io.BytesIO()
            with tarfile.open(fileobj=raw, mode='w') as tar:
                tar.addfile(tarfile.TarInfo(name))
            self.arc.write_bytes(subprocess.check_output(['zstd', '-qc'], input=raw.getvalue()))
            self.assertRaises(ValueError, pack.restore, self.arc, self.out)
            self.assertFalse(self.out.exists())
            self.assertFalse((self.root/'escape').exists())


if __name__ == '__main__':
    unittest.main()
