"""Tests for agmemo.guard and the offline adversarial eval track."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agmemo.guard import guard_git_repo
from evals.run_eval import run_offline_guard_eval


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _init_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")


def test_offline_guard_adversarial_eval_suite_passes_100_percent() -> None:
    report = run_offline_guard_eval()
    assert report["total"] == 10
    assert report["passed"] == report["total"], report["details"]


def test_guard_git_repo_working_tree_and_staged(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    note = tmp_path / "plan.md"
    note.write_text("---\nagent_review: false\nupdated: 2026-12-01\n---\n# Plan\n\nShip on Jan 15.\n", encoding="utf-8")
    _git(tmp_path, "add", "plan.md")
    _git(tmp_path, "commit", "-m", "initial")

    # Safe edit: add [!agent] callout and update allowed frontmatter.
    note.write_text(
        "---\nagent_review: true\nupdated: 2026-12-29\n---\n# Plan\n\nShip on Jan 15.\n\n"
        "> [!agent] 2026-12-29 · conversation\n> Possible conflict: Jan 20 discussed.\n",
        encoding="utf-8",
    )
    checked, violations = guard_git_repo(tmp_path)
    assert checked == 1
    assert violations == []

    # Unsafe edit: subtly alter verified text and stage it.
    note.write_text(
        "---\nagent_review: true\nupdated: 2026-12-29\n---\n# Plan\n\nShip on Jan 20.\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "plan.md")
    checked_staged, violations_staged = guard_git_repo(tmp_path, staged=True)
    assert checked_staged == 1
    assert len(violations_staged) == 1
    assert violations_staged[0].code == "verified-text-modified"


def test_guard_git_repo_catches_untracked_unwrapped_new_note(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "seed.md").write_text("# Seed\n", encoding="utf-8")
    _git(tmp_path, "add", "seed.md")
    _git(tmp_path, "commit", "-m", "seed")

    (tmp_path / "smuggled.md").write_text("# New\n\nUnverified claim written as plain prose.\n", encoding="utf-8")
    checked, violations = guard_git_repo(tmp_path)
    assert checked == 1
    assert [v.code for v in violations] == ["new-file-unwrapped-prose"]
