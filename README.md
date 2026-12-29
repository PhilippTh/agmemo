# agmemo

[![PyPI](https://img.shields.io/pypi/v/agmemo)](https://pypi.org/project/agmemo/)
[![CI](https://github.com/PhilippTh/agmemo/actions/workflows/ci.yml/badge.svg)](https://github.com/PhilippTh/agmemo/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![mypy](https://img.shields.io/badge/type--checked-mypy-blue)](https://mypy-lang.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Sponsor](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa)](https://github.com/sponsors/PhilippTh)

Inline epistemic provenance for Markdown-based AI agent memory. A harness-agnostic Agent Skill, a minimal Markdown provenance specification, a zero-LLM deterministic CLI, and a reproducible evaluation suite for co-authoring long-term memory with AI agents without losing ground truth.

## Why

Markdown vaults (Obsidian, plain git folders, LLM Wikis) are the most transparent, portable memory substrate for AI agents — no database lock-in, full git history, and directly editable by humans.

But recent empirical studies expose three concrete failure modes when agents write directly into shared Markdown memory:

1. **Silent corruption & memory poisoning:** Plainly worded false assertions or indirect prompt injections in external sources (emails, tickets, docs) harden into trusted memory (Karunanidhi, 2026; Motwani, 2026).
2. **Prompt-only labels aren't enough:** Showing provenance labels in prompts stops most attacks on frontier models, yet leaves 15–67% attack success on weaker models — and naive merging leaks untrusted provenance onto human-verified facts (Motwani, 2026).
3. **Filesystem drift & stale state:** Agent-maintained Markdown stores erode over time without deterministic tooling (Zhou et al., 2026), and agents struggle to track superseded facts unless state transitions are explicit (Fan et al., AAAI-27).

`agmemo` addresses all three with one simple, human-first primitive: **inline claim-level provenance inside the same Markdown note.**

See my **[Design Rationale & Literature Overview](docs/design-rationale.md)** for more information.

## The Core Idea

Every note mixes two strictly separated layers:

- **Plain Markdown** = human-verified ground truth (**immutable to agents**).
- **`> [!agent] YYYY-MM-DD · <source>` callouts** = unverified agent claims awaiting review.

![Example agmemo note rendered in Obsidian showing plain human-verified prose alongside dashed amber [!agent] callouts for a possible conflict and a superseded decision](docs/assets/example-note.png)
*Example note rendered in Obsidian with `presets/obsidian/agmemo.css`: plain human-verified prose alongside dashed amber `[!agent]` callouts flagging a possible conflict and recording a superseded decision (`Was: ...`).*

- **You (the human)** just read and edit your Markdown notes as usual (in Obsidian, VS Code, or any text editor). Unwrap a callout to approve it; delete it to reject it.
- **Your AI agent** reads `skills/agmemo/SKILL.md` and is the primary user of the `agmemo` CLI — using it to search, read, append, and update `[!agent]` blocks deterministically instead of making fragile raw edits to your Markdown files.
- **Hard guardrails, zero LLM calls:** `agmemo guard` diffs verified prose before/after and exits non-zero if a single character of human-verified text changed.

See my **[Inline Provenance Spec](docs/spec.md)** for more information.

## Design Rationale & Specification

Every mechanism in `agmemo` is deliberately minimal and tied to published empirical findings rather than ad-hoc prompting:

- **[`docs/design-rationale.md`](docs/design-rationale.md) — Literature Grounding & Tradeoffs:** Detailed walkthrough of the 2026 agent-memory research behind each decision — filesystem erosion & tool-harness leverage (Zhou et al., 2026), memory substrate regimes (Huang et al., NeurIPS 2026), prompt-only vs. runtime provenance enforcement & taint propagation (Motwani, 2026), plain-falsehood poisoning & bounded-occupancy retrieval (Karunanidhi, 2026), provenance-capped belief & LLM-judge variance (Singh, 2026), explicit supersession tracking (Fan et al., AAAI-27), context rot (Treude & Baltes, 2026), and rejected-claim tombstones (Agent Memory Atlas).
- **[`docs/spec.md`](docs/spec.md) — Inline Provenance Specification:** The complete, tool-agnostic Markdown convention — callout grammar, source attribution formats, frontmatter keys, conflict/supersession rules, read precedence, tombstone logging, and the formal immutability invariant checked by `agmemo guard`.

## Setup (Layered Adoption)

### 1. Install the Harness-Agnostic Skill (required)
`skills/agmemo/SKILL.md` follows the standard Agent Skills format and works across Claude Code, OpenCode, Codex, Cursor, Pi, Copilot, and Gemini CLI. It teaches your agent the inline provenance rules and instructs it to call `agmemo` whenever the CLI is installed (falling back to plain Markdown edits if not).

Install via [`agpack`](https://github.com/PhilippTh/agpack):
```yaml
dependencies:
  skills:
    - url: https://github.com/PhilippTh/agmemo
      path: skills/agmemo
```
Or copy `skills/agmemo/` into `.claude/skills/`, `.opencode/skills/`, or your harness's skills directory.

### 2. Install the CLI for Your Agent (recommended, optional)
The CLI is **designed primarily to be called by the agent** (via `SKILL.md`, with `--json` output and proper non-zero exit codes) so it never has to hand-edit raw Markdown files when reading or recording memory. It runs headlessly with zero network calls and zero LLM calls — no Obsidian desktop app required.

```bash
uv tool install agmemo   # or: pipx install agmemo
```

**Called by the agent during normal sessions:**

| Command | Why the agent uses it instead of raw file tools |
|---|---|
| `agmemo index [vault] --json` | Compact progressive-disclosure map of notes + pending counts (low token cost) |
| `agmemo search "<query>" [vault] --budget 1200 --json` | Headless search with **bounded occupancy** — separates `VERIFIED` from `UNVERIFIED [!agent]` hits |
| `agmemo read <note> --json` | Splits a note into verified blocks vs. numbered `[!agent]` callouts with parsed dates & sources |
| `agmemo add <note> --source "..." [--section "## ..."] [--kind conflict]` | Appends a valid `[!agent]` block, updates frontmatter, checks rejected tombstones, and **cannot touch verified prose** |
| `agmemo update <note> --block <id> --keep-was` | Edits only an existing `[!agent]` block with an optional `Was: ... (until <date>)` trail |
| `agmemo guard [vault] [--staged \| --base <ref>]` | Self-check (or git/agent hook) proving zero human-verified prose was altered |

**Optional commands for humans (or agent-assisted review sessions):**

| Command | Purpose |
|---|---|
| `agmemo queue [vault]` | List every unverified `[!agent]` callout across the vault (conflicts first, then oldest first) |
| `agmemo approve <note> --block <id>` | Unwrap an approved callout into verified prose and auto-clear `agent_review` when none remain |
| `agmemo reject <note> --block <id> [--tombstone]` | Delete a callout and optionally log a tombstone in `.agmemo/rejected.md` so agents don't re-propose it |
| `agmemo lint [vault]` | Check `agent_review` drift, malformed headers, stale callouts, broken `[[wikilinks]]`, and secret patterns |

### 3. Obsidian Convenience Presets (optional)
- [`presets/obsidian/agmemo.css`](presets/obsidian/agmemo.css) — subtle dashed-amber styling for `[!agent]` callouts.
- [`presets/obsidian/review-queue.base`](presets/obsidian/review-queue.base) — Obsidian Base filtering `agent_review == true` into a live review table.

## Evaluations

See [`evals/README.md`](evals/README.md) for the offline deterministic adversarial guard suite and the closed-pool cross-model precedence/supersession benchmark:

```bash
uv run python evals/run_eval.py --mode offline
```

## Development

```bash
uv sync --dev
uv run pytest
uv run ruff check .
uv run mypy agmemo
```

## Related

Also make sure to check out **[agpack](https://github.com/PhilippTh/agpack),** my AI tool agnostic agentic assets manager (a great way to istall and update `agmemo`).

## License

MIT — see [`LICENSE`](LICENSE).
