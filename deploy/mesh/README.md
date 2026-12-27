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
| `MESH_TOKEN_PASS_MODEL` | Optional. A model that Vercel Token Pass covers, such as `zai/glm-5.3`. See below |
| `OPENAI_API_KEY` | Optional, and billed by OpenAI. Used only when no Token Pass model is set |

With neither of the last two, messages are received but nobody answers.

## Answers on Token Pass credit

With `MESH_TOKEN_PASS_MODEL` set, that one model answers for every crew member. No key is needed, because the server
signs in to Vercel AI Gateway with its own Vercel identity.

- Every request names Token Pass as the only provider, so ordinary gateway credit and other providers are never billed.
- The same credit backs up Aurora's voice. The crew stop at half of each five-hour window, and leave one full
  window's worth, a fifth of the month, untouched. The rules are in `src/core/token_pass.py`.
- When the crew's share is used up, or the credit can't be read, messages are received without an answer.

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
