# dashboard

A local web dashboard for one workspace at a time: coding agent and shell tabs (tmux + xterm.js), a Tasks board (backlog, todo, doing, done), a
Knowledge base page (a wiki of markdown pages linked with `[[page-name]]`, plus uploaded files), git repos, GitHub PRs (changed ones stand out), links, VS Code tabs in containers, and an AI agent setting (the agent for all AI actions, with each agent's state: the Claude account, the local model server with its model, context, start/stop and output).
Python 3.11+ standard library only; xterm.js and gridstack.js are vendored. Runs on macOS and Linux.

## Install and run

```bash
git clone <this repository> dashboard && cd dashboard
./run.sh                          # the hub on port 8765: workspaces at /<name>/, open a folder, stop or remove one
./run.sh [--check] dir [port]     # one workspace on its own
```

Optional: `ln -s "$PWD/run.sh" ~/.local/bin/dashboard` to run it from anywhere. Update with `git pull`, or click the version (commit) next to the workspace name in the header; a running
dashboard restarts itself on the new code.

Needs python 3.11+. Optional: tmux (tabs survive restarts), claude / pi (agent tabs), gh (PR panel), git
(repos panel), docker or podman (VS Code tabs). On first run `run.sh` downloads the terminal fonts (JetBrainsMono and
Hack Nerd Font Mono) into `assets/fonts/` with curl.

The server prints its URL, then one `tmux -L <socket> attach -t <tab>` line per tab (and one per new tab), so tabs stay
reachable from any terminal when the page fails (detach with Ctrl+b d). Ctrl+C stops the server; the tabs keep running
in tmux and come back on the next start.

Tabs are grouped in the bar: pinned first, then one section per type (Agents, Shells, Code; with icons), then
your own groups, each in its own color. Click a section label to fold it (a folded section still shows a dot when a tab in it works or needs you). Drop a tab
onto the middle of another to make a group of the two (or from a tab's right-click menu), drag tabs onto a group, drag a group's label to move it, right-click it to rename or
ungroup. The tab bar folds to icons with states (the panel button left of the health light, or drag its edge narrower than
90 px).
New tabs open from the New tab button below the tabs: an agent session, a shell or VS Code (extensions add choices
through `hooks.newtab`). An agent tab inside a repo has Tasks and Notes buttons on its right edge: they open a panel with that
repo's tasks (search, filter by status) or knowledge base pages; drag its left edge to resize. A task opens in a popup, there and on the Tasks board. The header holds the Ask box for the active agent and, on the right, Board (boards only), Refresh (hover shows
when panels were last updated) and Help. The Settings tab holds the AI agent and the page settings (theme: System, Light or Dark, which the header and tab bar follow; text size and font; terminal look, tab bar, server
restart); each change applies at once and is kept in the browser.

The hub on port 8765 is the only address you open: `/` lists the workspaces, and each workspace is a page under it,
`/<folder name>/` (for example `http://127.0.0.1:8765/myproject/`). Each workspace still runs its own server on a private
port; the hub forwards its page to it and starts it on the first visit. Each workspace keeps its own page settings
(browser storage is kept per page). The shared list is `~/.config/dashboard/workspaces.json` (path and port); logs go to
`~/.local/state/dashboard/`. Click the workspace name in the header to switch, open, stop or remove dashboards. Stopping
a dashboard there also ends its tabs (agents, shells, the local model server) and VS Code containers; Ctrl+C keeps them. `DASHBOARD_HUB_PORT` moves the hub (workspaces get the next free ports).
`run.sh dir [port]` still runs one workspace on its own port, without the hub.

`run.sh` checks python, tmux, the agents (claude, pi), gh login, git, a running docker/podman, the fonts,
the workspace config and the port, then starts `dashboard.py`. `--check` only checks. The page restarts itself when
the code or a config file changes, and tabs survive restarts (tmux).

## Config

Later wins; tables merge, lists are replaced:

1. `defaults.toml` in this repository: every key, with comments
2. `~/.config/dashboard/config.toml`: personal
3. `<workspace>/.dashboard/config.toml`: that workspace (org, links, tmux socket, ...)

`<workspace>/.dashboard/` also holds `tasks/` and `docs/` (Tasks board and Knowledge base items; tasks have `open/` and `done/`, docs are wiki pages and any files; an open task's `status:` line is its board column; each repo has
its own in `repos/<repo>/`, shown apart on the board; the board and the Knowledge base show file changes within seconds, without a reload; all three are symlinks into one shared store, `[work] store`, default `~/Notes/dashboard/<workspace>/`; a folder that does not exist yet is created there and linked; move existing ones by hand), `icons/`
(favicons for links; `vendor/icons` has github, jira, confluence, aws) and `state.json` (the agent picked in the page, the side panel of each repo agent tab). Workspace specifics belong there, never in this repository.

On start, a workspace that is not a git repo and has no `AGENTS.md`, `CLAUDE.md` or `.dashboard/AGENTS.md` gets
`.dashboard/AGENTS.md` from `templates/AGENTS.md` (rules for any model or harness: scope, minimal changes, read-only repos,
tasks and the knowledge base, the dashboard config). Agent tabs get the dashboard's MCP server (`dashboard.py --mcp <workspace>`, `dash/mcp.py`, actions in `dash/notes.py`:
claude through `--mcp-config`, pi through `templates/pi-mcp.ts`; for that run only, your own MCP config is not changed). Its
tools write tasks and pages in the same format the Tasks board and Knowledge base page use, and `check` with `fix` repairs
dates, status lines, missing task numbers (`id:`, like a ticket number: unique in the workspace) and links from `home`. It is the workspace's own after that and is never overwritten. It stays
out of the folder, so agent tabs get it in their system prompt (claude `--append-system-prompt-file`, pi
`--append-system-prompt`); agents started outside the dashboard do not see it.

## Boards

Dashboard and any boards you add are fixed tabs holding a grid of panels, like Grafana dashboards. A panel shows
one data source (an extension's `SOURCES`) with a visualization (list, table, HTML, or the extension's own) and its
options. Drag a panel by its title bar, resize it from an edge; its ⋯ menu edits the title, visualization, refresh
interval and options, duplicates, views or removes it. The header Board button adds panels and
creates, renames, resets or deletes boards. Boards are saved in `<workspace>/.dashboard/boards.json` (gridstack.js is
vendored for the grid).

## Extensions

Each feature is a Python file in `dash/ext/` with its CSS and JS in `web/<name>.css` and `web/<name>.js`, enabled by the `extensions` list. Agents are
extensions too (`claude`, `pi`): each defines a `core.Agent`, and Settings → AI agent picks the one every AI button uses. An agent's `mcp` function lists its MCP servers (`claude mcp list`, `pi mcp list --json`); the MCP servers panel (`ai.mcp`) shows them in one row per installed agent. `dash/ext/__init__.py` lists what an extension can define. Core: `dash/core.py` (server, config,
hooks, self-reload) and `dash/page.py` (page shell and constants; its CSS and JS are `web/page.css`, `page.js`, `board.js`, `end.js`). A change in `dash/` restarts the server; a change in `web/` only reloads open pages. `web/API.md` lists the routes, panel data and events the page uses. To try a UI copy against the same server, set `[ui] dir` to its folder; files it lacks come from `web/`.

## AI agent

The first section of the Settings tab. Picks the agent for the Ask box, the task and page buttons and new agent tabs
(switching to Claude stops this dashboard's model server). Each agent's card shows its state: Claude ready or not logged
in (`claude auth status`), the local server running or stopped with its model. The selected agent's settings open in a
card below: "Dashboard tools" (on by default: new tabs of that agent get the dashboard's MCP server), then the Claude
account (email, org, plan, login end) or the server (state, what to do next, model, context, address). Other agents use a local
OpenAI-compatible model server, one per machine on port 9932, served as model `local-model`. The server is a command and
its arguments (folded under "Command and arguments"); presets per os are `[ai] macos` / `linux` (`{cmd, args}`, none by
default: set them in `~/.config/dashboard/config.toml`), listed by name, else by model and context; picking one saves
it, and saving restarts a running server. "Edit presets" adds (from the current command), renames, changes and deletes
them; once saved there, that list replaces the config's. The server output is folded and opens on a start. pi's card
also has pi options for new pi tabs: the thinking levels the model takes (over `[pi] thinking`), a default level
(`--thinking`) and extra arguments. A `-c`, `--ctx-size` or
`--max-model-len` in the arguments also sets the agents' context window. Agent tabs started from the
dashboard get the server as their provider, with the context window: pi through `templates/pi-dashboard.ts` (provider
`dashboard`). Its own config files are not changed; a tab picks up new settings when it starts. `[pi]` in the config adds
to that: `args` (flags of every tab), `model` (merged into pi's model definition) and `thinking` (the reasoning efforts the
server takes; pi hides the rest).
Settings are machine-wide, in `~/.local/state/dashboard/ai.json`. The server runs in a hidden tmux tab of the dashboard
that started it, with its output in the section; other dashboards only see that it runs.

