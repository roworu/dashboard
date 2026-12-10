# dashboard

A local web dashboard for one workspace at a time: coding agent and shell tabs (tmux + xterm.js), a Tasks board (backlog, todo, doing, done), a
Knowledge base page (a wiki of markdown pages linked with `[[page-name]]`, plus uploaded files), git repos, GitHub PRs (changed ones stand out), links, VS Code tabs in containers, and an AI agent setting (the agent for all AI actions, with each agent's state: the Claude account, the local model server with its model, context, start/stop and output).
Python 3.11+ standard library only; xterm.js is vendored. Runs on macOS and Linux.

## Install and run

```bash
git clone <this repository> dashboard && cd dashboard
./run.sh                          # the hub on port 8765: workspaces at /<name>/, open a folder, stop or remove one
./run.sh [--check] dir [port]     # one workspace on its own
```

Optional: `ln -s "$PWD/run.sh" ~/.local/bin/dashboard` to run it from anywhere. Update with `git pull`, or click Update under Settings → Dashboard version; a running
dashboard restarts itself on the new code.

Needs python 3.11+. Optional: tmux (tabs survive restarts), claude / pi (agent tabs), gh (PRs view), git
(Repos view), docker or podman (VS Code tabs). On first run `run.sh` downloads the terminal fonts (JetBrainsMono and
Hack Nerd Font Mono) into `assets/fonts/` with curl.

The server prints its URL, then one `tmux -L <socket> attach -t <tab>` line per tab (and one per new tab), so tabs stay
reachable from any terminal when the page fails (detach with Ctrl+b d). Ctrl+C stops the server; the tabs keep running
in tmux and come back on the next start.

The page has a bar on top and a tab column on the left, and shows one view or tab at a time. The bar holds the
workspace name (click it to switch, open or stop dashboards), the views (Repos, PRs, Tasks, Pages, Links, MCP; extensions
add more), Refresh and Settings. The left column holds the new tab buttons (agent, shell, VS Code) and the tabs; a tab
shows its state (working, needs you), and the favicon gets a dot when a tab needs you. The × on a tab closes it; right-click a tab to pin or
rename it. Ctrl+Alt+1..9 (Option+1..9 on a Mac) opens the Nth tab. An agent tab has Tasks and Notes switches at its right edge: they open a side panel with the tasks or
knowledge base pages of its repo or the workspace. Settings has two panes, like macOS and KDE Plasma settings: the sections on the left (AI agent,
Appearance with the theme: System, Light or Dark, Terminal, VS Code, About with the dashboard version, Update, Restart
and the keys), the picked one on the right, its rows in rounded groups. Page settings, and the picked section, are kept in the browser.

The hub on port 8765 is the only address you open: `/` lists the workspaces, and each workspace is a page under it,
`/<folder name>/` (for example `http://127.0.0.1:8765/myproject/`). Each workspace still runs its own server on a private
port; the hub forwards its page to it and starts it on the first visit. Each workspace keeps its own page settings
(browser storage is kept per page). The shared list is `~/.config/dashboard/workspaces.json` (path and port); logs go to
`~/.local/state/dashboard/`. The workspace name (or Settings → Dashboards) switches, opens, stops or removes dashboards. Stopping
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
its own in `repos/<repo>/`, shown apart on the board; the board and the Knowledge base show file changes within seconds, without a reload; all three are symlinks into one shared store, `[work] store` or Settings → Storage, default `~/Notes/dashboard/<workspace>/`; a folder that does not exist yet is created there and linked; a changed store moves the linked folders along; move real folders by hand; put the store in a synced folder (Syncthing, Nextcloud, git) and a workspace with the same folder name shares its tasks and pages between machines; two machines that add a task before they sync can give it the same number), `icons/`
(favicons for links; `vendor/icons` has github, jira, confluence, aws) and `state.json` (the agent picked in the page, the side panel of each repo agent tab). Workspace specifics belong there, never in this repository.

Move to a synced store (from one store per machine):

1. On the machine with the most data: Settings → Storage, put the synced folder (say `~/Sync/dashboard`), Save. Its folders move there. The old `.workspace` mark (a bare path) becomes `<host> <path>` on its own at start.
2. Wait for the sync. On the other machine, check that its workspace folder has the same name, then do the same in Settings. If the synced store already has a folder, it wins: the local one stays in the old store.
3. Copy what you want to keep from the old store (`~/Notes/dashboard/<workspace>/`) into the synced one by hand. Then run `check`: for a task with a number that another task also has, delete its `id:` line and run `check` with fix to give it a new number.
4. Folders that are not links yet (a workspace from before the store): stop the dashboard, move `.dashboard/tasks`, `docs` and `repos` into `<store>/<workspace>/`, then start it. It links them.

On start, a workspace that is not a git repo and has no `AGENTS.md`, `CLAUDE.md` or `.dashboard/AGENTS.md` gets
`.dashboard/AGENTS.md` from `templates/AGENTS.md` (rules for any model or harness: scope, minimal changes, read-only repos,
tasks and the knowledge base, the dashboard config). Agent tabs get the dashboard's MCP server (`dashboard.py --mcp <workspace>`, `dash/mcp.py`, actions in `dash/notes.py`:
claude through `--mcp-config`, pi through `templates/pi-mcp.ts`; for that run only, your own MCP config is not changed). Its
tools write tasks and pages in the same format the Tasks board and Knowledge base page use, and `check` with `fix` repairs
dates, status lines, missing task numbers (`id:`, like a ticket number: unique in the workspace) and links from `home`. It is the workspace's own after that and is never overwritten. It stays
out of the folder, so agent tabs get it in their system prompt (claude `--append-system-prompt-file`, pi
`--append-system-prompt`); agents started outside the dashboard do not see it.

## Extensions

Each feature is a Python file in `dash/ext/` with its CSS and JS in `web/<name>.css` and `web/<name>.js`, enabled by the
`extensions` list. Agents are extensions too (`claude`, `pi`): each defines a `core.Agent`, and Settings → AI agent picks
the one every AI button uses. An agent's `mcp` function lists its MCP servers (`claude mcp list`, `pi mcp list --json`);
the MCP view shows them. `dash/ext/__init__.py` lists what an extension can define. Core: `dash/core.py` (server, config,
hooks, self-reload) and `dash/page.py` (fills `web/index.html` with the page constants, vendor scripts and the files of
`web/`: `page.css`, `page.js`, the extensions' files, `end.js`). A change in `dash/` restarts the server; a change in
`web/` only reloads open pages. `web/API.md` lists the routes, view data and events the page uses. To try a UI copy
against the same server, set `[ui] dir` to its folder; files it lacks come from `web/`.

## AI agent

The first section of Settings. Picks the agent for the task and page buttons and new agent tabs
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


## VS Code

The VS Code button opens a folder in openvscode-server, in a docker or podman container per folder, shown in a tab. The
image is built on first use from `templates/vscode.Containerfile`: openvscode-server with git, ssh, gh, uv, make and the
`[vscode] packages`; a change to either builds it again. The editor's home (settings, extensions) is the named volume
`[vscode] volume`. Commits use the host's `user.name`/`user.email` for that folder. As `[vscode]` allows, the container
gets the host's ssh agent (`ssh_agent`; on macOS Docker Desktop, or `colima start --ssh-agent`; not podman machine),
`~/.ssh/known_hosts` (`known_hosts`), `~/.gitconfig` and `~/.config/git/` read-only (`gitconfig`; path-based includes
do not match inside, and host-only helpers or signing programs fail there) and, off by default, a `GH_TOKEN` from
`gh auth token` (`gh_token`; gh and git over https to github.com). Each start adds missing keys to the editor's
settings: follow the system light/dark mode, AI features off, no command center or layout buttons; keys already there
stay. Each folder gets the same port on each start when it is free, so the browser keeps the editor's layout.
Settings → VS Code changes the switches, the packages and the editor settings (`[vscode.editor]`) in the page; it
saves them in `~/.local/state/dashboard/vscode.json` (for every workspace on this machine, like the image and the volume),
over the config. Reset goes back to the config. New VS Code tabs use them.
