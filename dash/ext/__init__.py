"""Dashboard extensions: one module per feature, enabled by listing it in dashboard.toml `extensions`.

Every name below is optional; core and page.py pick up what a module defines.

Python (server):
  conf(__name__)            its table from dashboard.toml (core.conf)
  SOURCES                   {key: core.Source}: data for panels on boards (dash/boards.py), as "<extension>.<key>";
                            Source.fn(options) returns the data its visualization draws (shapes in web/API.md);
                            options["fresh"] asks to skip caches; Source.board puts it on a default board
  GET / POST                {path: fn(dict) -> JSON value}; POST needs the page token (checked by core)
  TARGETS                   {kind: fn(name) -> core.Target}: folders/prompts that agent and VS Code tabs open
  AGENT                     core.Agent: a coding agent for terminal tabs (claude, pi); buttons use core.agent()
  agent_cmd(agent, cmd) -> cmd  change the command of a new agent tab (ai: the local model as its provider)
  sse(client) -> [(ev, d)]  events for one open page, called with core.COND held; client = that page's dict
  save_state() / restore_state(d)  keep state over a self-reload (called with core.COND held / at start)
  start()                   once at start, after restore
  shutdown()                when the server is stopped (SIGTERM, Stop in the dashboard picker): end what it started
  THREADS                   background loops started at start
  check()                   cheap test run before a self-reload; raise if broken
  STATIC                    {path: content type} files served under /vendor/, from <workspace>/.dashboard, vendor/ or the assets dir

Page (browser):
  web/<name>.css, .js        its CSS and JS (name = module name), added after the core page's web/page.css, page.js, board.js;
                            JS sees core globals ($, post, handle, show, hooks, ...)
  JS                        JS built in Python, put before web/<name>.js (constants like GH_SVG)
  ASSETS                    vendor files to load: "x.css" as <link>, "x.js" as <script>
  ICONS                     {name: svg path} for header buttons and pages
  GLYPHS                    {name: svg path} for <i class="i i-name"></i>
  header() / tools()        header buttons (page.hbtn): main ones / icon-only ones on the right
  PAGE                      {"id", "icon", "label", "html", "first"}: a fixed tab with its own page (Settings), after the boards; before them if "first"
  hooks.viz[name] = {label, render(body, data, panel), options}   (JS) a visualization of its own (the Tasks board)
  hooks.settings / hooks.newtab   (JS) sections of the Settings tab / choices of the New tab button
  HELP                      [[what, mac keys, linux keys]] rows for the keys dialog
"""
