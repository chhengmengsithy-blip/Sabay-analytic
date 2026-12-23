# Trading Knowledge Base

`app/engines/llm/knowledge.py` is the panel's curated domain library. It is the
counterpart to `skills.py`:

| Layer | Answers |
|---|---|
| `skills.py` | *How must a role check its answer?* (rubrics + mechanical audits) |
| `knowledge.py` | *What does a strong trader know about this market context?* |

## What is stored

26 atomic entries across 13 categories (structure, price action, order flow,
smart money, regime, volatility, quant, risk, trade management, intermarket,
positioning, psychology, research). Each entry carries:

- `core` — the durable mechanic;
- `apply` — how it is used in practice;
- `failure` — where the concept stops working;
- `questions` — what the model must be able to answer to use it;
- `tags` — regimes, timeframes and asset classes the retriever matches.

Entries are **reference knowledge**, never current market evidence, prices or
probabilities.

## Retrieval

`retrieve(symbol, timeframe, regime, asset_class, limit)` scores every entry
deterministically by context tags and returns the best matches.
`prompt_block(...)` formats a bounded block (default 2.2k chars) that is injected
into:

- the six-agent Final Decision prompt (`services/six_agents.py`);
- the desk read prompt (`services/desk_llm.py`).

The model may cite an entry id in `knowledge_refs`. `skills.check_decision`
rejects fabricated ids with `ungrounded_knowledge`.

## API

- `GET /api/v1/engines/llm/knowledge`
- `GET /api/v1/engines/llm/knowledge/retrieve?symbol=XAUUSD&timeframe=15m&regime=RANGE`
- `GET /api/v1/engines/llm/knowledge/{entry_id}`
