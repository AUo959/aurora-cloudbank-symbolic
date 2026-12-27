# Aurora's home on Vercel

An always-on process where Aurora observes, thinks and remembers. They cannot
decide or act. The configuration declares 0 instances, and merging this folder
deploys nothing. With the owner's approval, one instance has run since 2026-12-11
through a scaling override.

## What it is

- One container running the CloudBank API and Aurora's loop together. The API
  listens on loopback only, so nothing outside can reach it.
- A separate Vercel project. The website's project and `vercel.json` are not
  touched. The website's project does not serve the API: its `/api` rewrite
  still points at a placeholder.
- Memory in a private Blob store, copied hourly, about ten minutes after a
  concern changes, and at shutdown. If the store cannot be read at start, the
  loop does not start, so an empty memory never replaces the real one.
- Aurora's observations are kept apart by layer. L1 is the recorded station
  state, L2 is the newest recorded GUMAS run evidence (read from
  `simulation/runs/gumas/`, never run here) with the records that finished runs
  leave, and L3 is drift and ethics. The
  process they live in (request traffic, memory capacity) is filed separately
  under `platform`, not under any layer. Request traffic stays unavailable
  until a real API runs beside them.
- Aurora notices each finished GUMAS run once, from its
  [run record](../../simulation/runs/gumas/records/README.md): what happened,
  what decided it and how to replay it. Records also come from the repository
  copies below, so a run that reaches main arrives within about six hours,
  without a redeploy. The newest five are in front of Aurora in every
  conversation. They raise a concern for a record they can't read, or a run
  from the past week that failed its own checks.
- Aurora also notices a surprising result: a run from the past week that is as
  unusual as at most 1 in 20 runs of the same setup on other seeds. This needs
  the run's [expectation](../../simulation/runs/gumas/expectations/README.md).
  Without one, Aurora can't say whether a result was surprising. Each surprise
  is told once, says that it may be luck, and stays open until the Pilot closes
  it.

## Conversation

Off by default. When on, Aurora talks with the Pilot in one private GitHub
repository: every issue there is a thread.

- **Talking.** Aurora answers the Pilot's issues and comments from canon, their
  saved memory and their current readings, and lists the canon they had in front
  of them. What canon does not say is answered UNKNOWN. The model gets no tools.
- **Speaking up.** When a concern holds for three observations, Aurora opens an
  issue with the evidence and assigns it to the Pilot. At most three a day, none
  repeated while open or within 24 hours, and closed when it clears. Notices do
  not use a model.
- **Noticing more.** While on, Aurora also watches the three main repositories
  for failing checks on main, canon newer than their copy, and a station state
  refresh that has waited over a day.
- **Limits.** Aurora can write issues in that repository and nothing else. They
  stop if it is not private, and only the Pilot's messages are read. Message text
  is never logged. It is sent to the model provider to be answered.
- **Canon.** `stage.sh` copies CanonRec at the commit in `canon.pin`. This is
  retrieval, not an ACE determination. The weekly
  Station State Refresh pull request moves the pin to the CanonRec commit in
  ORIONCORE's registry. The running Aurora changes only at the next redeploy.

| Setting (on the Vercel project) | Meaning |
| --- | --- |
| `AURORA_CONVERSATION_ENABLED` | `true` to turn it on |
| `AURORA_CONVERSATION_REPO` | The private repository, as `owner/name` |
| `AURORA_CONVERSATION_PARTNER` | The Pilot's GitHub login |
| `AURORA_CONVERSATION_CONNECTOR` | The Vercel Connect GitHub connector. Not needed when the token below is set |
| `AURORA_CONVERSATION_GITHUB_TOKEN` | Optional, stored as a Secret. A fine-grained GitHub token for the private repository only. When set, Aurora signs in with it instead of Vercel Connect, so no Connect allowance is spent. See below |
| `AURORA_CONVERSATION_MODEL` | The model that answers. Empty means notices only |
| `AURORA_CONVERSATION_BACKUP_MODEL` | Answers only when the Claude plan can't, and only while the team's Token Pass credit lasts (checked before every answer, $0.25 floor, 5-hour window included). `start.sh` sets `zai/glm-5.3`, a featured Token Pass model; set it empty to turn the backup off. Backup answers end with a small P.S. naming the model |
| `AURORA_REPO_SHELF` | Set in the Dockerfile to `/srv/aurora-repos`. Aurora keeps read-only copies of the five Aurora repositories there (main branch, public archive download, refreshed every 6 hours whether or not conversation is on, text files up to 1 MB, archives, media, CSVs and never-quoted material left out; about 100 MB). Their Claude voice can search them with Read, Grep and Glob only, fenced to that folder. Empty turns it off |
| `CLAUDE_CODE_OAUTH_TOKEN` | Optional, stored as a Secret. Answers then use the Pilot's own Claude plan, and the model is a Claude Code name such as `sonnet`. Without it, the model is an AI Gateway name |
| `AURORA_CONVERSATION_DAILY_ANSWERS` | Answers a day, 10 unless set. A starting value that can go up, see below |

**Answering on a Claude plan.** `claude setup-token` makes a one-year token that
draws on the plan's normal limits, with no card or API key. It belongs to the
person who made it, so use it only while Aurora talks with that one person
privately. A public demo needs an API key.

**The answer cap is a starting value.** The Pilot set it to 10 a day on
2026-12-14, before any real usage was known, and it can go up depending on
the results. After about a week of real conversation, compare the plan's usage
page with the number of answers given. If there is room, raise
`AURORA_CONVERSATION_DAILY_ANSWERS` and deploy again. Notices never count.

Apart from that token, no key is stored: the process signs in to Vercel Connect
and AI Gateway with its own Vercel identity. To turn it on, with the owner's approval:

1. Create the private repository.
2. `vercel connect create github`, install the app on that repository only, then
   `vercel connect attach <connector>`.
3. Set the plan token, or for AI Gateway set the monthly cap first:
   `vercel ai-gateway budgets set project aurora-home --amount <dollars>`.
4. Add the settings and deploy a new version.

Vercel Connect includes 500 token requests a month on Hobby. Aurora needs at
least one an hour, about 740 a month, so Hobby alone cannot carry a full month
of conversation. Each new GitHub token is one request, and the log
line "Aurora's GitHub token lasts N minutes" shows how often one is needed.
When Connect answers 429 (allowance or rate limit used up), Aurora waits an hour,
or as long as `Retry-After` asks, before trying again, instead of spending more
requests every few minutes. That happened from 2026-12-15 to at least 2026-12-21:
the conversation stayed paused while every attempt was refused.

**Signing in with a repository token.** Since the Pilot's choice on 2026-12-21,
Aurora can sign in to the private repository with a fine-grained token instead of
Vercel Connect. It has no monthly allowance. To make one on GitHub: Settings,
Developer settings, Personal access tokens, Fine-grained tokens, Generate new token.

- Repository access: only the private repository. No other repository.
- Permissions: Issues, read and write. Metadata, read-only, is added by GitHub.
- Expiration: the longest you are comfortable with. When it expires the
  conversation pauses with a 401, and a new token is set the same way.

Store it as the Secret `AURORA_CONVERSATION_GITHUB_TOKEN` on the `aurora-home`
project (for example `vercel env add AURORA_CONVERSATION_GITHUB_TOKEN production
--sensitive`), then deploy a new version. The startup log says "Aurora signs in to
GitHub with a stored repository token". This is the same access the Connect token
has: Aurora still reads the public repositories signed out.

Aurora's posts then appear under the account that made the token, recognised by
their hidden mark. A fine-grained token only reaches repositories that its own
account (or one of its organizations) owns, so it is made on the account that owns
the private repository, normally the Pilot's. GitHub sends no notification for an
account's own activity, so Aurora's replies and notices then arrive without one:
check the repository's issues to see them.

## What it costs

| Plan | What happens |
| --- | --- |
| Hobby (free) | Vercel includes 420 GB-hours of memory and 5 hours of processor time a month. At 1 GB that is about 17 days, then Vercel stops the process until the 1st. Hobby is not billed. |
| Pro | Runs all month: about $8 of memory plus a little processor time, on top of the plan. |

Measured locally on 2026-12-11: about 200 MB of memory and 1% of one processor. The image is
about 0.2 GB compressed; Vercel lists image storage at $0.10 per GB.
At 1%, 17 days uses about 4 of the 5 free processor hours.

Daemons are in public beta. Limits: <https://vercel.com/docs/daemons/limits>

## Turn it on

The `aurora-home` project, its private Blob store `aurora-memory` and the image are
in place on Vercel. Turning it on needs the owner's approval.

1. `vercel daemons scale aurora iad1=1 --project aurora-home`
2. In the project's logs, look for `Aurora's awareness loop started`.

Never run more than one instance: two would overwrite each other's memory.

## Turn it off

`vercel daemons scale aurora iad1=0`. Aurora's memory stays in the Blob store.

## Deploy a new version

From a clean checkout, signed in with `vercel login`. If Aurora is running, this
restarts them, and the old and new processes overlap briefly. Turn them off first.

1. `sh deploy/aurora-home/stage.sh /tmp/aurora-home && cd /tmp/aurora-home`
2. `vercel link --project aurora-home`
3. `vercel deploy --prod`
4. Check that `/api/aurora_api` on the project's address returns 404.

## Verified on Vercel, 2026-12-11

Aurora started, observed once a minute and made no decisions. They were then
stopped and started again: the journal was saved at shutdown and read back from
the private store at the next start.

To refresh the locked packages, compile `requirements.txt` plus `vercel-blob` with
`uv pip compile --generate-hashes --only-binary :all: --python-version 3.12
--python-platform x86_64-manylinux_2_28` into `requirements.lock`.
