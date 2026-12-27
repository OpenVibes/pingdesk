<p align="center"><img src="brand/icon.svg" width="96" alt="Pingdesk icon: a slip dropping into a tray"></p>
<h1 align="center">Pingdesk</h1>
<p align="center"><b>One inbox for your agents.</b><br>
Runs on your own server with Docker. No cloud, no outside account, no telemetry.</p>
<p align="center">
<a href="https://pingdesk.servewell.site/"><b>Website</b></a> ·
<a href="#try-the-demo">Demo</a> ·
<a href="#run-it">Run it</a> ·
<a href="#connect-an-app">Connect an app</a> ·
<a href="#connect-an-agent">Connect an agent</a> ·
<a href="#security-and-privacy">Security</a>
</p>

![The Pingdesk feed: one question for the owner with an answer field, one stuck alert, and open alerts grouped by app](docs/shots/web-feed.png)

You have a few small apps on a home server and coding agents that could look after them. The agents don't know when something changed, and two of them may do the same job twice. Pingdesk is the tray in between: your apps post a short alert when you change something, one agent claims it, does the work through that app's own tools and resolves it. You hear about it only when an agent has a question or gives up.

## What it does

- **Claimed once.** A claim is atomic and comes with a lease of 15 minutes. If two agents ask at the same moment, one gets the alert and the other gets an empty list.
- **Dead agents don't block anything.** When a lease runs out, the alert goes back to open.
- **Five tries, then you.** After each failed try the pause grows (5, 15, 60, 60 minutes). After the fifth the alert is marked stuck and you are told once.
- **Same alert twice counts once.** Every alert has a key. A retry with the same key changes nothing. New edits of the same thing within 10 minutes fold into one open alert.
- **Playbooks decide.** For each kind of alert you write once what agents should do. Kinds without a playbook wait until you write one.
- **Only you can answer.** An agent can ask you a question. No agent key can answer it, not even one with full rights.
- **Text is data.** An alert may name one tool to read more with. If the name looks like a tool that writes, Pingdesk drops it and marks the alert.
- **Agents don't wake agents.** What an agent changes is written down as information, not handed out as work, unless a playbook says so.
- **It can ring.** Webhooks wake your agents for the kinds you choose. They carry an id and a kind, no text.
- **"What did I miss?"** One call sums up what changed since yesterday, app by app.
- **Who did what here.** `changes` tells which key posted, claimed or resolved an alert, and when, for a time range such as `yesterday` or `last 7 days`. It never repeats an alert's text. The rules stand in [docs/CHANGES.md](docs/CHANGES.md); `sweep` and `post` keys can't read it.

There is no Android app, on purpose: the web page fits a phone, and the phone is supposed to stay in your pocket.

| | |
|---|---|
| ![An alert opened: an agent's question with an answer field](docs/shots/web-alert.png) A question, answered in one line | ![The list of playbooks, with one new kind waiting on top](docs/shots/web-playbooks.png) One playbook per kind |
| ![Connected apps with their counts and keys](docs/shots/web-apps.png) Who posts, and with which key | ![The log of all alerts with search and filters](docs/shots/web-log.png) Everything that came in |

<sub>The screenshots show the built-in demo. The meals, bills and notes are invented.</sub>

## Try the demo

You need Python 3.11 or newer, no Docker.

```bash
git clone https://github.com/OpenVibes/pingdesk && cd pingdesk
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/pingdesk demo
```

Open `http://127.0.0.1:8651/app/` and sign in with `demo@example.com` / `demo-password-1`. The alerts come from four made-up apps, the demo calls nobody, and its data is thrown away when you stop it.

## Run it

You need a server with Docker Compose 2.24 or newer, and a private network such as Tailscale or WireGuard. Pingdesk speaks plain HTTP: close port `8650` to the internet and the rest of the house.

```bash
git clone https://github.com/OpenVibes/pingdesk
cd pingdesk/server
docker compose up -d --build
```

1. Open `http://my-server:8650/app/` and make your account. The first account owns the place, and sign-up closes behind it.
2. Make two keys under Settings: a `post` key for an app, a `sweep` key for your agents.
3. Connect them as shown below.

To install over SSH from your own computer instead, in the repository folder there:

```bash
cp server/.env.example server/.env
server/deploy.sh my-server
```

Fill in `server/.env` first. `deploy.sh` sends it to the server and replaces the one there; without a local `server/.env` the server keeps its own, and with none at all it runs on the defaults (UTC, open to every network the server is in). It runs the tests inside the image before it restarts anything.

Without Docker: `PINGDESK_DATA=./data PINGDESK_PORT=8650 .venv/bin/pingdesk serve`.

### Settings

All optional, in `server/.env`:

| Variable | Default | What it does |
|---|---|---|
| `PINGDESK_BIND`, `PINGDESK_PORT` | `0.0.0.0`, `8650` | Address and port it listens on |
| `PINGDESK_TZ` | `UTC` | Time zone for times and words like "yesterday" |
| `PINGDESK_PUBLIC_URL` | empty | Your address, for links in mails and webhooks |
| `PINGDESK_LEASE_SECONDS` | `900` | How long a claim lasts |
| `PINGDESK_FOLD_SECONDS` | `600` | How long new edits fold into the open alert |
| `PINGDESK_RETENTION_DAYS` | `30` | How long finished alerts are kept |
| `PINGDESK_SESSION_DAYS` | `30` | How long you stay signed in |
| `PINGDESK_MAIL_URL`, `PINGDESK_MAIL_KEY` | empty | Optional Ping Mail server for questions; also under Settings |
| `PINGDESK_DATA` | `/data` | Folder of the database and `secret.key` |

## Connect an app

Your server hands out `/notify.py`: one file, standard library only. Copy it next to your code.

```python
import sqlite3
from notify import Notifier, init_outbox

db = sqlite3.connect("bills.db")
db.execute("CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY, title TEXT)")
init_outbox(db)
notify = Notifier.from_env("bills", "bills.db")   # reads NOTIFY_URL and NOTIFY_KEY

with db:   # your change and its alert, in one transaction
    row = db.execute("INSERT INTO entries (title) VALUES (?)", ("Cloud backup",))
    notify.enqueue(db, kind="entry.created", object=f"entry:{row.lastrowid}",
                   summary="Cloud backup added, renews yearly",
                   actor={"type": "me", "name": "phone", "via": "phone"},
                   fetch={"tool": "get_entry", "arguments": {"id": row.lastrowid}})

notify.flush_once()   # in a long-running app: notify.start() once,
                      # then notify.wake() after each commit
```

The alert waits in your app's own database until Pingdesk has it, so a restart loses nothing. Not Python? It is one POST:

```bash
curl http://my-server:8650/api/v1/alerts \
  -H "Authorization: Bearer $NOTIFY_KEY" \
  -H "Content-Type: application/json" \
  -d '{"key": "bills:108", "app": "bills", "kind": "bills.entry.created",
       "object": "entry:412", "summary": "Cloud backup added, renews yearly",
       "needs": "agent", "actor": {"type": "me", "name": "phone", "via": "phone"}}'
```

## Connect an agent

Pingdesk doesn't bring agents or start them. Any agent that speaks MCP over HTTP can join with a `sweep` key, for example Claude Code:

```bash
claude mcp add --transport http pingdesk http://my-server:8650/mcp \
  --header "Authorization: Bearer pdk_…"
```

Then give it a standing order, on a timer or from a webhook: *Check Pingdesk. Claim what is open, follow each playbook, resolve with a short note. Ask me only if you must.*

| Where | What |
|---|---|
| `/app/` | The web app, for desktop and phone |
| `/mcp` | MCP over streamable HTTP, `Bearer pdk_…` |
| `/api/v1/…` | REST; `/api/v1/health` for a check, `/api/openapi.json` describes every route |
| `/notify.py` | The sender file for your apps |
| `/` | A short page about the server |

## How it works

```
 you change something
        │
   your app ── notify.py ──▶ outbox in the app's own SQLite
                                   │ POST /api/v1/alerts
                                   ▼
   agent ◀── claim + playbook ── Pingdesk ── question ──▶ you
     │                             ▲  ▲                    │
     └─ reads the app, does the ───┘  └───── answer ───────┘
        work, resolves
```

An alert is `open`, `claimed`, `needs_me`, `resolved`, `dismissed` or `info`. An agent with a question lets go of the alert; your answer opens it again, and the next agent reads your words with it. Everything lives in one SQLite file.

## Security and privacy

- Passwords are stored with scrypt, keys and sessions as SHA-256 hashes. Webhook addresses are encrypted with a key kept beside the database.
- A `post` key for an app can only post, and only as that app. `read` reads. `sweep` claims and resolves but can't change playbooks. `full` can, and still can't answer for you.
- Nothing leaves the server except calls to the webhooks and the mail server you enter yourself.
- Plain HTTP. Keep it on Tailscale or WireGuard.
- One owner. No teams, no shared desks.

## Command line

```
pingdesk serve [--host 0.0.0.0] [--port 8650]
pingdesk demo [--host 127.0.0.1] [--port 8651]
pingdesk create-key --email you@example.com --name renewloft-app --scope post --app renewloft
pingdesk reset-password --email you@example.com
```

`reset-password` prints a new password and signs out every other session.

## Development

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e ".[test]"
.venv/bin/pytest -q
```

The web app and the website have no build step.

| Path | What |
|---|---|
| `pingdesk/` | Server, MCP tools, web app and `notify.py` |
| `server/` | Dockerfile, Compose file, `deploy.sh` |
| `site/` | The website |
| `tests/` | Tests |
| [CONTRACT.md](CONTRACT.md) | REST, MCP, database, rules and `notify.py`, in full |
| [docs/PRODUCT.md](docs/PRODUCT.md) | Screens, states and wording |
| [docs/BRAND.md](docs/BRAND.md) | Colours and type |

## License

[MIT](LICENSE) © 2026 OpenVibes. Not affiliated with the makers of Claude Code, Docker, Tailscale or WireGuard.
