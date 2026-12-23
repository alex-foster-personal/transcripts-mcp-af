"""Tests over made-up transcripts in a temporary folder, plus the bundled samples. No network."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from starlette.testclient import TestClient

from transcripts_mcp_af import archive as arc
from transcripts_mcp_af import server as srv
from transcripts_mcp_af.config import Config, ConfigError, load
from transcripts_mcp_af.redact import REDACTED, redact

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples" / "archive"
FAKE_KEY = "sk-ant-api03-EXAMPLEEXAMPLEEXAMPLE"
MADE_UP = "not-a-real-value"
# (lead, body length). The bodies are filled in at run time, so the repo stores no token-shaped text.
TOKEN_SHAPES = (("ghp_", 36), ("tskey-auth-", 20), ("xoxb-", 16), ("AKIA", 16), ("AIza", 35), ("sk-proj-", 20),
                ("xai-", 20), ("dp.st.", 24), ("Bearer ", 30))
KEY_LABEL = "PRIVATE KEY"


def _write(path: Path, *lines: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{line if isinstance(line, str) else json.dumps(line)}\n" for line in lines))
    return path


def _msg(content: str, role: str = "user", **extra: Any) -> dict[str, Any]:
    return {"role": role, "content": content, **extra}


def _call(root: Path, tool: str, args: dict[str, Any]) -> Any:
    async def run() -> Any:
        async with Client(srv.create_server(arc.Archive(root))) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(run())


def _data(root: Path, tool: str, args: dict[str, Any] | None = None) -> Any:
    result = _call(root, tool, args or {})
    assert not result.is_error, result.content[0].text
    assert json.loads(result.content[0].text) == result.structured_content
    assert len(result.content[0].text.encode()) <= srv.MAX_RESULT_BYTES
    return result.structured_content


def test_samples_cover_the_three_formats() -> None:
    overview = _data(SAMPLES, "archive_overview")
    assert overview["agents"] == {"claude": 1, "codex": 1, "generic": 1}
    assert set(overview["projects"]) == {"weather-app", "recipe-site", "garden-planner"}
    assert overview["skipped_line_count"] == overview["unreadable_file_count"] == 0


def test_list_filters_and_pages_newest_first() -> None:
    first = _data(SAMPLES, "list_sessions", {"limit": 2})
    assert [s["project"] for s in first["sessions"]] == ["garden-planner", "recipe-site"]
    assert first["total"] == 3 and first["next_cursor"] == 2
    second = _data(SAMPLES, "list_sessions", {"limit": 2, "cursor": 2})
    assert [s["project"] for s in second["sessions"]] == ["weather-app"] and second["next_cursor"] is None
    claude = _data(SAMPLES, "list_sessions", {"agent": "claude"})["sessions"][0]
    assert claude["title"] == "Add a Fahrenheit option to the forecast page"
    assert (claude["message_count"], claude["user_message_count"]) == (4, 1)


def test_search_then_read_the_hit() -> None:
    hit = _data(SAMPLES, "search_transcripts", {"query": "TRAILING search"})["results"][0]
    assert hit["agent"] == "codex" and "<mark>trailing</mark>" in hit["snippet"]
    page = _data(SAMPLES, "read_session", {"session_id": hit["session_id"], "from_ordinal": hit["ordinal"]})
    assert "trailing s" in page["messages"][0]["content"] and page["next_from"] is None


def test_search_pages_without_repeats(tmp_path: Path) -> None:
    _write(tmp_path / "a.jsonl", *[_msg(f"needle {n}") for n in range(5)])
    seen: list[int] = []
    cursor: int | None = 0
    while cursor is not None:
        data = _data(tmp_path, "search_transcripts", {"query": "needle", "limit": 2, "cursor": cursor})
        seen += [hit["ordinal"] for hit in data["results"]]
        cursor = data["next"]
    assert seen == [0, 1, 2, 3, 4]


def test_thinking_only_on_request() -> None:
    args = {"session_id": "00000000-0000-4000-8000-000000000001"}
    assert all("thinking" not in m for m in _data(SAMPLES, "read_session", args)["messages"])
    shown = _data(SAMPLES, "read_session", {**args, "include_thinking": True})["messages"]
    assert shown[1]["thinking"] == "Find where temperatures are formatted."


@pytest.mark.parametrize(("count", "size", "max_chars"), [(40, 6_000, 5_000), (200, 300, 200), (8, 25_000, 20_000)])
def test_read_session_stops_at_the_cap_and_resumes(tmp_path: Path, count: int, size: int, max_chars: int) -> None:
    _write(tmp_path / "big.jsonl", *[_msg("é" * size) for _ in range(count)])
    seen: list[int] = []
    start: int | None = 0
    while start is not None:
        data = _data(tmp_path, "read_session",
                     {"session_id": "big", "from_ordinal": start, "limit": 200, "max_chars": max_chars})
        assert all(len(m["content"]) <= max_chars and m["content_chars"] == size for m in data["messages"])
        seen += [m["ordinal"] for m in data["messages"]]
        start = data["next_from"]
    assert seen == list(range(count))


def test_list_and_search_stay_under_the_cap(tmp_path: Path) -> None:
    long_text, long_name = "é" * 2000, "é" * 500
    for n in range(50):
        _write(tmp_path / f"s{n:02}.jsonl", _msg(f"needle {long_text}", cwd=f"/x/{long_name}"))
    for tool, args, key, more in (("list_sessions", {}, "sessions", "next_cursor"),
                                  ("search_transcripts", {"query": "needle"}, "results", "next")):
        data = _data(tmp_path, tool, {**args, "limit": 50})
        assert 0 < len(data[key]) <= 50
        assert data[more] == (len(data[key]) if len(data[key]) < 50 else None)


def test_secrets_are_redacted_and_cannot_be_searched_for(tmp_path: Path) -> None:
    padding = "x" * 190  # puts the key across the trim point of first_message
    _write(tmp_path / "s.jsonl", _msg(f"{padding} {FAKE_KEY}"),
           {"type": "assistant", "message": {"content": [
               {"type": "tool_use", "name": "Bash", "input": {"password": MADE_UP}}]}})
    for tool, args in (("list_sessions", {}), ("read_session", {"session_id": "s"}),
                       ("search_transcripts", {"query": "x"})):
        text = _call(tmp_path, tool, args).content[0].text
        assert "sk-ant" not in text and MADE_UP not in text
    assert _data(tmp_path, "search_transcripts", {"query": "sk-ant-api03"})["results"] == []


@pytest.mark.parametrize("secret", [
    FAKE_KEY, *(f"{lead}{'A' * length}" for lead, length in TOKEN_SHAPES),
    "eyJhbGciOiJI.eyJzdWIiOiIx.SflKxwRJSMeKK",
    f"-----BEGIN {KEY_LABEL}-----\nAAAA\n-----END {KEY_LABEL}-----"])
def test_redact_token_shapes(secret: str) -> None:
    assert redact(f"a {secret} b") == f"a {REDACTED} b"


def test_redact_keeps_the_name() -> None:
    assert redact("EXAMPLE_TOKEN=abc123") == f"EXAMPLE_TOKEN={REDACTED}"
    userinfo = f"sam:{MADE_UP}"
    assert redact(f"ftp://{userinfo}@files.example.com/x") == f"ftp://{REDACTED}@files.example.com/x"


def test_redact_escaped_json() -> None:
    # A tool input that holds JSON as a string is escaped again when it is serialised.
    text = json.dumps({"body": json.dumps({"password": MADE_UP, "user": "sam"})})
    masked = redact(text)
    assert MADE_UP not in masked
    assert json.loads(json.loads(masked)["body"]) == {"password": REDACTED, "user": "sam"}


def test_bad_lines_are_counted_and_the_rest_is_read(tmp_path: Path) -> None:
    _write(tmp_path / "s.jsonl", "not json", "[1]", _msg("kept"), '{"role":"user","content":"\\ud800"}')
    _write(tmp_path / "other.jsonl", {"unrelated": True})
    overview = _data(tmp_path, "archive_overview")
    assert (overview["session_count"], overview["skipped_line_count"]) == (1, 2)
    assert _data(tmp_path, "read_session", {"session_id": "s"})["messages"][0]["content"] == "kept"


def test_changed_and_duplicate_files(tmp_path: Path) -> None:
    archive = arc.Archive(tmp_path)
    path = _write(tmp_path / "a" / "same.jsonl", _msg("one"))
    _write(tmp_path / "b" / "same.jsonl", _msg("two"))
    assert sorted(s.id for s in archive.sessions()) == ["same", "same~2"]
    _write(path, _msg("one"), _msg("more"))
    assert sorted(s.message_count for s in archive.sessions()) == [1, 2]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need extra rights on Windows")
def test_symlinks_cannot_leave_the_archive(tmp_path: Path) -> None:
    outside = _write(tmp_path / "outside.jsonl", _msg("private"))
    root = tmp_path / "root"
    root.mkdir()
    (root / "link.jsonl").symlink_to(outside)
    assert arc.Archive(root).sessions() == []


def test_unknown_session_and_empty_query_are_tool_errors() -> None:
    assert _call(SAMPLES, "read_session", {"session_id": "../outside"}).is_error
    assert _call(SAMPLES, "search_transcripts", {"query": "   "}).is_error


def test_config(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    path = tmp_path / "c.toml"
    path.write_text('archive_dir = "logs"\nport = 9000\n')
    config = load(path)
    assert config.archive_dir == (tmp_path / "logs").resolve() and "localhost:9000" in config.allowed_hosts
    assert load(ROOT / "config.example.toml").archive_dir == SAMPLES


@pytest.mark.parametrize(("text", "says"), [
    ("", "archive_dir"), ('archive_dir = "missing"', "not a folder"),
    ('archive_dir = "."\nhost = "0.0.0.0"', "not loopback"), ('archive_dir = "."\nport = "1"', "port"),
    ('archive_dir = "."\ntypo = 1', "typo"), ('archive_dir = "."\nallowed_hosts = "x"', "allowed_hosts")])
def test_bad_config_is_refused(tmp_path: Path, text: str, says: str) -> None:
    (tmp_path / "c.toml").write_text(text)
    with pytest.raises(ConfigError, match=says):
        load(tmp_path / "c.toml")


def test_no_config_exits_2(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv(srv.CONFIG_ENV, raising=False)
    assert srv.main([]) == 2
    assert "--config" in capsys.readouterr().err


def test_stdio_command() -> None:
    params = StdioServerParameters(command=sys.executable, args=[
        "-m", "transcripts_mcp_af", "--config", str(ROOT / "config.example.toml")])

    async def run() -> Any:
        async with Client(stdio_client(params)) as client:
            return await client.call_tool("archive_overview", {})

    assert asyncio.run(run()).structured_content["session_count"] == 3


def test_http_host_check_and_health() -> None:
    config = Config(SAMPLES, "127.0.0.1", 8814, ("127.0.0.1:8814",))
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}}
    headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
    with TestClient(srv.build_app(config), base_url="http://127.0.0.1:8814") as client:
        assert client.post("/mcp", json=body, headers=headers).status_code == 200
        assert client.post("/mcp", json=body, headers={**headers, "host": "evil.example.com"}).status_code == 421
        assert client.get(srv.HEALTH_PATH, headers={"host": "evil.example.com"}).text == "ok"
