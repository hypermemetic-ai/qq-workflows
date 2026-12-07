#!/usr/bin/env python3
"""Stage the T3 Astra gate, check it, release project defaults, or roll it back.

Install from a committed profiles/t3-astra tree. Supply --environment-id and
--project IDs on the first install (infer1's two known IDs are built in).
Run in the T3 service environment so launch-argument overrides are visible.
After the route retirement prerequisite passes, stage the gate. Observe its
digest in a fresh app-server on each instance. Then run --activate PROJECT
with one --loaded INSTANCE=GATE_SHA256 per instance. Release workflows first;
release 3SEN after its live acceptance. --loaded records operator evidence.

The private astra-planner/install.json records the Git revision and a files
map of profile-relative paths to SHA-256 digests.

--all-projects --exclude PROJECT makes the planner the environment default
for every project except the named escape hatch (T3's "No project"). Threads
created before that release keep their role.

--fence-successor THREAD records rehearsal before the first turn, including
for an allocated ID before creation. --migration THREAD STATE is the operator's
explicit handover or restoration following the drain and receipt checks.
"""
import argparse
from contextlib import closing, contextmanager
import copy
from datetime import UTC, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import uuid

INFER1 = "d04bfe16-7b54-4232-a754-b5b37af996ce"
WORKFLOWS = "f222c9ae-9138-4e9e-aed8-ac655b6ee144"
THREE_SEN = "0066156a-1000-46c9-8490-c2e34d1319bc"
LEGACY_DEFAULT = {"instanceId": "codex", "model": "gpt-6.2-astra",
                  "options": [{"id": "reasoningEffort", "value": "high"}]}
DEFAULT = {**LEGACY_DEFAULT, "options": [{"id": "reasoningEffort", "value": "max"}]}
OPUS_DEFAULT = {"instanceId": "claudeAgent", "model": "claude-opus-5-5",
                "options": [{"id": "effort", "value": "xhigh"}]}
OVERRIDE = "T3CODE_CODEX_LAUNCH_ARGS"
LINK_PROFILE = os.name != "nt"
MISSING = object()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def regular(path):
    require(not path.is_symlink() and (not path.exists() or path.is_file()),
            f"conflicting file: {path}")


def directory(path):
    require(not path.is_symlink() and (not path.exists() or path.is_dir()),
            f"conflicting directory: {path}")


def atomic(path, data, mode=0o600, *, expected=None):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.chmod(mode)
        if expected is not None:
            require(path.read_bytes() == expected, "concurrent T3 settings edit; retry")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def mutation_lock(private):
    if os.name == "nt":
        import msvcrt
        name = private / "install.lock"
    else:
        import fcntl
        name = Path.home() / ".local/state/codex-route/lock"
    name.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    regular(name)
    with name.open("a+b") as lock:
        if os.name == "nt":
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def tokens(raw):
    """Port of shared/cliArgs.ts tokenizeCliArgs, with spans for surgical removal."""
    require(isinstance(raw, str), "launchArgs must be a string")
    index = 0
    while index < len(raw):
        if raw[index] in " \t\n\r\f\v":
            index += 1
            continue
        start = index
        token = []
        quote = None
        while index < len(raw):
            char = raw[index]
            if not quote and char in " \t\n\r\f\v":
                break
            index += 1
            if char == quote:
                quote = None
            elif not quote and char in "\"'":
                quote = char
            elif char == "\\" and index < len(raw) and (
                (quote == '"' and raw[index] in '"\\$`')
                or (not quote and (raw[index].isspace() or raw[index] in '"\''))
            ):
                token.append(raw[index])
                index += 1
            else:
                token.append(char)
        # An open quote would swallow a newly appended argument.
        require(quote is None, "unterminated quote in launchArgs")
        yield "".join(token), start, index


def dev_values(raw):
    """Codex accepts separated, inline, and attached short config flags."""
    words = iter(token for token, _, _ in tokens(raw))
    for word in words:
        if word == "--":
            raise ValueError("cannot append a config override after --")
        if word in ("--config", "-c"):
            value = next(words, None)
            require(value is not None, "missing config value in launchArgs")
        elif word.startswith(("--config=", "-c=")):
            value = word.split("=", 1)[1]
        elif word.startswith("-c"):
            value = word[2:]
        else:
            continue
        key, sep, value = value.partition("=")
        if key.strip() == "developer_instructions":
            require(sep, "missing developer_instructions value")
            try:
                decoded = tomllib.loads("v=" + value)["v"]
            except tomllib.TOMLDecodeError:
                decoded = value.strip()  # Codex's raw string fallback
            require(isinstance(decoded, str), "developer_instructions must be text")
            yield decoded


def instance_env(instance, key):
    value = os.environ.get(key, "")
    for variable in instance.get("environment", []):
        if (variable["name"].upper() if os.name == "nt" else variable["name"]) == key:
            require("secret" not in variable and not variable.get("valueRedacted"),
                    f"cannot verify redacted {key} override")
            value = variable["value"]
    return value


def prior_instructions(raw, instance):
    values = list(dev_values(raw))
    if values:
        return values[-1]
    config = instance.get("config", {})
    home = config.get("homePath", "").strip() or instance_env(instance, "CODEX_HOME").strip() or "~/.codex"
    config_path = Path(home).expanduser() / "config.toml"
    settings = tomllib.loads(config_path.read_text(encoding="utf8")) if config_path.exists() else {}
    # A named profile can supply different developer text. Resolve the selection.
    profile = settings.get("profile")
    words = iter(word for word, _, _ in tokens(raw))
    for word in words:
        if word in ("--profile", "-p"):
            profile = next(words)
        elif word.startswith(("--profile=", "-p=")):
            profile = word.partition("=")[2]
        elif word.startswith("-p") and len(word) > 2:
            profile = word[2:]
    base = settings.get("developer_instructions", "")
    return settings.get("profiles", {}).get(profile, {}).get("developer_instructions", base)


def remove_owned(raw, record):
    if raw is None:
        return None, False
    matches = [(start, end) for word, start, end in tokens(raw) if word == record["token"]]
    if not matches:
        return raw, False
    require(len(matches) == 1, "ambiguous duplicate owned gate")
    start, end = matches[0]
    if record["separator"] and start and raw[start - 1] == " ":
        start -= 1
    clean = raw[:start] + raw[end:]
    if not clean and record["wasAbsent"]:
        return None, True
    return clean, True


def plan_launch(settings, old, new, gate, rollback):
    for name in (old or new)["instances"]:
        instances = settings.get("providerInstances", {})
        instance = instances.get(name)
        existing = old["launch"][name] if old else None
        was_implicit = existing["implicit"] if existing else name not in instances
        if instance is None and name == "codex" and old is None:
            # T3's built-in codex is enabled even without a persisted envelope.
            instance = {"driver": "codex"}
            settings.setdefault("providerInstances", instances)[name] = instance
        if rollback and (not isinstance(instance, dict) or instance.get("driver") != "codex"):
            continue
        if instance is None and name != "codex" and old and new is not None:
            # Removed from T3 outside the installer: its launch arguments went with it.
            new["instances"].remove(name)
            print(f"{name}: removed from T3 settings; the gate no longer covers it", file=sys.stderr)
            continue
        require(isinstance(instance, dict) and instance.get("driver") == "codex",
                f"missing existing Codex instance {name}")
        config = instance.get("config", {})
        require(isinstance(config, dict), f"{name}: invalid Codex configuration")
        raw = config.get("launchArgs")
        if "launchArgs" in config and not isinstance(raw, str):
            if rollback:
                continue
            raise ValueError(f"{name}: launchArgs must be a string")
        rest = raw
        if existing:
            try:
                rest, matched = remove_owned(raw, existing)
            except ValueError:
                if not rollback:
                    raise
                print(f"Preserved changed {name} launch arguments", file=sys.stderr)
                continue
            if rollback and not matched:
                print(f"Preserved changed {name} launch arguments", file=sys.stderr)
                continue
            require(matched, f"{name}: owned launch argument changed")
            if not rollback:
                require(list(dev_values(raw))[-1:] == list(dev_values(shlex.quote(existing["token"]))),
                        f"{name}: later developer instructions shadow the gate")
        if rollback:
            try:
                external = instance_env(instance, OVERRIDE)
            except ValueError:
                print(f"{name}: external {OVERRIDE} cannot be verified", file=sys.stderr)
            else:
                if "astra-planner/profile/role.py" in external:
                    print(f"{name}: external {OVERRIDE} still references the gate", file=sys.stderr)
            if rest is None:
                config.pop("launchArgs", None)
            else:
                config["launchArgs"] = rest
            if existing["configAbsent"] and not config:
                instance.pop("config", None)
            if was_implicit and instance == {"driver": "codex"}:
                del instances[name]
            if old["instancesAbsent"] and not instances:
                settings.pop("providerInstances", None)
            continue
        base = prior_instructions(rest or "", instance)
        require(isinstance(base, str), f"{name}: invalid base developer instructions")
        require("astra-planner/profile/role.py" not in base, f"{name}: conflicting unowned gate")
        composed = (base + "\n\n" if base else "") + gate
        token = "--config=developer_instructions=" + json.dumps(composed, ensure_ascii=False)
        separator = " " if rest and not rest[-1].isspace() else ""
        if existing and existing["token"] == token:
            target = raw  # keep the user's quoting and all other arguments in place
            record = existing
        else:
            target = (rest or "") + separator + shlex.quote(token)
            record = {"token": token, "wasAbsent": rest is None, "separator": bool(separator), "implicit": was_implicit,
                      "configAbsent": existing["configAbsent"] if existing else "config" not in instance}
        require(list(dev_values(target))[-1:] == [composed], f"{name}: another setting shadows the gate")
        override = instance_env(instance, OVERRIDE)
        if override.strip():
            require(list(dev_values(override))[-1:] == [composed], f"{name}: {OVERRIDE} shadows the gate")
        instance.setdefault("config", {})["launchArgs"] = target
        new["launch"][name] = record


def plan_defaults(settings, old, new, activate):
    previous = old["projects"] if old else {}
    owned = (old or {}).get("plannerDefault", LEGACY_DEFAULT)
    overrides = settings.get("projectSettingsOverrides", {})
    if new is None:
        for pid, record in previous.items():
            entry = overrides.get(pid, {})
            if entry.get("defaultModelSelection") != owned:
                continue  # operator now owns this field
            if "before" in record:
                entry["defaultModelSelection"] = record["before"]
            else:
                entry.pop("defaultModelSelection")
            if record["entryAbsent"] and not entry:
                overrides.pop(pid)
        if previous and old["overridesAbsent"] and not overrides:
            settings.pop("projectSettingsOverrides", None)
        return
    target = new.get("plannerDefault", LEGACY_DEFAULT)
    for pid in previous:
        require(overrides.get(pid, {}).get("defaultModelSelection") == owned,
                f"project {pid}: owned default changed")
        overrides[pid]["defaultModelSelection"] = target
    for pid in activate:
        require(pid in new["scope"], f"project {pid} outside installation scope")
        if pid not in new["projects"]:
            entry = overrides.get(pid, {})
            record = {"entryAbsent": pid not in overrides}
            if "defaultModelSelection" in entry:
                record["before"] = entry["defaultModelSelection"]
            new["projects"][pid] = record
            settings.setdefault("projectSettingsOverrides", overrides)
            overrides.setdefault(pid, {})["defaultModelSelection"] = target


def plan_global(settings, old, new):
    """Own the environment default while every project except the exclusions is released."""
    before = old.get("all") if old else None
    after = new.get("all") if new else None
    owned = (old or {}).get("plannerDefault", LEGACY_DEFAULT)
    if after and not before:
        after["defaultAbsent"] = "defaultModelSelection" not in settings
        if not after["defaultAbsent"]:
            after["defaultBefore"] = settings["defaultModelSelection"]
        settings["defaultModelSelection"] = new["plannerDefault"]
    elif before and after and settings.get("defaultModelSelection") == owned:
        settings["defaultModelSelection"] = new["plannerDefault"]
    elif before and not after and settings.get("defaultModelSelection") == owned:
        # An operator's later choice owns the field; restore only our own value.
        if before["defaultAbsent"]:
            settings.pop("defaultModelSelection")
        else:
            settings["defaultModelSelection"] = before["defaultBefore"]


def source_bundle(checkout):
    revision = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    prefix = "profiles/t3-astra/"
    archive = subprocess.check_output(["git", "-C", checkout, "archive", revision, prefix])
    files = {}
    executables = []
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for item in tar:
            if item.isdir():
                continue
            require(item.isfile() and item.name.startswith(prefix), f"invalid profile source: {item.name}")
            name = item.name[len(prefix):]
            files[name] = tar.extractfile(item).read()
            if item.mode & 0o111:
                executables.append(name)
    require("gate.md" in files and "role.py" in files, "incomplete gate source")
    return revision, files, sorted(executables)


def db_uri(data):
    return (data / "statev2.sqlite").resolve().as_uri()


def check_scope(data, scope):
    with closing(sqlite3.connect(db_uri(data) + "?mode=ro", uri=True)) as db:
        for pid in scope:
            row = db.execute("SELECT project_id FROM projection_projects WHERE project_id=? AND deleted_at IS NULL",
                             (pid,)).fetchone()
            require(row, f"unknown local project ID {pid}")
        sequence, = db.execute("SELECT coalesce(max(sequence), 0) FROM orchestration_events").fetchone()
        return {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "sequence": sequence}


def migration(path, data, env, args):
    thread, state = (args.fence_successor, "rehearse") if args.fence_successor else args.migration
    require(thread.strip() and state in ("live", "rehearse", "unmigrated"), "invalid migration")
    registry = json.loads(path.read_bytes())
    # Reserve the SQLite writer while binding the fence. T3 cannot commit its
    # first run between the absence check and publication. No T3 row is written.
    with closing(sqlite3.connect(db_uri(data) + "?mode=rw", uri=True)) as db:
        db.execute("BEGIN IMMEDIATE")
        if args.fence_successor:
            started = db.execute("SELECT 1 FROM orchestration_events WHERE aggregate_kind='thread' "
                                 "AND application_event_version=2 AND stream_id=? AND event_type='run.created' LIMIT 1",
                                 (thread,)).fetchone()
            require(not started, "successor already started; retain incumbent")
        else:
            require(db.execute("SELECT 1 FROM orchestration_v2_projection_threads WHERE thread_id=? "
                               "AND deleted_at IS NULL", (thread,)).fetchone(), "unknown migration thread")
        if registry[env].get(thread) != state:
            registry[env][thread] = state
            atomic(path, json_bytes(registry))


def validate_manifest(record, env):
    require(record.get("owner") == "t3-astra" and record.get("version") == 1
            and record.get("environmentId") == env, "foreign or invalid install manifest")
    require(re.fullmatch(r"[0-9a-f]{40,64}", record["revision"]), "invalid source revision")
    for name in record["createdDirectories"]:
        require(not Path(name).is_absolute() and ".." not in Path(name).parts, "invalid profile directory record")
    for name, sha in record["files"].items():
        require(not Path(name).is_absolute() and ".." not in Path(name).parts
                and re.fullmatch(r"[0-9a-f]{64}", sha), "invalid profile file record")


def profile_path(root, name):
    path = root / name
    directory(root)
    for parent in path.relative_to(root).parents:
        directory(root / parent)
    return path


def release_path(private, manifest):
    directory(private / "revisions")
    root = private / "revisions" / manifest["revision"]
    directory(root)
    return root


def stage_bundle(private, manifest, files, check):
    root = release_path(private, manifest)
    for name, data in files.items():
        target = profile_path(root, name)
        regular(target)
        if target.exists():
            require(target.read_bytes() == data, f"private revision differs: {name}")
            if os.name != "nt":
                require(bool(target.stat().st_mode & 0o111) == (name in manifest["executables"]),
                        f"private executable mode differs: {name}")
        elif check:
            raise ValueError(f"missing private revision file: {name}")
        else:
            atomic(target, data, 0o700 if name in manifest["executables"] else 0o600)


def file_state(private, name, manifest):
    if not manifest or name not in manifest["files"]:
        return None
    if LINK_PROFILE:
        return ("link", str(release_path(private, manifest) / name))
    return ("file", manifest["files"][name])


def installed_state(path):
    if path.is_symlink():
        return ("link", os.readlink(path))
    if path.is_file():
        return ("file", digest(path.read_bytes()))
    return ("directory", None) if path.exists() else None


def profile_changes(private, old, new, *, recover=False):
    """Validate the entire change before touching even the first profile file."""
    names = set((old or {}).get("files", {})) | set((new or {}).get("files", {}))
    changes = []
    for name in sorted(names):
        path = profile_path(private / "profile", name)
        actual = installed_state(path)
        previous = file_state(private, name, old)
        target = file_state(private, name, new)
        if actual is not None and actual[0] == "link" and actual in (previous, target):
            source = Path(actual[1])
            record = old if actual == previous else new
            if (source.is_symlink() or not source.is_file()
                    or digest(source.read_bytes()) != record["files"][name]):
                actual = ("modified release", None)
        if actual != previous:
            if recover and actual == target:
                continue
            if new is None:
                if actual is not None:
                    print(f"Preserved changed profile path {name}", file=sys.stderr)
                continue
            raise ValueError(f"conflicting profile path: {name}")
        if actual != target:
            changes.append((name, path, target))
    return changes


def deploy_files(private, old, new):
    changes = profile_changes(private, old, new, recover=True)
    for name, path, target in changes:
        if target is None:
            path.unlink()
            continue
        source = release_path(private, new) / name
        regular(source)
        data = source.read_bytes()
        require(digest(data) == new["files"][name], f"private revision differs: {name}")
        if target[0] == "file":
            atomic(path, data)
        else:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = path.with_name("." + uuid.uuid4().hex)
            try:
                tmp.symlink_to(source)
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
    if old:
        retired = set(old["createdDirectories"]) - set((new or {}).get("createdDirectories", ()))
        directories = [profile_path(private / "profile", name) for name in retired]
        for path in sorted(directories, key=lambda p: len(p.parts), reverse=True):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()


def merge_settings(before, after, current):
    """Replay only changed leaves after interruption, preserving newer route writes."""
    if before == after or current == after:
        return current
    if current == before:
        return after
    if all(isinstance(value, dict) or value is MISSING for value in (before, after, current)):
        left = {} if before is MISSING else before
        right = {} if after is MISSING else after
        merged = dict({} if current is MISSING else current)
        for key in left.keys() | right.keys():
            value = merge_settings(left.get(key, MISSING), right.get(key, MISSING), merged.get(key, MISSING))
            if value is MISSING:
                merged.pop(key, None)
            else:
                merged[key] = value
        return merged if merged or after is not MISSING else MISSING
    raise ValueError("concurrent change to an owned settings field; inspect pending.json and the private backup")


def publish(private, settings_path, journal):
    old, new = journal["old"], journal["new"]
    for record in (old, new, journal.get("otherRevision")):
        if record:
            validate_manifest(record, journal["environmentId"])
    regular(settings_path)
    original = settings_path.read_bytes()
    settings = json.loads(original)
    target = merge_settings(journal["before"], journal["after"], settings)
    registry = private / "migrations.json"
    regular(registry)
    if not registry.exists() and old is None:
        atomic(registry, json_bytes({journal["environmentId"]: {}}))
    if new:
        require(isinstance(json.loads(registry.read_bytes())[journal["environmentId"]], dict),
                "invalid migration registry")
    deploy_files(private, old, new)
    if journal.get("otherRevision"):
        deploy_files(private, journal["otherRevision"], None)
    if settings != target:
        atomic(settings_path, json_bytes(target), expected=original)
    require(json.loads(settings_path.read_bytes()) == target, "settings verification failed; retry")
    if new:
        profile_changes(private, new, new)
        # Re-read the effective settings under the same lock as the write.
        verify = copy.deepcopy(new)
        gate = (private / "profile/gate.md").read_bytes().decode("utf8")
        plan_launch(target, new, verify, gate, False)
        require(verify["launch"] == new["launch"], "effective launch instructions changed")
        plan_defaults(target, new, verify, [])
        atomic(private / "install.json", json_bytes(new))
    else:
        (private / "install.json").unlink(missing_ok=True)
    (private / "pending.json").unlink()


def rollback_pending(private, settings_path, journal, env):
    # Installation may have stopped between two profile files, or after an
    # uncoordinated settings writer changed an owned field. Remove either
    # recorded revision where it still matches. Never replay the disputed edit.
    records = [r for r in (journal["new"], journal["old"], journal.get("otherRevision")) if r]
    before = json.loads(settings_path.read_bytes())
    after = copy.deepcopy(before)
    for record in records:
        validate_manifest(record, env)
        plan_launch(after, record, None, "", True)
        plan_defaults(after, record, None, [])
        plan_global(after, record, None)
    undo = {"environmentId": env, "old": records[0], "new": None, "before": before, "after": after}
    if len(records) > 1:
        undo["otherRevision"] = records[1]
    atomic(private / "pending.json", json_bytes(undo))
    publish(private, settings_path, undo)


def install(args, home, private):
    data = home / "userdata"
    directory(data)
    settings_path = data / "settings.json"
    manifest_path = private / "install.json"
    pending = private / "pending.json"
    registry = private / "migrations.json"
    for path in (settings_path, manifest_path, pending, registry):
        regular(path)
    env = (data / "environment-id").read_text(encoding="utf8").strip()
    require(env and (not args.environment_id or env == args.environment_id), "environment ID mismatch")
    if pending.exists():
        require(not args.check, "installation incomplete; rerun the installer")
        journal = json.loads(pending.read_bytes())
        require(env == journal["environmentId"], "pending operation belongs to another environment")
        if args.rollback:
            rollback_pending(private, settings_path, journal, env)
        else:
            publish(private, settings_path, journal)
    old = json.loads(manifest_path.read_bytes()) if manifest_path.exists() else None
    if manifest_path.exists():
        validate_manifest(old, env)
    elif args.check or args.rollback:
        print("Gate is absent")
        return int(args.check)
    if args.fence_successor or args.migration:
        require(old, "install the profile before recording a handover")
        migration(registry, data, env, args)
        return 0
    original = settings_path.read_bytes()
    before = json.loads(original)
    after = copy.deepcopy(before)
    new, files, gate = None, {}, ""
    if not args.rollback:
        revision, files, executables = source_bundle(args.source_checkout)
        gate = files["gate.md"].decode("utf8")
        scope = sorted(set(args.project or (old and old["scope"])
                           or ([WORKFLOWS, THREE_SEN] if env == INFER1 else [])))
        require(scope and (old or args.environment_id or env == INFER1), "supply the environment and scoped project IDs")
        if env == INFER1:
            require(set(scope) <= {WORKFLOWS, THREE_SEN}, "project outside infer1 adoption")
        # Check only the owned deployment. Opening an idle SQLite WAL database,
        # even in mode=ro, can create its missing -wal and -shm files.
        if old:
            require(old["scope"] == scope, "configured project scope differs from installation")
            boundary = old["boundary"]
            newly_released = set(args.activate) - old["projects"].keys()
            if newly_released:
                check_scope(data, newly_released)
        else:
            boundary = check_scope(data, scope)
        parents = {p.as_posix() for name in files for p in Path(name).parents}
        already_owned = set(old["createdDirectories"]) if old else set()
        created = sorted(p for p in parents if p in already_owned or not (private / "profile" / p).exists())
        new = {"owner": "t3-astra", "version": 1, "revision": revision,
               "files": {name: digest(value) for name, value in files.items()}, "executables": executables,
               "createdDirectories": created,
               "instances": list(old["instances"]) if old else ["codex"] if os.name == "nt" else ["codex", "codexComp"],
               "environmentId": env, "scope": scope, "boundary": boundary, "plannerDefault": (OPUS_DEFAULT if args.opus or (old and old.get("plannerDefault") == OPUS_DEFAULT) else DEFAULT),
               "projects": copy.deepcopy(old["projects"]) if old else {}, "launch": {},
               "instancesAbsent": old["instancesAbsent"] if old else "providerInstances" not in before,
               "overridesAbsent": (old["overridesAbsent"] if old and old["projects"] else
                                   bool(args.activate) and "projectSettingsOverrides" not in before)}
        if old and old.get("all"):
            new["all"] = copy.deepcopy(old["all"])
        if args.activate:
            require(old and old["revision"] == revision and old["files"] == new["files"],
                    "stage this profile revision before activating a project")
            if env == INFER1 and THREE_SEN in args.activate:
                require(WORKFLOWS in old["projects"], "release workflows and complete its owner check first")
            expected = {name + "=" + new["files"]["gate.md"] for name in new["instances"]}
            require(set(args.loaded) == expected, "record the loaded gate digest on each fresh app-server")
        elif args.loaded:
            raise ValueError("--loaded is used with --activate")
        if args.all_projects:
            require(old and old["revision"] == revision and old["files"] == new["files"],
                    "stage this profile revision before releasing every project")
            require(old["projects"], "release one project and confirm its loaded gate first")
            excluded = sorted(set(args.exclude))
            require(excluded, "name at least one excluded project as the escape hatch")
            if not new.get("all"):
                new["all"] = {"excluded": excluded, "boundary": check_scope(data, excluded)}
            elif new["all"]["excluded"] != excluded:
                check_scope(data, excluded)
                new["all"]["excluded"] = excluded  # keep the original cutover boundary
        elif args.exclude:
            raise ValueError("--exclude is used with --all-projects")
        if old and old["projects"] and old["files"].get("gate.md") != new["files"]["gate.md"]:
            raise ValueError("roll back active defaults before staging a changed gate")
    plan_launch(after, old, new, gate, args.rollback)
    plan_defaults(after, old, new, args.activate)
    plan_global(after, old, new)
    if new is not None and (old or registry.exists()):
        require(isinstance(json.loads(registry.read_bytes())[env], dict), "invalid migration registry")
    changes = profile_changes(private, old, new)
    if args.check:
        stage_bundle(private, new, files, True)
        require(old == new and before == after and not changes, "installed profile or settings differ")
    elif old != new or before != after or changes:
        private.mkdir(mode=0o700, exist_ok=True)
        if new:
            stage_bundle(private, new, files, False)
        backup = private / "backups" / uuid.uuid4().hex
        directory(backup.parent)
        atomic(backup / "settings.json", original)
        journal = {"environmentId": env, "old": old, "new": new, "before": before, "after": after}
        require(settings_path.read_bytes() == original, "concurrent T3 settings edit; retry")
        atomic(pending, json_bytes(journal))
        publish(private, settings_path, journal)
    elif new:
        stage_bundle(private, new, files, True)
    if new:
        print(f"Profile {new['revision']}, gate SHA-256 {new['files']['gate.md']}")
        print("Released projects:", ", ".join(new["projects"]) or "(none)")
        if new.get("all"):
            print("Every other project is released except:", ", ".join(new["all"]["excluded"]))
    else:
        print("Rolled back owned settings and profile")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-checkout", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--t3-home", type=Path, default=Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3"))
    parser.add_argument("--environment-id")
    parser.add_argument("--project", action="append", metavar="ID")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    mode.add_argument("--activate", action="append", default=[], metavar="PROJECT_ID")
    mode.add_argument("--fence-successor", metavar="THREAD_ID")
    mode.add_argument("--migration", nargs=2, metavar=("THREAD_ID", "STATE"))
    mode.add_argument("--all-projects", action="store_true",
                      help="make the planner the environment default for every project except --exclude")
    parser.add_argument("--opus", action="store_true", help="transfer planner defaults to routed Opus xhigh and retain the worker ledger")
    parser.add_argument("--exclude", action="append", default=[], metavar="PROJECT_ID")
    parser.add_argument("--loaded", action="append", default=[], metavar="INSTANCE=GATE_SHA256")
    args = parser.parse_args()
    try:
        home = args.t3_home.expanduser().absolute()
        require(not home.resolve().is_relative_to(args.source_checkout.resolve()),
                "T3 state must live outside the source checkout")
        private = home / "astra-planner"
        directory(private)
        if args.check:
            return install(args, home, private)
        with mutation_lock(private):
            return install(args, home, private)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, StopIteration,
            sqlite3.Error, subprocess.CalledProcessError, tarfile.TarError) as error:
        print(f"Astra installer: {error}", file=sys.stderr)
        return 1 if args.check else 2


if __name__ == "__main__":
    sys.exit(main())
