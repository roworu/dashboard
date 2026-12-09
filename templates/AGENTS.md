# $name workspace

This folder is a workspace with a local dashboard (`dashboard`): a web page with agent and shell tabs (tmux), a Tasks board, a Knowledge base (a wiki of pages and files), repos, PRs and more. You may run in one of its tabs. Any model or harness may read this file, so it assumes no hooks or slash commands: do each step yourself.

## Scope

- Root session: your working folder is this workspace (not inside a repo). You organize work: tasks, the knowledge base, planning, reading code and tickets.
- Repo session: your working folder is inside a repo ($repos). Follow that repo's own `AGENTS.md` or `CLAUDE.md`. The read-only and no-commit rules for repos below do not apply there; the rest does.

## Rules

- Do what is asked with the least code and words that fully solve it. Reply with the change and a one-line summary. Ask only when you are blocked.
- Make the smallest change. Read the relevant code, its callers and tests first. Keep behavior and style. No unrelated refactors, new abstractions, error handling, tests, docs or config unless asked.
- Type-hint the functions you write or change. Public functions get a one-line docstring. Comment only a why that is not obvious.
- Use simple words and short sentences.
- Review and trim your diff, then run the relevant existing tests. If they fail or you skipped them, say so.
- Commit or push only when asked. No AI attribution lines (`Co-Authored-By`, "Generated with") in commits or PR bodies.
- Ask before you post anything outward (PR, issue or ticket comments, chat, email), and say what you will post.
- Never print, copy or commit secrets (`.env*`, `.secrets/`, `*.age`, lines with keys or passwords).

## Repos

- $repos_line
- To change a repo, the user starts an agent tab inside it (the repo's agent button on the dashboard).

## Tools

Write tasks and knowledge base pages with `$tool` (`--help` on any command lists its options):

- `task list [--repo R] [--all]`: open tasks with their numbers (`--all`: done ones too)
- `task new "Title" [--repo R] [--status backlog|todo|doing] [--tags a,b] --body "- [ ] step"`: prints its number and path
- `task status 12|PATH backlog|todo|doing|done`: done moves it to `done/` and fixes links to it
- `note list [--repo R]`: pages and the line that says what each is about
- `note new "Title" [--repo R] [--tags a,b] --body "One line: what the page is about."`: links it from `home`, prints the path
- `check [--fix]`: finds format problems in all tasks and pages; `--fix` repairs dates, status lines, missing task numbers and links from `home`

`--body -` reads stdin. `--repo` takes a repo name: a repo session uses its repo's tasks and pages; a root session uses the workspace's. Edit a task or page as a plain file, then run `check --fix`.

## Tasks

One file per piece of work. The Tasks board shows them. Each task has a number, unique in the workspace, like a ticket: call it `#12` in tasks, pages and replies.

- A task is a checklist (`- [ ] step`) of work to do, with links to tickets, PRs and knowledge base pages (`[[page-name]]`).
- At the start: list the open tasks and read them. Check the live status of their tickets and PRs before you rely on it.
- Set `doing` when you start. Tick a step when it is done. When all steps are done or moved into another task, set it `done`.
- Next steps and follow-ups go into a task (a new one with `--status backlog` if none fits), never into the knowledge base.

## Knowledge base

A wiki: one page per topic, always current. It holds what stays true and is not plain from the code, git history or tickets: how things work, decisions and their reasons, gotchas, who does what. It is not a log: never write what a session did, or when.

- A page starts with one line that says what it is about. Short sections, simple sentences.
- Link pages with `[[page-name]]`; `[[page-name|text]]` sets the link text. Link the first mention of any topic that has its own page. `home` is the index.
- Before you work on a topic, read its page and the pages it links. Search the folder (`$docs/`, `$repo_docs/`) for other mentions.
- When you learn something that stays true, update the page for that topic: fix wrong lines, add the fact in the right section, delete what is no longer true. Make a new page only for a new topic, and link it from related pages.
- A fact that changes (ticket or PR status, versions, counts) carries its date, like "(state 2026-12-08)". Check the live state before you rely on it.
- Files you did not write (PDF, office files, CSV exports, client copies) are sources: read them, never edit them. If one looks stale, say so.
- The user uploads and removes files on the Knowledge base page. Never delete, move or rename a page or file without asking.
- No secrets in pages.
- Before you finish: if you learned something that stays true, put it in the knowledge base as above; put next steps in a task. If nothing new was learned, change nothing.

## The dashboard

- Config: `.dashboard/config.toml` here (this workspace), `~/.config/dashboard/config.toml` (personal). Every key, with comments: `$defaults`. Later files win. The page reloads itself when a config file changes. Edit the config only when asked.
- `.dashboard/` also holds the tasks above, each repo's tasks and pages (`repos/`), `boards.json` (panel layout), `state.json` (page settings) and `icons/`. The page writes the first two: don't edit them.
- The dashboard's code is in its own repository (`$code`), not here. Don't change it from this workspace.
- Tabs run in tmux and survive restarts. Don't kill tmux sessions or the dashboard server.

The dashboard wrote this file once and never overwrites it. Add this workspace's own facts here (team, systems, links, where things are).
