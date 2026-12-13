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
  `simulation/runs/gumas/`, never run here), and L3 is drift and ethics. The
  process they live in (request traffic, memory capacity) is filed separately
  under `platform`, not under any layer. Request traffic stays unavailable
  until a real API runs beside them.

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
