# dashboard

A local web dashboard for your projects (folders) on one page: coding agent and shell tabs (tmux + xterm.js), a Tasks board (backlog, todo, doing, done), a
Knowledge base page (a wiki of markdown pages linked with `[[page-name]]`, plus uploaded files), git repos, GitHub PRs (changed ones stand out), links, VS Code tabs in containers, and an AI agent setting (the agent for all AI actions, with each agent's state: the Claude account, the local model server with its model, context, start/stop and output).
Python 3.11+ standard library only; xterm.js is vendored. Runs on macOS and Linux.

## Install and run

```bash
git clone <this repository> dashboard && cd dashboard
./run.sh [--check] [dir] [port]   # the dashboard on port 8765 with your open projects; dir is opened as one
```

Optional: `ln -s "$PWD/run.sh" ~/.local/bin/dashboard` to run it from anywhere. Update with `git pull`, or click Update under Settings → Dashboard version; a running
dashboard restarts itself on the new code.

Needs python 3.11+. Optional: tmux (tabs survive restarts), claude / pi (agent tabs), gh (PRs view), git
(Repos view), docker or podman (VS Code tabs). On first run `run.sh` downloads the terminal fonts (JetBrainsMono and
Hack Nerd Font Mono) into `assets/fonts/` with curl.

The server prints its URL, then one `tmux -L <socket> attach -t <tab>` line per tab (and one per new tab), so tabs stay
reachable from any terminal when the page fails (detach with Ctrl+b d). Ctrl+C stops the server; the tabs keep running
in tmux and come back on the next start.

The page has a bar on top and a column on the left, and shows one view or tab at a time. The bar holds the views (Repos,
PRs, Tasks, Pages, Links, MCP; extensions add more), a search box (views, tabs and the text of their chats, repos, PRs,
tasks and pages) and Settings; the views show every open project. The button on the left folds the left column to a
rail of tab icons with their status dots. The left column lists the open projects, each with its tabs under it; it scrolls with the mouse wheel. Click a project's name to
fold or unfold it (kept in the browser); its header has buttons for a new agent and shell tab, and its ⋯ menu adds VS
Code, Close (ends its tabs, editors and hides it) and Remove (also takes it off the list; its files stay). "Open project"
at the bottom opens the system's folder picker (macOS, zenity, kdialog, or the desktop portal over gdbus; without one it
asks for a path) and opens the folder as a project, or reopens a closed one. A tab shows its state (working, needs you), and the
favicon gets a dot when a tab needs you. The × on a tab closes it; right-click a tab to pin or rename it. Ctrl+Alt+1..9
(Option+1..9 on a Mac) opens the Nth tab. An agent tab has Tasks and Notes switches at its right edge: they open a side
panel with the tasks or knowledge base pages of its repo or project. Settings has two panes, like macOS and KDE Plasma
settings: the sections on the left (AI agent, Appearance with the theme: System, Light or Dark, Terminal, VS Code,
Storage, Prompts, About with the dashboard version, Update, Restart and the keys), the picked one on the right, its rows in
rounded groups. Page settings, and the picked section, are kept in the browser.

One server on port 8765 (`DASHBOARD_PORT` moves it) serves every project. The list of projects is
`~/.config/dashboard/projects.json` (path, slug, open); the first start takes over the old `workspaces.json` list. A
project's slug is its folder name (`-2`, `-3` when taken); paths of its tasks and pages in the page and the API start
with it (`myproject/tasks/...`, a path in its store folder). Each project's tabs run on their own tmux socket, `dashboard-<slug>`, so
closing one ends only its tabs. Ctrl+C or SIGTERM stops the server and keeps every tab. Logs of earlier versions were
in `~/.local/state/dashboard/`.

`run.sh` checks python, tmux, the agents (claude, pi), gh login, git, a running docker/podman, the fonts,
the config and the port, then starts `dashboard.py`. `--check` only checks. The page restarts itself when
the code or a config file changes, and tabs survive restarts (tmux).

## Config

Later wins; tables merge, lists are replaced. Every project shares it:

1. `defaults.toml` in this repository: every key, with comments
2. `~/.config/dashboard/config.toml`: yours (org, links, ...); `~/.config/dashboard/icons/` holds link favicons

Nothing of the dashboard goes into a project's folder. Its data lives in its store folder, `<store>/<project folder name>/`
(`[work] store` or Settings → Storage, default `~/Notes/dashboard`; `""` = `~/.config/dashboard/store`): `tasks/` and `docs/` (Tasks board and Knowledge base items; tasks have `open/` and `done/`, docs are wiki pages and any files; an open task's `status:` line is its board column; each repo has
its own in `repos/<repo>/`, shown apart on the board; the board and the Knowledge base show file changes within seconds, without a reload) and the project's optional notes for agents, `agent-notes.md` (below). A changed store moves the open projects' folders along. Put the store in a synced folder (Syncthing, Nextcloud, git) and a project with the same folder name shares its tasks and pages between machines; two machines that add a task before they sync can give it the same number. A project an older version set up has `<project>/.dashboard/` (folders or links into the store): on open its tasks, docs, repos and `AGENTS.md` move into the store folder, and the folder goes when nothing else is in it. The store also holds the prompts edited in Settings (`prompts/`) and the links added in the page (`links.json`). Task numbers are unique in a project. Project specifics belong there, never in this repository. Choices made in the page (the agent, hidden PRs, side panels) are kept in `~/.local/state/dashboard/state.json`.

Every agent tab gets the main prompt (the `AGENTS.md` prompt: what the dashboard is and how to use it, for any model or
harness: scope, minimal changes, read-only repos, tasks and the knowledge base, the dashboard config). A project can add
notes for its agents (its own facts: team, systems, links), written in Settings → Projects or from its ⋯ menu (Notes for
agents) and kept in its store folder as `agent-notes.md`; they go below the main prompt. At each start the two are written
into `~/.local/state/dashboard/agent-prompts/<project>.md` and passed by flag (claude `--append-system-prompt-file`, pi
`--append-system-prompt`), so nothing is put in the project folder and edits reach the next tab; agents started outside
the dashboard do not see it. Agent tabs get the dashboard's MCP server (`dashboard.py --mcp <project folder>`, `dash/mcp.py`, actions in `dash/notes.py`:
claude through `--mcp-config`, pi through `templates/pi-mcp.ts`; for that run only, your own MCP config is not changed). Its
tools write tasks and pages in the same format the Tasks board and Knowledge base page use, and `check` with `fix` repairs
dates, status lines, missing task numbers (`id:`, like a ticket number: unique in the project) and links from `home`.

## Prompts

The dashboard's prompts, the same for every project, are files in `<store>/prompts/`: `AGENTS.md` (the main prompt;
`$name`, `$home` and other `$words` are filled in per project), `task.md`, `doc.md` and `pr.md` (the first message of a
task's, a page's and a PR's agent tab). The defaults are in `prompts/` of this repository; they are copied to the store
when missing, and again when a default changes and the copy was not edited. Settings → Prompts edits them (Default puts
back the repository's text). Settings → Projects holds each project's own notes for its agents (above).

## Links

The Links view shows `[links] items` from the config, then the links added in the page (Add link; × removes one), kept in
`<store>/links.json`.

## Extensions

Each feature is a Python file in `dash/ext/` with its CSS and JS in `web/<name>.css` and `web/<name>.js`, enabled by the
`extensions` list. Agents are extensions too (`claude`, `pi`): each defines a `core.Agent`, and Settings → AI agent picks
the one every AI button uses. An agent's `mcp` function lists its MCP servers (`claude mcp list`, `pi mcp list --json`);
the MCP view shows them, sorted, with each one's state and command; it shows the last lists at once (kept in
`~/.local/state/dashboard/mcp.json`) and asks the agents again in the background when they are 5 minutes old, or on
Check now. `dash/ext/__init__.py` lists what an extension can define. Core: `dash/core.py` (server, config,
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
saves them in `~/.local/state/dashboard/vscode.json` (for every project on this machine, like the image and the volume),
over the config. Reset goes back to the config. New VS Code tabs use them.
