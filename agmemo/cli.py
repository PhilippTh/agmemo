"""Command-line interface for agmemo."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal
from typing import cast

import click
from rich.console import Console
from rich.table import Table

from agmemo import __version__
from agmemo.guard import check_note_transition
from agmemo.guard import guard_git_repo
from agmemo.lint import lint_vault
from agmemo.ops import AgmemoError
from agmemo.ops import add_callout
from agmemo.ops import approve_callout
from agmemo.ops import reject_callout
from agmemo.ops import update_callout
from agmemo.parser import CalloutKind
from agmemo.parser import parse_note
from agmemo.search import build_index
from agmemo.search import collect_queue
from agmemo.search import search_vault

console = Console()
err_console = Console(stderr=True)


def _dump_json(payload: object) -> None:
    click.echo(json.dumps(payload, indent=2, ensure_ascii=False))


@click.group()
@click.version_option(version=__version__, prog_name="agmemo")
def main() -> None:
    """Inline provenance tooling for Markdown-based AI agent memory."""


@main.command("read")
@click.argument("note", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--json", "as_json", is_flag=True, help="Emit structured JSON for agent consumption.")
def cmd_read(note: Path, as_json: bool) -> None:
    """Inspect a Markdown note split into verified blocks and [!agent] callouts."""
    parsed = parse_note(note.read_text(encoding="utf-8"))
    payload = {
        "path": str(note),
        "frontmatter": {
            k: str(v) if not isinstance(v, (bool, int, float, list, dict)) else v for k, v in parsed.frontmatter.items()
        },
        "verified_blocks": [
            {"start_line": b.start_line, "end_line": b.end_line, "text": b.text} for b in parsed.verified_blocks
        ],
        "agent_callouts": [c.to_dict() for c in parsed.callouts],
    }
    if as_json:
        _dump_json(payload)
        return

    console.print(
        f"[bold]{note}[/bold]  (verified blocks: {len(parsed.verified_blocks)}, agent callouts: {len(parsed.callouts)})"
    )
    if parsed.verified_blocks:
        console.print("\n[bold green]VERIFIED[/bold green]")
        for block in parsed.verified_blocks:
            console.print(f"[dim]L{block.start_line}-L{block.end_line}[/dim]")
            console.print(block.text)
    if parsed.callouts:
        console.print("\n[bold yellow]UNVERIFIED [!agent] CALLOUTS[/bold yellow]")
        for callout in parsed.callouts:
            tag = f"#{callout.block_id} [{callout.kind}] {callout.date or 'NO-DATE'} · {callout.source or 'NO-SOURCE'}"
            console.print(f"[yellow]{tag}[/yellow] [dim](L{callout.start_line}-L{callout.end_line})[/dim]")
            console.print(callout.body)


@main.command("add")
@click.argument("note", type=click.Path(dir_okay=False, path_type=Path))
@click.option(
    "--source", required=True, help="Source attribution (e.g. 'email from X, \"Subj\", 2026-12-01' or 'inferred')."
)
@click.option("--body", default=None, help="Claim text. Reads from stdin if omitted.")
@click.option("--section", default=None, help="Heading title to insert under (e.g. '## Decisions').")
@click.option(
    "--kind",
    type=click.Choice(["claim", "conflict", "superseded", "inferred"]),
    default="claim",
    show_default=True,
    help="Callout kind; conflict/superseded auto-prefixes the claim.",
)
@click.option("--date", "iso_date", default=None, help="Override ISO date (YYYY-MM-DD).")
@click.option(
    "--vault",
    "vault_root",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Vault root for tombstone checks.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def cmd_add(
    note: Path,
    source: str,
    body: str | None,
    section: str | None,
    kind: str,
    iso_date: str | None,
    vault_root: Path | None,
    as_json: bool,
) -> None:
    """Append a provenance-tagged [!agent] callout without touching verified prose."""
    claim_body = body if body is not None else sys.stdin.read()
    root = vault_root or note.parent
    try:
        result = add_callout(
            note,
            claim_body,
            source,
            date=iso_date,
            section=section,
            kind=cast(CalloutKind, kind),
            vault_root=root,
        )
    except AgmemoError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise SystemExit(1) from exc

    if as_json:
        _dump_json(
            {
                "path": str(result.path),
                "block_id": result.block_id,
                "tombstone_warnings": list(result.tombstone_warnings),
            }
        )
        return

    console.print(f"[green]Added callout #{result.block_id}[/green] to {result.path}")
    for warning in result.tombstone_warnings:
        err_console.print(f"[yellow]Warning (matches rejected tombstone):[/yellow] {warning}")


@main.command("update")
@click.argument("note", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--block", "block_id", type=int, required=True, help="1-based [!agent] callout ID to update.")
@click.option("--body", default=None, help="Replacement claim text. Reads from stdin if omitted.")
@click.option("--source", default=None, help="Updated source attribution (defaults to existing).")
@click.option("--date", "iso_date", default=None, help="Override ISO date (YYYY-MM-DD).")
@click.option(
    "--kind",
    type=click.Choice(["claim", "conflict", "superseded", "inferred"]),
    default="claim",
    show_default=True,
)
@click.option("--keep-was", is_flag=True, help="Append 'Was: <previous> (until <date>)' supersession trail.")
def cmd_update(
    note: Path,
    block_id: int,
    body: str | None,
    source: str | None,
    iso_date: str | None,
    kind: str,
    keep_was: bool,
) -> None:
    """Update an existing [!agent] callout in place (refuses verified prose)."""
    new_body = body if body is not None else sys.stdin.read()
    try:
        result = update_callout(
            note,
            block_id,
            new_body,
            source=source,
            date=iso_date,
            kind=cast(CalloutKind, kind),
            keep_was=keep_was,
        )
    except AgmemoError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise SystemExit(1) from exc

    console.print(f"[green]Updated callout #{result.block_id}[/green] in {result.path}")


@main.command("approve")
@click.argument("note", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--block", "block_id", type=int, required=True, help="1-based [!agent] callout ID to verify.")
def cmd_approve(note: Path, block_id: int) -> None:
    """Promote an [!agent] callout into plain human-verified prose."""
    try:
        result = approve_callout(note, block_id)
    except AgmemoError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise SystemExit(1) from exc

    console.print(
        f"[green]Approved callout #{result.block_id}[/green] in {result.path} "
        f"(remaining callouts: {result.remaining_callouts})"
    )


@main.command("reject")
@click.argument("note", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--block", "block_id", type=int, required=True, help="1-based [!agent] callout ID to delete.")
@click.option("--tombstone", is_flag=True, help="Record a rejected-claim tombstone in .agmemo/rejected.md.")
@click.option("--reason", default=None, help="Optional reason recorded alongside the tombstone.")
@click.option(
    "--vault",
    "vault_root",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Vault root for .agmemo/rejected.md.",
)
def cmd_reject(
    note: Path,
    block_id: int,
    tombstone: bool,
    reason: str | None,
    vault_root: Path | None,
) -> None:
    """Delete an [!agent] callout and optionally write a rejected-claim tombstone."""
    try:
        result = reject_callout(
            note,
            block_id,
            reason=reason,
            tombstone=tombstone,
            vault_root=vault_root,
        )
    except AgmemoError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise SystemExit(1) from exc

    extra = " + tombstone logged" if result.tombstone_written else ""
    console.print(
        f"[green]Rejected callout #{result.block_id}[/green] in {result.path}{extra} "
        f"(remaining callouts: {result.remaining_callouts})"
    )


@main.command("queue")
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=Path())
@click.option("--conflicts-first/--oldest-first", default=True, show_default=True)
@click.option("--older-than", type=int, default=None, help="Only show callouts older than N days.")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def cmd_queue(path: Path, conflicts_first: bool, older_than: int | None, as_json: bool) -> None:
    """List all unverified [!agent] callouts waiting for review."""
    items = collect_queue(path, conflicts_first=conflicts_first, older_than_days=older_than)
    if as_json:
        _dump_json([item.to_dict() for item in items])
        return

    if not items:
        console.print("[green]No pending [!agent] callouts.[/green]")
        return

    table = Table(title=f"Review Queue ({len(items)} pending)")
    table.add_column("Note", style="cyan")
    table.add_column("#", justify="right")
    table.add_column("Kind")
    table.add_column("Date")
    table.add_column("Source")
    table.add_column("Claim")
    for item in items:
        preview = " ".join(item.body.split())
        if len(preview) > 70:
            preview = preview[:69] + "…"
        kind_style = "red" if item.kind in {"conflict", "superseded"} else "yellow"
        table.add_row(
            item.path,
            str(item.block_id),
            f"[{kind_style}]{item.kind}[/{kind_style}]",
            item.date or "?",
            item.source or "?",
            preview,
        )
    console.print(table)


@main.command("search")
@click.argument("query")
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=Path())
@click.option("--verified-only", is_flag=True, help="Search only human-verified prose.")
@click.option("--budget", type=int, default=1200, show_default=True, help="Approximate token budget.")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def cmd_search(query: str, path: Path, verified_only: bool, budget: int, as_json: bool) -> None:
    """Search notes with explicit verified vs. unverified separation and bounded occupancy."""
    result = search_vault(path, query, verified_only=verified_only, token_budget=budget)
    if as_json:
        _dump_json(result.to_dict())
        return

    console.print(
        f"Query: [bold]{result.query}[/bold]  "
        f"(verified: {len(result.verified_hits)}, unverified: {len(result.agent_hits)}, ~{result.tokens_used} tokens)"
    )
    if result.verified_hits:
        console.print("\n[bold green]VERIFIED[/bold green]")
        for hit in result.verified_hits:
            console.print(f"- [cyan]{hit.path}[/cyan]:L{hit.start_line}  {hit.snippet}")
    if result.agent_hits:
        console.print("\n[bold yellow]UNVERIFIED [!agent][/bold yellow]")
        for hit in result.agent_hits:
            meta = f"{hit.date or '?'} · {hit.source or '?'}"
            console.print(f"- [cyan]{hit.path}[/cyan] #{hit.block_id} ({meta})  {hit.snippet}")


@main.command("index")
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=Path())
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def cmd_index(path: Path, as_json: bool) -> None:
    """Print a compact progressive-disclosure catalog of notes."""
    entries = build_index(path)
    if as_json:
        _dump_json([entry.to_dict() for entry in entries])
        return

    for entry in entries:
        badge = f" [yellow]({entry.pending_callouts} pending)[/yellow]" if entry.pending_callouts else ""
        date_part = f" [dim]{entry.updated}[/dim]" if entry.updated else ""
        console.print(f"- [cyan]{entry.path}[/cyan]{date_part}{badge} — {entry.summary}")


@main.command("lint")
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=Path())
@click.option(
    "--max-age", type=int, default=30, show_default=True, help="Warn on unverified callouts older than N days."
)
@click.option("--no-links", is_flag=True, help="Skip wikilink resolution check.")
@click.option("--no-secrets", is_flag=True, help="Skip secret-pattern scanning.")
@click.option("--strict", is_flag=True, help="Treat warnings as failures (non-zero exit).")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def cmd_lint(
    path: Path,
    max_age: int,
    no_links: bool,
    no_secrets: bool,
    strict: bool,
    as_json: bool,
) -> None:
    """Run deterministic provenance, link, staleness, and secret checks."""
    checked, findings = lint_vault(
        path,
        max_age_days=max_age,
        check_links=not no_links,
        check_secrets=not no_secrets,
    )
    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warning"]

    if as_json:
        _dump_json(
            {
                "files_checked": checked,
                "errors": len(errors),
                "warnings": len(warnings),
                "findings": [f.to_dict() for f in findings],
            }
        )
    else:
        for finding in findings:
            color: Literal["red", "yellow"] = "red" if finding.severity == "error" else "yellow"
            loc = f":{finding.line}" if finding.line is not None else ""
            console.print(
                f"[{color}]{finding.severity.upper()}[/{color}] {finding.path}{loc} [{finding.code}] {finding.message}"
            )
        if not findings:
            console.print(f"[green]OK[/green] ({checked} file(s) checked, 0 findings)")

    if errors or (strict and warnings):
        raise SystemExit(1)


@main.command("guard")
@click.argument("path", type=click.Path(exists=True, path_type=Path), default=Path())
@click.option("--staged", is_flag=True, help="Check staged git changes against HEAD.")
@click.option("--base", "base_ref", default=None, help="Check HEAD against a base git ref.")
@click.option(
    "--before",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Compare two files directly (before).",
)
@click.option(
    "--after",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Compare two files directly (after).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
def cmd_guard(
    path: Path,
    staged: bool,
    base_ref: str | None,
    before: Path | None,
    after: Path | None,
    as_json: bool,
) -> None:
    """Verify deterministically that zero human-verified prose was altered."""
    if (before is not None) != (after is not None):
        err_console.print("[red]Error:[/red] Pass both --before and --after together.")
        raise SystemExit(2)

    if before is not None and after is not None:
        violations = check_note_transition(
            str(after),
            before.read_text(encoding="utf-8"),
            after.read_text(encoding="utf-8"),
        )
        checked = 1
    else:
        try:
            checked, violations = guard_git_repo(path, staged=staged, base_ref=base_ref)
        except RuntimeError as exc:
            err_console.print(f"[red]Error:[/red] {exc}")
            raise SystemExit(2) from exc

    if as_json:
        _dump_json(
            {
                "files_checked": checked,
                "ok": not violations,
                "violations": [v.to_dict() for v in violations],
            }
        )
    elif violations:
        for violation in violations:
            err_console.print(f"[red]VIOLATION[/red] {violation.path} [{violation.code}]: {violation.message}")
            if violation.diff:
                err_console.print(violation.diff)
    else:
        console.print(f"[green]PASS[/green] ({checked} changed Markdown file(s) verified)")

    if violations:
        raise SystemExit(1)
