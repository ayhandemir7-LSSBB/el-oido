# CLAUDE.md

@AGENTS.md

## Claude Code setup
- Subagents (`.claude/agents/`): `builder` writes a card's task notebook; `reviewer` checks it against the spec before the card moves to Review. Keep their prompts short.
- Hook (`.claude/hooks/guard.py`): blocks git commit, push, reset and merge, recursive `rm`, and any access to `.env` or `secrets/`. If it blocks you, print the command for Ayhan instead.
- Comm board: `board.md`. Write one line per handover in its comm log.
