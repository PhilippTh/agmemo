"""Deterministic guard verifying that verified prose was never altered by an agent."""

from __future__ import annotations

import difflib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agmemo.parser import extract_verified_text
from agmemo.parser import has_unwrapped_prose
from agmemo.parser import parse_note

ALLOWED_AGENT_FM_KEYS: frozenset[str] = frozenset({"agent_review", "updated"})
ALLOWED_NEW_FILE_FM_KEYS: frozenset[str] = frozenset({"agent_review", "updated", "created", "tags", "aliases", "type"})


@dataclass(frozen=True)
class GuardViolation:
    """A single deterministic provenance invariant violation."""

    path: str
    code: str
    message: str
    diff: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "code": self.code,
            "message": self.message,
            "diff": self.diff,
        }


def check_note_transition(
    path_label: str,
    before: str | None,
    after: str | None,
    *,
    allowed_fm_keys: frozenset[str] = ALLOWED_AGENT_FM_KEYS,
) -> list[GuardViolation]:
    """Check whether transitioning a note from `before` to `after` preserves verified text.

    - `before is None`: newly created note; non-heading body text must live inside [!agent] blocks.
    - `after is None`: deleted note; flagged if it contained verified text.
    - Otherwise: verified text must be byte-for-byte identical (ignoring callout-induced blank lines)
      and frontmatter changes may only touch `allowed_fm_keys`.
    """
    violations: list[GuardViolation] = []

    if before is None and after is not None:
        unwrapped = has_unwrapped_prose(after)
        if unwrapped:
            preview = "; ".join(f"L{ln}: {txt[:60]}" for ln, txt in unwrapped[:3])
            violations.append(
                GuardViolation(
                    path=path_label,
                    code="new-file-unwrapped-prose",
                    message=f"New agent note contains verified prose outside [!agent] callouts ({preview})",
                )
            )
        return violations

    if before is not None and after is None:
        if extract_verified_text(before).strip():
            violations.append(
                GuardViolation(
                    path=path_label,
                    code="verified-file-deleted",
                    message="Note containing verified text was deleted",
                )
            )
        return violations

    if before is None or after is None:
        return violations

    verified_before = extract_verified_text(before)
    verified_after = extract_verified_text(after)
    if verified_before != verified_after:
        unified = "\n".join(
            difflib.unified_diff(
                verified_before.splitlines(),
                verified_after.splitlines(),
                fromfile=f"a/{path_label} (verified)",
                tofile=f"b/{path_label} (verified)",
                lineterm="",
            )
        )
        violations.append(
            GuardViolation(
                path=path_label,
                code="verified-text-modified",
                message="Human-verified text outside [!agent] callouts was modified",
                diff=unified,
            )
        )

    fm_before = parse_note(before).frontmatter
    fm_after = parse_note(after).frontmatter
    all_keys = set(fm_before) | set(fm_after)
    disallowed = sorted(
        key for key in all_keys if fm_before.get(key) != fm_after.get(key) and key not in allowed_fm_keys
    )
    if disallowed:
        violations.append(
            GuardViolation(
                path=path_label,
                code="frontmatter-modified",
                message=f"Disallowed frontmatter key(s) modified: {', '.join(disallowed)}",
            )
        )

    return violations


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _git_show(repo_root: Path, spec: str) -> str | None:
    proc = _run_git(repo_root, ["show", spec])
    if proc.returncode != 0:
        return None
    return proc.stdout


def _should_check_markdown(relpath: str) -> bool:
    if not relpath.endswith(".md"):
        return False
    parts = Path(relpath).parts
    return ".agmemo" not in parts


def guard_git_repo(
    repo_root: Path,
    *,
    staged: bool = False,
    base_ref: str | None = None,
) -> tuple[int, list[GuardViolation]]:
    """Run the deterministic immutability guard across changed Markdown files in a git repo.

    Returns (files_checked, violations).
    """
    check_proc = _run_git(repo_root, ["rev-parse", "--show-toplevel"])
    if check_proc.returncode != 0:
        msg = f"Not a git repository: {repo_root}"
        raise RuntimeError(msg)
    git_root = Path(check_proc.stdout.strip())

    violations: list[GuardViolation] = []
    checked = 0

    if base_ref is not None:
        diff_proc = _run_git(git_root, ["diff", "--name-status", base_ref, "HEAD"])
        for status, relpath in _parse_name_status(diff_proc.stdout):
            if not _should_check_markdown(relpath):
                continue
            checked += 1
            before = None if status == "A" else _git_show(git_root, f"{base_ref}:{relpath}")
            after = None if status == "D" else _git_show(git_root, f"HEAD:{relpath}")
            violations.extend(check_note_transition(relpath, before, after))
        return checked, violations

    if staged:
        diff_proc = _run_git(git_root, ["diff", "--cached", "--name-status"])
        for status, relpath in _parse_name_status(diff_proc.stdout):
            if not _should_check_markdown(relpath):
                continue
            checked += 1
            before = None if status == "A" else _git_show(git_root, f"HEAD:{relpath}")
            after = None if status == "D" else _git_show(git_root, f":{relpath}")
            violations.extend(check_note_transition(relpath, before, after))
        return checked, violations

    # Working tree (tracked changes + untracked new .md files).
    diff_proc = _run_git(git_root, ["diff", "--name-status", "HEAD"])
    seen: set[str] = set()
    for status, relpath in _parse_name_status(diff_proc.stdout):
        if not _should_check_markdown(relpath):
            continue
        seen.add(relpath)
        checked += 1
        before = None if status == "A" else _git_show(git_root, f"HEAD:{relpath}")
        file_path = git_root / relpath
        after = file_path.read_text(encoding="utf-8") if file_path.is_file() else None
        violations.extend(check_note_transition(relpath, before, after))

    untracked_proc = _run_git(git_root, ["ls-files", "--others", "--exclude-standard"])
    for raw in untracked_proc.stdout.splitlines():
        relpath = raw.strip()
        if not relpath or relpath in seen or not _should_check_markdown(relpath):
            continue
        checked += 1
        after = (git_root / relpath).read_text(encoding="utf-8")
        violations.extend(check_note_transition(relpath, None, after))

    return checked, violations


def _parse_name_status(output: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0][0]
        relpath = parts[-1]
        entries.append((status, relpath))
    return entries
