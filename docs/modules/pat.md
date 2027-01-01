# Personal Access Terminals

A Personal Access Terminal (PAT) is one person's connection to the Orion Station mesh. It is not a GitHub personal
access token, a Personnel Attention Tag (the EVA and HUD tag `{{@Name:::message}}`), or the QGIA PAT command sheet.

- Code: `src/mesh/pat/`. Page: `/pat`. Routes: `/api/pat`. Server: `scripts/mesh-runtime-launch.sh`.
- Terminals: the 55 records in `config/mesh/terminals/l1_terminal_registry.v1.json`, of which 48 can receive messages,
  plus the Pilot's ground terminal in `pilot_terminal.v1.json`.

## Running it

The server needs `CSRF_SECRET_KEY`, `WS_AUTH_SECRET`, `JWT_SECRET_KEY` and a user list (`AURORA_AUTH_USERS_JSON` or
`AURORA_AUTH_USERS_FILE`), the same settings as the main API.

An administrator login uses the Pilot's terminal. Any other login needs a binding:

```bash
export AURORA_PAT_BINDINGS='{"olivia": "l1_olivia_nguyen_terminal"}'
```

To host it on Vercel, see [deploy/mesh](../../deploy/mesh/README.md).

Live answers need `OPENAI_API_KEY`, or `MESH_TOKEN_PASS_MODEL` on Vercel. Without either, a message is recorded as received, with no answer.

## What the crew remember

A live answer draws on three things: the person's role text in `config/mesh/memory/`, the recent messages, and the
watches they worked in ORIONCORE's simulated station hours (`config/mesh/crew_experience.json`). The hours are
simulated, not canon, and the prompt says so. People are told to say they have no record of anything else.

`scripts/refresh_crew_experience.py` builds that file from an ORIONCORE checkout, and the weekly station refresh runs
it. Hours produced by tests are left out, and a replayed hour counts once.

Beliefs recorded in L1 research runs are not included: those runs use scripted inputs and none is saved on `main`.

## Addressing

| Text | Goes to |
| --- | --- |
| `{{@agent.Archy ::: message}}` or `{{@Archy ::: message}}` | One person or relay, who becomes the active line |
| `message` or `{{message}}` | The active line, or Aurora when there is none |
| `{{@mesh ::: message}}`, `@all`, `@constellation` | Everyone |
| `{{@#crew_lounge ::: message}}` | A group channel the sender belongs to |
| `{{@mesh ::: Arbitration required: description}}` | Everyone, and opens an arbitration |

A single composer may hold several blocks. All of them are checked before any is sent.

## Private groups

Open **New private group** on the PAT page, name the group, and choose at least two other reachable terminals.
The group appears in **Channels** for its members. Select it to send and reply on that line. The creator is
included, and the roster is fixed after creation. Use a new group when the roster needs to change.

API clients can send `{"name": "Night watch", "members": ["l2_archy_terminal", "l2_oppy_terminal"]}` to
`POST /api/pat/private-groups`
with their usual login and CSRF headers. Repeating creation with the same creator, name and roster returns
the existing group. `GET /api/pat/me` lists the caller's groups. Use a group's returned `channel` for
`POST /api/pat/messages` or the `name` query parameter on `GET /api/pat/channel`.

Delivery, mentions and replies stay within the roster. Private group messages use the usual delivery holds
and receipts. They stay out of the live model adapter, the older mesh channel history, and shared health
counts. PAT audit records contain metadata only, and an administrator sees the group's records only if their
terminal is a member.

## Delivery states

Each recipient has their own state, and each state is a separate fact:

| State | Meaning |
| --- | --- |
| `queued` | Accepted and waiting. The reason is recorded: do not disturb, stillness, or the cutoff |
| `delivered` | It reached the terminal |
| `acknowledged` | The owner marked it seen, or the terminal confirmed receipt because no live answer is available |
| `deferred` | The owner will answer later |
| `responded` | The recipient answered, and `reply_id` names the answer |
| `expired` | Its time ran out first. A hail lasts 60 seconds. A late reply does not change this |
| `failed` | The recipient could not answer |

Sending the same `request_id` again returns the first message. Traffic between ground and station carries the modeled
one-way light time from CanonRec's ground segment doctrine as a recorded value; delivery is not delayed by it.

## Who is interrupted

- **Available**: delivered at once.
- **Do not disturb**: held until the owner is available. P1 passes.
- **Invisible**: delivered quietly. Others see "Hidden", and nothing answers for the owner.

A direct message pings its recipient. A channel message pings only people it names and people whose own focus terms it
contains. A first name two people share pings neither. P1 pings everyone and P3 pings nobody. At most six recipients
of one message are asked for a live answer.

## Controls

Both need an administrator, a CSRF token and a reason, and both are audited without message text.

- **Arbitration** brings stillness: only P1 traffic and lines to Aurora move until it is resolved. Anyone with a
  terminal can open one.
- **Emergency cutoff** stops all mesh messages, on `/api/mesh` too. It is a communications control, not L3 containment.

No message, request class, alias or sender label grants authority to act.

## Limits

- Without `MESH_DATABASE_URL`, one server process with SQLite storage (`runtime/mesh/pat.db`), which is not safe for
  several workers. With it, the record is in Postgres and any number of servers may share it.
- The page refreshes every three seconds.
- Hailing plays a tone. There is no voice.
- Location services from the 2025 designs are not built, because no location source exists.
- A message whose live answer was in progress when the server stopped, or when the cutoff was engaged, stays
  `delivered`. Send it again to ask again.
