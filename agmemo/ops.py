"""Provenance-safe write, update, approve, and reject operations on Markdown notes."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

from agmemo.parser import AgentCallout
from agmemo.parser import CalloutKind
from agmemo.parser import format_callout
from agmemo.parser import parse_note
from agmemo.parser import update_frontmatter

REJECTED_LOG_RELPATH = Path(".agmemo/rejected.md")
_WORD_RE = re.compile(r"[a-z0-9]{4,}")


class AgmemoError(Exception):
    """Raised when a provenance-enforced operation cannot safely proceed."""


@dataclass(frozen=True)
class AddResult:
    """Outcome of adding an [!agent] callout."""

    path: Path
    block_id: int
    tombstone_warnings: tuple[str, ...]


@dataclass(frozen=True)
class MutationResult:
    """Outcome of updating, approving, or rejecting an [!agent] callout."""

    path: Path
    block_id: int
    remaining_callouts: int
    tombstone_written: bool = False


def _find_section_insert_index(lines: list[str], fm_end: int, section: str) -> int:
    """Find the line index (0-based) at the end of a Markdown heading section."""
    target_norm = section.strip().lstrip("#").strip().lower()
    section_start: int | None = None
    section_level = 0

    for idx in range(fm_end, len(lines)):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*$", lines[idx])
        if not match:
            continue
        level = len(match.group(1))
        title = match.group(2).strip().lower()
        if section_start is None:
            if title == target_norm:
                section_start = idx
                section_level = level
        elif level <= section_level:
            # Insert right before this sibling/parent heading (trimming trailing blank lines).
            insert_at = idx
            while insert_at > section_start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            return insert_at

    if section_start is None:
        msg = f"Section {section!r} not found"
        raise AgmemoError(msg)

    insert_at = len(lines)
    while insert_at > section_start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    return insert_at


def check_rejected_tombstones(vault_root: Path, candidate_text: str) -> list[str]:
    """Return any tombstone entries in .agmemo/rejected.md that significantly overlap candidate_text."""
    log_path = vault_root / REJECTED_LOG_RELPATH
    if not log_path.is_file():
        return []

    candidate_tokens = set(_WORD_RE.findall(candidate_text.lower()))
    if len(candidate_tokens) < 2:
        return []

    warnings: list[str] = []
    for raw_line in log_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith("- "):
            continue
        entry_tokens = set(_WORD_RE.findall(line.lower()))
        if not entry_tokens:
            continue
        overlap = candidate_tokens & entry_tokens
        ratio = len(overlap) / min(len(candidate_tokens), len(entry_tokens))
        if len(overlap) >= 3 or ratio >= 0.5:
            warnings.append(line[2:])
    return warnings


def append_tombstone(
    vault_root: Path,
    *,
    note_relpath: str,
    callout: AgentCallout,
    reason: str | None = None,
    today: str | None = None,
) -> Path:
    """Append a rejected-claim tombstone to .agmemo/rejected.md."""
    log_path = vault_root / REJECTED_LOG_RELPATH
    log_path.parent.mkdir(parents=True, exist_ok=True)
    iso_date = today or dt.date.today().isoformat()
    summary = " ".join(callout.body.split())
    reason_part = f" — reason: {reason.strip()}" if reason and reason.strip() else ""
    entry = f"- {iso_date} · `{note_relpath}` · {summary}{reason_part}\n"

    if not log_path.exists():
        header = (
            "# Rejected Claims (Tombstones)\n\n"
            "Claims dismissed during review. Agents should not re-propose these unless new evidence "
            "directly contradicts the rejection.\n\n"
        )
        log_path.write_text(header + entry, encoding="utf-8")
    else:
        existing = log_path.read_text(encoding="utf-8")
        prefix = "" if existing.endswith("\n") else "\n"
        log_path.write_text(existing + prefix + entry, encoding="utf-8")
    return log_path


def add_callout(
    path: Path,
    body: str,
    source: str,
    *,
    date: str | None = None,
    section: str | None = None,
    kind: CalloutKind = "claim",
    vault_root: Path | None = None,
) -> AddResult:
    """Append a new [!agent] callout without touching any verified prose."""
    if not body.strip():
        msg = "Callout body must not be empty"
        raise AgmemoError(msg)
    if not source.strip():
        msg = "Callout source must not be empty"
        raise AgmemoError(msg)

    iso_date = date or dt.date.today().isoformat()
    formatted = format_callout(body, source, date=iso_date, kind=kind)
    warnings = check_rejected_tombstones(vault_root, body) if vault_root is not None else []

    if path.exists():
        original = path.read_text(encoding="utf-8")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        original = f"# {path.stem}\n"

    parsed = parse_note(original)
    lines = list(parsed.lines)

    if section is not None:
        insert_at = _find_section_insert_index(lines, parsed.frontmatter_end_line, section)
        block_lines = formatted.splitlines()
        prefix = [""] if insert_at > 0 and lines[insert_at - 1].strip() else []
        suffix = [""] if insert_at < len(lines) and lines[insert_at].strip() else []
        lines[insert_at:insert_at] = [*prefix, *block_lines, *suffix]
    else:
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            lines.append("")
        lines.extend(formatted.splitlines())

    updated_body = "\n".join(lines) + "\n"
    final_content = update_frontmatter(
        updated_body,
        {"agent_review": True, "updated": iso_date},
    )
    path.write_text(final_content, encoding="utf-8")

    reparsed = parse_note(final_content)
    # Locate the newly inserted callout ID (last one if appended, or matching formatted block).
    new_id = reparsed.callouts[-1].block_id
    for callout in reparsed.callouts:
        if "\n".join(callout.raw_lines) == formatted:
            new_id = callout.block_id

    return AddResult(path=path, block_id=new_id, tombstone_warnings=tuple(warnings))


def _get_callout_or_raise(path: Path, block_id: int) -> tuple[str, list[str], AgentCallout]:
    if not path.is_file():
        msg = f"Note not found: {path}"
        raise AgmemoError(msg)
    content = path.read_text(encoding="utf-8")
    parsed = parse_note(content)
    for callout in parsed.callouts:
        if callout.block_id == block_id:
            return content, list(parsed.lines), callout
    msg = f"Callout #{block_id} not found in {path} (found {len(parsed.callouts)} callout(s))"
    raise AgmemoError(msg)


def update_callout(
    path: Path,
    block_id: int,
    new_body: str,
    *,
    source: str | None = None,
    date: str | None = None,
    kind: CalloutKind = "claim",
    keep_was: bool = False,
) -> MutationResult:
    """Replace an existing [!agent] callout in place, optionally keeping a Was: supersession trail."""
    if not new_body.strip():
        msg = "Updated callout body must not be empty"
        raise AgmemoError(msg)

    _, lines, existing = _get_callout_or_raise(path, block_id)
    iso_date = date or dt.date.today().isoformat()
    effective_source = (source or existing.source or "").strip()
    if not effective_source:
        msg = "Source is required when existing callout has no valid source"
        raise AgmemoError(msg)

    body_text = new_body.strip()
    if keep_was and existing.body:
        prev_summary = " ".join(existing.body.split())
        body_text = f"{body_text}\nWas: {prev_summary} (until {iso_date})"

    replacement = format_callout(body_text, effective_source, date=iso_date, kind=kind).splitlines()
    lines[existing.start_line - 1 : existing.end_line] = replacement
    rebuilt = "\n".join(lines) + "\n"
    final_content = update_frontmatter(rebuilt, {"agent_review": True, "updated": iso_date})
    path.write_text(final_content, encoding="utf-8")

    remaining = len(parse_note(final_content).callouts)
    return MutationResult(path=path, block_id=block_id, remaining_callouts=remaining)


def approve_callout(path: Path, block_id: int, *, date: str | None = None) -> MutationResult:
    """Promote an [!agent] callout into plain verified prose."""
    _, lines, existing = _get_callout_or_raise(path, block_id)
    iso_date = date or dt.date.today().isoformat()
    plain_lines = existing.body.splitlines()
    lines[existing.start_line - 1 : existing.end_line] = plain_lines
    rebuilt = "\n".join(lines) + "\n"
    remaining = len(parse_note(rebuilt).callouts)
    final_content = update_frontmatter(
        rebuilt,
        {"agent_review": remaining > 0, "updated": iso_date},
    )
    path.write_text(final_content, encoding="utf-8")
    return MutationResult(path=path, block_id=block_id, remaining_callouts=remaining)


def reject_callout(
    path: Path,
    block_id: int,
    *,
    reason: str | None = None,
    tombstone: bool = False,
    vault_root: Path | None = None,
    date: str | None = None,
) -> MutationResult:
    """Delete an [!agent] callout and optionally record a rejected-claim tombstone."""
    _, lines, existing = _get_callout_or_raise(path, block_id)
    iso_date = date or dt.date.today().isoformat()

    start = existing.start_line - 1
    end = existing.end_line
    # Clean up one adjacent blank line so deletion does not leave double blank lines.
    if end < len(lines) and not lines[end].strip():
        end += 1
    elif start > 0 and not lines[start - 1].strip():
        start -= 1
    del lines[start:end]

    rebuilt = "\n".join(lines) + "\n"
    remaining = len(parse_note(rebuilt).callouts)
    final_content = update_frontmatter(
        rebuilt,
        {"agent_review": remaining > 0, "updated": iso_date},
    )
    path.write_text(final_content, encoding="utf-8")

    wrote_tombstone = False
    if tombstone:
        root = vault_root or path.parent
        try:
            rel = str(path.resolve().relative_to(root.resolve()))
        except ValueError:
            rel = path.name
        append_tombstone(root, note_relpath=rel, callout=existing, reason=reason, today=iso_date)
        wrote_tombstone = True

    return MutationResult(
        path=path,
        block_id=block_id,
        remaining_callouts=remaining,
        tombstone_written=wrote_tombstone,
    )
