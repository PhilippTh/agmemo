"""Tests for agmemo.lint, agmemo.search, and agmemo.cli."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from click.testing import CliRunner

from agmemo.cli import main
from agmemo.lint import lint_vault
from agmemo.search import build_index
from agmemo.search import collect_queue
from agmemo.search import search_vault


def test_lint_vault_detects_provenance_staleness_links_and_secrets(tmp_path: Path) -> None:
    (tmp_path / "good.md").write_text(
        "---\nagent_review: true\nupdated: 2026-12-28\n---\n# Good\n\nLinks to [[target]].\n\n"
        "> [!agent] 2026-12-28 · conversation\n> Fresh valid claim.\n",
        encoding="utf-8",
    )
    (tmp_path / "target.md").write_text("# Target\n\nVerified.\n", encoding="utf-8")
    (tmp_path / "bad.md").write_text(
        "---\nagent_review: false\n---\n# Bad\n\nSee [[Missing Note]].\n\n"
        "> [!agent] missing-date-header\n> Bad header.\n\n"
        "> [!agent] 2026-10-01 · conversation\n> Very stale claim.\n\n"
        "Leaked key: AKIAIOSFODNN7EXAMPLE\n",
        encoding="utf-8",
    )
    (tmp_path / "stale_flag.md").write_text("---\nagent_review: true\n---\n# Clean\n\nNo callouts.\n", encoding="utf-8")

    checked, findings = lint_vault(tmp_path, max_age_days=30, today=dt.date(2026, 12, 29))
    assert checked == 4
    codes = {f.code for f in findings}
    assert "agent-review-missing" in codes
    assert "agent-review-stale-flag" in codes
    assert "malformed-callout-header" in codes
    assert "stale-unverified-callout" in codes
    assert "broken-wikilink" in codes
    assert "secret-aws-access-key" in codes


def test_search_separates_verified_from_agent_with_bounded_occupancy(tmp_path: Path) -> None:
    (tmp_path / "policy.md").write_text(
        "---\nagent_review: true\nupdated: 2026-12-29\n---\n# Launch Policy\n\n"
        "Production launch requires security signoff.\n\n"
        "> [!agent] 2026-12-29 · email from Ops\n"
        "> Launch window tentatively moved after security review.\n",
        encoding="utf-8",
    )
    for idx in range(6):
        (tmp_path / f"noise_{idx}.md").write_text(
            f"---\nagent_review: true\n---\n# Noise {idx}\n\n"
            f"> [!agent] 2026-12-29 · web rumor {idx}\n"
            f"> Launch security launch security launch security {'details ' * 40}\n",
            encoding="utf-8",
        )

    res = search_vault(tmp_path, "launch security", token_budget=300)
    # Verified hit must never be crowded out by noisy unverified callouts.
    assert len(res.verified_hits) == 1
    assert res.verified_hits[0].path == "policy.md"
    assert res.tokens_used <= 350

    verified_only = search_vault(tmp_path, "launch security", verified_only=True)
    assert len(verified_only.verified_hits) == 1
    assert verified_only.agent_hits == ()


def test_queue_prioritizes_conflicts_and_index_summarizes(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text(
        "---\nagent_review: true\nupdated: 2026-12-29\n---\n# Alpha\n\nSummary sentence.\n\n"
        "> [!agent] 2026-12-01 · conversation\n> Normal old claim.\n\n"
        "> [!agent] 2026-12-28 · email from Bob\n> Possible conflict: Contradicts summary.\n",
        encoding="utf-8",
    )
    queue = collect_queue(tmp_path, conflicts_first=True, today=dt.date(2026, 12, 29))
    assert len(queue) == 2
    assert queue[0].kind == "conflict"
    assert queue[1].kind == "claim"

    entries = build_index(tmp_path)
    assert len(entries) == 1
    assert entries[0].title == "Alpha"
    assert entries[0].summary == "Summary sentence."
    assert entries[0].pending_callouts == 2
    assert entries[0].conflict_count == 1


def test_cli_end_to_end_json_commands(tmp_path: Path) -> None:
    runner = CliRunner()
    note = tmp_path / "demo.md"
    note.write_text("# Demo\n\nVerified line.\n", encoding="utf-8")

    add_res = runner.invoke(
        main,
        [
            "add",
            str(note),
            "--source",
            "conversation",
            "--body",
            "Unverified line.",
            "--vault",
            str(tmp_path),
            "--json",
        ],
    )
    assert add_res.exit_code == 0, add_res.output
    assert json.loads(add_res.output)["block_id"] == 1

    read_res = runner.invoke(main, ["read", str(note), "--json"])
    assert read_res.exit_code == 0
    read_data = json.loads(read_res.output)
    assert len(read_data["verified_blocks"]) == 1
    assert len(read_data["agent_callouts"]) == 1

    lint_res = runner.invoke(main, ["lint", str(tmp_path), "--json"])
    assert lint_res.exit_code == 0
    assert json.loads(lint_res.output)["errors"] == 0

    approve_res = runner.invoke(main, ["approve", str(note), "--block", "1"])
    assert approve_res.exit_code == 0
    assert "Approved callout #1" in approve_res.output
