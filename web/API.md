# Page API

The contract between the server (`dash/`) and the page (`web/`). A page that keeps to it can be changed or swapped
without touching Python. Field lists marked "see" are long: the named function is the source of truth.

## Rules

- Every request needs a local `Host` (`localhost`, `127.0.0.1`), else 403.
- POST bodies are JSON. POST needs the header `X-Token: <TOKEN>`; a wrong token answers 403 "stale page, reload it".
- `GET /events` needs `?token=<TOKEN>`.
- One page at `/` shows every open project. Paths of tasks and pages start with the project's slug
  (`<slug>/tasks/open/x.md`, a path in the project's store folder); a scope is a project (`<slug>`) or one of its repos (`<slug>/<repo>`), and so
  is a repo name.

## Page constants

`dash/page.py` writes these as `let` globals where `{{head}}` stands in `web/index.html`:

| name | value |
|---|---|
| `PROJECTS` | the known projects (projects.listing; the `projects` event replaces it) |
| `VERSION` | the dashboard version |
| `TOKEN` | for POST and `/events` |
| `BUILD`, `WEB` | code and `web/` versions; `hello` compares them |
| `HELP` | `[[what, mac keys, linux keys]]` |
| `AGENTS`, `AGENT` | `{name: {label, icon, color}}`; the active agent `{name, label}` or `null` |

## Core routes

| route | answer |
|---|---|
| `GET /` | the page |
| `GET /events?token=` | the event stream (see Events) |
| `GET /vendor/<path>` | static files listed in an extension's `STATIC` |
| `GET /data?src=<id>[&fresh=1]` | data of one view (see View data) |
| `POST /reload` | restart the server on the current code |
| `POST /update` | `git fetch`, then `git merge --ff-only @{u}` of the dashboard code |
| `POST /update/check` | `{new: ["<hash> <date> <subject>"]}` the remote has that this code lacks, or `{error}` |
| `GET /projects` | `[{slug, name, path, short, open, exists}]` (projects.listing) |
| `POST /projects/open` `{path}` or `{slug}` | add a folder or reopen a project: `{project}` |
| `POST /projects/pick` | open the folder chosen in the system's folder picker: as `/projects/open`, `{}` if cancelled, `{nopicker: true}` if there is none |
| `POST /projects/close`, `/projects/remove` `{slug}` | end its tabs; hide it, or also drop it from the list |

## POST results

Every POST answers a JSON object. `handle()` (web/page.js) acts on these keys; others are ignored:

- `toast: {kind: info|ok|warn|err, title, body}`: a notice
- `reload: true`: redraw the view
- `term: id`: show that tab (once it exists)
- `items`, `docs`: reload tasks and pages; `open: path` opens one, `edit: true` in the editor (work.js)

## View data

`/data` calls the source's `fn(options)` and caches the answer for its `every` seconds (`fresh` skips the cache). Any
answer may be `{error}`.

| source | shape |
|---|---|
| `links.links` | `{items: [{icon, name, url, note, own?}], file}`; `own`: the index of a link added in the page, in `file` |
| `ai.mcp` | `{at, checking, own: [{name, line, text}], agents: [{name, label, hidden, dashboard, servers?: [{name, st: ok/auth/bad, detail, where}]} or {…, error}]}`: the last lists (checked at `at`); `checking`: a new check runs, ask again; no `servers` yet: not checked; `own`: servers added for dashboard tabs (`text`: the command with a new line before each option, for Edit); `hidden`: added servers off in the agent's dashboard tabs; `dashboard`: the built-in server on or off, which the CLIs do not list |
| `repos.repos` | `{repos: [row], agent, code, fetch: {on, every, ago}}`; row: see repos.repo_row (`name` = `<slug>/<folder>`, `project`, `folder`) |
| `github.prs` | `{user, want, groups: [{key, label, prs, hidden: [{name, title}]} or {key, error}], agent, code}`, or `{gh_error}`; a PR: see github.pr_item |

`agent` says whether to show the agent button.

## Extension routes

| route | answer |
|---|---|
| `GET /ai/status` | `{agent, agents: [{name, label, installed, how, login, account, cmd, modes, icon, color}], mcp_off, account?}`: the agent in use, Claude, Codex and every installed ACP agent with its command line (and how it signs in), the Claude account (ai.status) |
| `POST /ai/cmd` `{agent, cmd}` | an agent's command line for new tabs: env vars, program, flags |
| `POST /ai/mcp` `{agent, on}` | dashboard tools on or off |
| `POST /ai/mcp/add` `{name, cmd}`, `/ai/mcp/del` `{name}`, `/ai/mcp/use` `{agent, server, on}` | add (or replace) a server for dashboard tabs, remove it; an added server on or off in an agent's dashboard tabs |
| `GET /prinfo?pr=<owner/repo#n>[&fresh]` | PR bar: `{title (HTML), url, state, author, head, base, review, add, del, files, updated, checks, html}` or `{error}` |
| `GET /prsearch?q=[&mine=1]` | `{prs: [PR], agent, code}` or `{error}` |
| `POST /prhide` `{pr, hide}` | hide or show a PR in "Involving me" |
| `POST /pull` `{repo}` | `git fetch`, then `git merge --ff-only @{u}` |
| `POST /agent` `{kind, name, extra, agent, project, parent, worktree}`, `/shell` `{project}` | new agent chat (`{chat}`) or shell tab (`{term}`); `agent`: which one, else the one in use (Claude, Codex or an ACP agent's id like `opencode-cli`); `kind: root` = in the project's folder; `worktree` (repo tabs): in its own git worktree, else the `[chat] worktrees` default; `parent`: the session of the tab that starts it |
| `POST /agent/report` `{project, from, to, message}` | a child tab's report to its parent (MCP `report_back`): a message to the parent's chat |
| `POST /agent/use` `{agent}` | the active agent |
| `POST /chat/send` `{id, text}`, `/chat/stop` `{id}`, `/chat/unqueue` `{id, index}` | a chat's message (it waits while a turn runs), interrupt the turn, take back a waiting message |
| `POST /chat/answer` `{id, req, allow, always?, text?, answers?}` | answer a permission the agent asks for (`req`: the item's `perm.req`); `answers` {question: option} answers a question; `always`: also what the agent suggests |
| `POST /chat/context` `{id, fresh?}` | how full the chat's context window is and what fills it: `{context: {used, size, percent, categories: [{id, name, tokens, kind (used, deferred, buffer, free)}], files: [{path, type, tokens}]} \| null}`. Claude Code says all of it (its `/context`: the memory files such as CLAUDE.md, skills, tools, messages), asked after every turn; Codex and ACP agents say only `used` and `size`, so `categories` and `files` are empty. `fresh` asks Claude's running process now; null until the agent has said. Kept with the chat |
| `POST /chat/models` `{id, fresh?}` | the models the chat's agent offers this account, for the picker: `{models: [{id, label, efforts, effort, default, note}], error?}`. `efforts`: what it can think at, least first (none: no choice); `effort`: the one it has when none is picked ("" = not said); `default`: the agent's own model. The server keeps a list for 10 minutes per agent (`fresh` asks the agent again); `error` is in the user's words (not signed in, not installed) |
| `POST /chat/model` `{id, model, effort}` | the user's pick (`""` = the agent's own): `model` must be an `id` of the list, an `effort` the model does not take is dropped. Claude takes it at once, the others with the next turn. Kept with the chat |
| `POST /chat/mode` `{id, mode}`, `/chat/rename` `{id, name}`, `/chat/describe` `{id, desc}`, `/chat/close` `{id}` | the permission mode (`default`, `acceptEdits`, `plan`), a chat tab's name and note, end it |
| `POST /term/input` `{id, data, cid}`, `/term/resize` `{id, cols, rows, cid}`, `/term/close`, `/term/rename` `{id, name}`, `/term/redraw` `{id}` | terminal tabs |
| `GET /api/items` | every task (work.items_json) |
| `GET /api/docs` | every page and file (work.docs_json) |
| `GET /api/scopes` | `[scope]`: the projects and their repos (`<slug>`, `<slug>/<repo>`) |
| `GET /kb/doc?path=` | `{html, ...}`, `{text, editable}`, `{embed}` or `{error}` (work.doc_view) |
| `GET /kb/file?path=` | the raw file |
| `GET /api/store` | `{store, conf, homes: {slug: folder}}`: the store saved in Settings, the config's, each open project's folder in it |
| `GET /prompts` | `{prompts: [{name, about, text, custom, file, default}], projects: [{slug, name, path, home, file, text}]}`: the dashboard's prompts and each open project's notes for agents (work.prompts_info) |
| `POST /prompts` `{name, text}`, `/project/notes` `{slug, text}` | save a prompt ("" = the default), a project's notes for agents ("" = none) |
| `GET /flow?project=` | `{name, doc, runs, agents, repos, columns, default, file, fresh}`: a project's chart (flow.json in its store folder: roles, flows of nodes and edges `[from, to, label, port]`, widget places), its runs, what the nodes pick from, and `fresh`, the chart a new project starts with (ext/flow.py) |
| `POST /flow/save` `{project, doc}` | keep the chart whole; answers `{doc}` as kept, or an error toast |
| `GET /flow/models?project=&agent=` | `{models, error?}` for a role's model and effort |
| `POST /flow/run` `{project, flow, node?}`, `/flow/stop` `{project, run}`, `/flow/gate` `{project, run, node, allow}` | run a flow from a trigger node, stop a run, answer a gate that waits |
| `POST /links/add` `{name, url, note}`, `/links/remove` `{own}` | links added in the page |
| `GET /api/side` | `{projects: {slug: path}, repos: {name: path}, open: {tab: view}}`; a tab is a terminal's id (`12`) or a chat's (`c3`) |
| `POST /item/check`, `/item/raw`, `/item/save`, `/item/new`, `/item/status` | tasks |
| `POST /kb/new`, `/kb/upload`, `/kb/remove` | pages and files |
| `POST /store` `{store}` | save the store ("" = the config's) and move the open projects' store folders there |
| `POST /side` `{id, view}` | the side panel view (`tasks`, `notes`, `context` for a chat only, "" = none) of an agent tab: `id` is a shell's id or `c<id>` for a chat |

## Events

`/events` is a server-sent event stream. Each `data` is JSON.

| event | data | when |
|---|---|---|
| `hello` | `{build, web}` | on connect, and when `web/` changes; the page reloads if either differs from `BUILD`/`WEB` |
| `notice` | `{kind, title, body}` | a toast for every page |
| `projects` | `[project]` (as `GET /projects`) | on connect, and when a project is opened, closed or removed |
| `term` | `{id, title, cwd, project, session}` | a shell tab appeared |
| `status` | `{id, path, name, born}` | a shell tab changed (its folder, name) |
| `size` | `{id, cols, rows}` | another page resized a terminal |
| `out` | `{id, b64}` | terminal output (base64) |
| `exit` | `{id, code}` | a terminal's process ended |
| `closed` | `{id}` | a terminal tab is gone |
| `chat` | `{id, project, cwd, agent, title, session, parent, name, desc, st (idle, busy, ask), alive, born, active, model, pick: {model, effort}, ctx: {used, size, percent} or null, mode, modes, queue, items, all}` | a chat tab appeared or changed (`model`: what the agent says it runs on; `pick`: the user's choice, see `/chat/model`): `items` are those changed since the page last heard (the whole chat when `all`); see below |
| `chat_closed` | `{id}` | a chat tab is gone |
| `agent` | `{name}` | the active agent changed |
| `work` | `{}` | task or page files changed on disk |
| `flow` | a run: `{id, project, flow, flow_name, at, ms, state (running, waiting, ok, failed, stopped), trigger, steps: {node: {state (pending, running, waiting, ok, failed, denied, stopped, skipped = not taken), t0, ms, in, out, warn, chat}}, rev}` | a run started or changed |

## Chat items

A chat is a list of items (`dash/transcript.py`); an item with a known `id` replaces the one the page has. Common keys: `id`,
`seq`, `k` (kind). Kinds:

| `k` | keys |
|---|---|
| `user` | `text` |
| `text`, `thinking` | `text`, `live` (still streaming) |
| `tool` | `tool` (its id), `name`, `server` (the MCP server of the tool, null: the agent's own), `input`, `status` (`running`, `ok`, `err`, `denied`, `stopped`), `result`, `perm`, `sub` (steps of a subagent), `sub_last` |
| `note` | `text`, `level` (`info`, `warn`, `err`) |

`perm` is `{req, state (pending, allowed, denied, cancelled), name, sug}`: a permission the agent asks for. A `pending` one waits for
`POST /chat/answer`. Messages that wait for the turn to end are not items: they are `queue` of the `chat` event.
