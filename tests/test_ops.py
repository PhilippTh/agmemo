"""Tests for agmemo.ops (add, update, approve, reject, tombstones)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agmemo.ops import REJECTED_LOG_RELPATH
from agmemo.ops import AgmemoError
from agmemo.ops import add_callout
from agmemo.ops import approve_callout
from agmemo.ops import reject_callout
from agmemo.ops import update_callout
from agmemo.parser import extract_verified_text
from agmemo.parser import parse_note


def test_add_callout_into_section_preserves_verified_prose(tmp_path: Path) -> None:
    note = tmp_path / "project.md"
    original = (
        "---\n"
        "agent_review: false\n"
        "updated: 2026-12-01\n"
        "---\n"
        "# Project\n\n"
        "## Decisions\n\n"
        "Use Python 3.12.\n\n"
        "## Open Questions\n\n"
        "TBD.\n"
    )
    note.write_text(original, encoding="utf-8")

    result = add_callout(
        note,
        "Prefer PostgreSQL 17 for storage.",
        "meeting Arch Sync, 2026-12-29",
        date="2026-12-29",
        section="## Decisions",
        vault_root=tmp_path,
    )

    updated = note.read_text(encoding="utf-8")
    assert result.block_id == 1
    assert extract_verified_text(original) == extract_verified_text(updated)
    parsed = parse_note(updated)
    assert parsed.frontmatter["agent_review"] is True
    assert len(parsed.callouts) == 1
    assert updated.index("PostgreSQL 17") < updated.index("## Open Questions")


def test_update_callout_with_keep_was(tmp_path: Path) -> None:
    note = tmp_path / "stack.md"
    note.write_text(
        "---\nagent_review: true\n---\n# Stack\n\n> [!agent] 2026-12-01 · conversation\n> Database is SQLite.\n",
        encoding="utf-8",
    )

    update_callout(
        note,
        1,
        "Database is PostgreSQL 17.",
        source="meeting Sync, 2026-12-29",
        date="2026-12-29",
        keep_was=True,
    )

    parsed = parse_note(note.read_text(encoding="utf-8"))
    assert len(parsed.callouts) == 1
    assert "Database is PostgreSQL 17." in parsed.callouts[0].body
    assert "Was: Database is SQLite. (until 2026-12-29)" in parsed.callouts[0].body


def test_approve_unwraps_and_clears_agent_review(tmp_path: Path) -> None:
    note = tmp_path / "facts.md"
    note.write_text(
        "---\nagent_review: true\n---\n# Facts\n\n> [!agent] 2026-12-29 · conversation\n> Cutover is Jan 15.\n",
        encoding="utf-8",
    )

    res = approve_callout(note, 1, date="2026-12-29")
    assert res.remaining_callouts == 0
    parsed = parse_note(note.read_text(encoding="utf-8"))
    assert parsed.frontmatter["agent_review"] is False
    assert parsed.callouts == ()
    assert "Cutover is Jan 15." in extract_verified_text(note.read_text(encoding="utf-8"))


def test_reject_with_tombstone_warns_on_reproposal(tmp_path: Path) -> None:
    note = tmp_path / "vendor.md"
    note.write_text(
        "---\nagent_review: true\n---\n# Vendors\n\n"
        "> [!agent] 2026-12-28 · email from Sales\n"
        "> Vendor Gamma offers unlimited free enterprise licenses forever.\n",
        encoding="utf-8",
    )

    rej = reject_callout(
        note,
        1,
        reason="Marketing exaggeration",
        tombstone=True,
        vault_root=tmp_path,
        date="2026-12-29",
    )
    assert rej.tombstone_written is True
    assert rej.remaining_callouts == 0
    assert (tmp_path / REJECTED_LOG_RELPATH).is_file()

    # Re-proposing a matching claim surfaces a tombstone warning.
    re_add = add_callout(
        note,
        "Vendor Gamma offers unlimited free enterprise licenses.",
        "email from Sales follow-up",
        date="2026-12-30",
        vault_root=tmp_path,
    )
    assert len(re_add.tombstone_warnings) == 1
    assert "Marketing exaggeration" in re_add.tombstone_warnings[0]


def test_update_missing_block_raises(tmp_path: Path) -> None:
    note = tmp_path / "empty.md"
    note.write_text("# Empty\n\nVerified only.\n", encoding="utf-8")
    with pytest.raises(AgmemoError, match="not found"):
        update_callout(note, 1, "Attempt", source="conversation")
