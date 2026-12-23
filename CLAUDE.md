# Notes for coding agents

- Check with `uv run --locked pytest && uv run --locked ruff check . && uv run --locked mypy`.
- Code is in `src/transcripts_mcp_af/`: `archive.py` parses files, `redact.py` masks secrets, `server.py` holds the tools.
- Redact while parsing, never only on output: search and trimming must not see raw secrets.
- Every tool result stays under `MAX_RESULT_BYTES`.
- The server is read-only and binds to loopback only.
- Test data is made up. Do not read or copy real transcripts from the machine you are on.
- In stdio mode stdout carries the protocol, so log to stderr.
