# SeeForce

**Visualize your codebase architecture from source code annotations.**

SeeForce scans your code for C4 model annotations and generates an interactive architecture diagram — systems, containers, components, and their relationships — directly from the code, so it never gets out of sync.

Live instance: [seeforce.io](https://seeforce.io)

---

## How it works

1. **Annotate** your code with `@c1:system`, `@c2:container`, `@c3:component` markers
2. **Scan** your repo locally → generates `.seeforce/workspace.json`
3. **Import** into SeeForce (upload the file or import from GitHub)

---

## Scanning a project

From this repo root, use `just scan`:

```bash
# Scan the current repo
just scan

# Scan a specific project
just scan ../path/to/project

# Scan multiple repos that share a C4 model (e.g. backend + frontend)
just scan ../my-backend ../my-frontend
```

Output: `.seeforce/workspace.json` in the first scanned path. Commit it to your repo.

### Annotation format

Each element has a one-line `short_desc` (shown on the node) and a `description` written as a bullet list of what it does (shown in the sidebar).

```python
"""
@c1:system
name: My System
short_desc: Does something useful
description: |
  - Does something useful
  - Answers "what does this system exist for?"
"""

"""
@c2:container
name: API Server
system: My System
technology: Python / Django
short_desc: Serves the HTTP API
description: |
  - Serves the REST API for:
    - Accounts
    - Orders
  - Persists orders in the Database
"""

"""
@c3:component
name: Auth Service
container: API Server
short_desc: Manages login and sessions
description: |
  - Signs users in
  - Keeps sessions alive
uses:
  - Database:
    - "reads user records"
    - "stores session tokens"
    short_desc: "reads users, stores sessions"
    technology: PostgreSQL
"""
```

Each leaf bullet of a `description` is a **capability**, and each item of a `uses:` list an **action**. The comparison view and `seeforce delta` mark them one by one as added, removed or reworded.

Supported languages: Python, TypeScript, JavaScript, Go, Rust, Java, C#, Ruby.

---

## Importing into SeeForce

**Upload:** click `+ New project` → `Upload file` → select `.seeforce/workspace.json`

**GitHub import:** click `+ New project` → `Import from GitHub` → enter `owner/repo` and branch. The repo must contain a `.seeforce/workspace.json` (run `just scan` first and commit it).

---

## Self-hosting (on-premise)

`docker-compose up` runs SeeForce on your own machine with **password login** — no GitHub
OAuth app, no GitHub environment variables. GitHub OAuth cannot redirect back to an internal
hostname, so the on-prem profile (`c4_project.settings.onprem`) routes allauth's password form
instead of the GitHub button.

Set one variable to the address people type in their browser — hosts, CORS and the post-login
redirect are all derived from it. It defaults to `http://localhost:3000`:

```bash
SEEFORCE_BASE_URL=http://workstation.lan:3000 docker compose up
```

Sign-up stays closed. The first start creates one `admin` account and prints its password in
the startup output — read it there, open `$SEEFORCE_BASE_URL` and sign in. A later start finds
the account and changes nothing. Set `SEEFORCE_ADMIN_PASSWORD` to choose the password instead of
reading it from the logs, and create further accounts from `/admin/`.

Point the CLI at your instance so it stops addressing the hosted service:

```bash
seeforce login --api-url $SEEFORCE_BASE_URL
```

`seeforce mcp install` then wires the MCP server to the same instance.

**What on-prem does not have:** GitHub import and sync, and the pull request picker in the map.
Upload a `.seeforce/workspace.json` with `+ New project` instead. `seeforce delta` still works —
it compares two revisions from the local git checkout without touching GitHub.

To run with GitHub OAuth instead, set `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` and switch
`DJANGO_SETTINGS_MODULE` back to `c4_project.settings.dev`.

---

## Stack

| Layer | Tech |
|---|---|
| Backend | Django + Django REST Framework |
| Auth | django-allauth (GitHub OAuth, or password on-prem) |
| Frontend | React + React Flow + ELK layout |
| DB | PostgreSQL |
| Deploy | Render |

---

## Development

**Requirements:** Python 3.12+, Node 18+, [uv](https://github.com/astral-sh/uv), [just](https://github.com/casey/just)

```bash
# Backend
cd backend && uv sync && uv run python manage.py migrate && uv run python manage.py runserver

# Frontend
cd frontend && npm install && npm run dev
```

Or with just:

```bash
just backend   # Django dev server on :8000
just frontend  # Vite dev server on :3000
```

## Contributing

Pull requests are welcome. Commits must be signed off (`git commit -s`) — see
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

Source available under the [Functional Source License 1.1, Apache 2.0 future
license](LICENSE) (FSL-1.1-ALv2). Use it, modify it, self-host it, including
commercially inside your own company. The one thing you may not do is offer
SeeForce, or something substantially similar, as a competing product or
service. Every release turns into Apache-2.0 two years after it ships.
