# Presentation Readiness Plan — `AUo959/aurora-cloudbank-symbolic`

**Goal:** get the repo in shape to be read by other professionals and prospective employers.
**Date:** 2026-07-24
**Baseline:** commit `b371cc5`, main, public, MIT, 2,984 tracked files, 27 MB.

---

## The headline

**The substance is stronger than the presentation.** That is the whole finding, and it is good news, because
it means almost all the work here is subtraction and framing rather than building.

Verified on a clean clone (Python 3.12, `requirements.txt` only):

| Check | Result |
|---|---|
| `pip install -r requirements.txt` | ✅ clean, no conflicts |
| `import api.aurora_api` | ✅ **1.7 s**, 293 OpenAPI paths / 301 operations / 30 tags |
| Full test suite | **2,979 passed**, 45 failed, 34 errors, 60 skipped — 5 min 27 s |
| CI (`aurora-ci-minimal`) | ✅ green, consistently, across main and feature branches |
| Secret scanning | enabled; no credentials found in tree |
| GitHub Pages site | ✅ live, polished, CSP headers set |
| Open issues | only 6 — issue hygiene is genuinely good |

A reviewer who actually clones this repo will find a large FastAPI application that installs and boots in under
two seconds with ~3,000 passing tests. That is a better result than most portfolio repos achieve.

The problem is that **almost no reviewer will get that far**, because of what they see first.

---

## What a reviewer sees, in order

1. **Sidebar** → the homepage link `aurora-cloudbank-symbolic.vercel.app` **returns 404**. First click, dead link.
2. **README** → genuinely good. Clean, 297 lines, well-structured tables. This is an asset.
3. **Root listing** → **52 files and 49 directories.** The impression built by the README collapses here.
4. **CONTRIBUTING.md** → first line is `# Contributing to Aurora CloudBank Symbolic# Contributing to Aurora
   Reflective Autonomy System`. Two merged H1s from a stitched draft. **This is the single most damaging
   artifact in the repo** — it is a one-click-away, unmistakable sign of unreviewed generated output.
5. **Pull requests** → **24 open Dependabot PRs**. Reads as abandoned.
6. **CHANGELOG** → "24,145 lines deployed", "100% goal achievement… completed 2 days early". LOC-as-achievement
   is a self-own to anyone who has reviewed PRs for a living.

Items 1, 4, and 6 are the ones that cost you a reader. None takes longer than 30 minutes.

---

## Decisions taken

- **Framing:** engineering-first, domain disclosed. Lead with the transferable engineering; state plainly that
  Aurora/Orion Station is the simulation domain it is built against. No mismatch for a reviewer to discover.
- **Dependabot:** close the backlog and reconfigure to grouped weekly with a low PR cap.
- **Cleanup:** untrack the already-ignored artifacts and tidy root. No source-code moves.

---

## Phase 0 — Stop the bleeding

**~45 minutes. Zero risk. Do this before anything else.** Every item is visible without cloning.

| # | Action | Detail |
|---|---|---|
| 0.1 | **Rewrite `CONTRIBUTING.md`** | 3 merged-header lines (1, 5, 7) and a duplicated "Code Style" section (lines 19 and 125). It is a stitch of two different drafts. Rewrite clean at ~120 lines. |
| 0.2 | **Fix the homepage link** | Repo `homepage` field points at a 404ing Vercel deployment. Repoint to `https://auo959.github.io/aurora-cloudbank-symbolic/`, which is live and good. |
| 0.3 | **CHANGELOG credibility pass** | Strip "24,145 lines deployed", "100% goal achievement… 2 days early", "Zero HIGH Vulnerabilities" (lines 193, 210, 214–216, 281, 350). Replace with what changed and why. |
| 0.4 | **Turn off the template flag** | `is_template: true` puts a "Use this template" button on the repo. Almost certainly unintended. |
| 0.5 | **Add topics** | Currently none. Add ~8: `fastapi`, `python`, `llm`, `observability`, `ai-safety`, `quantum-computing`, `agent-memory`, `simulation`. Drives discovery and tells a reader what this is in two seconds. |
| 0.6 | **Add a real CI badge** | README has four static shields (`python 3.11+`, `MIT`, …) that assert nothing. A live `aurora-ci-minimal` badge is worth more than all four. |
| 0.7 | **Fix broken link** | `CONTRIBUTING.md` → `docs/CI_WORKFLOW_FIX.md` does not exist. (Only broken link across all key docs — the rest check out.) |

---

## Phase 1 — Repo hygiene

**~2–3 hours. Low risk. No source-code moves.**

**1.1 Untrack the 167 already-ignored files.** `.gitignore` *already* lists these patterns — the files were
committed before the rules were added, so they are still tracked. `git rm --cached` resolves it:

- `.aurora/seals/FILE_test_t71_tools_*.json` + `_backup.zip` pairs — test-run seal artifacts
- `.aurora/quicksaves/archive/quicksave_2025*.json` — session snapshots
- `.nexus/arbitration/entropy_*.json` — 67 timestamped run outputs
- 111 timestamped machine-output files in total

Review the ~15 that are *deliberately* tracked despite matching (`.env.example`, `.env.secure.template`) and
keep those.

**1.2 Delete backup directories.** `.github/workflows_backup/` (7 files dated 20250925) and
`.github/workflows/pr_evaluation.yml.backup`. Git *is* the backup — committing backups of version-controlled
files reads as not trusting the tool.

**1.3 Tidy root.** 52 root files is the core problem. Relocate without touching code:
- Registries → `config/`: `staff_registry.json`, `threadcore_registry.json`,
  `ORION_STATION_CANONICAL_STAFF_REGISTRY.json`, `AU_CORE_MASTER_TREE.yaml`, `symbolic_config.yaml`,
  `diagnostics.json`
- Agent instructions → `.github/`: `COPILOT_INSTRUCTIONS.md` (`AGENTS.md` and `CLAUDE.md` stay — they are
  conventional at root now)
- Demo HTML → `static/`: `aurora_dashboard.html`, `web-demo.html`
- Consolidate 7 `requirements-*.txt` files. Document what each is for, or fold into `pyproject.toml` extras.
- 4 root Dockerfiles → `deployment/`, leaving the primary one at root

Target: **under 20 root files.** Each move needs a grep for path references first.

**1.4 Prune `docs/`.** 505 files, 389 of them in `docs/archive/`. Archive is at least contained — but consider
whether a public repo needs to ship 389 archived operational reports at all.

---

## Phase 2 — Kill the maintenance noise

**~2 hours. Low risk, high signal payoff.**

**2.1 Close the 24 Dependabot PRs** and rewrite `.github/dependabot.yml`: weekly schedule, grouped updates,
`open-pull-requests-limit: 5`. It will re-open a small, clean, current set. A repo with 3 open dep PRs reads as
maintained; 24 reads as abandoned.

**2.2 Delete stale branches.** 12 non-Dependabot branches, several finished:
`copilot/fix-failing-workflows-actions`, `codex/ci-workflow-repair`, `claude/issue-798-token-budgets`,
`aurora/1161-*` (4 branches), `queue/escalation-surfaced-20260720-0735`.
*Check with Codex first — per your working note, it runs cloudbank issues concurrently and may hold claims.*

**2.3 Consolidate workflows.** 38 workflow files. In the last 100 runs, **79 were project-board bookkeeping**
("CI Status Project Automation", "Project Board CI Sync"). Your actual CI ran once. The Actions tab — which
reviewers open — shows bot chatter rather than engineering. Move the bookkeeping to a schedule instead of
per-event, or drop it.

---

## Phase 3 — The clean-clone experience

**~4–6 hours. Medium risk, needs a branch.** This is what converts a curious reviewer into an impressed one.

Today a fresh `git clone && pip install -r requirements.txt && pytest` yields **45 failures and 34 errors**.
The pass rate is 98.5%, but a reviewer does not compute pass rates — they see red and conclude it is broken.
Almost all of it is environmental, not logic:

| Cause | Count | Fix |
|---|---|---|
| `PermissionError: /var/lib/nemo_snapshots` | 26 errors | Hardcoded system path with no dev fallback. Real portability defect. Fall back to `tempfile.gettempdir()`. |
| `ModuleNotFoundError: 'mcp'` | 10 errors | Undeclared optional dep. Add `pytest.importorskip`. |
| `redis ConnectionError` (localhost:6379) | 6 | Skip cleanly when Redis is absent instead of failing. |
| `AURORA auth users are not configured` | 3 | Provide the dev fixture the error message already describes. |
| `parameter 'request' must be an instance of starlette.requests.Request` | 5 | SlowAPI rate-limit decorator applied to handlers without a `Request` param. **Real bug.** |
| `ImportError: PILOT_SEAL_SIGNATURE` from `connector/auth/token.py` | 3 files | Name does not exist in the module. **Real bug** — a genuine broken import on main. |
| Assorted 400/403 assertion mismatches | ~14 | Triage individually. |

**Target: a clean clone runs green,** with optional-dependency tests reporting as *skipped* — which is honest
and reads as deliberate engineering.

Also worth doing here: the suite takes **5.5 minutes**. Ensure `pytest -m unit` gives a fast path and say so in
the README.

---

## Phase 4 — Reframe the README

**~3–4 hours.** The README is already well-built; this is targeted revision, not a rewrite.

**4.1 Reframe the opening** per the decision taken. Current line 8 reads *"A quantum-symbolic computing platform
for enterprise AI"* and the domain is never mentioned — yet `modules/crew_agents/`,
`simulation/L1_CANON_CHARACTER_ROSTER.md` (164 KB), and in-character CHANGELOG credits are all right there. A
reviewer who clicks in finds a mismatch between what they were sold and what they see, and mismatch costs more
credibility than either framing would on its own.

Lead with the engineering. Then one honest paragraph naming Aurora/Orion Station as the simulation domain it is
built and stress-tested against. This turns your biggest liability into your most distinctive asset: *"I built a
continuity system and ran it against a domain hard enough to prove it."*

**4.2 Correct the numbers.** Reviewers check these, and every wrong one costs you:
- "~339 HTTP routes" → actual **301 operations across 293 paths**
- "253 test files" → actual **293**
- "30+ modules" → 38 ✅ accurate

**4.3 Be honest about CI.** `aurora-ci-minimal.yml` runs the full suite under `continue-on-error: true`, and the
critical-test step treats collection errors as passes. CI is green partly by construction. Any reviewer who
opens that YAML sees it. After Phase 3 you can make the suite blocking for real — a much stronger claim than a
green badge that does not mean anything.

**4.4 Mark in-progress work as in-progress.** Review v2 flagged this and it is still open: `quantum_state.py`
`apply_gate()` honestly says "gates not fully implemented in mock" while the docs call the module
production-hardened. Trust the code's honesty and align the docs to it. Labeling something alpha costs nothing;
being caught overselling costs everything.

---

## Phase 5 — Amplify

**~2–3 hours. Do this only after 0–4.**

- **Surface the Pages site.** `auo959.github.io/aurora-cloudbank-symbolic` is genuinely well-designed and
  currently invisible — the sidebar points at the 404 instead. Fixed in 0.2; link it from the README top too.
- **Add a social preview image.** Controls how the repo renders when linked in Slack, LinkedIn, or a job
  application. Currently the default auto-generated card.
- **Add one architecture diagram** to the README. `ARCHITECTURE_QUICKMAP.md` is good but text-only; a single
  L1/L2/L3 + runtime-flow image is the highest-value visual you can add.
- **Pin the repo** on your GitHub profile.
- **Consider a `docs/WALKTHROUGH.md`** — "here is one request end to end, through middleware, ethics gate,
  memory tier, and audit log." One concrete trace demonstrates more engineering judgment than 500 reference
  docs. This is the single best addition available to you, and it does not exist yet.

---

## Sequencing

| Phase | Effort | Risk | Payoff |
|---|---|---|---|
| **0 — Stop the bleeding** | 45 min | none | **Highest.** Removes every "unreviewed output" tell. |
| 1 — Hygiene | 2–3 h | low | High. Root goes from sprawl to designed. |
| 2 — Noise | 2 h | low | High. Repo reads maintained. |
| 3 — Clean clone | 4–6 h | medium | High, but only for reviewers who clone. |
| 4 — README reframe | 3–4 h | low | High. Fixes the expectation mismatch. |
| 5 — Amplify | 2–3 h | none | Medium. Compounds the rest. |

**Total: ~2 working days.** Phase 0 alone captures a disproportionate share of the benefit and can ship today.

Phases 0–2 can go straight to main as small commits. Phase 3 needs a branch and a full test pass. Phase 4 is a
single reviewable PR.

---

## Explicitly not recommended

- **Restructuring the 49 top-level directories.** Real problem, but it touches imports across 2,984 files and
  risks breaking a working system for cosmetic gain. Phases 0–2 capture most of the visual benefit at a
  fraction of the risk.
- **Rewriting history to purge artifacts.** `git rm --cached` gets the tree clean. Force-pushing a rewritten
  main breaks every clone and open PR for no reviewer-visible benefit — nobody evaluating you will run
  `git log` against deleted blobs.
- **Deleting the simulation domain content.** It is the most distinctive thing here. The fix is framing, not
  removal.

---

## The one-sentence version

The engineering is real and it works; the presentation is what a reviewer will judge, and roughly 45 minutes of
subtraction removes every signal that currently undercuts it.
