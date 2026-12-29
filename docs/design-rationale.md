# Design Rationale & Literature Grounding

`agmemo` is deliberately lightweight — plain Markdown files, a harness-agnostic `SKILL.md`, and a zero-LLM deterministic CLI. Every design choice is grounded in empirical findings from recent agent-memory research rather than ad-hoc intuition.

## 1. Why Filesystem Markdown — and Why Not Prompts Alone?

**Zhou et al. (2026)** (*Filesystem-Based Memory for LLM Agents: Organization, Evolution, and Sustainability*, [arXiv:2607.26637](https://arxiv.org/abs/2607.26637)) conducted the first systematic study of Markdown directory trees as agent memory. Two findings directly shape `agmemo`:

- **Search economy is real:** Organized Markdown stores roughly halve retrieval token cost as a store grows.
- **Self-organization erodes — and tooling matters as much as the model:** Across long growth streams, organization degrades for all but the strongest management model, and *changing the tool set reshapes the store as strongly as swapping the LLM*.

**Treude & Baltes (2026)** (*Context Rot in AI-Assisted Software Development*, [arXiv:2606.09090](https://arxiv.org/abs/2606.09090)) similarly found stale references in **23.0%** of 356 real repositories' AI context files (`CLAUDE.md`, `AGENTS.md`, `.cursorrules`), demonstrating that classical deterministic consistency checkers catch substantial context rot cheaply.

**Design consequence:** `agmemo` pairs its Markdown convention with deterministic CLI primitives (`add`, `update`, `lint`, `guard`) instead of relying on prompt discipline alone.

## 2. Why Scoped, Lazy Retrieval Instead of Dumping Everything?

**Huang et al. (NeurIPS 2026)** (*Harness the Memory: A Holistic Evaluation of Memory Substrates in Memory Agents*, [arXiv:2608.15008](https://arxiv.org/abs/2608.15008)) evaluated 11 memory substrates across 26 performance and auxiliary-LLM-cost metrics. Their core finding is that **no single substrate dominates**: broad retrieval helps factual QA, whereas excessive retrieval *harms* sequential decision-making by pulling attention away from action-critical context, and substrates that work well at moderate scales become brittle at long horizons.

**Design consequence:** `agmemo` explicitly targets the personal/project knowledge regime (tens to hundreds of human-curated notes), provides a compact `agmemo index` for progressive disclosure, and bounds search output to a configurable token budget (`agmemo search --budget`).

## 3. Why Inline Claim-Level Provenance + Deterministic Diff Guards?

Two 2026 security studies expose why standard Markdown memory and auto-memory break down under real-world (noisy or adversarial) inputs:

- **Motwani (2026)** (*Ask, Forget, Repair: What Provenance-Gated Agent Memory Costs Across Six Language Models*, [arXiv:2611.36401](https://arxiv.org/abs/2611.36401)) evaluated six LLMs from four vendors under three conditions: no defense, provenance labels *shown to the model*, and labels *enforced by the runtime*.
  - Showing labels alone cut wrong actions from 2–93% down to 0–1% on four models, **but left 15% and 67% attack success on the other two**.
  - Runtime enforcement reduced successful planted attacks to **0%** (absent user mis-approval).
  - Crucially, *labels without enforcement* cost label-respecting models up to **30 points of clean-run utility** because merging let user-verified answers inherit untrusted provenance ("taint propagation").
- **Karunanidhi (2026)** (*Utility Under Attack: Agent Memory Poisoning and the Limits of Content Screening and Provenance Ranking*, [arXiv:2608.21230](https://arxiv.org/abs/2608.21230)) showed that:
  - Poisoning just **1.2%** of a LongMemEval corpus with plainly worded false assertions (no prompt-injection syntax) dropped accuracy from **0.850 to 0.300**.
  - A 4-stage write-time content screen (83.2% recall on prompt injection) rejected **0 of 360** plain false assertions.
  - Additive scalar provenance penalties in retrieval ranking had **no usable setting**: any weight strong enough to resist poison also suppressed legitimate untrusted evidence (collapsing accuracy to 0.0417). The paper recommends **bounded occupancy constraints** instead of scalar ranking weights.

**Design consequences:**
1. **Inline `[!agent]` callouts** preserve legitimate unverified evidence visibly inside the note without either silently promoting it to truth or filtering it away.
2. **Immutable verified prose + no merging across trust boundaries** directly prevents taint propagation (Motwani 2026).
3. **`agmemo guard`** provides zero-LLM deterministic enforcement for the models that ignore prompt-only labels (Motwani 2026).
4. **`agmemo search`** enforces **bounded occupancy** by separating `VERIFIED` and `UNVERIFIED [!agent]` results into distinct token-capped buckets (Karunanidhi 2026).

## 4. Why Explicit Conflict & Supersession Markers?

- **Singh (2026)** (*When Does Belief-Based Agent Memory Help? Reliability-Conditional Updating and Provenance-Capped Poisoning Defense*, [arXiv:2606.22030](https://arxiv.org/abs/2606.22030)) demonstrated that trust mechanisms barely matter on clean conversational benchmarks like LoCoMo, but produce large gains when evidence conflicts or varies in source trustworthiness — and that trust must be **capped by source provenance**, never by textual confidence. Singh also quantified a **27.5-point discrepancy** between strict token-F1 and LLM-as-judge on identical outputs.
- **Fan et al. (AAAI-27)** (*Can Agent Memory Systems Track Evolving State?*, [arXiv:2608.19652](https://arxiv.org/abs/2608.19652)) showed on `StateMemBench` that existing memory systems and long-context baselines fail heavily on superseded facts, and that explicitly structuring **supersession** lifted current-state accuracy by **+32 to +67 points** (+15 to +32 from state structure alone in token-matched controls).

**Design consequences:**
- `Possible conflict:` and `Possibly superseded:` callout prefixes make contradictions explicit rather than letting newer text silently overwrite verified ground truth.
- `agmemo update --keep-was` preserves a compact `Was: <prior> (until <date>)` supersession arc inside agent-owned callouts.
- `evals/` uses **deterministic and closed-pool grading** rather than LLM-as-judge to avoid evaluation variance (Singh 2026).

## 5. Why Rejected-Claim Tombstones?

The **Agent Memory Atlas** (a commit-pinned audit of 1,000+ open-source memory systems) identifies **asymmetry of correction** as the central failure mode across agent memory: almost every system builds extraction and retrieval, while almost none remembers what a human explicitly *rejected*, allowing future sessions to silently re-extract the same wrong claim from old transcripts or emails.

**Design consequence:** `agmemo reject --tombstone` logs dismissed claims in `.agmemo/rejected.md`, and `agmemo add` warns on token overlap against prior rejections.

## 6. Relationship to Existing Community Standards

- **Karpathy's LLM Wiki (Apr 2026):** `agmemo` complements the LLM Wiki pattern for vaults where the human *also* authors and curates notes directly, shifting provenance from whole-directory ownership (`raw/` vs `wiki/`) to claim-level inline ownership inside shared notes.
- **Open Knowledge Format (OKF):** Compatible with OKF YAML frontmatter (`sources`, `generated`, `verified`, `status`, `stale_after`); `agmemo` adds sub-document provenance inside the Markdown body.

## References

- Fan, X., Liu, M., Yang, R., Ouyang, S., & Han, J. (2026). *Can Agent Memory Systems Track Evolving State?* AAAI-27. [arXiv:2608.19652](https://arxiv.org/abs/2608.19652).
- Huang, W.-C., et al. (2026). *Harness the Memory: A Holistic Evaluation of Memory Substrates in Memory Agents.* NeurIPS 2026 (Evaluations & Datasets Track). [arXiv:2608.15008](https://arxiv.org/abs/2608.15008).
- Karunanidhi, A. (2026). *Utility Under Attack: Agent Memory Poisoning and the Limits of Content Screening and Provenance Ranking.* [arXiv:2608.21230](https://arxiv.org/abs/2608.21230).
- Motwani, R. (2026). *Ask, Forget, Repair: What Provenance-Gated Agent Memory Costs Across Six Language Models.* [arXiv:2611.36401](https://arxiv.org/abs/2611.36401).
- Singh, P. (2026). *When Does Belief-Based Agent Memory Help? Reliability-Conditional Updating and Provenance-Capped Poisoning Defense.* [arXiv:2606.22030](https://arxiv.org/abs/2606.22030).
- Treude, C., & Baltes, S. (2026). *Context Rot in AI-Assisted Software Development: Repurposing Documentation Consistency for AI Configuration Artifacts.* [arXiv:2606.09090](https://arxiv.org/abs/2606.09090).
- Zhou, S., et al. (2026). *Filesystem-Based Memory for LLM Agents: Organization, Evolution, and Sustainability.* [arXiv:2607.26637](https://arxiv.org/abs/2607.26637).
