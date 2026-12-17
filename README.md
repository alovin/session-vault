# session-vault

Archive, search and restore your local AI coding sessions before the host
app's retention window deletes them. Zero dependencies (Python 3.9+ stdlib),
fully offline, no account, no API key.

Inspired by [Recallnor](https://www.producthunt.com/products/recallnor)
(Product Hunt, 2026-12-15 leaderboard #27), which keeps Claude Code sessions
beyond 30 days on a Mac. This is an independent clean-room implementation of
the same idea as a cross-platform CLI: no original code or assets are used,
and it works on any agent that stores sessions as JSONL files (e.g.
`~/.claude/projects/<project>/<session>.jsonl`).

## Usage

```bash
# Archive everything (run it on a schedule; it never deletes anything)
python3 session_vault.py archive --src ~/.claude/projects --vault ~/.session-vault

# What is in the vault?
python3 session_vault.py list --vault ~/.session-vault
python3 session_vault.py stats --vault ~/.session-vault

# "How did we solve this last time?"
python3 session_vault.py search "flaky retry" --vault ~/.session-vault
python3 session_vault.py search "backoff" --vault ~/.session-vault --json

# Bring a deleted session back so `claude --resume` finds it again
python3 session_vault.py restore <session-id> --vault ~/.session-vault --to ~/.claude/projects
```

## Safety properties

- **Archive never deletes** — not from the source, not from the vault.
- **Never shrinks**: if the source file got truncated or rotated and the
  archived copy is larger, archiving skips it (override with `--force`).
- **Restore never clobbers**: a differing existing file is refused unless
  `--force`; an identical file is a no-op.
- The vault is plain files mirroring relative paths, plus `manifest.json`
  with SHA-256 hashes — inspectable and back-up-able with any tool.
- Search exit code is `1` when nothing matches, `2` on usage errors, so it
  composes in scripts.

## Scope

In scope: JSONL session files, full-text search over extracted message text,
list/stats/restore. Out of scope: an MCP server, a GUI, cloud sync, and
session formats that are not JSONL. Search is substring matching over
extracted text, not semantic search.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT (own clean-room code). See [LICENSE](LICENSE).
