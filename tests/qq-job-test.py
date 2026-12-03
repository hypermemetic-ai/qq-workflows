#!/usr/bin/env python3
"""Bounded launcher tests. No systemd units are started.

One tiny subprocess proves inheritable-pipe handling by reading seven bytes.

The separate operator-run live proof uses --profile oom-proof for a disposable
ArrayBuffer allocation, then checks that the unit and its descendants are gone.
"""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("qq_job", Path(__file__).resolve().parents[1] / "scripts/qq-job.py")
JOB = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(JOB)
UNIT = "qq-job-" + "1" * 32 + ".scope"


class InstallerTest(unittest.TestCase):
    begin = b"<!-- QQ_JOB_RESOURCE_START -->"
    end = b"<!-- QQ_JOB_RESOURCE_END -->"
    original_block = begin + b"\nprevious guidance\n" + end
    prefix = b"private \xff notes\r\n\r\n"
    suffix = b"  \r\nprivate notes with no final newline"

    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        root = Path(temporary.name)
        cls.source = root / "checkout"
        cls.source.mkdir()
        repo = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("installer", repo / "scripts/install-qq-job.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        for name in ("scripts/install-qq-job.py", *installer.FILES):
            target = cls.source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo / name, target)
        cls.bin = root / "bin"
        cls.bin.mkdir()
        systemctl = cls.bin / "systemctl"
        systemctl.write_text('#!/bin/sh\nif [ "$2" = restart ] && [ "$FAIL_RESTART" = 1 ]; then exit 1; fi\n')
        systemctl.chmod(0o700)
        for command in (["init", "-q"], ["add", "."],
                        ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                         "commit", "-qm", "fixture"]):
            subprocess.run(["git", *command], cwd=cls.source, check=True,
                           env={"HOME": str(root), "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1"})

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "fixture home"
        self.agreements = self.home / ".codex/AGENTS.md"
        self.agreements.parent.mkdir(parents=True)
        template = (self.source / "config/qq-job/agent-guidance.txt").read_bytes()
        launcher = os.fsencode(shlex.quote(str(self.home / ".local/bin/qq-job")))
        self.rendered = template.replace(b"{{QQ_JOB}}", launcher).rstrip(b"\n")

    def install(self, *, fail_restart=False):
        env = {"HOME": str(self.home), "PATH": str(self.bin) + os.pathsep + os.defpath,
               "FAIL_RESTART": "1" if fail_restart else "0"}
        return subprocess.run([sys.executable, "-I", self.source / "scripts/install-qq-job.py"],
                              cwd=self.source, env=env, capture_output=True, text=True, timeout=15)

    def private_target(self):
        target = self.root / "private/instructions"
        target.parent.mkdir()
        self.agreements.symlink_to(os.path.relpath(target, self.agreements.parent))
        return target

    def test_updates_private_target_atomically_through_symlink(self):
        target = self.private_target()
        original_link = self.agreements.readlink()
        original = self.prefix + self.original_block + self.suffix
        target.write_bytes(original)
        target.chmod(0o640)
        previous = self.root / "previous"
        previous.hardlink_to(target)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.agreements.readlink(), original_link)
        self.assertEqual(target.read_bytes(), self.prefix + self.rendered + self.suffix)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
        self.assertEqual(previous.read_bytes(), original)

    def test_regular_file_and_unchanged_reinstall(self):
        self.agreements.write_bytes(self.original_block)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.agreements.is_symlink())
        self.assertEqual(self.agreements.read_bytes(), self.rendered)
        before = self.agreements.stat()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        after = self.agreements.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

    def test_refuses_bad_markers_before_writing(self):
        target = self.private_target()
        for block in (b"", self.begin, self.end, self.begin + self.original_block,
                      self.original_block + self.end, self.end + self.begin):
            with self.subTest(block=block):
                original = self.prefix + block + self.suffix
                target.write_bytes(original)
                before = target.stat()
                result = self.install()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("marker", result.stderr)
                self.assertEqual(list(self.home.iterdir()), [self.agreements.parent])
                self.assertTrue(self.agreements.is_symlink())
                self.assertEqual(self.agreements.read_bytes(), original)
                self.assertEqual(target.stat().st_ino, before.st_ino)
                self.assertEqual(target.stat().st_mtime_ns, before.st_mtime_ns)

    def test_refuses_dangling_link(self):
        target = self.private_target()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("regular file", result.stderr)
        self.assertTrue(self.agreements.is_symlink())
        self.assertFalse(target.exists())
        self.assertEqual(list(self.home.iterdir()), [self.agreements.parent])

    def test_activation_failure_restores_private_target(self):
        target = self.private_target()
        original_link = self.agreements.readlink()
        original = self.prefix + self.original_block + self.suffix
        target.write_bytes(original)
        target.chmod(0o640)
        result = self.install(fail_restart=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("restart", result.stderr)
        self.assertEqual(self.agreements.readlink(), original_link)
        self.assertEqual(target.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)


class JobTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.policy = copy.deepcopy(JOB.DEFAULT_POLICY)
        self.policy["state_dir"] = str(self.directory / "state")
        self.policy["monitor_state_dir"] = str(self.directory / "monitor")
        self.profile = self.policy["profiles"]["default"]

    def cgroup(self, unit=UNIT):
        aggregate = self.directory / "cgroup" / "qqjobs.slice"
        path = aggregate / unit
        path.mkdir(parents=True, exist_ok=True)
        for filename, setting in [("memory.high", "memory_high_bytes"),
                                  ("memory.max", "memory_max_bytes"),
                                  ("memory.swap.max", "memory_swap_max_bytes")]:
            (path / filename).write_text(str(self.profile[setting]))
            (aggregate / filename).write_text(str(self.policy["aggregate"][setting]))
        for filename, value in {"pids.max": self.profile["tasks_max"], "cpu.weight": 50,
                                "memory.oom.group": 1, "cgroup.events": "populated 0\nfrozen 0\n"}.items():
            (path / filename).write_text(str(value))
        return path

    def record(self, unit=UNIT):
        record = {"unit": unit, "cwd": "/private/project", "executable": "/usr/bin/node",
                  "profile": "default", "limits": self.profile, "status": "starting",
                  "scope_start_requested": False}
        JOB.atomic_json(JOB.job_record_path(self.policy, unit), record)
        return record

    def fake_bus(self, calls):
        class Bus:
            def start_scope(self, unit, properties):
                calls.append((unit, properties))

            def close(self):
                calls.append("closed")
        return Bus

    def test_default_budgets_and_explicit_small_proof(self):
        JOB.validate_policy(self.policy)
        self.assertEqual(self.profile["memory_max_bytes"], 4 * JOB.GIB)
        self.assertEqual(self.profile["memory_swap_max_bytes"], 256 * JOB.MIB)
        self.assertEqual(self.policy["profiles"]["oom-proof"]["memory_max_bytes"], 64 * JOB.MIB)
        self.assertEqual(self.policy["profiles"]["oom-proof"]["memory_high_bytes"], 64 * JOB.MIB)
        self.assertEqual(self.policy["profiles"]["oom-proof"]["memory_swap_max_bytes"], 0)

    def test_profile_increases_require_operator_configuration(self):
        with self.assertRaisesRegex(JOB.ContainmentError, "not approved"):
            JOB.profile_for(self.policy, "unapproved-large")
        self.policy["profiles"]["larger"] = dict(self.profile, memory_max_bytes=6 * JOB.GIB)
        JOB.validate_policy(self.policy)
        self.assertEqual(JOB.profile_for(self.policy, "larger")[1]["memory_max_bytes"], 6 * JOB.GIB)

    def test_policy_refuses_unlimited_and_above_aggregate_budgets(self):
        for value in ["max", True, 0, -1, 2 ** 64]:
            with self.subTest(value=value):
                policy = copy.deepcopy(self.policy)
                policy["profiles"]["default"]["memory_max_bytes"] = value
                with self.assertRaises(JOB.ContainmentError):
                    JOB.validate_policy(policy)
        self.profile["memory_swap_max_bytes"] = 2 * JOB.GIB
        with self.assertRaisesRegex(JOB.ContainmentError, "aggregate"):
            JOB.validate_policy(self.policy)

    def test_operator_policy_rejects_group_write(self):
        path = self.directory / "policy.json"
        path.write_text(json.dumps(self.policy))
        path.chmod(0o660)
        with self.assertRaisesRegex(JOB.ContainmentError, "operator-owned"):
            JOB.load_policy(path)
        path.chmod(0o600)
        self.assertEqual(JOB.load_policy(path)["slice"], "qqjobs.slice")

    def test_sender_pid_is_zero_even_in_a_pid_namespace(self):
        with mock.patch.object(JOB.os, "getpid", return_value=3):
            properties = JOB.scope_properties(self.policy, self.profile)
        self.assertIn(("PIDs", "au", [0]), properties)
        self.assertIn(("OOMPolicy", "s", "kill"), properties)
        names = [row[0] for row in properties]
        self.assertNotIn("ExecStart", names)
        self.assertNotIn("CPUQuotaPerSecUSec", names)
        self.assertNotIn("IOWeight", names)

    def test_verified_gate_executes_literal_arguments_with_caller_environment(self):
        calls, execution = [], []
        path = self.cgroup()
        self.record()
        cwd = os.getcwd()
        command = ["/bin/echo", "$HOME", "a b", "$(touch /tmp/never-created)"]
        with mock.patch.dict(os.environ, {"QQ_JOB_TEST_SENTINEL": "preserved"}):
            JOB.child_gate(UNIT, "default", command, self.policy, self.fake_bus(calls),
                           lambda: path, lambda *args: execution.append(args))
        self.assertEqual(os.getcwd(), cwd)
        self.assertEqual(execution[0][:2], (command[0], command))
        self.assertEqual(execution[0][2]["QQ_JOB_TEST_SENTINEL"], "preserved")
        self.assertEqual(calls[0][0], UNIT)
        self.assertEqual(calls[-1], "closed")
        self.assertEqual(JOB.bounded_json(JOB.job_record_path(self.policy, UNIT))["status"], "running")

    def test_gate_never_executes_when_kernel_limits_are_missing_or_unlimited(self):
        path = self.cgroup()
        self.record()
        for broken in ["max", str(self.profile["memory_max_bytes"] + 1), None]:
            with self.subTest(broken=broken):
                limit = path / "memory.max"
                limit.unlink(missing_ok=True)
                if broken is not None:
                    limit.write_text(broken)
                execute = mock.Mock()
                with self.assertRaises(JOB.ContainmentError):
                    JOB.child_gate(UNIT, "default", ["/bin/true"], self.policy,
                                   self.fake_bus([]), lambda: path, execute)
                execute.assert_not_called()

    def test_gate_never_executes_if_scope_attachment_is_denied(self):
        self.record()
        execute = mock.Mock()
        bus = mock.Mock()
        bus.start_scope.side_effect = JOB.ContainmentError("sandbox denied bus access")
        with self.assertRaisesRegex(JOB.ContainmentError, "sandbox denied"):
            JOB.child_gate(UNIT, "default", ["/bin/true"], self.policy, lambda: bus,
                           lambda: self.cgroup(), execute)
        execute.assert_not_called()
        bus.close.assert_called_once()
        record = JOB.bounded_json(JOB.job_record_path(self.policy, UNIT))
        self.assertEqual(record["status"], "starting")
        self.assertTrue(record["scope_start_requested"])
        with self.assertRaisesRegex(JOB.ContainmentError, "capacity"):
            JOB.prune_records(JOB.job_record_path(self.policy, UNIT).parent, 0)

    def test_bus_connection_denial_is_durably_refused_and_reclaimable(self):
        self.record()
        execute = mock.Mock()
        connect = mock.Mock(side_effect=PermissionError("sandbox denied bus connection"))
        with self.assertRaisesRegex(PermissionError, "denied bus connection"):
            JOB.child_gate(UNIT, "default", ["/bin/true"], self.policy, connect, execute=execute)
        execute.assert_not_called()
        record_path = JOB.job_record_path(self.policy, UNIT)
        record = JOB.bounded_json(record_path)
        self.assertEqual(record["status"], "refused")
        self.assertEqual(record["refusal_phase"], "before_start")
        self.assertIs(record["scope_start_requested"], False)
        self.assertEqual(record["exit_status"], JOB.FAILURE)
        self.assertEqual(JOB.prune_records(record_path.parent, 0), 0)
        self.assertFalse(record_path.exists())

    def test_parent_completes_pre_start_refusal_without_manager_access(self):
        policy = self.policy

        class RefusedChild:
            def __init__(self, argv, **kwargs):
                unit = argv[3]
                path = JOB.job_record_path(policy, unit)
                record = JOB.bounded_json(path)
                record.update(status="refused", refusal_phase="before_start",
                              scope_start_requested=False, exit_status=JOB.FAILURE)
                JOB.atomic_json(path, record)

            def poll(self):
                return JOB.FAILURE

            def wait(self):
                return JOB.FAILURE

        with mock.patch.object(JOB, "control_unit", side_effect=JOB.ContainmentError("manager access denied")) as control:
            self.assertEqual(JOB.launch(["/bin/true"], policy, popen=RefusedChild), JOB.FAILURE)
        control.assert_not_called()
        record = JOB.status_report(policy)["jobs"][0]
        self.assertEqual(record["status"], "refused")
        self.assertEqual(record["exit_status"], JOB.FAILURE)

    def test_gate_requires_aggregate_and_group_oom_limits(self):
        path = self.cgroup()
        (path.parent / "memory.max").write_text("max")
        with self.assertRaises(JOB.ContainmentError):
            JOB.verify_limits(path, UNIT, self.policy, self.profile)
        (path.parent / "memory.max").write_text(str(self.policy["aggregate"]["memory_max_bytes"]))
        (path / "memory.oom.group").write_text("0")
        with self.assertRaisesRegex(JOB.ContainmentError, "group OOM"):
            JOB.verify_limits(path, UNIT, self.policy, self.profile)

    def test_only_own_unique_units_can_be_controlled(self):
        with mock.patch.object(JOB.subprocess, "run") as run:
            with self.assertRaisesRegex(JOB.ContainmentError, "non-job"):
                JOB.control_unit("paseo.service", "stop")
            run.assert_not_called()

    def test_cgroup_path_rejects_escape_and_requires_v2(self):
        proc, mount = self.directory / "proc", self.directory / "mount"
        (proc / "self").mkdir(parents=True)
        for content in ["1:memory:/job\n", "0::/../escaped\n"]:
            (proc / "self/cgroup").write_text(content)
            with self.assertRaises(JOB.ContainmentError):
                JOB.cgroup_path(proc, mount)
        (proc / "self/cgroup").write_text("0::/user.slice/qqjobs.slice/" + UNIT + "\n")
        self.assertEqual(JOB.cgroup_path(proc, mount), mount / "user.slice/qqjobs.slice" / UNIT)

    def test_shell_string_is_passed_once_without_requoting(self):
        command = "printf '%s' '$HOME'; exit 19"
        self.assertEqual(JOB.shell_argv(command), ["/bin/bash", "-lc", command])
        self.assertEqual(JOB.shell_argv(command, "/bin/zsh", False), ["/bin/zsh", "-c", command])
        with self.assertRaises(JOB.ContainmentError):
            JOB.shell_argv(command, "bash")

    def test_launch_preserves_exit_stream_inheritance_and_fast_command_record(self):
        self.assert_launch_result(23, 23)

    def test_launch_preserves_signal_status_and_forwards_before_attachment(self):
        self.assert_launch_result(-signal.SIGTERM, 128 + signal.SIGTERM, early_signal=True)

    def test_gate_launch_preserves_an_inheritable_pipe(self):
        # Exercise an actual inheritable descriptor, as used by make's jobserver.
        # The fixture child reads a fixed seven bytes and exits; no scope starts.
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        os.set_inheritable(read_fd, True)
        os.write(write_fd, b"literal")
        os.close(write_fd)

        def spawn(argv, **kwargs):
            self.assertEqual(kwargs, {"close_fds": False})
            unit = argv[3]
            path = self.cgroup(unit)
            record_path = JOB.job_record_path(self.policy, unit)
            record = JOB.bounded_json(record_path)
            record.update(status="running", cgroup=str(path))
            JOB.atomic_json(record_path, record)
            return subprocess.Popen([sys.executable, "-c",
                                     "import os,sys; sys.exit(0 if os.read(int(sys.argv[1]),7)==b'literal' else 7)",
                                     str(read_fd)], **kwargs)

        with mock.patch.object(JOB, "control_unit", return_value=subprocess.CompletedProcess([], 0, "Result=success\n", "")):
            self.assertEqual(JOB.launch(["/fixture"], self.policy, popen=spawn), 0)

    def assert_launch_result(self, child_status, expected, early_signal=False):
        calls, controls, sent = [], [], []
        policy = self.policy
        fixture = self.cgroup

        class Child:
            def __init__(self, argv, *, close_fds):
                self_test.assertIs(close_fds, False)
                calls.append(argv)
                unit = argv[3]
                path = fixture(unit)
                record_path = JOB.job_record_path(policy, unit)
                record = JOB.bounded_json(record_path)
                record.update(status="running", cgroup=str(path))
                JOB.atomic_json(record_path, record)
                self.first = True
                self.forwarding = False

            def poll(self):
                if early_signal and self.first:
                    self.first = False
                    self.forwarding = True
                    signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
                    self.forwarding = False
                if self.forwarding:
                    return None
                return child_status

            def wait(self):
                return child_status

            def send_signal(self, number):
                sent.append(number)

        def control(unit, *args):
            controls.append((unit, args))
            return subprocess.CompletedProcess([], 1 if args[0] == "kill" else 0,
                                               "Result=success\nMemoryPeak=123\n", "not loaded" if args[0] == "kill" else "")

        # Reentrant poll from signal forwarding must not emit the same signal.
        self_test = self
        command = ["/bin/echo", "literal $HOME", "two words"]
        with mock.patch.object(JOB, "control_unit", side_effect=control):
            result = JOB.launch(command, policy, popen=Child)
        self.assertEqual(result, expected)
        self.assertEqual(calls[0][7:], command)
        self.assertIn((calls[0][3], ("stop",)), controls)
        rows = JOB.status_report(policy)["jobs"]
        self.assertEqual(rows[0]["status"], "finished")
        self.assertEqual(rows[0]["exit_status"], expected)
        if early_signal:
            self.assertEqual(sent, [signal.SIGTERM])

    def test_cleanup_detects_remaining_descendants(self):
        path = self.cgroup()
        (path / "cgroup.events").write_text("populated 1\nfrozen 0\n")
        with mock.patch.object(JOB, "control_unit", return_value=subprocess.CompletedProcess([], 0, "", "")), \
             mock.patch.object(JOB.time, "monotonic", side_effect=[0, 4]):
            with self.assertRaisesRegex(JOB.ContainmentError, "descendants remain"):
                JOB.cleanup_scope(UNIT, path)

    def test_oom_incident_is_private_bounded_and_excludes_arguments_and_environment(self):
        self.policy["max_job_records"] = 1
        record = self.record()
        record.update(argv=["SECRET_ARGUMENT"], environment={"token": "SECRET_ENV"})
        JOB.record_oom(self.policy, record, {"events": {"oom_kill": 1}}, "oom-kill")
        directory = self.directory / "monitor/incidents"
        path = next(directory.glob("*.json"))
        text = path.read_text()
        self.assertNotIn("SECRET", text)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        record["unit"] = "qq-job-" + "2" * 32 + ".scope"
        JOB.record_oom(self.policy, record, {}, "oom-kill")
        self.assertEqual(len(list(directory.glob("*.json"))), 1)

    def test_normal_failure_is_not_reported_as_oom(self):
        JOB.record_oom(self.policy, self.record(), {}, "exit-code")
        self.assertFalse((self.directory / "monitor/incidents").exists())

    def test_pruning_keeps_running_jobs_and_newest_completed_records(self):
        path = JOB.job_record_path(self.policy, UNIT)
        for number, status in [(1, "finished"), (2, "finished"), (3, "running")]:
            unit = "qq-job-" + str(number) * 32 + ".scope"
            JOB.atomic_json(path.parent / (unit + ".json"), {"status": status, "finished_at": number})
        JOB.prune_records(path.parent, 2)
        self.assertEqual(len(list(path.parent.glob("*.json"))), 2)

    def test_prior_boot_records_are_reclaimed_even_when_status_is_running(self):
        path = JOB.job_record_path(self.policy, UNIT)
        prior = "00000000-0000-0000-0000-000000000001"
        current = "00000000-0000-0000-0000-000000000002"
        JOB.atomic_json(path, {"status": "running", "boot_id": prior})
        self.assertEqual(JOB.prune_records(path.parent, 0, current), 0)
        self.assertFalse(path.exists())

    def test_full_live_record_registry_refuses_before_spawning_and_preserves_records(self):
        self.policy["max_job_records"] = 1
        record = self.record()
        record.update(status="running", boot_id=JOB.boot_id())
        path = JOB.job_record_path(self.policy, UNIT)
        JOB.atomic_json(path, record)
        spawn = mock.Mock()
        with self.assertRaisesRegex(JOB.ContainmentError, "capacity"):
            JOB.launch(["/bin/true"], self.policy, popen=spawn)
        spawn.assert_not_called()
        self.assertEqual(JOB.bounded_json(path), record)
        self.assertEqual(len(list(path.parent.glob("*.json"))), 1)

    def test_unknown_records_also_consume_capacity(self):
        path = JOB.job_record_path(self.policy, UNIT)
        path.write_text("not valid JSON")
        with self.assertRaisesRegex(JOB.ContainmentError, "capacity"):
            JOB.prune_records(path.parent, 0)
        self.assertEqual(path.read_text(), "not valid JSON")

    def test_new_records_include_boot_identifier_and_reclaim_completed_capacity(self):
        self.policy["max_job_records"] = 1
        path = JOB.job_record_path(self.policy, UNIT)
        JOB.atomic_json(path, {"status": "finished", "boot_id": JOB.boot_id(), "finished_at": 1})
        unit = "qq-job-" + "2" * 32 + ".scope"
        new_path = JOB.create_job_record(self.policy, unit, {"status": "starting", "boot_id": JOB.boot_id()})
        self.assertFalse(path.exists())
        self.assertEqual(JOB.bounded_json(new_path)["boot_id"], JOB.boot_id())
        self.assertEqual(len(list(path.parent.glob("*.json"))), 1)

    def test_atomic_record_fsyncs_file_then_parent_directory(self):
        path = self.directory / "record.json"
        observed = []
        actual = os.fsync

        def sync(fd):
            observed.append("directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
            actual(fd)

        with mock.patch.object(JOB.os, "fsync", side_effect=sync):
            JOB.atomic_json(path, {"durable": True})
        self.assertEqual(observed, ["file", "directory"])
        self.assertEqual(JOB.bounded_json(path), {"durable": True})

    def test_dry_run_never_spawns_and_does_not_disclose_arguments(self):
        out = io.StringIO()
        with mock.patch.object(JOB, "load_policy", return_value=self.policy), \
             mock.patch.object(JOB, "launch") as launch, contextlib.redirect_stdout(out):
            self.assertEqual(JOB.main(["--dry-run", "--", "/bin/echo", "SECRET_ARGUMENT"]), 0)
        launch.assert_not_called()
        self.assertNotIn("SECRET_ARGUMENT", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["mode"], "sandbox-preserving-scope")


class SlotRoutingTest(unittest.TestCase):
    """Routing to slot with a fixture slot script. No systemd units are started."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.policy = copy.deepcopy(JOB.DEFAULT_POLICY)
        self.policy["state_dir"] = str(self.directory / "state")
        self.policy["monitor_state_dir"] = str(self.directory / "monitor")
        self.out = self.directory / "seen"
        self.slot = self.directory / "fake-slot"
        self.policy["slot_routing"] = {"slot": str(self.slot), "path_prefixes": [str(self.directory / "work") + "/"]}
        self.fake_slot('exec "$@"')
        environment = {key: value for key, value in os.environ.items()
                       if key not in ("SLOT", "FGX_SLOT", "SLOT_MEM", "FGX_SLOT_MEM")}
        patcher = mock.patch.dict(os.environ, environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_slot(self, body):
        # Records what slot was given (SLOT_MEM, argument count, first argument), then runs body.
        lines = ["#!/bin/sh", 'printf "%s %s %s" "${SLOT_MEM:-unset}" "$#" "$1" > ' + str(self.out), body]
        self.slot.write_text(chr(10).join(lines) + chr(10))
        self.slot.chmod(0o755)

    def run_routed(self, command, profile=None, **kwargs):
        kwargs.setdefault("check_scope", lambda: None)
        kwargs.setdefault("find_scope", lambda pid: None)
        kwargs.setdefault("capped_scope", lambda: False)
        return JOB.launch_routed(command, self.policy, profile, **kwargs)

    def test_routing_follows_the_resolved_working_directory(self):
        work = self.directory / "work"
        (work / "deep").mkdir(parents=True)
        other = self.directory / "music"
        other.mkdir()
        link = self.directory / "alias"
        link.symlink_to(work)
        outside_link = work / "to-music"
        outside_link.symlink_to(other)
        self.assertTrue(JOB.routes_to_slot(self.policy, str(work)))
        self.assertTrue(JOB.routes_to_slot(self.policy, str(work / "deep")))
        self.assertTrue(JOB.routes_to_slot(self.policy, str(link)))
        self.assertFalse(JOB.routes_to_slot(self.policy, str(outside_link)))
        self.assertFalse(JOB.routes_to_slot(self.policy, str(other)))
        self.assertFalse(JOB.routes_to_slot(self.policy, str(self.directory / "workshop")))

    def test_name_prefixes_and_symlinked_prefixes(self):
        share = self.directory / "share"
        (share / "fgx-play").mkdir(parents=True)
        (share / "fgxother").mkdir()
        target = self.directory / "worktree"
        target.mkdir()
        (self.directory / "3sen").symlink_to(target)
        self.policy["slot_routing"]["path_prefixes"] = [str(share / "fgx-"), str(self.directory / "3sen")]
        self.assertTrue(JOB.routes_to_slot(self.policy, str(share / "fgx-play")))
        self.assertFalse(JOB.routes_to_slot(self.policy, str(share / "fgxother")))
        self.assertTrue(JOB.routes_to_slot(self.policy, str(target)))

    def test_default_prefixes_cover_3sen_and_leave_other_projects_alone(self):
        policy = JOB.validate_policy(copy.deepcopy(JOB.DEFAULT_POLICY))
        with mock.patch.object(JOB.os.path, "realpath", side_effect=os.path.normpath), \
             mock.patch.object(JOB.os.path, "isdir", return_value=False):
            for cwd in ["/home/qqp/.t3/worktrees/fgx/t3-1e496f5b", "/home/qqp/.t3/worktrees/fgx/guard/x",
                        "/home/qqp/.t3/worktrees/t3-1e496f5b/hit-entry-2", "/home/qqp/projects/fgx",
                        "/home/qqp/projects/3sen/crates", "/home/qqp/tmp/studies/a", "/home/qqp/tmp",
                        "/scratch/three-sen-interop.x/baseline", "/home/qqp/.local/share/three-sen-play",
                        "/home/qqp/.local/share/fgx-play"]:
                self.assertTrue(JOB.routes_to_slot(policy, cwd), cwd)
            for cwd in ["/home/qqp/.t3/worktrees/iso-notation/a", "/home/qqp/.t3/worktrees/score-viewer/b",
                        "/home/qqp/.t3/worktrees/learning-app/c", "/home/qqp/projects/qq-workflows",
                        "/home/qqp/projects/media-box", "/home/qqp", "/home/qqp/tmpfoo", "/scratchy",
                        "/home/qqp/.local/share/qq-job"]:
                self.assertFalse(JOB.routes_to_slot(policy, cwd), cwd)

    def test_policy_without_routing_gets_the_default_and_bad_routing_is_refused(self):
        policy = copy.deepcopy(JOB.DEFAULT_POLICY)
        del policy["slot_routing"]
        self.assertEqual(JOB.validate_policy(policy)["slot_routing"], JOB.DEFAULT_SLOT_ROUTING)
        policy = copy.deepcopy(JOB.DEFAULT_POLICY)
        policy["slot_routing"] = {"path_prefixes": []}
        routing = JOB.validate_policy(policy)["slot_routing"]
        self.assertEqual(routing, {"path_prefixes": [], "slot": JOB.DEFAULT_SLOT_ROUTING["slot"]})
        self.assertFalse(JOB.routes_to_slot(policy, "/home/qqp/tmp"))
        for bad in [{"path_prefixes": ["/"]}, {"path_prefixes": ["relative/"]}, {"slot": "slot"},
                    {"path_prefixes": "/home/"}, {"other": 1}, []]:
            policy = copy.deepcopy(JOB.DEFAULT_POLICY)
            policy["slot_routing"] = bad
            with self.assertRaises(JOB.ContainmentError, msg=bad):
                JOB.validate_policy(policy)

    def test_example_policy_matches_the_default_routing(self):
        example = json.loads((Path(__file__).resolve().parents[1] / "config/qq-job/policy.example.json").read_text())
        self.assertEqual(example["slot_routing"], JOB.DEFAULT_SLOT_ROUTING)
        JOB.validate_policy(example)

    def test_slot_mem_is_set_only_for_a_profile_above_slots_default(self):
        self.assertEqual(JOB.slot_memory(4 * JOB.GIB), "4G")
        self.assertEqual(JOB.slot_memory(64 * JOB.MIB), "64M")
        self.assertEqual(JOB.slot_memory(4 * JOB.GIB + 1), str(4 * JOB.GIB + 1))
        # default (4G) is under slot's 7G: slot's own cap applies.
        self.assertEqual(self.run_routed(["/bin/true"]), 0)
        self.assertEqual(self.out.read_text().split(), ["unset", "1", "/bin/true"])
        self.assertEqual(self.run_routed(["/bin/true"], "large"), 0)
        self.assertEqual(self.out.read_text().split()[0], "8G")
        exactly = {"memory_max_bytes": 7 * JOB.GIB}
        self.assertEqual(JOB.routed_slot_memory(exactly, {}), (None, "slot default"))
        self.assertEqual(JOB.routed_slot_memory({"memory_max_bytes": 7 * JOB.GIB + JOB.MIB}, {})[0], "7169M")
        # A caller's own SLOT_MEM (or FGX_SLOT_MEM) reaches slot as for a direct call, for any profile.
        for name in ["SLOT_MEM", "FGX_SLOT_MEM"]:
            with mock.patch.dict(os.environ, {name: "2G"}):
                for profile in [None, "large"]:
                    self.assertEqual(self.run_routed(["/bin/true"], profile), 0)
                    seen = self.out.read_text().split()[0]
                    self.assertEqual(seen, "2G" if name == "SLOT_MEM" else "unset", (name, profile))
        rows = JOB.status_report(self.policy)["jobs"]
        self.assertEqual(rows[0]["slot_memory_source"], "caller's SLOT_MEM")
        self.assertEqual(rows[0]["slot_memory_max"], "2G")

    def test_exit_status_passes_through_including_slot_refusals(self):
        self.assertEqual(self.run_routed(["/bin/sh", "-c", "exit 23"]), 23)
        for code in [75, 73, 2, 125]:
            self.fake_slot(f"exit {code}")
            self.assertEqual(self.run_routed(["/bin/true"]), code)
        self.fake_slot("kill -TERM $$")
        self.assertEqual(self.run_routed(["/bin/true"]), 128 + signal.SIGTERM)

    def test_routed_record_says_so_and_holds_no_command_line(self):
        self.assertEqual(self.run_routed(["/bin/true", "SECRET_ARGUMENT"]), 0)
        rows = JOB.status_report(self.policy)["jobs"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["status"], row["exit_status"], row["routed"], row["note"]),
                         ("finished", 0, "slot", "routed to slot"))
        self.assertEqual((row["slot_memory_max"], row["slot_memory_source"]), (None, "slot default"))
        self.assertNotIn("SECRET_ARGUMENT", json.dumps(row))

    def test_record_shows_the_cap_the_kernel_applied(self):
        scope = self.directory / "slot-slot1-10-5.scope"
        scope.mkdir()
        (scope / "memory.max").write_text(str(9 * JOB.GIB))
        (scope / "cgroup.events").write_text("populated 0")
        self.assertEqual(self.run_routed(["/bin/true"], find_scope=lambda pid: scope,
                                         stop_leftovers=lambda path, pid: False), 0)
        row = JOB.status_report(self.policy)["jobs"][0]
        self.assertEqual((row["slot_memory_max"], row["slot_memory_source"]), ("9G", "slot default"))

    def test_nested_job_keeps_the_outer_slot_memory_and_skips_the_probe(self):
        os.environ["SLOT"] = "2"
        probes = []
        self.assertEqual(self.run_routed(["/bin/true"], "large", check_scope=lambda: probes.append(1),
                                         capped_scope=lambda: True), 0)
        self.assertEqual(probes, [])
        self.assertEqual(self.out.read_text().split()[0], "unset")
        row = JOB.status_report(self.policy)["jobs"][0]
        self.assertTrue(row["nested_in_slot"])
        self.assertEqual(row["slot_memory_source"], "outer slot job")

    def test_slot_set_outside_a_capped_scope_is_never_run_in_place(self):
        marker = self.directory / "ran"
        os.environ["SLOT"] = "1"
        with self.assertRaisesRegex(JOB.ContainmentError, "not in a capped slot or qq-job scope"):
            self.run_routed(["/usr/bin/touch", str(marker)], capped_scope=lambda: False)
        self.assertFalse(marker.exists())
        self.assertFalse(self.out.exists())
        # main keeps such a job on the qqjobs path, as before routing.
        work = self.directory / "work"
        work.mkdir()
        calls = []
        for capped, expected in [(False, "scope"), (True, "routed")]:
            with mock.patch.object(JOB, "load_policy", return_value=self.policy),                  mock.patch.object(JOB.os, "getcwd", return_value=str(work)),                  mock.patch.object(JOB, "in_capped_job_scope", return_value=capped),                  mock.patch.object(JOB, "launch_routed", side_effect=lambda c, p, n: calls.append("routed") or 0),                  mock.patch.object(JOB, "launch", side_effect=lambda c, p, n: calls.append("scope") or 0):
                self.assertEqual(JOB.main(["--", "/bin/true"]), 0)
            self.assertEqual(calls[-1], expected)

    def test_capped_scope_needs_a_slot_or_qq_job_scope_with_a_memory_max(self):
        for name, memory, expected in [("slot-slot2-55-7.scope", "7516192768", True),
                                       ("slot-light1-55-7.scope", "3221225472", True),
                                       (UNIT, "4294967296", True), ("slot-slot2-55-7.scope", "max", False),
                                       ("session-3.scope", "4294967296", False), ("app-t3code-x.scope", "max", False)]:
            path = self.directory / name
            path.mkdir(exist_ok=True)
            (path / "memory.max").write_text(memory + chr(10))
            self.assertEqual(JOB.in_capped_job_scope(lambda: path), expected, (name, memory))
        self.assertFalse(JOB.in_capped_job_scope(lambda: self.directory / "slot-slot1-1-1.scope"))

    def test_missing_slot_fails_visibly_and_never_runs_the_command(self):
        marker = self.directory / "ran"
        self.policy["slot_routing"]["slot"] = str(self.directory / "no-slot")
        work = self.directory / "work"
        work.mkdir()
        error = io.StringIO()
        with mock.patch.object(JOB, "load_policy", return_value=self.policy), \
             mock.patch.object(JOB.os, "getcwd", return_value=str(work)), contextlib.redirect_stderr(error):
            self.assertEqual(JOB.main(["--", "/usr/bin/touch", str(marker)]), JOB.FAILURE)
        self.assertIn("slot is missing", error.getvalue())
        self.assertFalse(marker.exists())
        self.slot.chmod(0o644)
        self.policy["slot_routing"]["slot"] = str(self.slot)
        with self.assertRaisesRegex(JOB.ContainmentError, "not executable"):
            self.run_routed(["/usr/bin/touch", str(marker)])
        self.assertFalse(marker.exists())

    def test_no_systemd_scope_refuses_instead_of_running_uncapped(self):
        marker = self.directory / "ran"
        denied = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1, "", "Failed to connect to bus: Permission denied")
        with self.assertRaisesRegex(JOB.ContainmentError, "without a memory cap: Failed to connect"):
            self.run_routed(["/usr/bin/touch", str(marker)], check_scope=lambda: JOB.check_slot_scope(denied))
        self.assertFalse(marker.exists())
        self.assertFalse(self.out.exists())
        seen = []
        JOB.check_slot_scope(lambda argv, **kwargs: seen.append((argv, kwargs["env"])) or subprocess.CompletedProcess(argv, 0))
        if os.geteuid():
            self.assertEqual(seen[0][0][1:], ["--user", "--scope", "-q", "true"])
            self.assertTrue(seen[0][1]["XDG_RUNTIME_DIR"])

    def test_main_routes_commands_and_shell_strings_by_working_directory(self):
        work = self.directory / "work"
        work.mkdir()
        calls = []
        for cwd, expected in [(work, "routed"), (self.directory, "scope")]:
            for argv, command in [(["--", "/bin/echo", "x y"], ["/bin/echo", "x y"]),
                                  (["--shell-command", "echo 'x'; exit 3"], ["/bin/bash", "-lc", "echo 'x'; exit 3"]),
                                  (["--profile", "large", "--", "/bin/true"], ["/bin/true"])]:
                with mock.patch.object(JOB, "load_policy", return_value=self.policy), \
                     mock.patch.object(JOB.os, "getcwd", return_value=str(cwd)), \
                     mock.patch.object(JOB, "launch_routed", side_effect=lambda c, p, n: calls.append(("routed", c, n)) or 0), \
                     mock.patch.object(JOB, "launch", side_effect=lambda c, p, n: calls.append(("scope", c, n)) or 0):
                    self.assertEqual(JOB.main(argv), 0)
                self.assertEqual(calls[-1][:2], (expected, command))
        self.assertEqual([call[2] for call in calls], ["default", "default", "large"] * 2)

    def test_oom_proof_profile_keeps_its_own_scope(self):
        work = self.directory / "work"
        work.mkdir()
        out = io.StringIO()
        with mock.patch.object(JOB, "load_policy", return_value=self.policy), \
             mock.patch.object(JOB.os, "getcwd", return_value=str(work)), contextlib.redirect_stdout(out):
            self.assertEqual(JOB.main(["--dry-run", "--profile", "oom-proof", "--", "/bin/true"]), 0)
        self.assertEqual(json.loads(out.getvalue())["mode"], "sandbox-preserving-scope")

    def test_routed_dry_run_never_spawns_and_does_not_disclose_arguments(self):
        work = self.directory / "work"
        work.mkdir()
        out = io.StringIO()
        with mock.patch.object(JOB, "load_policy", return_value=self.policy), \
             mock.patch.object(JOB.os, "getcwd", return_value=str(work)), \
             mock.patch.object(JOB, "launch_routed") as launch, contextlib.redirect_stdout(out):
            self.assertEqual(JOB.main(["--dry-run", "--profile", "large", "--", "/bin/echo", "SECRET_ARGUMENT"]), 0)
        launch.assert_not_called()
        self.assertNotIn("SECRET_ARGUMENT", out.getvalue())
        row = json.loads(out.getvalue())
        self.assertEqual((row["mode"], row["slot_memory_max"]), ("routed-to-slot", "8G"))
        out = io.StringIO()
        with mock.patch.object(JOB, "load_policy", return_value=self.policy),              mock.patch.object(JOB.os, "getcwd", return_value=str(work)), contextlib.redirect_stdout(out):
            self.assertEqual(JOB.main(["--dry-run", "--", "/bin/true"]), 0)
        row = json.loads(out.getvalue())
        self.assertEqual((row["slot_memory_max"], row["slot_memory_source"]), (None, "slot default"))

    def test_signals_go_to_the_scope_once_it_exists_and_to_slot_before(self):
        proc = self.directory / "proc"
        for pid, children in [(10, "11"), (11, "12 13"), (12, ""), (13, "")]:
            (proc / str(pid) / "task" / str(pid)).mkdir(parents=True)
            (proc / str(pid) / "task" / str(pid) / "children").write_text(children)
        scope = self.directory / "cgroup" / "slot-slot1-10-99.scope"
        scope.mkdir(parents=True)
        (scope / "cgroup.procs").write_text("21 22")
        (scope / "cgroup.events").write_text("populated 1")
        sent = []
        kill = lambda pid, number: sent.append((pid, number))
        JOB.signal_slot_job(10, signal.SIGTERM, scope, proc, kill)
        self.assertEqual(sent, [(21, signal.SIGTERM), (22, signal.SIGTERM)])
        sent.clear()
        JOB.signal_slot_job(10, signal.SIGINT, None, proc, kill)
        self.assertEqual(sorted(sent), [(pid, signal.SIGINT) for pid in [10, 11, 12, 13]])
        sent.clear()
        (scope / "cgroup.events").write_text("populated 0")
        JOB.signal_slot_job(10, signal.SIGHUP, scope, proc, kill)
        self.assertIn((10, signal.SIGHUP), sent)

    def test_scope_is_found_by_slot_pid_and_never_an_outer_one(self):
        mount = self.directory / "cgroup"
        apps = mount / "user.slice/user-1000.slice/user@1000.service/app.slice"
        (apps / "app-slot.slice" / "slot-slot3-77-5.scope").mkdir(parents=True)
        (apps / "app-slot.slice" / "slot-slot3-177-5.scope").mkdir()
        self.assertIsNone(JOB.slot_scope(77 + 1, mount, 1000))
        self.assertIsNone(JOB.slot_scope(7, mount, 1000))
        self.assertEqual(JOB.slot_scope(77, mount, 1000).name, "slot-slot3-77-5.scope")
        (apps / "other.slice" / "slot-light2-10-5.scope").mkdir(parents=True)
        self.assertEqual(JOB.slot_scope(10, mount, 1000).parent.name, "other.slice")
        (mount / "system.slice" / "slot-slot1-12-5.scope").mkdir(parents=True)
        self.assertEqual(JOB.slot_scope(12, mount, 1000).parent.name, "system.slice")
        with self.assertRaisesRegex(JOB.ContainmentError, "did not start"):
            JOB.stop_slot_leftovers(mount / "slot-slot1-77-5.scope", 10)
        with self.assertRaisesRegex(JOB.ContainmentError, "did not start"):
            JOB.stop_slot_leftovers(mount / UNIT, 10)

    def test_leftovers_in_the_job_scope_are_stopped_after_slot_exits(self):
        scope = self.directory / "slot-slot1-10-5.scope"
        scope.mkdir()
        (scope / "cgroup.events").write_text("populated 1")
        calls = []

        def run(argv, **kwargs):
            calls.append(argv[1:])
            (scope / "cgroup.events").write_text("populated 0")
            return subprocess.CompletedProcess(argv, 0, "", "")

        self.assertTrue(JOB.stop_slot_leftovers(scope, 10, run))
        self.assertEqual(calls, [["--user", "stop", "slot-slot1-10-5.scope"]])
        self.assertFalse(JOB.stop_slot_leftovers(scope, 10, run))

    def test_signal_before_slot_starts_is_forwarded_once_it_does(self):
        sent = []

        class Child:
            pid = 4242

            def __init__(self, argv, **kwargs):
                signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

            def poll(self):
                return -signal.SIGTERM if sent else None

            def wait(self):
                return -signal.SIGTERM

        result = self.run_routed(["/bin/true"], popen=Child,
                                 signal_job=lambda pid, number, scope: sent.append((pid, number)))
        self.assertEqual(result, 128 + signal.SIGTERM)
        self.assertEqual(sent, [(4242, signal.SIGTERM)])


if __name__ == "__main__":
    unittest.main()
