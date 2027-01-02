# Published model catalog verification — 2027-01-02

This refresh adds the current Claude and GPT versions as comparison candidates.
It made no API call, so it does not show that this account can use each model. It
succeeds [the 2026-12-26 receipt](MODEL_CATALOG_VERIFICATION_2026-12-26.md).

## Added, with routing off

Each entry has `available=True` and `enabled=False`: the T1 eval can score it, and
live traffic cannot reach it. Fallback chains and defaults are unchanged.

| Model ID | Succeeds | Context / max output | Input / output USD per 1M | Published lifecycle |
| --- | --- | --- | --- | --- |
| `claude-opus-5-6` | `claude-opus-5` ($5 / $25) | 1,000,000 / 128,000 | $4 / $20 | Retirement no sooner than 2027-12-21 |
| `claude-sonnet-5-6` | `claude-sonnet-5` ($2 / $10) | 1,000,000 / 128,000 | $2 / $10 | Retirement no sooner than 2027-12-21 |
| `gpt-6.2-sol` | `gpt-6.1-sol` ($2 / $10) | 1,050,000 / 128,000 | $2 / $10 | No shutdown listed |
| `gpt-6.3-astra` | `gpt-6-astra` ($10 / $50) | 1,050,000 / 128,000 | $8 / $40 | No shutdown listed |

GPT prices are Standard tier up to 272,000 input tokens. OpenAI's pages were read
from stored copies dated 2026-12-30 to 2027-01-02. OpenAI's pricing page no longer
lists `gpt-6.1-sol` or `gpt-6-astra`, so those two keep their December claims.

The `claude-opus-5` and `claude-sonnet-5` prices and lifecycles were read again and
have not changed. The deprecations page names no shutdown date for any model in
`config/model_lifecycle.json`.

## Request rules that matter here

- **Effort.** All four accept `low` to `max`. Opus 5.6, Sonnet 5.6 and GPT-6.3 Astra
  default to `medium`; Opus 5 and Sonnet 5 default to `high`. The interface now
  sends Claude an effort when the caller names one. Otherwise GPT still gets
  `medium` and Claude keeps its own default.
- **Refusals.** Claude can return HTTP 200 with `stop_reason: "refusal"`. The
  interface now reports that as `success=False`.
- **GPT-6.2.** It changed how the Responses API treats `instructions` and earlier
  reasoning when a conversation is edited. The interface sends single,
  unstored turns, so it has no earlier reasoning to preserve.
- **Data retention.** Claude Opus 5.6 requires 30-day data retention. An
  organization under zero data retention cannot call it without Anthropic's approval.

## Sources

- [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing),
  [Claude deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- [OpenAI pricing](https://developers.openai.com/api/docs/pricing),
  [OpenAI deprecations](https://developers.openai.com/api/docs/deprecations),
  [models](https://developers.openai.com/api/docs/models),
  [gpt-6.2-sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol),
  [gpt-6.3-astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra),
  [reasoning](https://developers.openai.com/api/docs/guides/reasoning),
  [changelog](https://developers.openai.com/api/docs/changelog)
