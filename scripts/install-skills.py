#!/usr/bin/env python3
"""Link the shared skills from a permanent checkout into native user skill directories."""
import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="*", help="skill directories (default: Codex and Claude Code)")
    parser.add_argument("--check", action="store_true", help="verify links without writing")
    args = parser.parse_args()
    directories = args.directories or [
        Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "skills",
        Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills",
    ]
    source = Path(__file__).resolve().parents[1] / "skills"
    for directory in directories:
        for entry in sorted(source.glob("*/SKILL.md")):
            target = directory / entry.parent.name
            if target.is_symlink() and target.resolve() == entry.parent:
                continue
            if target.is_symlink() or target.exists():
                parser.error(f"unrelated skill at {target}")
            if args.check:
                parser.error(f"missing link at {target}")
            directory.mkdir(parents=True, exist_ok=True)
            target.symlink_to(entry.parent, target_is_directory=True)
            print(f"Linked {target}")


if __name__ == "__main__":
    main()
