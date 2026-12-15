"""Dashboard extensions: one module per feature, enabled by listing it in dashboard.toml `extensions`.

Every name below is optional; core and page.py pick up what a module defines.

Python (server):
  conf(__name__)            its table from dashboard.toml (core.conf)
  SOURCES                   {key: core.Source}: data for page views at /data?src=<extension>.<key>;
                            Source.fn(options) returns it (shapes in web/API.md); options["fresh"] asks to skip caches
  GET / POST                {path: fn(dict) -> JSON value}; POST needs the page token (checked by core)
  TARGETS                   {kind: fn(name) -> core.Target}: folders/prompts that agent and VS Code tabs open
  AGENT                     core.Agent: a coding agent for terminal tabs (claude, pi); buttons use core.agent()
  agent_cmd(agent, cmd) -> cmd  change the command of a new agent tab (ai: its command line from Settings)
  agent_mcp(agent) -> (servers, names)  MCP servers to add to a new agent tab, and its own ones to hide (ai: the MCP view)
  sse(client) -> [(ev, d)]  events for one open page, called with core.COND held; client = that page's dict
  save_state() / restore_state(d)  keep state over a self-reload (called with core.COND held / at start)
  start()                   once at start, after restore and after the open projects were opened
  project_open(slug)        a project opened (at start or in the page): link its folders, attach its tabs, ...
  project_close(slug)       a project is closed (its menu in the page): end what it started for it
  THREADS                   background loops started at start
  check()                   cheap test run before a self-reload; raise if broken
  STATIC                    {path: content type} files served under /vendor/, from ~/.config/dashboard, vendor/ or the assets dir

Page (browser):
  web/<name>.css, .js        its CSS and JS (name = module name), added after web/page.css, page.js in web/index.html;
                            JS adds views (VIEWS), tabs (TABS), bar parts (BAR) and settings (SETTINGS), see web/page.js
  names                     a data-* attribute or a class that a page-wide handler or rule reads is the module's own:
                            prefix it with the module (data-work-doc, data-term-new), as page-wide click handlers
                            catch any element with that name; page.js owns data-v, -k, -proj, -set, -dirty and
                            -form (its value names the module's form); CSS that places an element (margins,
                            position) goes under its parent's selector, not on a shared class like .dot
                            (tests/test_page.py checks the data-* names)
  ASSETS                    vendor files to load: "x.css" as <link>, "x.js" as <script>
  HELP                      [[what, mac keys, linux keys]] rows for the keys table in Settings
"""
