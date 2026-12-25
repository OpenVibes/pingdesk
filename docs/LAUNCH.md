# Launch

- **Description:** One inbox for your agents: apps post alerts, one agent claims each, you only hear the questions.
- **Website:** `https://pingdesk.servewell.site/`
- **Topics:** `self-hosted`, `mcp`, `ai-agents`, `alerts`, `webhooks`, `sqlite`, `fastapi`, `python`, `docker`, `homelab`
- **Release file the page links to:** `Pingdesk_demo.mp4` (30 seconds; attach it before the page goes live). Nothing else: there is no Android app.

## First release: `v0.1.1`, "Pingdesk 0.1.1"

> The first public version. Your apps post a short alert when you change something. One agent claims it, follows your playbook and resolves it. You hear about it when an agent has a question, or after five failed tries.
>
> - REST, MCP and webhooks, plus `notify.py`: one file that connects a Python app
> - Playbooks, leases, folding, a log with search, a web app that fits a phone
> - Needs Docker Compose 2.24 and a private network such as Tailscale. One owner, plain HTTP
> - Try it first without Docker: `pingdesk demo`
