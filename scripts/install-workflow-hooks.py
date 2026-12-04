"""Add workflow disclosure hooks to this user's Claude and Codex settings."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def install(path, command, check):
    path = path.resolve()  # Account-specific Codex homes may share a hooks.json symlink.
    old = path.read_bytes() if path.exists() else None
    config = json.loads(old.decode("utf-8-sig")) if old is not None else {}
    changed = False
    for event in ("SessionStart", "UserPromptSubmit"):
        group = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
        if event == "SessionStart":
            group["matcher"] = "^(startup|resume|compact|fork|clear)$"
        groups = config.setdefault("hooks", {}).setdefault(event, [])
        if group in groups:
            continue
        if any("workflow_support.py" in h.get("command", "") for g in groups for h in g["hooks"]):
            raise ValueError(f"review the existing {event} workflow hook in {path}")
        changed = True
        groups.append(group)
    if not changed:
        print(f"Verified {path}")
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
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--codex-home", type=Path, action="append")
    args = parser.parse_args()
    home = Path(os.getenv("T3CODE_HOME") or Path.home() / ".t3")
    script = home / "claude-architect/.claude/skills/t3-openspec-architect/scripts/workflow_support.py"
    if not script.is_file():
        parser.error(f"install the architect skill first: {script}")
    words = [Path(sys.executable).as_posix(), "-I", script.as_posix(), "hook"]
    command = subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)
    try:
        install(Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json", command, args.check)
        for folder in args.codex_home or [Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")]:
            install(folder / "hooks.json", command, args.check)
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
