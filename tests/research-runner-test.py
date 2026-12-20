"""Offline units. Pass --live outside an allocation for scheduled infer1 integration tests."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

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
        self.owner = owner()
        self.base = self.root / "spaces"
        self.space = self.base / self.owner
        self.work = self.space / "work"
        self.enterContext(patch.multiple(runner, BASE=self.base, KEPT=self.root / "kept",
                                         STUDIES=self.root / "studies", ASSETS=self.root / "assets"))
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
