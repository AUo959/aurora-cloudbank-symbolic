# The mesh on Vercel

The mesh server and the Personal Access Terminals, in their own Vercel project. Merging this folder deploys nothing.
What the terminals do is in [docs/modules/pat.md](../../docs/modules/pat.md).

## What it is

- One Python function running `src/servers/mesh_server.py`, and no other CloudBank code that answers requests.
- Messages live in a Postgres database, because Vercel keeps no files between requests. The app refuses to start
  without one.
- Two doors. Vercel Authentication covers every address of the project, so only members of the Vercel team can load
  the page. The mesh's own login then decides whose terminal it is.
- A message that asks for a live answer is not confirmed until the answer is saved, because Vercel may stop the
  server as soon as it responds. The function may run for five minutes.
- The chamber checks for news every three seconds here. An open socket would be billed for as long as the page is open.

## Settings on the Vercel project

| Setting | Meaning |
| --- | --- |
| `MESH_DATABASE_URL` | The database. Adding Neon with the prefix `MESH_` sets it |
| `JWT_SECRET_KEY`, `CSRF_SECRET_KEY`, `WS_AUTH_SECRET` | Three different random values, stored as Secrets |
| `AURORA_AUTH_USERS_JSON` | `{"pilot": {"role": "admin", "password_env": "MESH_PILOT_PASSWORD"}}` |
| `MESH_PILOT_PASSWORD` | The Pilot's password, stored as a Secret. The Pilot sets it |
| `OPENAI_API_KEY` | Optional. Without it, messages are received but nobody answers |

## Deploying

1. `deploy/mesh/stage.sh /tmp/mesh` copies the committed files into a new folder.
2. In that folder, link the project and deploy it with the Vercel CLI.
3. Before sharing the address, open it signed out. It must show Vercel's login page.

## Changing the packages

`requirements.txt` is compiled from `requirements.in`:

```bash
uv pip compile deploy/mesh/requirements.in --python-version 3.12 --python-platform linux --generate-hashes \
  --custom-compile-command "see deploy/mesh/README.md" -o deploy/mesh/requirements.txt
```

`.github/workflows/mesh-postgres.yml` installs exactly these packages and runs the mesh tests on Postgres.
