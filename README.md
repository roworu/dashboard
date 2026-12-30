# dashboard

A local web dashboard for your projects (folders) on one page: coding agents as chats (Claude Code, Codex and any agent that speaks the Agent Client Protocol; no terminal) and shell tabs (tmux + xterm.js), a Tasks board (backlog, todo, doing, done), a
Knowledge base page (a wiki of markdown pages linked with `[[page-name]]`, plus uploaded files), git repos, GitHub PRs (changed ones stand out), links, and an AI agent setting (the agent for all AI actions, with each agent's state and command line: env vars, program, flags).
Python 3.11+ standard library only; xterm.js is vendored. Runs on macOS and Linux.

## Install and run

```bash
git clone <this repository> dashboard && cd dashboard
./run.sh [--check] [dir] [port]   # the dashboard on port 8765 with your open projects; dir is opened as one
```

Optional: `ln -s "$PWD/run.sh" ~/.local/bin/dashboard` to run it from anywhere. Update with `git pull`, or click Update under Settings → Dashboard version; a running
dashboard restarts itself on the new code.

Needs python 3.11+ and tmux (shell tabs run in it, so they survive restarts). Optional: claude / codex / an ACP agent like opencode (agent chats), gh (PRs view), git
(Repos view). On first run `run.sh` downloads the terminal fonts (JetBrainsMono and
Hack Nerd Font Mono) into `assets/fonts/` with curl.

The server prints its URL, then one `tmux -L <socket> attach -t <tab>` line per shell tab (and one per new one), so they stay
reachable from any terminal when the page fails (detach with Ctrl+b d). Ctrl+C stops the server; the terminal tabs keep running
in tmux and come back on the next start. A Claude chat ends with the server and continues on the next message (below).

The page has a bar on top and a column on the left, and shows one view or tab at a time. The bar holds the views (Repos,
PRs, Tasks, Pages, Links, MCP; extensions add more) and Settings; the views show every open project. The button on the left folds the left column to a
rail of tab icons with their status dots. The left column lists the open projects, each with its tabs under it; it scrolls with the mouse wheel. Click a project's name to
fold or unfold it (kept in the browser); its header has buttons for a new agent and shell tab, and its ⋯ menu adds VS
Code, Close (ends its tabs, editors and hides it) and Remove (also takes it off the list; its files stay). "Open project"
at the bottom opens the system's folder picker (macOS, zenity, kdialog, or the desktop portal over gdbus; without one it
asks for a path) and opens the folder as a project, or reopens a closed one. A tab shows its state (working, needs you), and the
favicon is only a status dot: blue when a tab asks you, amber while one works, gray when all are idle. The × on a tab closes it; right-click a tab to pin or rename it. Ctrl+Alt+1..9
(Option+1..9 on a Mac) opens the Nth tab. An agent chat has Tasks, Notes and Context switches at its right edge: they open a side
panel with the tasks or knowledge base pages of its repo or project, or how full the agent's context window is (the Context switch is a
ring that fills as it does, and turns amber, then red, near the limit). Claude Code says what fills it as `/context` does (system prompt, tools,
memory files such as CLAUDE.md with the files listed and their tokens, skills, messages), asked after every turn; Codex and ACP agents say the
total only. It is kept with the chat. Settings has two panes, like macOS and KDE Plasma
settings: the sections on the left (AI agent, Appearance with the theme: System, Light or Dark, Terminal,
Storage, Prompts, About with the dashboard version, Update, Restart and the keys), the picked one on the right, its rows in
rounded groups. Page settings, and the picked section, are kept in the browser.

One server on port 8765 (`DASHBOARD_PORT` moves it) serves every project. The list of projects is
`~/.config/dashboard/projects.json` (path, slug, open). A
project's slug is its folder name (`-2`, `-3` when taken); paths of its tasks and pages in the page and the API start
with it (`myproject/tasks/...`, a path in its store folder). Each project's terminal tabs run on their own tmux socket, `dashboard-<slug>`, so
closing one ends only its tabs. Ctrl+C or SIGTERM stops the server and keeps every terminal tab.

`run.sh` checks python, tmux, the agents (claude, codex, opencode, ...), gh login, git, the fonts,
the config and the port, then starts `dashboard.py`. `--check` only checks. The page restarts itself when
the code or a config file changes, and terminal tabs survive restarts (tmux); chats continue on their next message.

## Config

Later wins; tables merge, lists are replaced. Every project shares it:

1. `defaults.toml` in this repository: every key, with comments
2. `~/.config/dashboard/config.toml`: yours (org, links, ...); `~/.config/dashboard/icons/` holds link favicons

Nothing of the dashboard goes into a project's folder. Its data lives in its store folder, `<store>/<project folder name>/`
(`[work] store` or Settings → Storage, default `~/Notes/dashboard`; `""` = `~/.config/dashboard/store`): `tasks/` and `docs/` (Tasks board and Knowledge base items; tasks have `open/` and `done/`, docs are wiki pages and any files; an open task's `status:` line is its board column; each repo has
its own in `repos/<repo>/`, shown apart on the board; the board and the Knowledge base show file changes within seconds, without a reload) and the project's optional notes for agents, `agent-notes.md` (below). A changed store moves the open projects' folders along. Put the store in a synced folder (Syncthing, Nextcloud, git) and a project with the same folder name shares its tasks and pages between machines; two machines that add a task before they sync can give it the same number. The store also holds the prompts edited in Settings (`prompts/`) and the links added in the page (`links.json`). Task numbers are unique in a project. Project specifics belong there, never in this repository. Choices made in the page (the agent, hidden PRs, side panels) are kept in `~/.local/state/dashboard/state.json`.

Every agent tab gets the main prompt (the `AGENTS.md` prompt: what the dashboard is and how to use it, for any model or
harness: scope, minimal changes, read-only repos, tasks and the knowledge base, the dashboard config). A project can add
notes for its agents (its own facts: team, systems, links), written in Settings → Projects or from its ⋯ menu (Notes for
agents) and kept in its store folder as `agent-notes.md`; they go below the main prompt. At each start the two are written
into `~/.local/state/dashboard/agent-prompts/<project>.md` and given to the agent (Claude by `--append-system-prompt-file`, Codex as its developer instructions, an ACP agent in front of the
chat's first message), so nothing is put in the project folder and edits reach the next chat; agents started outside
the dashboard do not see it. Agent chats get the dashboard's MCP server (`dashboard.py --mcp <project folder>`, `dash/mcp.py`, actions in `dash/notes.py`:
as an MCP server of the agent's session, for that run only: your own MCP config is not changed). Its
tools write tasks and pages in the same format the Tasks board and Knowledge base page use, and `check` with `fix` repairs
dates, status lines, missing task numbers (`id:`, like a ticket number: unique in the project) and links from `home`.

## Agents as chats

Coding agents run without a terminal, the way [Void](https://github.com/voideditor/void) runs them (its `docs/README_api.md`): the
user's own program, signed in as the user is, in the project's folder, with the dashboard's system prompt and tools, and what it
says and does drawn by the page (`web/chat.js`): normal text with markdown, a card per tool call (the command, a diff of an edit, the
output), and the permissions it asks for as buttons (Allow, Always where the agent offers it, Deny; its questions as options). A
tab's state (working, asks you, idle) is what the agent says, not read from a screen. Enter sends, Shift+Enter adds a line; a
message sent while the agent works waits under the chat and goes out when its turn ends (× takes it back); Stop interrupts the turn.

| agent | how it is spoken to (`dash/agents/`) | signs in with |
|---|---|---|
| Claude Code | `claude -p`, stream-json in and out (the SDK's transport), one process for all the turns of a chat. The menu under the box is what it asks before a tool: Ask first, Accept edits, Plan only | `claude auth login` |
| Codex | `codex app-server` (JSON-RPC), one per turn, its thread goes on; its edits and commands ask first | `codex login` |
| any ACP agent: OpenCode, Gemini CLI, GitHub Copilot, Cursor, goose, Kimi, Qwen, Kiro, Cline, ... (the table is `dash/agents/acp.py`, Void's) | the Agent Client Protocol (JSON-RPC), one server per turn, its session goes on | its own login (Settings says which command) |

Every adapter reports through the same events (`dash/transcript.py`), so a new one is one file. The dashboard never sees an agent's
credentials: it runs the program you have installed (found on `PATH`, or in `[agents] extra_path`) and uses your plan and settings
(for Claude, your own `~/.claude` settings, allow rules and hooks apply; the dashboard's own tools run without asking, everything
else the agent's way). Settings → AI agent lists Claude, Codex and every ACP agent it finds installed, and picks the one the
buttons start; "Command" there sets env vars, program and flags for an agent's program.

A chat is kept in `~/.local/state/dashboard/chats/<project>/` (mode 600): its items and the agent's session id, so after a
restart the tab is as it was and the next message continues the agent's session. A turn running at a restart is cut off, and the
chat says so. A chat that is closed is gone from the dashboard; the agent keeps its own record of the session.
Tabs another tab starts (MCP `tab_new`) report back (`report_back`) as a message to the chat of their parent.
A **New** line (orange, as in Void) marks what the agent said while you were away: coming back to a chat tab, or to the page, draws it above the first
thing that came since, until you leave again. It is kept in the browser, so a reload does not lose it.
Under the chat's box are the **model** and, for a model that can think harder or less, the **effort**: both menus are what the agent
lists for your account (Claude: its own list; Codex: `model/list`; ACP agents: what a session of theirs offers). Nothing picked is the
agent's own choice. Claude takes a pick at once (even mid-turn, in the same process); Codex and ACP agents take it with the next
turn. A pick is kept with the chat. An ACP agent says the efforts only for the model its session is on, so another model's show once
a turn has run on it.
Not in a chat yet: slash commands, images and steering a turn as it goes (messages wait for its end). To use an agent's own
terminal UI, run it in a shell tab.

## Prompts

The dashboard's prompts, the same for every project, are files in `<store>/prompts/`: `AGENTS.md` (the main prompt;
`$name`, `$home` and other `$words` are filled in per project), `task.md`, `doc.md` and `pr.md` (the first message of a
task's, a page's and a PR's agent tab). The defaults are in `prompts/` of this repository; they are copied to the store
when missing, and again when a default changes and the copy was not edited. Settings → Prompts edits them (Default puts
back the repository's text). Settings → Projects holds each project's own notes for its agents (above).

## Flow

Each project has a Flow tab (the Flow button in its header): one chart of its agents, prompts and automations, saved in
`<store>/<project>/flow.json`. Flows are nodes joined by edges: a trigger (Run, a task moving into a column, or a time of
day), prompts (text added to the message of the agent they join), agent steps (a role: agent, model, effort, permission mode,
folder, prompt and MCP servers; each runs as a chat you can open), gates (the run waits for Allow or Deny) and actions (new
task, move a task, new page, toast). A step may use `{{trigger.task.title}}`, `{{prev.text}}` or `{{<node id>.text}}`. Logic and data work as in n8n: an If takes its true or false output by comparisons, a Switch takes the output of the first case that fits (or else), a Set makes an object of named fields; a branch not taken is dimmed and a node where branches meet runs once. Any text field takes `{{ expression }}` (`trigger.json.n`, `prev.json.title`, `lower(x)`, `re_find(...)`): the `{}` button lists the data the field can read, from the run shown. Select a node after a run to see its Input and Output. A node runs when
an edge into it carries data. Widgets on the same chart (cards: the Widgets button shows, hides and tidies them, two columns left of the nodes) change what Settings and the
project's views change, through the same routes: the prompts (a picker over `AGENTS.md`, `task.md` and the others), the project's notes, the default
agent and its command, the MCP servers, the storage, the agent tab, terminal and appearance options of this browser, the project's tasks, pages,
agent chats (open, close, new), links, and the project's folders and actions. The last 30 runs are kept in
`~/.local/state/dashboard/flows/`.

## Links

The Links view shows `[links] items` from the config, then the links added in the page (Add link; × removes one), kept in
`<store>/links.json`.

## Extensions

Each feature is a Python file in `dash/ext/` with its CSS and JS in `web/<name>.css` and `web/<name>.js`, enabled by the
`extensions` list. Agents are extensions too (`claude`, `codex`, `acp`): each defines a `core.Agent` (or a list of them) with the adapter that runs its
chats, and Settings → AI agent picks the one every AI button uses. An agent's `mcp` function lists its MCP servers (`claude mcp list`);
the MCP view shows them, sorted, with each one's state and command; it shows the last lists at once (kept in
`~/.local/state/dashboard/mcp.json`) and asks the agents again in the background when they are 5 minutes old, or on
Check now. The agents' own servers are only listed. The dashboard's servers reach its tabs by flag per new tab, so the
agents' own MCP config is not changed:
- "Added by the dashboard": the built-in server, and servers you add (a name and a command: env vars, program and args, over several lines if you like,
  e.g. `docker run -i --rm ghcr.io/yctimlin/mcp_excalidraw:latest`, or an `https://…/mcp` URL; Edit puts one back in the
  form, and Add with the same name replaces it). Every agent gets them as MCP servers of its session.
- In each agent's list, a checkbox on the dashboard's servers turns one on or off in that agent's new tabs (the
  built-in one is "Dashboard tools" in Settings).
Added servers and the ones turned off are machine-wide, in `~/.local/state/dashboard/ai.json` (`mcp`, `mcp_hidden`). `dash/ext/__init__.py` lists what an extension can define. Core: `dash/core.py` (server, config,
hooks, self-reload) and `dash/page.py` (fills `web/index.html` with the page constants, vendor scripts and the files of
`web/`: `page.css`, `page.js`, the extensions' files, `end.js`). A change in `dash/` restarts the server; a change in
`web/` only reloads open pages. `web/API.md` lists the routes, view data and events the page uses. To try a UI copy
against the same server, set `[ui] dir` to its folder; files it lacks come from `web/`.

## AI agent

The first section of Settings. Picks the agent for the task and page buttons and new agent tabs. Each agent's card
shows its state: Claude ready or not logged in (`claude auth status`), others ready once installed (Settings names the command that signs one in). The selected agent's
settings open in a card below: "Dashboard tools" (on by default: new tabs of that agent get the dashboard's MCP server),
"Command", then the Claude logins. A login is a folder for Claude's sign-in (`CLAUDE_CONFIG_DIR`, default `~/.claude-<name>`); "Default"
is Claude's own. Add one, sign in once in a shell tab (`CLAUDE_CONFIG_DIR=<folder> claude auth login`), then its switch makes new Claude
tabs use it (open tabs keep theirs). Each login shows its account (email, org, plan). The list is in `ai.json` too.
"Command" is one line for the agent's new tabs: env vars, the program (a path or a leading `~` works) and its flags,
e.g. `DISABLE_TELEMETRY=1 claude --model opus`. The dashboard adds its own flags after it; empty runs the plain program. A model
picked under the chat's box goes after it (and wins); with none picked, the command's own `--model` stands. Providers are set in each
agent's own settings, not here. Commands are machine-wide, in
`~/.local/state/dashboard/ai.json`; a tab picks up a new one when it starts.
