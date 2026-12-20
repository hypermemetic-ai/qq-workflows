"""Inspect or explicitly maintain the legacy Claude and Codex passage hooks.

T3 supplies project instructions itself. The default invocation changes nothing.
Existing standalone consumers can still install and check the registry reader.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


SESSION_MATCHER = "^(startup|resume|compact|fork|clear)$"


async def codex_hooks(binary, folder):
    """Ask a private stdio server how Codex sees this home. No thread or turn."""
    server = await asyncio.create_subprocess_exec(
        binary, "app-server", env={**os.environ, "CODEX_HOME": str(folder)},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, limit=4 * 1024 * 1024)

    async def request(method, params, number=None):
        message = {"method": method, "params": params}
        if number:
            message["id"] = number
        server.stdin.write(json.dumps(message).encode() + b"\n")
        await server.stdin.drain()
        if number:
            while line := await server.stdout.readline():
                reply = json.loads(line)
                if reply.get("id") == number and "method" not in reply:
                    if "error" in reply:
                        raise ValueError(f"Codex {method} failed for {folder}: {reply['error']['message']}")
                    return reply["result"]
            raise ValueError(f"Codex ended before {method} replied for {folder}")

    try:
        await request("initialize", {"clientInfo": {"name": "workflow_check", "version": "1"},
                                     "capabilities": {"experimentalApi": True}}, 1)
        await request("initialized", {})
        result = await request("hooks/list", {"cwds": [str(Path.cwd())]}, 2)
        return [hook for row in result["data"] for hook in row["hooks"]]
    finally:
        server.stdin.close()
        try:
            await asyncio.wait_for(server.wait(), 4)
        except asyncio.TimeoutError:
            server.kill()
            await server.wait()


async def check_codex(home, folders, command):
    settings = home / "userdata/settings.json"
    data = json.loads(settings.read_text(encoding="utf-8-sig")) if settings.is_file() else {}
    config = data.get("providerInstances", {}).get("codex", {}).get("config", {})
    selected = config.get("shadowHomePath") or config.get("homePath")
    # Trust keys contain the logical home, even when hooks.json is a symlink.
    paths = [Path(selected)] if selected else []
    for folder in dict.fromkeys(p.expanduser().absolute() for p in paths + folders):
        source = folder / "hooks.json"
        install(source, command, True)
        try:
            hooks = await asyncio.wait_for(codex_hooks(config.get("binaryPath") or "codex", folder), 12)
        except asyncio.TimeoutError:
            raise ValueError(f"Timed out checking Codex hooks in {folder}") from None
        problems = []
        for event, matcher in (("sessionStart", SESSION_MATCHER), ("userPromptSubmit", None)):
            matches = [h for h in hooks if h.get("command") == command and h.get("eventName") == event
                       and h.get("matcher") == matcher and Path(h.get("sourcePath") or "") == source]
            if len(matches) != 1:
                problems.append(f"{event} has {len(matches)} matching commands")
            elif not matches[0].get("enabled"):
                problems.append(f"{event} disabled")
            elif matches[0].get("trustStatus") != "trusted":
                problems.append(f"{event} {matches[0].get('trustStatus') or 'trust unknown'}")
        if problems:
            raise ValueError(f"Review workflow hooks in Codex for {folder}: {', '.join(problems)}")
        print(f"Codex reports both workflow hooks enabled and trusted for {folder}")


def check_access(home, script):
    """Exercise the installed reader as the user that will run the hooks."""
    if os.name == "nt":
        import ctypes
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise ValueError("run the registry check from the ordinary T3 user session")
    folder = home / "workflow-support"
    registry = json.loads((folder / "registry.json").read_text(encoding="utf-8-sig"))
    helper = [sys.executable, "-I", str(script)]
    route = json.loads(subprocess.check_output([*helper, "route"]))
    if route != registry["inbox"] or not route["environmentId"] or not route["threadId"]:
        raise ValueError("installed helper returned a different or incomplete inbox")
    for thread in registry["seats"]:
        # --lifecycle validates even the sources already loaded by Codex.
        context = subprocess.check_output([*helper, "context", "--lifecycle", "--thread", thread]).decode("utf-8")
        if "Standing decision unavailable for " in context:
            raise ValueError(f"installed helper could not restore the registered passages for {thread}")
    # The hook writes its delivery cache beside the registry. Leave live receipts alone.
    with tempfile.TemporaryFile(dir=folder) as probe:
        probe.write(b"check")
        probe.flush()
    print("Verified workflow route, registered context and cache directory access.")


def install(path, command, check):
    path = path.resolve()  # Account-specific Codex homes may share a hooks.json symlink.
    old = path.read_bytes() if path.exists() else None
    config = json.loads(old.decode("utf-8-sig")) if old is not None else {}
    changed = False
    script = "workflow_support.py"
    for event in ("SessionStart", "UserPromptSubmit"):
        group = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
        if event == "SessionStart":
            group["matcher"] = SESSION_MATCHER
        groups = config.setdefault("hooks", {}).setdefault(event, [])
        matches = [h for g in groups for h in g["hooks"] if script in h.get("command", "")]
        if group in groups and len(matches) == 1:
            continue
        if matches:
            raise ValueError(f"review the existing {event} {script} hook in {path}")
        changed = True
        groups.append(group)
    if not changed:
        print(f"Verified definitions in {path}")
        return
    if check:
        raise ValueError(f"workflow hooks are absent from {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".workflow-hooks-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        if (path.read_bytes() if path.exists() else None) != old:
            raise ValueError(f"settings changed during install: {path}")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    print(f"Installed {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", action="store_true", help="install only the standalone passage reader")
    mode.add_argument("--check", action="store_true", help="verify settings and Codex hook trust, including T3's active home")
    mode.add_argument("--check-access", action="store_true", help="verify the installed registry from the session user's shell")
    parser.add_argument("--codex-home", type=Path, action="append")
    args = parser.parse_args()
    if not (args.legacy or args.check or args.check_access):
        print("No hooks installed. Only standalone registry consumers need --legacy.")
        sys.exit(0)
    home = Path(os.getenv("T3CODE_HOME") or Path.home() / ".t3")
    script = home / "claude-architect/.claude/skills/t3-openspec-architect/scripts/workflow_support.py"
    if not script.is_file():
        parser.error(f"missing legacy helper: {script}")
    def hook_command(target):
        words = [Path(sys.executable).as_posix(), "-I", target.as_posix(), "hook"]
        return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)
    command = hook_command(script)
    try:
        if "def host_supplies_context(" not in script.read_text(encoding="utf-8-sig"):
            raise ValueError("update the installed workflow helper before using legacy hooks")
        if args.check_access:
            check_access(home, script)
            sys.exit(0)
        install(Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json", command, args.check)
        folders = args.codex_home or [Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")]
        if args.check:
            asyncio.run(check_codex(home, folders, command))
        else:
            for folder in folders:
                install(folder / "hooks.json", command, False)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
