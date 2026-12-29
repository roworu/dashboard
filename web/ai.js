// MCP view: {at, checking, own: [{name, line, text: line with a new line before each option}], agents: [{name, label, tools, hidden, dashboard?, servers: [{name, st, detail, where}] or error}]}
// (ai.mcp_servers). Settings: the agent cards, its dashboard tools, its command line (env vars, program, flags) and the Claude account, from /ai/status.
PATHS.mcp = 'M12 22v-5M9 8V2M15 8V2M18 8v5a6 6 0 0 1-12 0V8z';
// The last lists show at once; while the server checks them again (checking), the view asks again every 1.5 s.
// The agents' own servers are only listed; the dashboard's (built in, added here) have a checkbox per agent: on or off in its new tabs.
const MCP_ST = {ok: ['ok', 'connected'], auth: ['warn', 'needs login'], bad: ['bad', 'failed']};
const since = t => { const s = Math.round(Date.now() / 1000 - t); return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`; };
const mcpUse = (a, server, on, can) => `<input type=checkbox data-aimcpuse="${esc(a)}" data-aimcpsrv="${esc(server)}"${on ? ' checked' : ''}${can ? '' : ' disabled'}`
  + ` title="${can ? 'on or off in new dashboard tabs of this agent' : 'this agent cannot get it'}">`;
const mcpRow = (name, where, right, on = true, title = '') => `<div class="srow${on ? '' : ' off'}" title="${esc(title)}"><span class=rh><span class=mname>${name}</span>`
  + `<small class=dim>${esc(where)}</small></span>${right}</div>`;
const mcpBtn = (o, act, icon, word, title) => `<button data-aimcp${act}="${esc(o.name)}" data-aimcptext="${esc(o.text)}" title="${title}">${ic(icon)}${word}</button>`;
VIEWS.push({id: 'mcp', label: 'MCP', icon: 'mcp', order: 60, src: 'ai.mcp', draw: d => {
  if (d.checking) setTimeout(() => { if (view === 'mcp') draw(); }, 1500);
  const own = d.own || [], spark = ic('spark');
  return head(ic('mcp') + 'MCP servers', (d.checking ? 'checking…' : d.at ? 'checked ' + since(d.at) : '')
    + ` <button data-mcpcheck${d.checking ? ' disabled' : ''} title="ask the agents again (slow: they connect to each server)">${ic('refresh')}Check now</button>`)
  + '<p class=dim>Changes here reach new dashboard tabs only: the agents\' own MCP config is not changed.</p>'
  + `<h3 class=mcph>Added by the dashboard<span class=dim>to every agent's dashboard tabs</span></h3><div class="group mcp">`
  + mcpRow(spark + 'dashboard', 'tasks, pages, search of this project', badge('own', 'built in'))
  + own.map(o => mcpRow(spark + esc(o.name), o.line, `<span class=cact>${mcpBtn(o, 'edit', 'code', 'Edit', 'put it in the form below; Add saves it')}${mcpBtn(o, 'del', 'x', 'Remove', 'remove from dashboard tabs')}</span>`)).join('')
  + `<form data-form=aimcpadd class="srow mcpadd"><input name=name placeholder="name, e.g. excalidraw" required>`
  + `<textarea name=cmd rows=3 spellcheck=false required title="Ctrl/⌘+Enter adds it" placeholder="ENV=1 npx -y mcp-excalidraw-server, or https://…/mcp\n(lines may end in \\)"></textarea><button class=primary title="a server with the same name is replaced">${ic('plus')}Add</button></form></div>`
  + d.agents.map(a => {
    const ss = (a.servers || []).slice().sort((x, y) => (x.where === 'claude.ai') - (y.where === 'claude.ai') || x.name.localeCompare(y.name, undefined, {sensitivity: 'base'}));
    const n = st => ss.filter(s => s.st === st).length, hid = a.hidden || [];  // hid: added servers off for this agent
    const sum = a.servers ? [[n('ok'), 'connected'], [n('auth'), 'need login'], [n('bad'), 'failed']]
      .filter(([k]) => k).map(([k, w]) => `${k} ${w}`).join(' · ') || 'none' : '';
    return `<h3 class=mcph>${esc(a.label)}<span class=dim>${esc(sum)}</span></h3><div class="group mcp">`
      + (a.dashboard === undefined ? '' : mcpRow(spark + 'dashboard', 'built in', mcpUse(a.name, 'dashboard', a.dashboard, true), a.dashboard))
      + own.map(o => { const on = !hid.includes(o.name); return mcpRow(spark + esc(o.name), 'added by the dashboard', mcpUse(a.name, o.name, on, a.tools), on); }).join('')
      + (a.error !== undefined ? `<pre class=err>${esc(a.error)}</pre>` : !a.servers ? '<p class=dim>checking…</p>' : ss.map(s => {
        const [cls, word] = MCP_ST[s.st] || MCP_ST.bad;
        return mcpRow(`<i class="dot ${cls}"></i>${esc(s.name)}`, s.where, badge(cls, esc(s.st === 'bad' && s.detail ? s.detail : word)), true, s.detail);
      }).join('')) + '</div>';
  }).join('');
}});
const mcpAct = (path, body) => post(path, body).then(r => { handle(r); draw(); });
$('#view').addEventListener('click', e => {
  if (e.target.closest('[data-mcpcheck]')) draw(true);
  const x = e.target.closest('[data-aimcpdel]'); if (x) mcpAct('/ai/mcp/del', {name: x.dataset.aimcpdel});
  const ed = e.target.closest('[data-aimcpedit]'), f = ed && $('#view form[data-form=aimcpadd]');
  if (f) { f.elements.name.value = ed.dataset.aimcpedit; f.elements.cmd.value = ed.dataset.aimcptext; f.dataset.dirty = 1; f.elements.cmd.focus(); }
});
$('#view').addEventListener('change', e => {
  const c = e.target.closest('[data-aimcpuse]'); if (!c) return;
  const {aimcpuse: agent, aimcpsrv: server} = c.dataset;
  mcpAct(server === 'dashboard' ? '/ai/mcp' : '/ai/mcp/use', {agent, server, on: c.checked});
});
$('#view').addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target.matches('form[data-form=aimcpadd] textarea')) e.target.form.requestSubmit();
});
$('#view').addEventListener('submit', e => {
  const f = e.target.closest('form[data-form=aimcpadd]'); if (!f) return;
  e.preventDefault(); delete f.dataset.dirty;
  mcpAct('/ai/mcp/add', {name: f.elements.name.value, cmd: f.elements.cmd.value});
});

function aiCard(a, d) {  // [level, state, second line]
  if (!a.installed) return ['dim', 'not installed', ''];
  if (!a.account) return ['ok', 'ready', a.cmd || a.how];
  const ac = d.account || {}; return ac.loggedIn ? ['ok', 'ready', ['cloud', ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).join(' · ')] : ['bad', 'not logged in', 'cloud account'];
}
// One row per Claude login (a CLAUDE_CONFIG_DIR): its account, a switch to use it in new tabs, and Remove.
const loginRow = l => {
  const a = l.account || {}, home = l.dir || '~/.claude', code = `CLAUDE_CONFIG_DIR=${home} claude auth login`;
  const about = a.loggedIn ? esc([a.email, a.orgName, a.subscriptionType && a.subscriptionType + ' plan'].filter(Boolean).join(' · ')) + ` · <code>${esc(home)}</code>`
    : `${badge('bad', 'not logged in')} run <code>${esc(l.dir ? code : 'claude auth login')}</code> in a shell tab${a.error ? ` <small class=dim>${esc(a.error)}</small>` : ''}`;
  return `<label>${rowHead(`<span class=ailname>${esc(l.name)}${l.active ? badge('ok', 'in use') : ''}</span>`, about)}`
    + (l.id ? `<button type=button data-ailogindel="${esc(l.id)}" title="remove from this list; its folder stays">${ic('x')}</button>` : '')
    + `<input type=checkbox data-ailoginuse="${esc(l.id)}"${l.active ? ' checked' : ''} title="use this login in new Claude tabs"></label>`;
};
const AI_EG = {claude: 'DISABLE_TELEMETRY=1 claude --model opus', codex: 'CODEX_HOME=~/.codex-work codex'};  // placeholders
SETTINGS.push({id: 'ai', label: 'AI agent', icon: 'spark', order: 0, html: async () => {
  const d = await getJSON('/ai/status'), sel = d.agents.find(a => a.name === d.agent), ac = d.account;
  return '<h3>AI agent</h3><p class=dim>Used by the task and page buttons and new agent tabs.</p><div class=aiags>' + d.agents.map(a => {
    const [lvl, st, sub] = aiCard(a, d);
    return `<button class="aiag${a.name === d.agent ? ' on' : ''}" data-aiag="${esc(a.name)}"${a.installed ? '' : ' disabled'}>`
      + `${ic(a.icon || 'spark', a.color)}<span><b>${esc(a.label)}</b><small>${badge(lvl, esc(st))}${sub ? ' ' + esc(sub) : ''}</small></span></button>`;
  }).join('') + '</div>' + (!sel ? '' : `<div class=aipanel><h4>${esc(sel.label)} settings</h4>`
    + `<form data-form=cmd data-aicmd="${esc(sel.name)}" class=group>` + setRow('Dashboard tools', sel.tools ? `new ${esc(sel.label)} tabs get the dashboard's MCP server: tasks and pages` : `${esc(sel.label)} cannot get them`,
      `<input type=checkbox data-aimcp="${esc(sel.name)}"${d.mcp_off.includes(sel.name) ? '' : ' checked'}${sel.tools ? '' : ' disabled'}>`)
    + setRow('Command', `env vars, the program and its flags for new tabs; models and providers are set in ${esc(sel.label)}'s own settings`,
      `<input name=cmd value="${esc(sel.cmd)}" placeholder="${esc(AI_EG[sel.name] || sel.name)}">`)
    + '<div class="srow end"><span class=cact><button class=primary>Save</button></span></div></form>'
    + (!sel.account && sel.login ? '<h4>Account</h4>' + group(infoRow('Signed in with', 'sign in once, in a shell tab: it keeps the login', esc(sel.how || 'its own login') + ` · <code>${esc(sel.login)}</code>`)) : '')
    + (ac && sel.account ? '<h4>Logins</h4><p class="dim note">New Claude tabs use the one in use; open tabs keep theirs. Each login has its own folder (<code>CLAUDE_CONFIG_DIR</code>).</p>'
    + group(...d.logins.map(loginRow),
      `<form data-form=ailoginadd class="srow loginadd"><input name=name placeholder="name, e.g. Work" required><input name=dir placeholder="folder (default ~/.claude-name)"><button class=primary>${ic('plus')}Add login</button></form>`) : '') + '</div>');
}});
setInterval(() => { if (view === 'settings') draw(); }, 3000);
const aiAct = (path, body) => post(path, body).then(r => { handle(r); for (const f of document.querySelectorAll('#view form[data-dirty]')) delete f.dataset.dirty; draw(true); });
$('#view').addEventListener('click', e => { const c = e.target.closest('[data-aiag]'); if (c && !c.classList.contains('on')) aiAct('/agent/use', {agent: c.dataset.aiag}); });
$('#view').addEventListener('submit', e => { const f = e.target.closest('form[data-form=cmd]'); if (f) { e.preventDefault(); f.elements.cmd.blur(); aiAct('/ai/cmd', {agent: f.dataset.aicmd, cmd: f.elements.cmd.value}); } });
$('#view').addEventListener('change', e => { const c = e.target.closest('[data-ailoginuse]'); if (c) aiAct('/ai/login/use', {id: c.dataset.ailoginuse}); });
$('#view').addEventListener('click', e => { const x = e.target.closest('[data-ailogindel]'); if (x) aiAct('/ai/login/del', {id: x.dataset.ailogindel}); });
$('#view').addEventListener('submit', e => { const f = e.target.closest('form[data-form=ailoginadd]'); if (f) { e.preventDefault(); aiAct('/ai/login/add', {name: f.elements.name.value, dir: f.elements.dir.value}); } });
$('#view').addEventListener('change', e => { if (e.target.matches('[data-aimcp]')) aiAct('/ai/mcp', {agent: e.target.dataset.aimcp, on: e.target.checked}); });
