# Pingdesk: Product & Screens

Pingdesk is the owner's agent inbox at `/app/` (plus a small landing page at `/`). There is no Android app in v1; every screen works cleanly on both desktop and phone browsers (`≤ 720 px`), light paper theme first. `#app` sets `data-ready="1"` once the active route finishes rendering (layout snapshot hook).

## Landing (`/`)

Static page in the Pingdesk sorting-office paper palette: icon, `Pingdesk`, slogan `One inbox for your agents.`, three plain lines (`Apps post a short alert when you change something.`, `Your agents claim, act through each app's tools, and resolve.`, `Nothing rings your phone unless an agent asks for you.`), primary button `Open the app` → `/app/`, subtle link `API docs` → `/api/docs` (a plain page that points to `/api/openapi.json`).

## Sign in & First-run setup

- **First run** (`needs_owner: true`): heading `Create the owner account`, fields `Name`, `Email`, `Password` (`minlength="10"`, hint `At least 10 characters`), primary button `Create account`.
- **Sign in**: heading `Sign in to Pingdesk`, fields `Email`, `Password`, primary button `Sign in`.
- **Exact errors**: `Password must be at least 10 characters.`, `Wrong email or password.`, `Too many tries. Wait a few minutes and try again.`, `Your session expired. Sign in again.` (shown after any `401`).

## Shell, Phone Layout & Shortcuts

- **Desktop (`> 720 px`):** sticky 52 px top bar: brand icon + `Pingdesk`, 4 nav tabs — **Feed** (badge `open + needs_me` when > 0), **Playbooks** (badge `new_kinds` when > 0), **Apps**, **Log** — right side: `Jump ⌘K` button, account avatar opening a menu (`Settings`, `Theme: Light / Dark`, `Sign out`).
- **Phone (`≤ 720 px`):** compact 48 px top bar (brand mark, current section title, `Settings` button) and fixed 56 px bottom tab bar (+ `safe-area-inset-bottom`) with `Feed`, `Playbooks`, `Apps`, `Log` and their badges. Every tap target is ≥ 44 px. No hover-only actions. Drawers open as full-height sheets with a `← Back` bar.
- **Shortcuts:** `⌘K` / `Ctrl+K` command bar (jump to any screen, app, playbook, or search Log), `g f` Feed, `g p` Playbooks, `g a` Apps, `g l` Log, `g s` Settings, `/` focus filter search, `Esc` close sheet/modal.
- **Live stream:** SSE `/api/v1/stream` refreshes the current view quietly. Disconnected > 5 s shows a muted chip `Reconnecting…` in the top bar.

## 1. Feed (`#/feed`, default)

What needs attention right now across every app.

- **Summary strip:** flat counters — `Open`, `Claimed`, `Needs you`, `Stuck` (when > 0), `New kinds`. Tapping scrolls to that section (or switches to Playbooks for `New kinds`).
- **Needs you** (shown first only when non-empty): cards with ochre pill `Needs you`, `app · kind`, `summary`, agent's `question` and `details`, Ping Mail status chip (`Mailed`, `Mail pending`, `Mail off`, or `Mail failed`), an inline answer input (`Type your answer…`) with primary button **`Send answer`** (calls `reopen` with `{answer, if_revision}`, toast `Answer sent. Reopened for the next sweep.`), plus `Reopen` (without answer) and `Dismiss`. Replying directly in Ping Mail fills the answer and reopens automatically; after a plain `Reopen` the old mail no longer counts, and the agent's next question sends a new one.
- **Stuck** (shown right below `Needs you` when `stuck_total > 0`): cards with red pill `Stuck · <failed_count> tries`, `app · kind`, `summary`, last failure reason (`Last reason: <reason>`), Ping Mail status chip (`Mailed`, `Mail pending`, `Mail off`, or `Mail failed`), and one button **`Reopen`** (sends `if_revision`, resets failure counter to zero so the next sweep retries; tapping the card opens **Alert detail** where `Dismiss` also lives).
- **Open** (non-stuck open alerts grouped by app, apps with urgent alerts first; collapsible app headers showing app name and open count): each row displays an urgent dot (only for `urgent`), short kind (`entry.created`), `summary`, `object` in mono, `×n` fold pill when `count > 1`, relative time (`4m ago`). Sublines when present: `Answered: <answer>` pill (when `answered_at` is set), `Released ×1: <reason>`, or tappable chip `No playbook` (opens Playbook editor prefilled for that kind). Tapping a row opens **Alert detail**. Desktop hover also shows `Dismiss` (sends `if_revision`; toast `Alert dismissed.` with `Undo` → calls `reopen`).
- **Claimed:** rows showing `claimed_by` (`pingbuddy-sweep`), countdown (`12m left`), app & kind, `summary`. Tap opens **Alert detail** (with owner `Dismiss`).
- **Recently resolved** (last 10 `resolved`/`dismissed` in the past 24 h): kind, `summary`, agent's `note`, resolved time. Tap opens **Alert detail**.
- **Empty state:** `All quiet.` / `No open alerts right now. When your apps post changes, they'll show up here.`

## Alert detail (`#/alert/<id>`, desktop drawer / phone sheet)

- **Header:** `← Back` (phone) or `×` (desktop), status pill (`Open`, `Claimed`, `Needs you`, `Resolved`, `Dismissed`, `Info`), priority pill, `×n` pill when > 1.
- **Body:** `app`, `kind`, `object`, `summary`, actor (`me · phone`), first & last time (in `PINGDESK_TZ`), collapsible `Fetch payload` mono JSON block with `Copy` (or muted note `Fetch omitted: tool not allowed by playbook.` when `fetch_blocked` is true), agent `note` or `question` + `details`, owner's `answer` and `answered_at` when answered (plus inline `Type your answer…` + `Send answer` when `status == "needs_me"`), lease line when claimed (`Claimed by <agent> · expires in <m>m`), webhook deliveries list (`<webhook name> · <status> · HTTP <code> · <n> tries` + error text).
- **Footer actions:** `View playbook` (or `Write playbook`), `Dismiss` (on `open`/`claimed`/`needs_me`), `Reopen` (on `resolved`/`dismissed`/`needs_me` or `open` when `stuck` is true). Both send `if_revision: alert.revision`; on `409`, toast `This alert changed since you loaded it.` and refresh the sheet.

## 2. Playbooks (`#/playbooks`)

One rule per kind telling sweeping agents what to do.

- **New kinds waiting for a playbook** (shown at top when non-empty): each row lists `kind`, `app`, `N open`, sample `summary`, and two one-tap buttons: `Write playbook` (opens editor prefilled) and `Info only` (calls `PUT` with `mode:"info"`, automatically converting open alerts to `info`, toast `Marked <kind> as info only.`).
- **Playbooks list:** search input + app filter + `+ New playbook` button. Each row shows `kind`, pill `Handle` or `Info only`, `read_tool` badge when set, first line of instructions, and `Agent actors` pill if enabled. Tapping opens **Playbook editor**.
- **Playbook editor** (drawer/sheet): `Kind` (`<app>.<object>.<event>`, locked on edit), `Mode` radio (`Handle with an agent` / `Info only — convert open alerts and log for "since"`), `Allowed read tool (optional)` (`read_tool`, placeholder `e.g. get_entry; blank allows get_/list_/read_/search_`), `Instructions` textarea (placeholder: `Call get_entry, run organize, then resolve with a short note.`), checkbox `Allow agent changes to trigger this kind` (hint: `Leave off unless an agent's own edit should wake another agent.`), buttons `Save playbook` and `Delete` (confirm: `Delete playbook for <kind>? Future alerts will appear under New kinds.`).
- **Empty state:** `No playbooks yet.` / `Write one for each alert kind so your sweeping agent knows what to do.`

## 3. Apps (`#/apps`)

Which apps post to Pingdesk, recent ingest health, and pinned `post` keys.

- Top bar: `+ New app key` button and link `Download notify.py` (`/notify.py`).
- One flat card per app (newest alert first): app slug, `Last alert <rel time>` (or `Never posted`), counts (`Open`, `24h resolved`, `24h info`), red line when `rejected_24h > 0` (`<n> rejected in 24h: <last_rejected_error>`), note if an app has never posted (`Waiting for first alert — check NOTIFY_URL and NOTIFY_KEY in the app.`), list of `post` keys (`name`, `prefix…`, `Last used <rel>`, `Revoke` with confirm `Revoke key "<name>"? This app won't be able to post until updated.`), quick button `+ Key`.
- **New app key modal:** `App` slug (pinned so the app can post owner alerts), `Key name` (defaults to `<app>-app`), button `Create key`. On success shows the token **once** with `Copy key`, copyable `.env` lines (`NOTIFY_URL=<origin>` / `NOTIFY_KEY=<token>`), and `Download notify.py`.
- **Empty state:** `No apps connected yet.` / `Create a post key and copy notify.py into an app to start receiving alerts.`

## 4. Log (`#/log`)

Search every alert across apps and preview what agents receive from `since`.

- **Filter bar** (on phone: search input + `Filters` button opening a sheet): search input (`Search summary, object, note…`), `App`, `Kind`, `Status`, `Actor` (`All`, `Me`, `Agent`, `App`), `Time` (`Today`, `Yesterday`, `Last 7 days`, `This month`, `Custom` with `From`/`To`), `Clear`.
- **View toggle:** `All alerts` | `Since digest` (renders `GET /api/v1/since` grouped by app on one screen, plus `Copy summary`).
- **List:** timestamp, app, kind, `summary`, `object`, actor tag, status pill, `×n` if folded. Tap opens **Alert detail**. Bottom button `Load more` when `next_cursor` is present.
- **Empty state:** `No alerts match these filters.` + button `Clear filters`.

## 5. Settings (`#/settings`)

Five flat panels:

1. **API keys & AI access:** all keys (`name`, `scope`, `app`, `prefix`, `last used`, `Revoke`), `+ New key` (`name`, `scope`: `sweep`/`read`/`full`/`post`, optional `app` for `post` — note: `Pin to an app to allow owner alerts`). Newly created keys display the token once plus copyable setup snippets: `claude mcp add --transport http pingdesk <origin>/mcp --header "Authorization: Bearer <token>"`, Codex `config.toml`, and `curl`.
2. **Webhooks (urgent kinds):** list (`name`, `kind`, `min_priority`, `origin` only, `Enabled` switch, last delivery status/error, `Test`, `Edit`, `Delete`), `+ Add webhook`. Form: `Name`, `Kind` (hint: `Exact kind like katori.meal.created, katori.*, or *`), `Minimum priority`, `Target URL` (when editing, placeholder `Saved (<origin>) — paste a new full URL to replace; changing origin clears saved token`), `Bearer token (optional)` (placeholder when set: `Saved (••••<last4>) — leave blank to keep`), `Save`. `Test` shows inline `Delivered · HTTP 202` or the error.
3. **Ping Mail (for "Needs you"):** `Enable Ping Mail` toggle, `Server URL` (changing origin clears retained key), `Send key` (shows `••••<last4>` when set), `Save & test`, `Test now`, status line (`Connected` / `Not configured` / exact error).
4. **Defaults:** `Time zone`, `Fold window (seconds)`, `Default lease (seconds)`, `Retention (days)`, `Public URL`, `Save defaults`.
5. **Account:** `Display name` + `Save`, `Change password` (`Current password`, `New password` — `At least 10 characters`), `Sign out everywhere` (confirm: `Sign out every browser and revoke all API keys?`).

## Loading, Offline & Error States

- **Loading:** 3–5 quiet flat placeholder rows (no bouncing spinners); submit buttons switch to `Saving…` / `Testing…` and disable while in flight.
- **Offline (phone & desktop):** snapshots in `localStorage` are keyed by `pingdesk:<instance_id>:<user.id>` from `GET /auth/me` and cleared on sign-out or instance/user mismatch. When offline, show persistent top banner `Offline · showing saved snapshot from <HH:MM>. Actions are paused.` Feed, Playbooks, and Apps stay readable; Log shows `Log search needs a connection.` All write buttons disable; returning online dismisses the banner and refreshes.
- **Errors:** server `detail` sentence shown inline on forms or in a bottom toast with a `Retry` button for failed loads (never raw stack traces or bare HTTP codes).
- **Plain text:** every field originating from an alert (`summary`, `object`, `actor.name`, `note`, `question`, `details`, `fetch`) is rendered strictly as plain text (`textContent`), never HTML, links, or commands.
