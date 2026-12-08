#!/usr/bin/env python3
# guard.py: Claude Code PreToolUse hook for El Oído.
# Blocks git commit/push/reset/merge, recursive rm, and any access to .env or secrets/.
# Exit code 2 = block (the message goes back to Claude). Exit code 0 = allow.
import json
import re
import sys

# Shell commands agents may not run (Ayhan does git and deletes himself)
BLOCKED_COMMANDS = [
    r"\bgit\s+(commit|push|reset|merge)\b",
    r"\brm\s+(-\S+\s+)*-[a-zA-Z]*[rR]",  # rm -r, rm -rf, rm -fr, rm -R ...
]
# .env as its own word (not .env.example) or anything under secrets/
SECRET_IN_COMMAND = r"(^|[\s/\"'=<>])\.env($|[\s\"';|&)<>])|(^|[\s/\"'=<>])secrets/"


def block(reason):
    print(f"Blocked by guard.py: {reason}", file=sys.stderr)
    sys.exit(2)


data = json.load(sys.stdin)
tool = data.get("tool_name", "")
args = data.get("tool_input", {}) or {}

if tool == "Bash":
    command = args.get("command", "")
    for pattern in BLOCKED_COMMANDS:
        if re.search(pattern, command):
            block("Ayhan runs git and deletes himself. Print the command for him instead.")
    if re.search(SECRET_IN_COMMAND, command):
        block(".env and secrets/ are off limits for agents.")
else:
    # Read, Edit, Write, MultiEdit, NotebookEdit and Grep pass a path in one of these keys
    path = str(args.get("file_path") or args.get("notebook_path") or args.get("path") or "")
    parts = path.replace("\\", "/").split("/")
    if parts[-1] == ".env":
        block(".env is off limits for agents.")
    if "secrets" in parts:
        block("secrets/ is off limits for agents.")

sys.exit(0)
