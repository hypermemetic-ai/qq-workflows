"""Native Codex routing guard. Limit a shared installation to one session."""
import argparse
import json
import re
import sys


ROLE = 'python3 -I "${T3CODE_HOME:-$HOME/.t3}/astra-planner/profile/role.py"'
STATUS = "node /home/qqp/projects/qq-workflows/scripts/git-status.mjs"
LIGHT = "SLOT_LANE=light ~/.local/bin/qq-job -- python3 -I "
SCRIPTS = LIGHT + "~/.t3/claude-architect/.claude/skills/t3-openspec-architect/scripts/"


def control(command):
    if command in (ROLE, STATUS, STATUS + " --cached", SCRIPTS + "workflow_support.py cases --open",
                   "git status --short --branch", "git diff --cached --check", "git diff --cached --stat"):
        return True
    # Only a quoted, single here-document, with no trailing shell command.
    first, _, body = command.partition("\n")
    if first.startswith(SCRIPTS + "astra_reply.py "):
        return (first[len(SCRIPTS):] in {f"astra_reply.py {mode} <<'DRAFT'"
                for mode in ("--advise", "--advise --finish", "--consult")}
                and body.endswith("\nDRAFT") and "DRAFT" not in body[:-6].split("\n"))
    record = LIGHT + "-B tools/change_record.py "
    return command.startswith(record) and bool(re.fullmatch(
        r"check (?:HEAD|[a-f0-9]{7,40})|commit(?: --from [a-f0-9-]{36})?"
        r"(?: --reconciled msg_[a-f0-9-]+)? -m '[^'\n]+'", command[len(record):]))


def route(event, session=None):
    if session is not None and session != event.get("session_id"):
        return
    kind = event["hook_event_name"]
    if kind == "SubagentStart":
        return {"hookEventName": kind, "additionalContext": (
            "Execute the agreed outcome here. Load only the procedure for your role and stage. "
            "Check and correct the result. Return evidence, contrary findings and pointers. "
            "Stop for changed authority or a failed premise. Leave adoption to the architect.")}
    if kind != "PreToolUse":
        return
    name = event["tool_name"]
    args = event.get("tool_input") or {}
    if name in ("collaborationspawn_agent", "spawn_agent", "multi_agent_v1spawn_agent"):
        if event.get("agent_id"):
            reason = "Keep execution here. Return a new decision to the architect."
        elif name == "collaborationspawn_agent" and args.get("fork_turns") == "all":
            return
        elif name != "collaborationspawn_agent" and args.get("fork_context") is True:
            return
        elif args.get("fork_turns") == "none" and args.get("task_name") == "blind_review":
            return
        else:
            reason = "Use explicit full history. Reserve blind_review for an independent verdict."
    elif event.get("agent_id"):
        return
    elif session and name == "Bash" and control(args.get("command", "").rstrip("\n")):
        return
    elif name in ("Bash", "Edit", "Write", "apply_patch", "view_image", "exec_command",
                  "shell", "shell_command", "write_stdin"):
        reason = "Fork with full history for one checked result. Keep the work there."
    else:
        return
    return {"hookEventName": kind, "permissionDecision": "deny", "permissionDecisionReason": reason}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    output = route(json.load(sys.stdin), parser.parse_args().session)
    if output:
        print(json.dumps({"hookSpecificOutput": output}))
