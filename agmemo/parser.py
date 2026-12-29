"""Markdown parser with inline [!agent] provenance callout awareness."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any
from typing import Literal

import yaml

CalloutKind = Literal["claim", "conflict", "superseded", "inferred"]

_CALLOUT_START_RE = re.compile(r"^>\s*\[!agent\](.*)$", re.IGNORECASE)
_HEADER_META_RE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*·\s*(.+?)\s*$")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^#{1,6}\s+\S")


@dataclass(frozen=True)
class AgentCallout:
    """A single inline [!agent] callout parsed from a Markdown note."""

    block_id: int
    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive
    header_raw: str
    date: str | None
    source: str | None
    kind: CalloutKind
    body: str
    raw_lines: tuple[str, ...]

    @property
    def is_valid_header(self) -> bool:
        """Return True if the callout header has a valid ISO date and non-empty source."""
        if self.date is None or not self.source:
            return False
        try:
            dt.date.fromisoformat(self.date)
        except ValueError:
            return False
        return True

    def age_days(self, today: dt.date | None = None) -> int | None:
        """Return age in days from the callout date, or None if date is missing/invalid."""
        if not self.is_valid_header or self.date is None:
            return None
        ref = today or dt.date.today()
        return (ref - dt.date.fromisoformat(self.date)).days

    def to_dict(self, today: dt.date | None = None) -> dict[str, Any]:
        """Serialize callout metadata for JSON output."""
        return {
            "id": self.block_id,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "date": self.date,
            "source": self.source,
            "kind": self.kind,
            "valid_header": self.is_valid_header,
            "age_days": self.age_days(today=today),
            "body": self.body,
        }


@dataclass(frozen=True)
class VerifiedBlock:
    """A contiguous span of human-verified Markdown prose."""

    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive
    text: str


@dataclass(frozen=True)
class ParsedNote:
    """Structured representation of a Markdown note split by provenance."""

    frontmatter: dict[str, Any]
    frontmatter_raw: str | None
    frontmatter_end_line: int  # 0 if no frontmatter, else 1-based line of closing ---
    verified_blocks: tuple[VerifiedBlock, ...]
    callouts: tuple[AgentCallout, ...]
    lines: tuple[str, ...]

    @property
    def has_callouts(self) -> bool:
        return bool(self.callouts)


def _split_frontmatter(lines: list[str]) -> tuple[dict[str, Any], str | None, int]:
    """Extract leading YAML frontmatter if present.

    Returns (parsed_dict, raw_yaml_without_delimiters, end_line_1based).
    """
    if not lines or lines[0].strip() != "---":
        return {}, None, 0

    for idx in range(1, len(lines)):
        if lines[idx].strip() in {"---", "..."}:
            raw = "\n".join(lines[1:idx])
            try:
                loaded = yaml.safe_load(raw)
            except yaml.YAMLError:
                loaded = {}
            data = loaded if isinstance(loaded, dict) else {}
            return data, raw, idx + 1

    return {}, None, 0


def _infer_kind(source: str | None, body: str) -> CalloutKind:
    stripped = body.lstrip()
    if stripped.lower().startswith("possible conflict:"):
        return "conflict"
    if stripped.lower().startswith("possibly superseded:"):
        return "superseded"
    if source and source.strip().lower().startswith("inferred"):
        return "inferred"
    return "claim"


def _strip_quote_prefix(line: str) -> str:
    if line.startswith("> "):
        return line[2:]
    if line.startswith(">"):
        return line[1:]
    return line


def _parse_callout_block(block_id: int, start_idx: int, raw_lines: list[str]) -> AgentCallout:
    match = _CALLOUT_START_RE.match(raw_lines[0])
    header_raw = match.group(1).strip() if match else ""
    meta = _HEADER_META_RE.match(header_raw)
    date_str = meta.group(1) if meta else None
    source_str = meta.group(2).strip() if meta else None
    body_lines = [_strip_quote_prefix(line) for line in raw_lines[1:]]
    body = "\n".join(body_lines).strip()
    kind = _infer_kind(source_str, body)
    return AgentCallout(
        block_id=block_id,
        start_line=start_idx + 1,
        end_line=start_idx + len(raw_lines),
        header_raw=header_raw,
        date=date_str,
        source=source_str,
        kind=kind,
        body=body,
        raw_lines=tuple(raw_lines),
    )


def _flush_verified(
    buf: list[tuple[int, str]],
    target: list[VerifiedBlock],
) -> None:
    if not buf:
        return
    # Trim leading/trailing blank lines from the block while keeping accurate line bounds.
    start = 0
    while start < len(buf) and not buf[start][1].strip():
        start += 1
    end = len(buf) - 1
    while end >= start and not buf[end][1].strip():
        end -= 1
    if start <= end:
        trimmed = buf[start : end + 1]
        target.append(
            VerifiedBlock(
                start_line=trimmed[0][0],
                end_line=trimmed[-1][0],
                text="\n".join(line for _, line in trimmed),
            )
        )
    buf.clear()


def parse_note(content: str) -> ParsedNote:
    """Parse a Markdown note into frontmatter, verified blocks, and [!agent] callouts."""
    lines = content.splitlines()
    frontmatter, fm_raw, fm_end = _split_frontmatter(lines)

    verified_blocks: list[VerifiedBlock] = []
    callouts: list[AgentCallout] = []
    verified_buf: list[tuple[int, str]] = []

    fence_marker: str | None = None
    idx = fm_end
    next_id = 1

    while idx < len(lines):
        line = lines[idx]

        # Track fenced code blocks so [!agent] examples inside code are ignored.
        fence_match = _FENCE_RE.match(line.lstrip())
        if fence_match:
            marker = fence_match.group(1)
            if fence_marker is None:
                fence_marker = marker
            elif marker[0] == fence_marker[0] and len(marker) >= len(fence_marker):
                fence_marker = None
            verified_buf.append((idx + 1, line))
            idx += 1
            continue

        if fence_marker is None and _CALLOUT_START_RE.match(line):
            _flush_verified(verified_buf, verified_blocks)
            start_idx = idx
            raw_callout = [line]
            idx += 1
            while idx < len(lines) and lines[idx].startswith(">"):
                raw_callout.append(lines[idx])
                idx += 1
            callouts.append(_parse_callout_block(next_id, start_idx, raw_callout))
            next_id += 1
            continue

        verified_buf.append((idx + 1, line))
        idx += 1

    _flush_verified(verified_buf, verified_blocks)

    return ParsedNote(
        frontmatter=frontmatter,
        frontmatter_raw=fm_raw,
        frontmatter_end_line=fm_end,
        verified_blocks=tuple(verified_blocks),
        callouts=tuple(callouts),
        lines=tuple(lines),
    )


def extract_verified_text(content: str) -> str:
    """Return canonicalized human-verified body text with frontmatter and [!agent] blocks removed.

    Consecutive blank lines are collapsed to a single blank line so inserting or removing an
    [!agent] callout never causes a spurious verified-text diff.
    """
    parsed = parse_note(content)
    callout_lines: set[int] = set()
    for callout in parsed.callouts:
        callout_lines.update(range(callout.start_line, callout.end_line + 1))

    out: list[str] = []
    prev_blank = True
    for line_no in range(parsed.frontmatter_end_line + 1, len(parsed.lines) + 1):
        if line_no in callout_lines:
            continue
        stripped_right = parsed.lines[line_no - 1].rstrip()
        if not stripped_right:
            if not prev_blank:
                out.append("")
                prev_blank = True
        else:
            out.append(stripped_right)
            prev_blank = False

    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def has_unwrapped_prose(content: str) -> list[tuple[int, str]]:
    """Return (line_no, line) pairs for verified non-heading prose lines in a note.

    Used by `guard` on newly created agent notes: headings may stay plain, while factual
    body text must live inside [!agent] callouts until verified.
    """
    parsed = parse_note(content)
    callout_lines: set[int] = set()
    for callout in parsed.callouts:
        callout_lines.update(range(callout.start_line, callout.end_line + 1))

    offenders: list[tuple[int, str]] = []
    for line_no in range(parsed.frontmatter_end_line + 1, len(parsed.lines) + 1):
        if line_no in callout_lines:
            continue
        line = parsed.lines[line_no - 1].strip()
        if not line or _HEADING_RE.match(line):
            continue
        offenders.append((line_no, line))
    return offenders


def format_callout(
    body: str,
    source: str,
    *,
    date: str | None = None,
    kind: CalloutKind = "claim",
) -> str:
    """Format a canonical [!agent] callout block."""
    iso_date = date or dt.date.today().isoformat()
    clean_body = body.strip()
    if kind == "conflict" and not clean_body.lower().startswith("possible conflict:"):
        clean_body = f"Possible conflict: {clean_body}"
    elif kind == "superseded" and not clean_body.lower().startswith("possibly superseded:"):
        clean_body = f"Possibly superseded: {clean_body}"

    header = f"> [!agent] {iso_date} · {source.strip()}"
    quoted_body = [f"> {line}" if line else ">" for line in clean_body.splitlines()]
    return "\n".join([header, *quoted_body])


def update_frontmatter(
    content: str,
    updates: dict[str, Any],
) -> str:
    """Update or insert YAML frontmatter keys while preserving body content verbatim."""
    lines = content.splitlines()
    _, fm_raw, fm_end = _split_frontmatter(lines)
    trailing_newline = content.endswith("\n")

    if fm_raw is None:
        fm_data: dict[str, Any] = dict(updates)
        dumped = yaml.safe_dump(fm_data, sort_keys=False, allow_unicode=True).rstrip("\n")
        body = "\n".join(lines)
        result = f"---\n{dumped}\n---\n\n{body}" if body else f"---\n{dumped}\n---\n"
        return result if result.endswith("\n") or not trailing_newline else f"{result}\n"

    fm_lines = lines[1 : fm_end - 1]
    remaining = dict(updates)
    new_fm_lines: list[str] = []

    for line in fm_lines:
        matched_key: str | None = None
        for key in list(remaining):
            if re.match(rf"^{re.escape(key)}\s*:", line):
                matched_key = key
                break
        if matched_key is not None:
            val = remaining.pop(matched_key)
            new_fm_lines.append(_format_yaml_scalar(matched_key, val))
        else:
            new_fm_lines.append(line)

    for key, val in remaining.items():
        new_fm_lines.append(_format_yaml_scalar(key, val))

    rebuilt = ["---", *new_fm_lines, "---", *lines[fm_end:]]
    result = "\n".join(rebuilt)
    if trailing_newline or not content:
        result += "\n"
    return result


def _format_yaml_scalar(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return f"{key}: {'true' if value else 'false'}"
    return f"{key}: {value}"
