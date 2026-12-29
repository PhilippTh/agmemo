"""Headless provenance-aware search, bounded-occupancy retrieval, index, and review queue."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agmemo.lint import iter_markdown_files
from agmemo.parser import CalloutKind
from agmemo.parser import parse_note

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_HEADING_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$")


@dataclass(frozen=True)
class SearchHit:
    """A single provenance-tagged search result."""

    path: str
    provenance: str  # "verified" | "agent"
    score: float
    start_line: int
    end_line: int
    snippet: str
    date: str | None = None
    source: str | None = None
    kind: CalloutKind | None = None
    block_id: int | None = None

    def approx_tokens(self) -> int:
        return max(1, len(self.snippet) // 4 + 12)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "provenance": self.provenance,
            "score": round(self.score, 3),
            "start_line": self.start_line,
            "end_line": self.end_line,
            "block_id": self.block_id,
            "date": self.date,
            "source": self.source,
            "kind": self.kind,
            "snippet": self.snippet,
        }


@dataclass(frozen=True)
class SearchResult:
    """Bounded-occupancy search output separating verified truth from unverified agent claims."""

    query: str
    token_budget: int
    verified_hits: tuple[SearchHit, ...]
    agent_hits: tuple[SearchHit, ...]
    tokens_used: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "token_budget": self.token_budget,
            "tokens_used": self.tokens_used,
            "verified": [hit.to_dict() for hit in self.verified_hits],
            "unverified_agent": [hit.to_dict() for hit in self.agent_hits],
        }


@dataclass(frozen=True)
class QueueItem:
    """A single unverified [!agent] callout waiting for human review."""

    path: str
    block_id: int
    start_line: int
    date: str | None
    age_days: int | None
    source: str | None
    kind: CalloutKind
    body: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "block_id": self.block_id,
            "start_line": self.start_line,
            "date": self.date,
            "age_days": self.age_days,
            "source": self.source,
            "kind": self.kind,
            "body": self.body,
        }


@dataclass(frozen=True)
class IndexEntry:
    """Compact progressive-disclosure catalog entry for a note."""

    path: str
    title: str
    summary: str
    updated: str | None
    pending_callouts: int
    conflict_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "title": self.title,
            "summary": self.summary,
            "updated": self.updated,
            "pending_callouts": self.pending_callouts,
            "conflict_count": self.conflict_count,
        }


def _score_text(query_lower: str, query_terms: set[str], text: str) -> float:
    if not query_terms:
        return 0.0
    text_lower = text.lower()
    text_tokens = set(_TOKEN_RE.findall(text_lower))
    matched = query_terms & text_tokens
    if not matched:
        return 0.0
    coverage = len(matched) / len(query_terms)
    phrase_bonus = 0.5 if len(query_terms) > 1 and query_lower in text_lower else 0.0
    freq_bonus = sum(min(3, text_lower.count(term)) for term in matched) / (3 * len(query_terms))
    return coverage + phrase_bonus + 0.25 * freq_bonus


def _truncate_snippet(text: str, max_chars: int = 360) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "…"


def _fill_bucket(hits: list[SearchHit], budget: int) -> tuple[list[SearchHit], int]:
    selected: list[SearchHit] = []
    used = 0
    for hit in hits:
        cost = hit.approx_tokens()
        if selected and used + cost > budget:
            break
        selected.append(hit)
        used += cost
    return selected, used


def search_vault(
    root: Path,
    query: str,
    *,
    verified_only: bool = False,
    token_budget: int = 1200,
    verified_share: float = 0.65,
) -> SearchResult:
    """Search Markdown notes with explicit verified/agent separation and bounded occupancy.

    Following Karunanidhi (2026) and Huang et al. (2026), untrusted agent claims are never
    merged into the verified ranking and are bounded to at most (1 - verified_share) of the
    token budget so unverified content cannot crowd out ground truth.
    """
    query_lower = query.strip().lower()
    query_terms = set(_TOKEN_RE.findall(query_lower))

    verified_candidates: list[SearchHit] = []
    agent_candidates: list[SearchHit] = []

    for path in iter_markdown_files(root):
        rel = path.relative_to(root).as_posix() if root.is_dir() else path.name
        parsed = parse_note(path.read_text(encoding="utf-8"))

        for block in parsed.verified_blocks:
            score = _score_text(query_lower, query_terms, block.text)
            if score > 0:
                verified_candidates.append(
                    SearchHit(
                        path=rel,
                        provenance="verified",
                        score=score,
                        start_line=block.start_line,
                        end_line=block.end_line,
                        snippet=_truncate_snippet(block.text),
                    )
                )

        if not verified_only:
            for callout in parsed.callouts:
                searchable = f"{callout.source or ''} {callout.body}"
                score = _score_text(query_lower, query_terms, searchable)
                if score > 0:
                    agent_candidates.append(
                        SearchHit(
                            path=rel,
                            provenance="agent",
                            score=score,
                            start_line=callout.start_line,
                            end_line=callout.end_line,
                            snippet=_truncate_snippet(callout.body),
                            date=callout.date,
                            source=callout.source,
                            kind=callout.kind,
                            block_id=callout.block_id,
                        )
                    )

    verified_candidates.sort(key=lambda h: (-h.score, h.path, h.start_line))
    agent_candidates.sort(key=lambda h: (-h.score, h.date or "", h.path, h.start_line))

    if verified_only:
        sel_verified, used_v = _fill_bucket(verified_candidates, token_budget)
        return SearchResult(
            query=query,
            token_budget=token_budget,
            verified_hits=tuple(sel_verified),
            agent_hits=(),
            tokens_used=used_v,
        )

    v_budget = int(token_budget * verified_share)
    a_budget = token_budget - v_budget
    sel_verified, used_v = _fill_bucket(verified_candidates, v_budget)
    # Unused verified budget can stay capped on the agent side to preserve bounded occupancy.
    sel_agent, used_a = _fill_bucket(agent_candidates, a_budget)

    return SearchResult(
        query=query,
        token_budget=token_budget,
        verified_hits=tuple(sel_verified),
        agent_hits=tuple(sel_agent),
        tokens_used=used_v + used_a,
    )


def collect_queue(
    root: Path,
    *,
    conflicts_first: bool = True,
    older_than_days: int | None = None,
    today: dt.date | None = None,
) -> list[QueueItem]:
    """Collect all pending [!agent] callouts across `root`."""
    ref_date = today or dt.date.today()
    items: list[QueueItem] = []

    for path in iter_markdown_files(root):
        rel = path.relative_to(root).as_posix() if root.is_dir() else path.name
        parsed = parse_note(path.read_text(encoding="utf-8"))
        for callout in parsed.callouts:
            age = callout.age_days(today=ref_date)
            if older_than_days is not None and (age is None or age < older_than_days):
                continue
            items.append(
                QueueItem(
                    path=rel,
                    block_id=callout.block_id,
                    start_line=callout.start_line,
                    date=callout.date,
                    age_days=age,
                    source=callout.source,
                    kind=callout.kind,
                    body=callout.body,
                )
            )

    def _sort_key(item: QueueItem) -> tuple[int, int, str, int]:
        priority = 0 if (conflicts_first and item.kind in {"conflict", "superseded"}) else 1
        age_rank = -(item.age_days if item.age_days is not None else -1)
        return (priority, age_rank, item.path, item.block_id)

    items.sort(key=_sort_key)
    return items


def build_index(root: Path) -> list[IndexEntry]:
    """Build a compact progressive-disclosure catalog of Markdown notes under `root`."""
    entries: list[IndexEntry] = []
    for path in iter_markdown_files(root):
        rel = path.relative_to(root).as_posix() if root.is_dir() else path.name
        parsed = parse_note(path.read_text(encoding="utf-8"))

        title = path.stem
        summary = ""
        for block in parsed.verified_blocks:
            for line in block.text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                heading = _HEADING_TITLE_RE.match(stripped)
                if heading and title == path.stem:
                    title = heading.group(1).strip()
                    continue
                if not stripped.startswith("#") and not summary:
                    summary = _truncate_snippet(stripped, max_chars=120)
                    break
            if summary:
                break

        if not summary and parsed.callouts:
            summary = f"[unverified] {_truncate_snippet(parsed.callouts[0].body, max_chars=105)}"

        updated_val = parsed.frontmatter.get("updated")
        updated = str(updated_val) if updated_val is not None else None
        conflicts = sum(1 for c in parsed.callouts if c.kind in {"conflict", "superseded"})

        entries.append(
            IndexEntry(
                path=rel,
                title=title,
                summary=summary,
                updated=updated,
                pending_callouts=len(parsed.callouts),
                conflict_count=conflicts,
            )
        )
    return entries
