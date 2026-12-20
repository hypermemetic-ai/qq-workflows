#!/usr/bin/env python3
"""Refresh compatibility links and retire the old Claude launch flags.

--settings-only also works on hosts with copied helpers. Keep the selected
providers, models, runtime and unrelated flags. Replaced files are backed up
under the private T3 home. Run --check to inspect without writing.
"""
from __future__ import annotations

import argparse
import copy
import datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid


# Keep installed paths, ownership markers and provider settings compatible.
CUSTOM_SKILL = "t3-openspec-architect"
OWNER = "t3-openspec-architect"
MARKER_VERSION = 3
INSTANCE = "claudeAgent"


class InstallError(Exception):
    pass


def require_directory(path):
    if path.is_symlink():
        raise InstallError(f"refusing conflicting directory symlink: {path}")
    if path.exists() and not path.is_dir():
        raise InstallError(f"expected directory: {path}")


def require_regular(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise InstallError(f"refusing conflicting file: {path}")


def require_link(path, target):
    if path.is_symlink():
        actual = Path(os.path.abspath(path.parent / os.readlink(path)))
        if actual != target:
            raise InstallError(f"refusing conflicting link: {path}")
    elif path.exists():
        raise InstallError(f"refusing existing skill path: {path}")


def json_object(path):
    value = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(value, dict):
        raise InstallError(f"expected JSON object: {path}")
    return value


def absolute(path):
    return Path(os.path.abspath(Path(path).expanduser()))


def atomic_write(path, data):
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def launch_args(existing, owned):
    """Strip exact profile paths. Preserve quoted arguments and Windows separators."""
    if not isinstance(existing, str):
        raise InstallError("Claude launchArgs must be a string")
    # Keep other tokens verbatim, including flags inside a quoted prompt.
    tokens = re.findall(r"""(?:[^\s'"]+|"(?:\\.|[^"\\])*"|'[^']*')+|\S""", existing)
    if any(token in ("'", '"') for token in tokens):
        raise InstallError("unbalanced quotes in Claude launchArgs")
    kept = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        flag, equals, value = token.partition("=")
        if flag.startswith("--") and flag[2:] in owned:
            if not equals and index + 1 < len(tokens):
                value = tokens[index + 1]
            value = value.strip("'\"")
            path = Path(value)
            if value.startswith(("~/", "~\\")):
                path = path.expanduser()
            if value and path == Path(owned[flag[2:]]):
                index += 1 if equals else 2
                continue
        kept.append(token)
        index += 1
    return existing if len(tokens) == len(kept) else " ".join(kept)


def retire_profile(settings, profile):
    owned = {"add-dir": str(profile), "append-system-prompt-file": str(profile / "instructions.md")}
    instances = settings.get("providerInstances", {})
    for scope in [settings, *settings.get("projectSettingsOverrides", {}).values()]:
        configs = [scope.get("providers", {}).get(INSTANCE, {})]
        for key, instance in scope.get("providerInstances", {}).items():
            if instance.get("driver", instances.get(key, {}).get("driver", key)) == INSTANCE:
                configs.append(instance.get("config", {}))
        for config in configs:
            if "launchArgs" in config and config["launchArgs"]:
                stripped = launch_args(config["launchArgs"], owned)
                if stripped:
                    config["launchArgs"] = stripped
                else:
                    del config["launchArgs"]


def compatibility_links(checkout, profile):
    source_instructions = checkout / "docs/t3-architect-instructions.md"
    if not source_instructions.is_file():
        raise InstallError(f"missing T3 instructions: {source_instructions}")

    skills = profile / ".claude/skills"
    links = {skills / CUSTOM_SKILL: checkout / "skills" / CUSTOM_SKILL}
    for path, target in links.items():
        if not (target / "SKILL.md").is_file():
            raise InstallError(f"missing source skill: {target}")
        require_link(path, target)

    instructions_path = profile / "instructions.md"
    marker_path = profile / ".t3-openspec-architect.json"
    for directory in (profile, profile / ".claude", skills):
        require_directory(directory)
    require_regular(marker_path)
    if marker_path.exists():
        existing_marker = json_object(marker_path)
        if existing_marker.get("owner") != OWNER or existing_marker.get("profile") != str(profile):
            raise InstallError(f"refusing unknown ownership marker: {marker_path}")
    elif instructions_path.exists() or instructions_path.is_symlink():
        raise InstallError(f"refusing unowned profile file: {instructions_path}")
    # Earlier installs copied the instructions; that owned copy becomes a link.
    copied_instructions = instructions_path.is_file() and not instructions_path.is_symlink()
    if not copied_instructions:
        require_link(instructions_path, source_instructions)
    links[instructions_path] = source_instructions

    marker = {"owner": OWNER, "version": MARKER_VERSION, "sourceCheckout": str(checkout),
              "profile": str(profile), "instance": INSTANCE}
    return links, {marker_path: (json.dumps(marker, indent=2) + "\n").encode()}, copied_instructions


def install(args):
    checkout = absolute(args.source_checkout)
    t3_home = absolute(args.t3_home)
    profile = absolute(args.profile or t3_home / "claude-architect")
    if t3_home.resolve().is_relative_to(checkout.resolve()) or profile.resolve().is_relative_to(checkout.resolve()):
        raise InstallError("T3 state and private backups must live outside the source checkout")
    if profile.resolve().is_relative_to((Path.home() / ".claude").resolve()):
        raise InstallError("the architect profile must live outside the Claude home")
    if args.claude_binary and not os.access(absolute(args.claude_binary), os.X_OK):
        raise InstallError("Claude Code executable missing")
    settings_path = t3_home / "userdata/settings.json"
    for directory in (t3_home, t3_home / "userdata", t3_home / "backups"):
        require_directory(directory)
    require_regular(settings_path)
    links, writes, copied_instructions = ({}, {}, False) if args.settings_only else compatibility_links(checkout, profile)
    instructions_path = profile / "instructions.md"
    original = settings_path.read_bytes() if settings_path.exists() else None
    settings = json_object(settings_path)
    current_settings = copy.deepcopy(settings)
    retire_profile(settings, profile)
    if current_settings != settings:
        writes[settings_path] = (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode()
    changed = {path: data for path, data in writes.items() if not path.exists() or path.read_bytes() != data}
    missing_links = {path: target for path, target in links.items() if not path.is_symlink()}
    if args.check:
        if changed or missing_links:
            print(f"Installation needs updating: {len(changed)} files, {len(missing_links)} links.")
            return 1
        print(f"Verified T3 architect profile: {profile}")
        return 0

    backup = None
    replaced = [settings_path] if settings_path in changed else []
    if copied_instructions:
        replaced.append(instructions_path)
    if replaced:
        backup = t3_home / "backups" / (OWNER + "-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
        backup.mkdir(mode=0o700, parents=True)
        backup.chmod(0o700)
        manifest = {}
        for number, path in enumerate(replaced):
            filename = f"{number}-{path.name}"
            atomic_write(backup / filename, path.read_bytes())
            manifest[filename] = str(path)
        atomic_write(backup / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
    if not args.settings_only:
        for directory in (t3_home, profile, profile / ".claude", profile / ".claude/skills"):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if settings_path in changed and settings_path.read_bytes() != original:
        raise InstallError("T3 settings changed during migration")
    for path, data in changed.items():
        atomic_write(path, data)
    if copied_instructions:
        instructions_path.unlink()
    for path, target in missing_links.items():
        path.symlink_to(target, target_is_directory=target.is_dir())
    print(f"Configured T3 architect profile: {profile}")
    print(f"Updated {len(changed)} files and linked {len(missing_links)} skills and instructions.")
    if backup:
        print(f"Private backups: {backup}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-checkout", default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--t3-home", default=os.getenv("T3CODE_HOME") or Path.home() / ".t3")
    parser.add_argument("--profile", help="default: <t3-home>/claude-architect")
    parser.add_argument("--claude-binary", help="optional legacy CLI path to check")
    parser.add_argument("--settings-only", action="store_true", help="leave copied helper files and links untouched")
    parser.add_argument("--check", action="store_true", help="verify without writing")
    args = parser.parse_args(argv)
    try:
        return install(args)
    except (InstallError, OSError, ValueError, AttributeError, TypeError) as error:
        print(f"T3 architect installation failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
