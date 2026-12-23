"""Reads a folder of JSONL transcripts. Everything it returns is already redacted.

Redaction happens while parsing, so search never matches against a secret and a
trimmed string can never carry the first half of one.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from transcripts_mcp_af.redact import redact

ROLES = ("user", "assistant", "system", "tool")


@dataclass
class Message:
    role: str
    content: str
    timestamp: str | None = None
    model: str | None = None
    thinking: str = ""
    is_system: bool = False
    is_sidechain: bool = False
    has_tool_use: bool = False


@dataclass
class Transcript:
    session_id: str = ""
    agent: str = ""
    cwd: str | None = None
    git_branch: str | None = None
    title: str | None = None
    messages: list[Message] = field(default_factory=list)
    skipped_lines: int = 0


@dataclass(frozen=True)
class Session:
    """What list_sessions shows: everything about a transcript except its messages."""

    id: str
    path: Path
    agent: str
    project: str
    title: str | None
    first_message: str | None
    started_at: str | None
    ended_at: str | None
    message_count: int
    user_message_count: int
    cwd: str | None
    git_branch: str | None


def _str(value: Any) -> str | None:
    return redact(value) if isinstance(value, str) and value else None


def _time(value: Any) -> str | None:
    """ISO 8601 text as UTC, so that times sort as strings."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError):
        return None


def _json(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _blocks(content: Any) -> tuple[str, str, set[str]]:
    """(text, thinking, block kinds) from a string or a list of content blocks."""
    if isinstance(content, str):
        return content, "", {"text"}
    texts: list[str] = []
    thoughts: list[str] = []
    kinds: set[str] = set()
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("type"))
        kinds.add(kind)
        if kind in ("text", "input_text", "output_text"):
            texts.append(str(block.get("text") or ""))
        elif kind == "thinking":
            thoughts.append(str(block.get("thinking") or ""))
        elif kind == "tool_use":
            texts.append(f"[tool_use {block.get('name')}] {_json(block.get('input'))}")
        elif kind == "tool_result":
            inner, _, _ = _blocks(block.get("content"))
            texts.append(f"[tool_result] {inner}")
        else:
            texts.append(f"[{kind}]")
    return "\n".join(texts), "\n".join(thoughts), kinds


def _claude(line: dict[str, Any], out: Transcript) -> None:
    message = line["message"]
    text, thinking, kinds = _blocks(message.get("content"))
    role = "tool" if kinds == {"tool_result"} else line["type"]
    out.cwd = out.cwd or _str(line.get("cwd"))
    out.git_branch = out.git_branch or _str(line.get("gitBranch"))
    out.messages.append(Message(
        role=role, content=redact(text), thinking=redact(thinking), timestamp=_time(line.get("timestamp")),
        model=_str(message.get("model")), is_system=bool(line.get("isMeta")),
        is_sidechain=bool(line.get("isSidechain")), has_tool_use="tool_use" in kinds))


def _codex(line: dict[str, Any], out: Transcript, state: dict[str, str]) -> None:
    payload = line.get("payload")
    if not isinstance(payload, dict):
        return
    if line["type"] == "session_meta":
        out.session_id = _str(payload.get("id")) or out.session_id
        out.cwd = _str(payload.get("cwd")) or out.cwd
        git = payload.get("git")
        out.git_branch = _str(git.get("branch")) if isinstance(git, dict) else out.git_branch
        return
    if line["type"] == "turn_context":
        state["model"] = str(payload.get("model") or "")
        return

    kind = payload.get("type")
    when = _time(line.get("timestamp"))
    model = _str(state.get("model"))
    if kind == "message":
        role = str(payload.get("role"))
        text, _, _ = _blocks(payload.get("content"))
        out.messages.append(Message(
            role=role if role in ROLES else "system", content=redact(text), timestamp=when,
            model=model if role == "assistant" else None, is_system=role not in ("user", "assistant"),
            thinking=state.pop("thinking", "") if role == "assistant" else ""))
    elif kind == "reasoning":
        summary = payload.get("summary")
        parts = [str(b.get("text") or "") for b in summary if isinstance(b, dict)] if isinstance(summary, list) else []
        state["thinking"] = redact("\n".join(parts))
    elif kind in ("function_call", "custom_tool_call"):
        given = payload.get("arguments", payload.get("input"))
        out.messages.append(Message(
            role="assistant", content=redact(f"[tool_use {payload.get('name')}] {_json(given)}"), timestamp=when,
            model=model, has_tool_use=True, thinking=state.pop("thinking", "")))
    elif kind in ("function_call_output", "custom_tool_call_output"):
        out.messages.append(Message(
            role="tool", content=redact(f"[tool_result] {_json(payload.get('output'))}"), timestamp=when))


def parse(path: Path) -> Transcript:
    """One .jsonl file: Claude Code, Codex rollout, or plain {"role", "content"} lines."""
    out = Transcript(session_id=redact(path.stem))
    state: dict[str, str] = {}
    with path.open(encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            if not raw.strip():
                continue
            try:
                line = json.loads(raw)
            except (ValueError, RecursionError):
                out.skipped_lines += 1
                continue
            if not isinstance(line, dict):
                out.skipped_lines += 1
                continue
            kind = line.get("type")
            if kind in ("session_meta", "response_item", "turn_context"):
                out.agent = out.agent or "codex"
                _codex(line, out, state)
            elif kind in ("user", "assistant") and isinstance(line.get("message"), dict):
                out.agent = out.agent or "claude"
                _claude(line, out)
            elif kind == "summary":
                out.title = out.title or _str(line.get("summary"))
            elif kind is None and line.get("role") in ROLES and "content" in line:
                out.agent = out.agent or "generic"
                text, thinking, kinds = _blocks(line["content"])
                out.cwd = out.cwd or _str(line.get("cwd"))
                out.messages.append(Message(
                    role=line["role"], content=redact(text), thinking=redact(thinking),
                    timestamp=_time(line.get("timestamp")), model=_str(line.get("model")),
                    is_system=line["role"] == "system", has_tool_use="tool_use" in kinds))
    return out


def _project(cwd: str | None, path: Path) -> str:
    if cwd:
        name = (PureWindowsPath(cwd) if "\\" in cwd else PurePosixPath(cwd)).name
        if name:
            return name
    return redact(path.parent.name)


def _summarise(path: Path, parsed: Transcript) -> Session:
    said = [m for m in parsed.messages if m.role == "user" and not m.is_system]
    times = [m.timestamp for m in parsed.messages if m.timestamp]
    return Session(
        id=parsed.session_id, path=path, agent=parsed.agent, project=_project(parsed.cwd, path), title=parsed.title,
        first_message=said[0].content[:1000] if said else None, started_at=min(times, default=None),
        ended_at=max(times, default=None), message_count=len(parsed.messages), user_message_count=len(said),
        cwd=parsed.cwd, git_branch=parsed.git_branch)


class Archive:
    """The .jsonl files under one folder. A file is read again only when its size or mtime changes."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._cache: dict[Path, tuple[tuple[int, int], Session | None, int]] = {}
        self.unreadable: list[str] = []
        self.skipped_lines = 0

    def _files(self) -> Iterator[Path]:
        if not self.root.is_dir():
            raise FileNotFoundError(f"archive folder {self.root} is not there")
        for folder, dirs, names in os.walk(self.root):
            dirs.sort()
            for name in sorted(names):
                path = Path(folder, name)
                # A symlink must not pull in a file from outside the archive folder.
                if name.endswith(".jsonl") and path.is_file() and path.resolve().is_relative_to(self.root):
                    yield path

    def sessions(self) -> list[Session]:
        """Every session, most recently active first."""
        cache: dict[Path, tuple[tuple[int, int], Session | None, int]] = {}
        unreadable: list[str] = []
        for path in self._files():
            try:
                stat = path.stat()
                key = (stat.st_mtime_ns, stat.st_size)
                entry = self._cache.get(path)
                if entry is None or entry[0] != key:
                    parsed = parse(path)
                    entry = (key, _summarise(path, parsed) if parsed.messages else None, parsed.skipped_lines)
            except OSError:
                unreadable.append(redact(str(path.relative_to(self.root))))
                continue
            cache[path] = entry
        self._cache, self.unreadable = cache, unreadable
        self.skipped_lines = sum(entry[2] for entry in cache.values())

        found: list[Session] = []
        seen: Counter[str] = Counter()
        for _, session, _ in cache.values():  # in path order, so duplicate ids are numbered the same each time
            if session is None:
                continue
            seen[session.id] += 1
            if seen[session.id] > 1:
                session = Session(**{**session.__dict__, "id": f"{session.id}~{seen[session.id]}"})
            found.append(session)
        return sorted(found, key=lambda s: s.ended_at or "", reverse=True)
