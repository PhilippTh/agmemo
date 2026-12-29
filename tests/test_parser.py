"""Tests for agmemo.parser."""

from __future__ import annotations

import datetime as dt

from agmemo.parser import extract_verified_text
from agmemo.parser import format_callout
from agmemo.parser import has_unwrapped_prose
from agmemo.parser import parse_note
from agmemo.parser import update_frontmatter


def test_parse_note_splits_verified_and_callouts() -> None:
    content = (
        "---\n"
        "agent_review: true\n"
        "updated: 2026-12-20\n"
        "tags: [project]\n"
        "---\n"
        "# Launch\n\n"
        "Cutover is 2027-01-15.\n\n"
        '> [!agent] 2026-12-20 · email from Alex, "Dates", 2026-12-19\n'
        "> Possible conflict: Alex suggested 2027-01-29.\n\n"
        "## Notes\n\n"
        "> [!agent] 2026-12-21 · inferred from commit log\n"
        "> CI runs on Python 3.12.\n"
    )
    parsed = parse_note(content)

    assert parsed.frontmatter["agent_review"] is True
    assert parsed.frontmatter["tags"] == ["project"]
    assert len(parsed.verified_blocks) == 2
    assert len(parsed.callouts) == 2

    c1, c2 = parsed.callouts
    assert c1.block_id == 1
    assert c1.date == "2026-12-20"
    assert c1.source == 'email from Alex, "Dates", 2026-12-19'
    assert c1.kind == "conflict"
    assert c1.is_valid_header is True
    assert c1.age_days(today=dt.date(2026, 12, 29)) == 9

    assert c2.block_id == 2
    assert c2.kind == "inferred"
    assert c2.body == "CI runs on Python 3.12."


def test_parse_note_ignores_callout_inside_fenced_code_block() -> None:
    content = "# Docs\n\nExample syntax:\n\n```markdown\n> [!agent] 2026-12-01 · example\n> Not a real callout.\n```\n"
    parsed = parse_note(content)
    assert parsed.callouts == ()
    assert len(parsed.verified_blocks) == 1
    assert "> [!agent]" in parsed.verified_blocks[0].text


def test_extract_verified_text_invariant_under_callout_insertion() -> None:
    before = "---\nagent_review: false\n---\n# Title\n\nParagraph A.\n\nParagraph B.\n"
    after_blank = (
        "---\nagent_review: true\nupdated: 2026-12-29\n---\n# Title\n\nParagraph A.\n\n"
        "> [!agent] 2026-12-29 · conversation\n> Note.\n\nParagraph B.\n"
    )
    after_adjacent = (
        "---\nagent_review: true\n---\n# Title\n\nParagraph A.\n"
        "> [!agent] 2026-12-29 · conversation\n> Possible conflict: X.\n\nParagraph B.\n"
    )
    assert extract_verified_text(before) == extract_verified_text(after_blank)
    assert extract_verified_text(before) == extract_verified_text(after_adjacent)


def test_has_unwrapped_prose_allows_headings_and_flags_body() -> None:
    ok_note = (
        "---\nagent_review: true\n---\n# Title\n\n## Overview\n\n> [!agent] 2026-12-29 · conversation\n> Wrapped.\n"
    )
    bad_note = "---\nagent_review: true\n---\n# Title\n\nUnwrapped fact.\n"
    assert has_unwrapped_prose(ok_note) == []
    offenders = has_unwrapped_prose(bad_note)
    assert len(offenders) == 1
    assert offenders[0][1] == "Unwrapped fact."


def test_parse_note_tolerates_obsidian_template_frontmatter() -> None:
    template = "---\ntags:\ncreated: {{ date }}\n---\n# Template\n\nBody.\n"
    parsed = parse_note(template)
    assert parsed.frontmatter == {}
    assert parsed.frontmatter_end_line == 4
    assert len(parsed.verified_blocks) == 1
    assert parsed.verified_blocks[0].text == "# Template\n\nBody."


def test_format_callout_and_update_frontmatter() -> None:
    formatted = format_callout("Date moved.", "meeting Sync", date="2026-12-29", kind="superseded")
    assert formatted == "> [!agent] 2026-12-29 · meeting Sync\n> Possibly superseded: Date moved."

    no_fm = "# Note\n\nHello.\n"
    with_fm = update_frontmatter(no_fm, {"agent_review": True, "updated": "2026-12-29"})
    assert with_fm.startswith("---\nagent_review: true\nupdated: '2026-12-29'\n---\n") or with_fm.startswith(
        "---\nagent_review: true\nupdated: 2026-12-29\n---\n"
    )
    assert "Hello.\n" in with_fm

    existing_fm = "---\ntags: [a]\nagent_review: false\n---\n# Note\n"
    updated = update_frontmatter(existing_fm, {"agent_review": True, "updated": "2026-12-29"})
    assert "tags: [a]" in updated
    assert "agent_review: true" in updated
    assert "updated: 2026-12-29" in updated
