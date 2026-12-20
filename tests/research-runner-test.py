"""Offline units. Pass --live outside an allocation for scheduled infer1 integration tests."""
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/research"))
import runner

LIVE = "--live" in sys.argv
if LIVE:
    sys.argv.remove("--live")


def owner():
    return f"wf-pilot-{uuid.uuid4()}"


class Unit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=os.getenv("QQ_JOB_TMP"))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.checkout = self.root / "target"
        (self.checkout / "assets").mkdir(parents=True)
        self.alias = self.root / "3sen"
        self.alias.symlink_to(self.checkout)
        self.owner = owner()
        self.base = self.root / "spaces"
        self.space = self.base / self.owner
        self.work = self.space / "work"
        self.enterContext(patch.multiple(runner, BASE=self.base, KEPT=self.root / "kept",
                                         STUDIES=self.root / "studies", ASSETS=self.alias / "assets"))
        self.enterContext(patch.object(runner, "managed", return_value=True))
        self.call("init")

    def call(self, action, **kw):
        return runner.dispatch({"owner": self.owner, "root": str(self.project), "action": action, **kw})

    def test_ownership_and_lifecycle(self):
        for field in (dict(owner="../other"), dict(owner="wf-pilot-foo"), dict(root="../project"),
                      dict(root=str(self.root))):
            with self.assertRaises(ValueError):
                self.call("close", **field)
        with self.assertRaises(ValueError):
            self.call("status", job="../control")
        self.assertEqual(self.space.stat().st_mode & 0o777, 0o700)
        (self.work / "result").write_text("abc")
        self.assertEqual(self.call("inspect", path=".")["entries"], ["result"])
        kept = Path(self.call("keep", path="/work/result")["path"])
        self.call("close")
        self.call("close")
        self.assertFalse(self.space.exists())
        self.assertEqual(kept.read_text(), "abc")
        self.assertFalse(kept.parent.stat().st_mode & 0o077)

    def test_copy_hold_and_snapshot(self):
        self.project = self.alias
        self.owner = owner()
        path = runner.STUDIES / "ju-test" / "pose.blend"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"model")
        with patch.object(runner.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "hold-id owner"
            result = self.call("copy", paths=[str(path)])
            add, release = run.call_args_list
            self.assertEqual(add.args[0][-1], path)
            self.assertEqual(release.args[0][-2:], ["release", "hold-id"])
            run.reset_mock()
            path.unlink()
            path.symlink_to(self.project)
            with self.assertRaises(ValueError):
                self.call("copy", paths=[str(path)])
            self.assertEqual(run.call_args_list[-1].args[0][-2:], ["release", "hold-id"])
        self.assertEqual(self.call("inspect", path=result["paths"][0])["text"], "model")

    def test_only_checkout_and_established_alias_can_import_character_inputs(self):
        asset = runner.ASSETS / "hero.blend"
        study = runner.STUDIES / "ju-test" / "pose.blend"
        study.parent.mkdir(parents=True)
        for path in (asset, study):
            path.write_bytes(b"model")
        (self.project / "assets").mkdir()
        (self.project / "assets/hero.blend").write_bytes(b"local")
        (self.project / "elsewhere").symlink_to(self.checkout)
        (self.project / "link").symlink_to(study.parent)
        with patch.object(runner, "hold") as hold:
            local, = self.call("copy", paths=["assets/hero.blend"])["paths"]
            self.assertEqual(self.call("inspect", path=local)["text"], "local")
            for root, source in (
                (self.project, asset), (self.project, asset.resolve()), (self.project, study),
                (self.project, "link/pose.blend"), (self.project, "elsewhere/assets/hero.blend"),
                (self.project, "../target/assets/hero.blend"),
                (self.project / "elsewhere", study), (self.project / "elsewhere", "assets/hero.blend"),
                (self.project / "elsewhere/assets", "hero.blend"),
                (self.root, "target"), (self.root, "studies/ju-test/pose.blend"),
                (self.checkout / "assets", "hero.blend"), (study.parent, "pose.blend"),
                (str(self.alias) + "/.", study), (str(self.alias) + "//", study),
                (str(self.project) + "/../3sen", study), ("/" + str(self.checkout), study),
            ):
                with self.subTest(root=root, source=source), self.assertRaises((ValueError, OSError)):
                    self.call("copy", owner=owner(), root=str(root), paths=[str(source)])
            hold.assert_not_called()
            hold.return_value = "hold-id owner"
            (self.checkout / "assets/file.exe").touch()
            (self.checkout / "assets/other").symlink_to(self.project)
            for root in (self.alias, self.checkout):
                self.project, self.owner = root, owner()
                for source in (asset, asset.resolve(), "assets/hero.blend", study):
                    copied, = self.call("copy", paths=[str(source)])["paths"]
                    self.assertEqual(self.call("inspect", path=copied)["text"], "model")
                for source in ("assets/file.exe", self.checkout / "assets/file.exe",
                               "assets/other/assets/hero.blend", "assets/../assets/hero.blend",
                               "assets//hero.blend", runner.STUDIES / "ju-test/../pose.blend",
                               runner.STUDIES / "unrelated/pose.blend"):
                    with self.subTest(source=source), self.assertRaises(ValueError):
                        self.call("copy", paths=[str(source)])

    def test_copy_character_export_and_editable_inputs(self):
        self.project, self.owner = self.checkout, owner()
        runtime = ("body.mesh.z", "a.tex.z", "b.tex.z", "mask.bin", "pose.cast",
                   "a.dat", "b.dat", "manifest.sha256")
        editable = ("base.obj.gz", "shape.target.gz", "skin.json.gz", "skeleton.rig")
        study = runner.STUDIES / "character-test" / "moves"
        moves = ("step.motion.gz", "turn.json.zst")
        groups = {runner.ASSETS / "runtime": runtime, runner.ASSETS / "editable": editable, study: moves}
        for directory, names in groups.items():
            directory.mkdir(parents=True)
            for name in names:
                (directory / name).write_text(name)
        with patch.object(runner, "hold", return_value="hold-id owner") as hold:
            copied = self.call("copy", paths=list(map(str, groups)))["paths"]
            self.assertEqual([call.args[1] for call in hold.call_args_list], ["add", "release"])
        for path, names in zip(copied, groups.values(), strict=True):
            for name in names:
                self.assertEqual(self.call("inspect", path=f"{path}/{name}")["text"], name)

    def test_character_inputs_reject_other_archives_and_sensitive_files(self):
        self.project, self.owner = self.alias, owner()
        for name in ("bundle.tar.gz", "data.gz", "image.z", "file.zst", "data.zip",
                     "body.mesh.gz", "obj.gz", "model.obj.gz.z", "shape.target.gz.exe"):
            (runner.ASSETS / name).touch()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsupported"):
                self.call("copy", paths=[f"assets/{name}"])
        for name in ("auth.json.gz", "auth.json.zst", "credentials.dat", "secret.mesh.z"):
            (runner.ASSETS / name).touch()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Sensitive"):
                self.call("copy", paths=[f"assets/{name}"])

    def test_unresolvable_alias_cannot_designate_a_different_project(self):
        self.alias.unlink()
        self.alias.symlink_to(self.root / "missing/../project")
        (self.project / "local.txt").write_text("local")
        with patch.object(runner, "hold") as hold:
            self.call("copy", paths=["local.txt"])
            with self.assertRaises(ValueError):
                self.call("copy", paths=[str(runner.STUDIES / "ju-test/pose.blend")])
            hold.assert_not_called()

    def test_release_failure_survives_cleanup_and_preserves_other_claims(self):
        self.project, self.owner = self.checkout, owner()
        study = runner.STUDIES / "ju-test" / "pose.blend"
        study.parent.mkdir(parents=True)
        study.touch()
        journal = self.base / self.owner / "control/hold"
        with patch.object(runner, "hold", side_effect=["own-id name", ValueError("busy")]):
            with self.assertRaisesRegex(ValueError, "busy"):
                self.call("copy", paths=[str(study)])
        record = runner.read(journal)
        self.assertEqual(record["id"], "own-id")
        listing = (f"other-id {self.owner} until done\n"
                   f"own-id {record['owner']} until private snapshot finished ju-test\n")
        with patch.object(runner, "hold", side_effect=[listing, ValueError("busy")]):
            with self.assertRaisesRegex(ValueError, "busy"):
                self.call("close")
        with patch.object(runner, "hold") as hold:
            runner.file_action(journal.parent.parent, dict(action="close", closing="stale"))
            hold.assert_not_called()
        self.assertEqual(runner.read(journal), record)
        with patch.object(runner, "hold", side_effect=[listing, "released"]) as hold:
            self.call("close")
            self.assertEqual([call.args[1:] for call in hold.call_args_list],
                             [("list",), ("release", "own-id")])
        self.assertFalse(journal.parent.parent.exists())

    def test_interrupted_add_and_already_released_cleanup(self):
        for released in (True, False):
            self.owner = owner()
            self.call("init")
            journal = self.base / self.owner / "control/hold"
            claim = self.owner + "-" + secrets.token_hex(16)
            runner.publish(journal, {"owner": claim, "id": "gone"} if released else {"owner": claim})
            listing = "unrelated other until done\n"
            if not released:
                listing += f"pending {claim} until private snapshot finished ju-test\n"
            with patch.object(runner, "hold", return_value=listing) as hold:
                self.call("close")
                self.assertEqual([call.args[1:] for call in hold.call_args_list],
                                 [("list",)] + ([] if released else [("release", "pending")]))
            self.assertFalse(journal.parent.parent.exists())

    def test_companion_files_and_sensitive_names(self):
        paths = ["model.gltf", "model.bin", "images/color.png", "tokenizer.json", "tokenizer_config.json"]
        (self.project / "images").mkdir()
        for path in paths:
            (self.project / path).write_text(path)
        copied = self.call("copy", paths=paths)["paths"]
        parent = Path(copied[0]).parent
        self.assertEqual(copied, [str(parent / path) for path in paths])
        for path in ("token.json", "api_token.txt", "tokenizer.json.key", "secret-tokenizer.json",
                     "tokenizer_config.json.bak", "my_tokenizer_config.json",
                     "auth.json", "id_rsa", "credentials/config.json", "password.txt"):
            target = self.project / path
            target.parent.mkdir(exist_ok=True)
            target.touch()
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Sensitive"):
                self.call("copy", paths=[path])

    def test_evidence_limits_and_reuse_survive_reopen(self):
        with patch.multiple(runner, KEPT_LIMIT=4, MAX_KEPT=2):
            (self.work / "result.txt").write_text("abc")
            first = self.call("keep", path="result.txt")
            self.call("close")
            self.call("init")
            path = self.work / "second.txt"
            path.write_text("xy")
            with self.assertRaisesRegex(ValueError, "storage limit"):
                self.call("keep", path=path.name)
            path.write_text("x")
            second = self.call("keep", path=path.name)
            path.write_text("")
            with self.assertRaisesRegex(ValueError, "Too many"):
                self.call("keep", path=path.name)
            path.write_text("abc")
            self.assertEqual(self.call("keep", path=path.name), first)
            self.assertEqual(Path(first["path"]).read_text(), "abc")
            self.assertEqual(Path(second["path"]).read_text(), "x")
            self.assertEqual(len(list((runner.KEPT / self.owner).iterdir())), 2)

    def test_reject_unsafe_inputs_and_outputs(self):
        (self.project / "dir").mkdir()
        (self.project / "dir/ok").write_text("abc")
        copied, = self.call("copy", paths=["dir"])["paths"]
        self.assertEqual(self.call("inspect", path=copied + "/ok")["text"], "abc")
        (self.project / "link").symlink_to(self.root)
        (self.project / "auth.key").write_text("abc")
        os.mkfifo(self.project / "pipe")
        os.link(self.project / "dir/ok", self.project / "alias")
        for path in ("../other", ".git/config", ".env", "auth.key", "link/project", "pipe",
                     "alias", str(self.root / "studies/unrelated/input.json"), "/etc/passwd"):
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                self.call("copy", paths=[path])
        (self.work / "escape").symlink_to(self.project)
        for action in ("inspect", "keep"):
            for path in ("escape/dir/ok", "../control/root", "/work/../control", "/etc/passwd"):
                with self.assertRaises((ValueError, OSError)):
                    self.call(action, path=path)
        (self.work / "link").symlink_to("/usr/bin/python3")
        (self.work / "large").write_bytes(b"123")
        with patch.object(runner, "LIMIT", 2), self.assertRaises(ValueError):
            runner.workspace_tree(self.work)

    def test_fail_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                runner.gpu_grant()
            with self.assertRaises(ValueError):
                runner.allocation(False)
        with patch.object(runner.ctypes, "CDLL", side_effect=OSError), self.assertRaises(OSError):
            runner.seccomp(-1)
        for kw in (dict(command=""), dict(command="true", gpu="yes"),
                   dict(command="true", timeoutSeconds=99999)):
            with self.assertRaises(ValueError):
                self.call("run", **kw)
        job = self.space / "control" / secrets.token_hex(16)
        job.mkdir()
        runner.save_status(job, "running", {}, None)
        self.assertEqual(self.call("status", job=job.name)["state"], "failed")

    def test_unpack_requires_authority_and_exact_download_name(self):
        for path in ("tool", "/packages/tool", "/downloads/../control/root", "/downloads/.name",
                     "/downloads/sub/file", "/downloads//bad", "/downloads/file.", "/downloads/-x"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.call("unpack", path=path)
        for fields in (dict(owner=owner()), dict(root=str(self.root))):
            with self.assertRaises(ValueError):
                self.call("unpack", path="/downloads/ok", **fields)
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            runner.allocation(False, unpack=True)
        args = runner.sandbox(self.space, False, 8, 9)
        self.assertNotIn("/downloads", args)
        self.assertNotIn("/packages", args)
        self.assertNotIn("--bind", args)
        self.assertIn("--ro-bind-fd", args)
        self.assertNotIn(str(self.space), " ".join(args))

    def test_even_a_forged_decoder_stream_is_bounded(self):
        def record(name, kind="file", data=b""):
            return json.dumps([name, kind, len(data)]).encode() + b"\n" + data

        valid = record("bin/tool", "exec", b"1234")
        for item in (record("../out"), record("/absolute"), record("dir/../../out"),
                     record("C:/file"), record("a\\b"), record("a\x00b"), record("a\nb"),
                     record("a/" * 65 + "x"), record("bin/./tool"), record("pipe", "fifo"),
                     record("link", "link", b"/etc/passwd"), record("link", "link", b"../out"),
                     record("link", "link", b"bin") + record("link/overwrite"),
                     record("link", "link", b"other") + record("other", "link", b"link"),
                     b'["negative","file",-1]\n', b'["bomb","file",9999999999]\n',
                     b'["truncated","file",4]\n', b"x" * 8193):
            with self.subTest(item=item[:60]), tempfile.TemporaryDirectory(dir=self.root) as stage:
                with self.assertRaises((ValueError, OSError)):
                    runner.receive_package(io.BytesIO(valid + item + b"done\n"), Path(stage), 1024, 20)
        self.assertFalse((self.root / "out").exists())
        for size, slots in ((3, 3), (4, 2)):
            with tempfile.TemporaryDirectory(dir=self.root) as stage, self.assertRaises(ValueError):
                runner.receive_package(io.BytesIO(valid + b"done\n"), Path(stage), size, slots)
        stage = self.space / "packages" / "test"
        stage.mkdir()
        result = runner.receive_package(io.BytesIO(valid + b"done\n"), stage, 4, 3)
        self.assertEqual(result, dict(entries=3, bytes=4))
        self.assertEqual(runner.package_usage(stage.parent), (4, 3))


@unittest.skipUnless(LIVE, "needs infer1 scheduler and bubblewrap")
class Live(unittest.TestCase):
    def setUp(self):
        self.owner = owner()
        self.space = runner.BASE / self.owner
        self.addCleanup(self.call, "close")
        self.call("init")

    def call(self, action, *, ok=True, **kw):
        request = {"owner": self.owner, "root": str(Path(__file__).resolve().parents[1]),
                   "action": action, **kw}
        r = subprocess.run(runner.RUNNER, input=json.dumps(request), text=True, capture_output=True,
                           env=dict(os.environ, RESEARCH_CANARY="never_inherit"), timeout=90)
        data = json.loads(r.stdout)
        self.assertEqual((r.returncode == 0, data["ok"]), (ok, ok), data)
        return data

    def wait(self, job, state="succeeded"):
        end = time.monotonic() + 150
        while time.monotonic() < end:
            r = self.call("status", job=job)
            if r["state"] not in runner.ACTIVE or (state == "running" and r["stdout"]):
                self.assertEqual(r["state"], state, r)
                return r
            time.sleep(0.2)
        self.fail("No result before deadline")

    def test_unpack_offline_tools(self):
        downloads = self.space / "downloads"
        with tarfile.open(downloads / "tools.tar.xz", "w:xz") as archive:
            archive.add("/usr/bin/sha256sum", arcname="./tools/bin/sha256sum")
            link = tarfile.TarInfo("tools/check")
            link.type, link.linkname = tarfile.SYMTYPE, "bin/sha256sum"
            archive.addfile(link)
        with zipfile.ZipFile(downloads / "scripts.zip", "w") as archive:
            entry = zipfile.ZipInfo("hello")
            entry.external_attr = 0o107555 << 16
            archive.writestr(entry, "#!/bin/sh\necho hello\n", compress_type=zipfile.ZIP_DEFLATED)
        tool = self.call("unpack", path="/downloads/tools.tar.xz")["path"]
        script = self.call("unpack", path="/downloads/scripts.zip")["path"]
        self.assertEqual(self.call("inspect", path=tool + "/tools")["entries"], ["bin", "check"])
        self.call("unpack", path="/downloads/scripts.zip", ok=False)
        self.call("keep", path=script + "/hello", ok=False)
        self.assertEqual((self.space / script[1:] / "hello").stat().st_mode & 0o7777, 0o700)
        job = self.call("run", command=f"""set -e
test "$({script}/hello)" = hello
test "$(echo abc | {tool}/tools/check)" = "$(echo abc | sha256sum)"
if touch /packages/write || rm {script}/hello; then exit 1; fi
test -z "$RESEARCH_CANARY"
test ! -e /home
test ! -e /archive
echo offline""")
        self.assertEqual(self.wait(job["job"])["stdout"], "offline\n")
        self.call("close")
        self.assertFalse(self.space.exists())

    def test_hostile_archives_roll_back(self):
        downloads = self.space / "downloads"
        archive_path = downloads / "bad"

        def refuse():
            self.call("unpack", path="/downloads/bad", ok=False)
            self.assertFalse((self.space / "control/unpacking").exists())
            self.assertEqual(list((self.space / "packages").iterdir()), [])
            self.assertEqual(list((self.space / "work").iterdir()), [])

        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE):
            with tarfile.open(archive_path, "w:gz") as archive:
                archive.addfile(tarfile.TarInfo("first"))
                entry = tarfile.TarInfo("unsafe")
                entry.type, entry.linkname = kind, "../../work"
                archive.addfile(entry)
                archive.addfile(tarfile.TarInfo("unsafe/escape"))
            refuse()
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("first", b"ok")
            archive.writestr("../../work/escape", b"oops")
        refuse()
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("first", b"ok")
            link = zipfile.ZipInfo("escape")
            link.external_attr = 0o120777 << 16
            archive.writestr(link, b"/work/private")
        refuse()
        with tarfile.open(archive_path, "w:gz") as archive:
            archive.addfile(tarfile.TarInfo("first"))
        archive_path.write_bytes(archive_path.read_bytes()[:-6])
        refuse()

    def test_install_isolation_resume_and_keep(self):
        (self.space / "downloads" / "input").write_text("readable")
        path, = self.call("copy", paths=["README.md"])["paths"]
        job = self.call("run", command=f"""set -e
test -s {path}
test "$(cat /downloads/input)" = readable
if touch /downloads/write /etc/write /usr/bin/write 2>/dev/null; then exit 1; fi
if unshare -Ur true; then exit 1; fi
python3 - <<'END'
import os, socket
for p in ['/home','/root','/etc/passwd','/run/user','/dev/nvidiactl','/dev/dri','/control',
          '/proc/1/root/home','/proc/sys/kernel','/downloads/write','/usr/bin/write']:
    assert not os.path.exists(p), p
for k in ['RESEARCH_CANARY','SSH_AUTH_SOCK','DISPLAY','DBUS_SESSION_BUS_ADDRESS','QQ_JOB_TMP']:
    assert k not in os.environ
for family in [socket.AF_INET, socket.AF_INET6, socket.AF_UNIX]:
    try: socket.socket(family)
    except PermissionError: continue
    raise AssertionError(family)
assert os.statvfs('/work').f_blocks * os.statvfs('/work').f_frsize <= {runner.LIMIT}
END
printf '#include <stdio.h>\\nint main(void){{puts("compiled");}}\\n' > test.c
gcc -o test test.c
python3 -m venv env
env/bin/pip install --no-index /usr/share/python-wheels/setuptools*.whl
ln -s /etc/passwd escape""")["job"]
        self.wait(job)
        self.call("status", job=job, owner=owner(), ok=False)
        self.call("keep", path="escape", ok=False)
        resumed = self.call("run", command="env/bin/python -c 'import setuptools' && ./test > result.txt")
        self.wait(resumed["job"])
        kept = Path(self.call("keep", path="/work/result.txt")["path"])
        self.addCleanup(shutil.rmtree, runner.KEPT / self.owner)
        self.call("close")
        self.assertFalse(self.space.exists())
        self.assertEqual(kept.read_text(), "compiled\n")

    def test_cancel_timeout_close(self):
        command = "trap '' TERM; echo running; sleep 60 & wait"
        job = self.call("run", command=command)["job"]
        self.wait(job, "running")
        self.call("run", command="true", ok=False)
        self.call("copy", paths=["README.md"], ok=False)
        self.assertEqual(self.call("cancel", job=job)["state"], "cancelled")
        timed = self.call("run", command=command, timeoutSeconds=1)
        self.assertEqual(self.wait(timed["job"], "failed")["code"], 124)
        flood = self.call("run", command="head -c 200000 /dev/zero; echo done")
        output = self.wait(flood["job"])["stdout"]
        self.assertTrue(output.endswith("done\n"))
        self.assertEqual(len(output), runner.TAIL)
        job = self.call("run", command=command)["job"]
        self.wait(job, "running")
        self.call("close")
        self.assertFalse(self.space.exists())

    def test_headless_h264(self):
        for gpu in (False, True):
            with self.subTest(gpu=gpu):
                if gpu and not Path("/dev/nvidia0").exists():
                    self.skipTest("no NVIDIA card")
                job = self.call("run", gpu=gpu, command="""set -eu
test -z "${DISPLAY-}${WAYLAND_DISPLAY-}"
ffmpeg -nostdin -v error -f lavfi -i testsrc2=size=64x48:rate=60 -frames:v 6 \
    -c:v libx264 -threads 1 -crf 18 -pix_fmt yuv420p -movflags +faststart -y clip.mp4
test "$(ffprobe -v error -select_streams v:0 -show_entries stream=codec_name \
    -of csv=p=0 clip.mp4)" = h264
ffmpeg -nostdin -v error -xerror -threads 1 -i clip.mp4 -pix_fmt yuv420p \
    -c:v rawvideo -threads 1 -f rawvideo -y decoded.yuv
test "$(stat -c %s decoded.yuv)" = "$((64 * 48 * 3 / 2 * 6))"
""")
                self.wait(job["job"])

    @unittest.skipUnless(Path("/dev/nvidia0").exists(), "no NVIDIA card")
    def test_offscreen_gpu(self):
        job = self.call("run", gpu=True, command="""set -e
test ! -e /dev/nvidia-modeset
test ! -e /dev/dri
vulkaninfo --summary | grep 'deviceName.*A2000'
python3 - <<'END'
import ctypes as c
lib = c.CDLL("libcuda.so.1")
ctx, p, n = c.c_void_p(), c.c_ulonglong(), c.c_int()
assert lib.cuInit(0) == lib.cuCtxCreate_v2(c.byref(ctx), 0, 0) == 0
assert lib.cuMemAlloc_v2(c.byref(p), 4096) == 0
assert lib.cuMemsetD32_v2(p, 71, 1024) == 0
assert lib.cuMemcpyDtoH_v2(c.byref(n), p, 4) == 0 and n.value == 71
END""")
        self.wait(job["job"])


if __name__ == "__main__":
    unittest.main()
