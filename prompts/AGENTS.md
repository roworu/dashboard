# $name project

This folder is a project with a local dashboard (`dashboard`): a web page with agent chats and shell tabs (tmux), a Tasks board, a Knowledge base (a wiki of pages and files), repos, PRs and more. You may run in one of its tabs. Any model or harness may read this file, so it assumes no hooks or slash commands: do each step yourself.

## Scope

- Root session: your working folder is this project (not inside a repo). You organize work: tasks, the knowledge base, planning, reading code and tickets.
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

Agent tabs of the dashboard have its `dashboard` MCP tools: `task_list`, `task_new`, `task_status`, `note_list`, `note_new` and `check`. Use them to create tasks and pages and to change a task's status, not file edits. Their scope is the repo you run in, else the project (`repo` changes it). A task has a number, like a ticket: `task_status` takes `12` or a path. Edit an existing task or page as a plain file, then run `check` with `fix`: it repairs dates, status lines, missing task numbers and links from `home`. `tab_new` starts another agent tab in a repo, on a PR or in the project folder, for one task with its finishing criteria: hand off repo work to it from a root session. Its report comes back to you as a message. A tab started so has `report_back`: call it with your results when its task is done.

## Tasks

One file per piece of work. The Tasks board shows them. Each task has a number, unique in the project: call it `#12` in tasks, pages and replies.

- A task is a checklist (`- [ ] step`) of work to do, with links to tickets, PRs and knowledge base pages (`[[page-name]]`).
- At the start: list the open tasks and read them. Check the live status of their tickets and PRs before you rely on it.
- Set `doing` when you start. Tick a step when it is done. When all steps are done or moved into another task, set it `done`.
- Next steps and follow-ups go into a task (a new one in `backlog` if none fits), never into the knowledge base.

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

- Config: `~/.config/dashboard/config.toml`, shared by every project. Every key, with comments: `$defaults`. The page reloads itself when a config file changes. Edit the config only when asked.
- Tasks and pages live outside this folder, in the dashboard's store: `$home` (`tasks/`, `docs/`, and each repo's in `repos/<repo>/`). Nothing of the dashboard belongs in this folder.
- The dashboard's code is in its own repository (`$code`), not here. Don't change it from this project.
- Shell tabs run in tmux and survive restarts. Don't kill tmux sessions or the dashboard server.

The dashboard gives this text to every agent tab it starts (Settings → Prompts edits it). A project's own facts (team, systems, links, where things are) go in its notes (Settings → Projects), added below.
