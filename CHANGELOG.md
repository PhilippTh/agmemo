# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-29

### Added

- **Inline Provenance Specification (`docs/spec.md`):** Tool-agnostic Markdown convention separating immutable human-verified prose from attributed `> [!agent] YYYY-MM-DD · <source>` callouts, with conflict/supersession markers (`Possible conflict:`, `Possibly superseded:`, `Was: ... (until <date>)`), read precedence rules, anti-injection discipline, and `.agmemo/rejected.md` tombstones.
- **Design Rationale (`docs/design-rationale.md`):** Academic literature grounding every design decision in 2026 empirical agent-memory research (Zhou et al., Huang et al., Motwani, Karunanidhi, Singh, Fan et al., Treude & Baltes, and Agent Memory Atlas).
- **Harness-Agnostic Agent Skill (`skills/agmemo/SKILL.md`):** Standard `SKILL.md` compatible with Claude Code, OpenCode, Codex, Cursor, Pi, Copilot, and Gemini CLI; teaches the provenance protocol and prefers the `agmemo` CLI when installed, falling back to plain Markdown edits otherwise.
- **Zero-LLM Deterministic CLI (`agmemo`):** Headless Python CLI designed primarily for agent use (`--json` output, proper non-zero exit codes) plus optional human/hook utilities:
  - Agent commands: `index`, `search` (bounded-occupancy `VERIFIED` vs. `UNVERIFIED [!agent]` separation), `read`, `add` (with tombstone overlap warnings), `update` (with `--keep-was` supersession trail), and `guard` (git-diff / file-pair immutability enforcement).
  - Human & maintenance commands: `queue`, `approve`, `reject` (`--tombstone`), and `lint` (`agent_review` drift, malformed headers, stale callouts, broken `[[wikilinks]]`, secret patterns).
- **Obsidian Presets (`presets/obsidian/`):** `agmemo.css` callout styling and `review-queue.base` dashboard.
- **Evaluation Suite (`evals/`):** Offline deterministic adversarial guard track (10 fixtures) and closed-pool live LLM precedence/supersession track (12 fixtures) avoiding LLM-as-judge variance.
