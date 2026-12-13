import contextlib
import io
import json
import shutil
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import preview_source as check


class Preview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.kit = self.root / "fit A"
        self.pointer = self.root / "current"
        self.pointer.symlink_to(self.kit)
        self.player = self.root / "player"
        self.player.write_bytes(b"binary GOLD shader")
        self.hud = self.root / "gold_hud.wgsl"
        self.hud.write_bytes(b"GOLD")
        self.dev = self.root / "dev"
        self.plan = self.root / "look", self.root / "land", self.root / "sub"
        self.actual = check.sources(*self.plan, self.dev)
        for files in [self.actual, check.sources(self.kit / "look", self.kit / "look/day.bin",
                                                self.kit / "motion/day.sub", self.kit / "moves")]:
            for name, path in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
        self.clip = self.root / "run 2.mp4"
        self.clip.write_bytes(b"movie")
        self.log = self.clip.with_suffix(".log")
        self.log.write_text(f"private guard.cast a12 on {self.plan[0]}\n"
                            f"pass draws 3 triangles from {self.plan[1]}\n"
                            f"perf: THREE_SEN_PERF_SUB: 5 substitutions from {self.plan[2]}\n"
                            f"video: 7 pictures to {self.clip} (h264)\n")

    def result(self, code, *, plan=False, light="day"):
        args = [self.pointer, self.player, self.dev, self.hud, "--light", light]
        args += ["--plan", *self.plan] if plan else ["--clip", self.clip]
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(check.main(list(map(str, args))), code, err.getvalue())
        if code != 2:
            return json.loads(out.getvalue())

    def test_same_bytes_with_different_paths(self):
        self.assertEqual(self.result(0, plan=True), self.result(0))

    def test_alias_moved_after_capture(self):
        self.result(0, plan=True)
        newer = self.root / "fit B"
        shutil.copytree(self.kit, newer)
        (newer / "motion/day.sub").write_text("new")
        self.pointer.unlink()
        self.pointer.symlink_to(newer)
        self.assertEqual(self.result(3)["differences"], ["motion"])

    def test_isolates_each_input(self):
        for name, path in self.actual.items():
            with self.subTest(name=name):
                path.write_text("other")
                self.assertEqual(self.result(3)["differences"], [name])
                path.write_text(name)

    def test_night_uses_moving_guard_and_its_own_light(self):
        for role, target in (("light", "look/night.bin"), ("motion", "motion/night.sub")):
            (self.kit / target).write_text("night " + role)
        decoy = self.kit / "dev/assets/fighter/poses/guard.json"
        decoy.parent.mkdir(parents=True)
        decoy.write_text("standing only")
        self.assertEqual(self.result(3, light="night")["differences"], ["light", "motion"])
        for role in ("light", "motion"):
            self.actual[role].write_text("night " + role)
        self.result(0, light="night")

    def test_stale_hud_and_empty_source(self):
        self.hud.write_bytes(b"latest")
        self.assertEqual(self.result(3)["differences"], ["HUD source absent from player"])
        self.hud.write_bytes(b"")
        self.result(2)

    def test_missing_or_mixed_evidence(self):
        self.result(2, light="night")
        text = self.log.read_text()
        for problem in (text + text, text.replace("run 2", "other"), text.replace("5 substitutions", "0 substitutions"),
                        text.replace(str(self.plan[0]), "look"), ""):
            self.log.write_text(problem)
            self.result(2)


if __name__ == "__main__":
    unittest.main()
