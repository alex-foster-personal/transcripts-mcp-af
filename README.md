# transcripts-mcp-af

An MCP server that lets an agent list, search and read a local folder of coding agent transcripts. It is for people who keep Claude Code, Codex or similar session logs and want an assistant to look up what was done before.

Started Tue 20 Oct 2026 as a private tool. This public copy was cleaned up and published, with a fresh history, on Wed 23 Dec 2026.

![A search of made-up coding agent transcripts finds the session where a bug was fixed, reads that conversation back, and a password in another session comes back hidden.](docs/demo.svg)

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- An MCP client

## Install

```bash
git clone https://github.com/alex-foster-personal/transcripts-mcp-af
cd transcripts-mcp-af
uv sync --locked
cp config.example.toml config.toml
```

Edit `archive_dir` in `config.toml`. The example value points at the made-up transcripts in `examples/archive`, so you can try it before pointing it at your own.

| Your transcripts | `archive_dir` |
|:--|:--|
| Claude Code | `~/.claude/projects` |
| Codex | `~/.codex/sessions` |
| Both, or others | a folder you copy them into |

## Use

Register it with your client as a stdio server. With Claude Code, from the cloned folder:

```bash
claude mcp add transcripts -- uv run --directory "$PWD" transcripts-mcp-af --config "$PWD/config.toml"
```

For clients configured with JSON, use absolute paths:

```json
{
  "mcpServers": {
    "transcripts": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/transcripts-mcp-af", "transcripts-mcp-af",
               "--config", "/path/to/transcripts-mcp-af/config.toml"]
    }
  }
}
```

Then ask things like "search my transcripts for the plural search bug and summarise the fix".

| Tool | What it returns |
|:--|:--|
| `archive_overview()` | session and message counts, agents, projects, unreadable files and lines |
| `list_sessions(agent?, project?, limit?, cursor?)` | sessions, most recently active first |
| `search_transcripts(query, project?, limit?, cursor?)` | messages containing every word of the query, with snippets |
| `read_session(session_id, from_ordinal?, limit?, max_chars?, include_thinking?)` | one page of a session |

For example, `search_transcripts(query="trailing search")` on the samples returns one hit from the `recipe-site` session, and `read_session` with that `session_id` and `ordinal` reads on from there.

### HTTP

```bash
uv run transcripts-mcp-af --config config.toml --http
```

This serves streamable HTTP at `http://127.0.0.1:8814/mcp`, with `GET /healthz` for liveness. It binds to loopback only and has no authentication, so any program or user on the machine can read the archive through it. Requests to `/mcp` with a `Host` header not in `allowed_hosts` are refused; `/healthz` answers any host with `ok`. If you put a proxy in front of it, add authentication there.

The config file can also be named with the `TRANSCRIPTS_MCP_CONFIG` environment variable.

## How it works

The server reads every `.jsonl` file under `archive_dir` and understands three shapes:

- Claude Code session files (`user` and `assistant` lines)
- Codex rollout files (`session_meta`, `turn_context` and `response_item` lines)
- plain lines of `{"role": "...", "content": "..."}`, with optional `timestamp`, `model` and `cwd`, where `role` is `user`, `assistant`, `system` or `tool`

It never writes to the archive. Session details are cached in memory and a file is read again when its size or modification time changes. Symlinks that lead outside the folder are ignored.

Token-shaped strings (common API key formats, bearer and JWT tokens, private key blocks, passwords in URLs, and values named like `..._TOKEN=` or `"password":`) are replaced with `[REDACTED]` as files are read, so search cannot match them either.

Each result is held under 48 KB of JSON. Long messages are cut to `max_chars`, and `next_cursor`, `next` and `next_from` say where to continue.

## Test

```bash
uv run --locked pytest
uv run --locked ruff check .
uv run --locked mypy
```

## Uninstall

It installs no service. Remove it from your client (`claude mcp remove transcripts`) and delete the cloned folder.

## Known gaps

- Redaction is pattern matching. A secret with no recognisable shape, and any other private text, is returned as it is. What the server returns goes to whatever model your client uses.
- Transcripts contain text from web pages, files and tools. An agent reading them can meet instructions planted there.
- There is no search index. Each search reads files again from newest to oldest, so a large archive is slow, above all for queries with few or no matches. The first call reads every file, and each page of `read_session` reads its whole session again.
- Search is plain word matching with no ranking, stemming or phrase syntax. It does not search thinking text.
- The Claude Code and Codex formats are internal to those tools and can change. The tests use small made-up samples, not every variant of either format.
- Only `.jsonl` files are read.
- Tested on Linux. CI also runs only on Linux.

## Licence

Apache-2.0. Copyright 2026 Alex Foster. See `LICENSE` and `NOTICE`.
