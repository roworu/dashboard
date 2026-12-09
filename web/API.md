# Page API

The contract between the server (`dash/`) and the page (`web/`). A page that keeps to it can be changed or swapped
without touching Python. Field lists marked "see" are long: the named function is the source of truth.

## Rules

- Every request needs a local `Host` (`localhost`, `127.0.0.1`), else 403.
- POST bodies are JSON. POST needs the header `X-Token: <TOKEN>`; a wrong token answers 403 "stale page, reload it".
- `GET /events` needs `?token=<TOKEN>`.
- Behind the hub the page lives at `/<slug>/`. `PREFIX_JS` (dash/page.py) adds the prefix to `fetch`, `EventSource` and
  `src`/`href`/`action`, so the page always uses absolute paths (`/data`, `/vendor/...`).

## Page constants

`dash/page.py` writes these as `let` globals before the page JS:

| name | value |
|---|---|
| `ROOT` | workspace folder |
| `HUB`, `BASE` | hub port; the `/<slug>` prefix, or `""` |
| `TOKEN` | for POST and `/events` |
| `BUILD`, `WEB` | code and `web/` versions; `hello` compares them |
| `BOARDS`, `DEFAULT_BOARDS` | boards (see Boards) |
| `SOURCES` | `{"<ext>.<key>": {title, viz, w, h, every, options, about, single, group}}` (boards.catalog) |
| `EXT` | enabled extension names, in load order |
| `HELP` | `[[what, mac keys, linux keys]]` |
| `AGENTS`, `AGENT` | `{name: {label, commands, icon, color}}`; the active agent `{name, label}` or `null` |

Extensions add their own in their Python `JS`: `GH_SVG` (github), `TASKS_BODY`, `SIDE_VIEWS` (work), `AI_HTML` (ai).

## Core routes

| route | answer |
|---|---|
| `GET /` | the page |
| `GET /whoami` | `{root, pid}` |
| `GET /events?token=` | the event stream (see Events) |
| `GET /vendor/<path>` | static files listed in an extension's `STATIC` |
| `GET /data?src=<id>&opts=<json>[&fresh=1]` | data of one panel (see Panel data) |
| `POST /boards/save` `{boards}` | `{}`, or a toast if the shape is wrong |
| `POST /reload` | restart the server on the current code |
| `POST /update` | `git pull --ff-only` of the dashboard code |
| `GET /workspaces` | `[{path, short, name, slug, port, running, exists, ...}]` (hub.listing) |
| `POST /workspaces/open`, `/stop`, `/forget` | hub actions |

## POST results

Every POST answers a JSON object. `handle()` (web/page.js) acts on these keys; others are ignored:

- `toast: {kind: info|ok|warn|err, title, body}`: a notice
- `reload: true`: reload the panels
- `term: id` / `editor: id`: show that tab (once it exists)
- `items`, `docs`: reload tasks and pages; `open: path` opens one, `edit: true` in the editor (work.js)

## Panel data

`/data` calls the source's `fn(options)`; options are cast to the types of their defaults. Any answer may be
`{error}` or `{empty}` (the panel shows the text) and may carry `act` (header HTML). The viz named by the source
draws the rest:

| source | viz | shape |
|---|---|---|
| `links.links` | `links` | `{items: [{icon, name, url, note}]}` |
| `ai.mcp` | `mcp` | `{agents: [{label, servers: [{name, ok, detail}]} or {label, error}]}` |
| `repos.repos` | `repos` | `{repos: [row], agent, code, fetch: {on, every, ago}}`; row: see repos.repo_row |
| `github.prs` | `prs` | `{user, want, groups: [{key, label, prs, hidden: [{name, title}]} or {key, error}], agent, code}`, or `{gh_error}`; a PR: see github.pr_item |
| `work.board` | `kanban` | `{}`: the board loads `/api/items` itself |

Generic shapes (web/board.js): `list` `{items: [{lvl, name, value, hint, cmd, title, post}], none}`, `table` `{cols, rows}`,
`html` `{html}`.

`agent` and `code` say whether to show the agent and VS Code buttons.

## Extension routes

| route | answer |
|---|---|
| `GET /ai/status` | agent, agents and their state, server settings, presets (ai.status) |
| `POST /ai/start`, `/ai/stop`, `/ai/reset`, `/ai/settings`, `/ai/presets`, `/ai/pi` | local model server |
| `POST /ai/agent` `{agent}`, `/ai/mcp` `{agent, on}` | pick the agent; dashboard tools on or off |
| `GET /claude/outside` | `[{sid, agent, name, status, ...}]` (claude.outside_json) |
| `POST /claude/stop` `{sid}` | stop a session outside the dashboard |
| `GET /prinfo?pr=<owner/repo#n>[&fresh]` | PR bar: `{title (HTML), url, state, author, head, base, review, add, del, files, updated, checks, html}` or `{error}` |
| `GET /prsearch?q=` | `{prs: [PR], agent, code}` or `{error}` |
| `POST /prhide` `{pr, hide}` | hide or show a PR in "Involving me" |
| `POST /pull` `{repo}`, `/checkout` `{repo, branch}` | git actions |
| `POST /agent` `{kind, name, extra, agent}`, `/shell` | new agent or shell tab: `{term}` |
| `POST /agent/use` `{agent}` | the active agent |
| `POST /term/input` `{id, data, cid}`, `/term/resize` `{id, cols, rows, cid}`, `/term/close`, `/term/rename` `{id, name}`, `/term/redraw` `{id}` | terminal tabs |
| `POST /code` `{kind, name}`, `/code/stop` `{id}` | VS Code tabs: `{editor}` |
| `GET /api/items` | every task (work.items_json) |
| `GET /api/docs` | every page and file (work.docs_json) |
| `GET /api/scopes` | `{"" or repo: {task: dir}}` |
| `GET /kb/doc?path=` | `{html, ...}`, `{text, editable}`, `{embed}` or `{error}` (work.doc_view) |
| `GET /kb/file?path=` | the raw file |
| `GET /api/side` | `{repos: {name: path}, open: {tab: view}}` |
| `POST /item/check`, `/item/raw`, `/item/save`, `/item/move`, `/item/new`, `/item/status` | tasks |
| `POST /kb/new`, `/kb/upload`, `/kb/remove` | pages and files |
| `POST /side` `{id, view}` | the side panel view of a tab |

## Events

`/events` is a server-sent event stream. Each `data` is JSON.

| event | data | when |
|---|---|---|
| `hello` | `{build, web}` | on connect, and when `web/` changes; the page reloads if either differs from `BUILD`/`WEB` |
| `notice` | `{kind, title, body}` | a toast for every page |
| `term` | `{id, title, cwd, tmux, agent, tag}` | a terminal tab appeared |
| `status` | `{id, st, cmd, path, shells, subagents, name}` | a terminal's state changed |
| `size` | `{id, cols, rows}` | another page resized a terminal |
| `out` | `{id, b64}` | terminal output (base64) |
| `exit` | `{id, code}` | a terminal's process ended |
| `closed` | `{id}` | a terminal tab is gone |
| `agent` | `{name}` | the active agent changed |
| `editors` | `[editor]` | the VS Code tab list changed |
| `work` | `{}` | task or page files changed on disk |
