# Published model catalog verification — 2026-12-26

This refresh re-reads the providers' published pages. It made no API call, so it
does not show that this account can use each model. It succeeds
[the 2026-11-07 receipt](MODEL_CATALOG_VERIFICATION_2026-11-07.md).

## Catalog entries (`modules/ai_core/unified_ai_interface.py`)

All four agree with the published pages. Dates are when each page was retrieved.

| Model ID | Published lifecycle | Context / max output | Standard input USD / 1M | Retrieved |
| --- | --- | --- | --- | --- |
| `claude-opus-5` | Active (legacy); retirement no sooner than 2027-07-24 | 1,000,000 / 128,000 | $5 | 2026-12-26 |
| `claude-sonnet-5` | Active (legacy); retirement no sooner than 2027-06-30 | 1,000,000 / 128,000 | $2 | 2026-12-26 |
| `gpt-6.1-sol` | No shutdown listed | 1,050,000 / 128,000 | $2 | 2026-12-20 |
| `gpt-6-astra` | No shutdown listed | 1,050,000 / 128,000 | $10 | 2026-12-19 |

## Replacements outside the catalog

| Where | Was | Provider shutdown | Now |
| --- | --- | --- | --- |
| 43 mesh manifests, `src/mesh/live_agents.py`, `src/config/settings.py` | `gpt-4.1-mini` | 2027-01-14 | `gpt-6-luna` (provider's replacement) |
| `.env.example` | `gpt-4o-mini` | 2027-01-14 | `gpt-6-luna` (provider's replacement) |
| `sonnet4_integration_hub.py`, `symbolic_config.yaml` | `gpt-4o` | 2027-01-14 | `gpt-6.1-sol`, as in the other hubs |
| `src/agents/crew/*.py` (metadata only) | `claude-sonnet-4-5` | 2026-11-30 | `claude-sonnet-5-6` (provider's replacement) |
| `src/agents/crew/chen.py`, `markov.py` (metadata only) | `gpt-4-turbo` | 2026-10-23 | `gpt-6.1-sol`, already in the catalog |

`gpt-6-luna` reasons at `medium` effort by default, and reasoning tokens count
against the output limit. Mesh replies are capped at a few hundred tokens, so the
manifests set `reasoning_effort` to `none`, which the model supports.

## Keeping it current

`config/model_lifecycle.json` records every model ID that code or config can
request. `scripts/check_model_lifecycle.py` runs weekly and opens an issue 60 days
before a published shutdown, or once a check is more than 60 days old. The CI
staleness test still fails at 90 days.

## Sources

- [OpenAI deprecations](https://developers.openai.com/api/docs/deprecations)
- [gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna.md),
  [gpt-6.1-sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol.md),
  [gpt-6-astra](https://developers.openai.com/api/docs/models/gpt-6-astra.md)
- [Anthropic model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations)
- [Claude Opus 5](https://platform.claude.com/docs/en/models/opus-5/overview),
  [Claude Sonnet 5](https://platform.claude.com/docs/en/models/sonnet-5/overview)
