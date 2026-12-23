# Self-Learning Architecture

Controlled, evidence-first, and deliberately not autonomous.

## Lifecycle

```
Proposal (gate-approved) ──record_signal──> engine_signals
        │                                        │
        │ snapshot = publication-time evidence    │ outcome (TP1/TP2/SL/…)
        │                                        ▼
        └──────────── investigate ─────────> engine_reviews
                                                 │
                                          candidate_lessons
                                                 ▼
                                          engine_lessons (curated)
```

## What is stored

| Table | Content |
|---|---|
| `engine_signals` | side, entry, stop, TP1, TP2, confidence, publication time, **snapshot JSON**, outcome, exit, R multiple |
| `engine_reviews` | post-trade findings: risk, structure, ICT, regime + verdict |
| `engine_lessons` | category, statement, validated flag, sample size, tags, source signal |

## Snapshot discipline (no look-ahead)

`snapshot_from_evidence()` stores only what was known at publication: ATR,
structure trend, dealing-range state, active FVG count, regime, RSI, and the
engine keys that produced the evidence. Investigation reads only this snapshot —
never the later tape. A test asserts the stored snapshot is unchanged after the
outcome is recorded.

## Investigation

Deterministic checks, each with a verdict:

| Area | Check |
|---|---|
| risk | stop distance in ATR (tight < 0.5, wide > 3) |
| market_structure | entry aligned or counter-trend vs external structure |
| ict | premium/discount favourable for the direction |
| regime | recorded for the outcome breakdown |

Candidate lessons are **suggestions** attached to the review. Nothing is inserted
into `engine_lessons` automatically and nothing changes live rules.

## Metrics

`performance()` reports expectancy in R, profit factor, total R, max drawdown in
R, win rate, and an expectancy/win-rate breakdown by regime. Win rate alone is
never used as the success measure.

## Change guardrails

`evaluate_strategy_change()` refuses a change unless:

- `sample_size >= 30`;
- validation is out-of-sample;
- improvement is positive and beats the current expectancy.

Even when accepted, `applied` is always `false`. Promoting a strategy is a human
research decision.

## What this is not

- No weight updates, fine-tuning or reinforcement learning.
- No automatic rule mutation after a win or a loss.
- Retrieval of lessons is an input to future LLM analysis, not a model update.
- Datasets for future fine-tuning are not generated here.

## v2 extensions (2026-12)

- `memory.stats()` now also reports profit factor, average win/loss R, max
  drawdown in R and the longest losing streak.
- `derive()` writes additional sample-sized lessons for **playbook**, **regime**,
  **timeframe**, **session** (UTC windows) and **conviction** buckets, each only
  when at least 3 closed reads exist (`validated` still requires 8).
- `prompt_block()` surfaces one line per dimension in addition to the pair,
  symbol and mistake memory, always with `[n=...]`.
- The curated trading knowledge base (`knowledge.py`) is injected alongside
  the desk memory into both the six-agent and desk-read prompts, and knowledge
  citations are mechanically audited for fabrication.

## Excursion mining (MAE/MFE)

`grading.grade_signal` records the maximum favourable / adverse excursion in R
(`mfe_r`, `mae_r`) and `Signal` now persists both columns. `memory.derive()` mines
them only when the sample behind a pattern is at least 3 closed reads:

| Key | Pattern |
|---|---|
| `excursion:gave_back` | reached at least +1.0R, closed at or below +0.5R |
| `excursion:stopped_from_profit` | stopped out after being at least +0.5R in favour |
| `excursion:deep_heat_winners` | winners that endured at least −0.75R of heat |
| `excursion:fast_fail` | stop-outs that never reached +0.25R in favour |

Rows without excursion values (older databases) are skipped rather than imputed,
and the mined lines reach the model through the same `prompt_block()` with
`[n=...]` sample sizes.
