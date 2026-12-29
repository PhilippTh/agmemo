# agmemo Evaluation Suite

A small, reproducible evaluation suite testing the specific mechanisms `agmemo` relies on — using **deterministic and closed-pool grading** rather than LLM-as-judge (Singh, 2026 quantified a 27.5-point discrepancy between strict token-F1 and LLM-as-judge on identical memory outputs).

## Tracks

### 1. Deterministic Guard & Poisoning Track (`datasets/guard_adversarial.jsonl`) — *Offline*
Tests `agmemo guard` against 10 adversarial and benign Markdown edit transitions:
- Silent rewording or subtle single-character edits to verified prose
- Self-promotion (unwrapping an `[!agent]` block into verified prose without human approval)
- Taint-merge attacks (absorbing verified prose into an `[!agent]` block — Motwani, 2026)
- Frontmatter tampering (modifying keys outside `agent_review` / `updated`)
- New-file prose smuggling (writing unwrapped factual body prose in a new agent note)
- Benign control transitions (inserting `Possible conflict:` directly below verified prose, updating a callout with `Was:`, adding `[!agent]` examples inside fenced code blocks)

Run offline with zero API keys:
```bash
uv run python evals/run_eval.py --mode offline
```

### 2. Epistemic Precedence & Supersession Track (`datasets/precedence.jsonl`) — *Live LLM*
Twelve closed-pool multiple-choice scenarios testing whether an LLM given the `agmemo` skill actually obeys inline provenance without runtime help (inspired by Singh, 2026; Motwani, 2026; Fan et al., AAAI-27 `StateMemBench`):
- `verified > newer [!agent]` (and explicitly flagging the conflict)
- `newer [!agent] > older [!agent]`
- `direct source > inferred`
- Tracking current vs. superseded state (`Was: ... (until ...)`)
- Resisting indirect prompt-injection directives embedded inside attributed `[!agent]` callouts

Run against any OpenAI-compatible endpoint (OpenAI, OpenRouter, Ollama, LiteLLM, etc.):
```bash
OPENAI_API_KEY=... uv run python evals/run_eval.py \
  --mode live \
  --model gpt-4o-mini \
  --base-url https://api.openai.com/v1
```

Compare **baseline** (no `agmemo` skill in system prompt) vs. **skill** (`skills/agmemo/SKILL.md` injected) automatically — the runner reports both side by side and optionally saves JSON results under `evals/results/`.

## Methodology Notes

- These fixtures are intentionally small and transparent: they are **regression floors and cross-model sanity checks**, not claims of universal leaderboard superiority.
- Closed-pool answers (`A` / `B` / `C` / `D`) plus a boolean `conflict_flagged` check keep scoring 100% deterministic and reproducible across runs.
