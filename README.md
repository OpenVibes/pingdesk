# Pingdesk

**One inbox for your agents.**

Pingdesk is a self-hosted alert hub for your personal apps and coding agents. Apps post short pointers when you change something (`notify.py` + transactional SQLite outbox); sweeping agents claim open alerts under an atomic lease, act through each app's own MCP tools, and resolve them.

## Quick start (local development)

```bash
cd ~/Desktop/pingdesk
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e ".[test]"
.venv/bin/pytest -q
```

### Run the demo server

```bash
.venv/bin/pingdesk demo --port 8651
```

Opens a throwaway demo on `http://127.0.0.1:8651/app/` (`demo@example.com` / `demo-password-1`) with made-up alerts across `katori`, `renewloft`, `paperloft`, and `hourloft`, and zero outbound HTTP calls.

### Run the server

```bash
PINGDESK_DATA=./data PINGDESK_PORT=8650 .venv/bin/pingdesk serve
```

Surfaces:
- `/` — landing page
- `/app/` — web app (desktop & phone)
- `/api/v1/...` — versioned REST API (`/api/v1/health` health check, `/api/openapi.json` describes every route)
- `/mcp` — MCP streamable HTTP (`Bearer pdk_…`)
- `/notify.py` — standalone stdlib sender helper copied into sending apps

## Deploy (Docker Compose on a private tailnet)

Pingdesk speaks plain HTTP and is designed to stay strictly on a private network (Tailscale or WireGuard); firewall port `8650` from the internet and LAN.

```bash
cp server/.env.example server/.env
server/deploy.sh my-server
```

Fill in `server/.env` first: `deploy.sh` sends it to the server and replaces the one there. Without a local `server/.env` the server keeps its own; with none at all it runs with the defaults (UTC, open to every network the server is in).

## CLI

- `pingdesk serve [--host 0.0.0.0] [--port 8650]`
- `pingdesk demo [--host 127.0.0.1] [--port 8651]`
- `pingdesk create-key --email you@example.com --name renewloft-app --scope post --app renewloft`
- `pingdesk reset-password --email you@example.com`

## Specification

- [CONTRACT.md](CONTRACT.md) — frozen REST, MCP, database, rule, and `notify.py` contract
- [docs/PRODUCT.md](docs/PRODUCT.md) — web & mobile screens, states, and copy
- [docs/BRAND.md](docs/BRAND.md) — light-first sorting-office palette, contrast, and typography

MIT License © 2026 OpenVibes.
