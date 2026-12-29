"""Deterministic linter for Markdown vaults using agmemo inline provenance."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from typing import Literal

from agmemo.parser import parse_note

Severity = Literal["error", "warning"]

IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".obsidian",
        ".agmemo",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".trash",
    }
)

_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\[\]]+)\]\]")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
_NON_MD_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf", ".csv", ".base", ".canvas", ".mp3", ".mp4"}
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("api-key-sk", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("private-key-header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)


@dataclass(frozen=True)
class LintFinding:
    """A single deterministic lint finding."""

    path: str
    line: int | None
    severity: Severity
    code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line": self.line,
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
        }


def iter_markdown_files(root: Path) -> Iterator[Path]:
    """Yield Markdown files under `root`, skipping hidden/system directories."""
    if root.is_file():
        if root.suffix.lower() == ".md":
            yield root
        return

    for path in sorted(root.rglob("*.md")):
        rel_parts = path.relative_to(root).parts[:-1]
        if any(part in IGNORED_DIRS or part.startswith(".") for part in rel_parts):
            continue
        yield path


def _collect_note_targets(root: Path, files: list[Path]) -> set[str]:
    """Build a case-insensitive set of resolvable wikilink targets (stems & relative paths)."""
    targets: set[str] = set()
    for path in files:
        targets.add(path.stem.lower())
        if root.is_dir():
            rel = path.relative_to(root).as_posix()
            targets.add(rel.lower())
            if rel.lower().endswith(".md"):
                targets.add(rel[:-3].lower())
    return targets


def _extract_wikilinks(lines: tuple[str, ...]) -> list[tuple[int, str]]:
    """Extract (line_no, raw_target) pairs outside fenced code blocks."""
    found: list[tuple[int, str]] = []
    fence_marker: str | None = None
    for idx, line in enumerate(lines, start=1):
        fence = _FENCE_RE.match(line.lstrip())
        if fence:
            marker = fence.group(1)
            if fence_marker is None:
                fence_marker = marker
            elif marker[0] == fence_marker[0] and len(marker) >= len(fence_marker):
                fence_marker = None
            continue
        if fence_marker is not None:
            continue
        for match in _WIKILINK_RE.finditer(line):
            raw = match.group(1).split("|", 1)[0].split("#", 1)[0].strip()
            if raw:
                found.append((idx, raw))
    return found


def _lint_file(
    path: Path,
    rel: str,
    *,
    targets: set[str],
    max_age_days: int,
    check_links: bool,
    check_secrets: bool,
    ref_date: dt.date,
) -> list[LintFinding]:
    """Run all deterministic lint checks on a single Markdown note."""
    parsed = parse_note(path.read_text(encoding="utf-8"))
    findings: list[LintFinding] = []

    fm_review = parsed.frontmatter.get("agent_review")
    if parsed.has_callouts and fm_review is not True:
        findings.append(
            LintFinding(
                path=rel,
                line=1,
                severity="error",
                code="agent-review-missing",
                message=f"Note has {len(parsed.callouts)} [!agent] callout(s) but agent_review is not true",
            )
        )
    elif not parsed.has_callouts and fm_review is True:
        findings.append(
            LintFinding(
                path=rel,
                line=1,
                severity="warning",
                code="agent-review-stale-flag",
                message="Frontmatter has agent_review: true but no [!agent] callouts remain",
            )
        )

    findings.extend(_lint_callouts(rel, parsed.callouts, max_age_days=max_age_days, ref_date=ref_date))
    if check_links:
        findings.extend(_lint_links(rel, parsed.lines, targets))
    if check_secrets:
        findings.extend(_lint_secrets(rel, parsed.lines))
    return findings


def _lint_callouts(
    rel: str,
    callouts: tuple[Any, ...],
    *,
    max_age_days: int,
    ref_date: dt.date,
) -> list[LintFinding]:
    findings: list[LintFinding] = []
    for callout in callouts:
        if not callout.is_valid_header:
            findings.append(
                LintFinding(
                    path=rel,
                    line=callout.start_line,
                    severity="error",
                    code="malformed-callout-header",
                    message=(
                        f"Callout #{callout.block_id} header {callout.header_raw!r} must match 'YYYY-MM-DD · <source>'"
                    ),
                )
            )
            continue
        age = callout.age_days(today=ref_date)
        if age is not None and age > max_age_days:
            findings.append(
                LintFinding(
                    path=rel,
                    line=callout.start_line,
                    severity="warning",
                    code="stale-unverified-callout",
                    message=(
                        f"Callout #{callout.block_id} has been unverified for {age} days (threshold: {max_age_days}d)"
                    ),
                )
            )
    return findings


def _lint_links(rel: str, lines: tuple[str, ...], targets: set[str]) -> list[LintFinding]:
    findings: list[LintFinding] = []
    for line_no, raw_target in _extract_wikilinks(lines):
        if Path(raw_target).suffix.lower() in _NON_MD_EXTS:
            continue
        norm = raw_target[:-3].lower() if raw_target.lower().endswith(".md") else raw_target.lower()
        if norm not in targets and Path(norm).name not in targets:
            findings.append(
                LintFinding(
                    path=rel,
                    line=line_no,
                    severity="warning",
                    code="broken-wikilink",
                    message=f"Broken wikilink [[{raw_target}]]",
                )
            )
    return findings


def _lint_secrets(rel: str, lines: tuple[str, ...]) -> list[LintFinding]:
    findings: list[LintFinding] = []
    for line_no, line in enumerate(lines, start=1):
        for secret_code, pattern in _SECRET_PATTERNS:
            if pattern.search(line):
                findings.append(
                    LintFinding(
                        path=rel,
                        line=line_no,
                        severity="error",
                        code=f"secret-{secret_code}",
                        message=f"Potential secret detected ({secret_code})",
                    )
                )
    return findings


def lint_vault(
    root: Path,
    *,
    max_age_days: int = 30,
    check_links: bool = True,
    check_secrets: bool = True,
    today: dt.date | None = None,
) -> tuple[int, list[LintFinding]]:
    """Run deterministic provenance and hygiene checks across `root`.

    Returns (files_checked, findings).
    """
    files = list(iter_markdown_files(root))
    check_vault_links = check_links and root.is_dir()
    targets = _collect_note_targets(root, files) if check_vault_links else set()
    ref_date = today or dt.date.today()

    findings: list[LintFinding] = []
    for path in files:
        rel = path.relative_to(root).as_posix() if root.is_dir() else path.name
        findings.extend(
            _lint_file(
                path,
                rel,
                targets=targets,
                max_age_days=max_age_days,
                check_links=check_vault_links,
                check_secrets=check_secrets,
                ref_date=ref_date,
            )
        )
    return len(files), findings
