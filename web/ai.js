// MCP view: {at, checking, own: [{name, line, text: line with a new line before each option}], agents: [{name, label, hidden, dashboard, servers: [{name, st, detail, where}] or error}]}
// (ai.mcp_servers). Settings: the agent cards, its dashboard tools, its command line (env vars, program, flags) and the Claude account, from /ai/status.
PATHS.mcp = 'M12 22v-5M9 8V2M15 8V2M18 8v5a6 6 0 0 1-12 0V8z';
// The last lists show at once; while the server checks them again (checking), the view asks again every 1.5 s.
// The agents' own servers are only listed; the dashboard's (built in, added here) have a checkbox per agent: on or off in its new tabs.
const MCP_ST = {ok: ['ok', 'connected'], auth: ['warn', 'needs login'], bad: ['bad', 'failed']};
const since = t => { const s = Math.round(Date.now() / 1000 - t); return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`; };
const mcpUse = (a, server, on) => `<input type=checkbox data-aimcpuse="${esc(a)}" data-aimcpsrv="${esc(server)}"${on ? ' checked' : ''}`
  + ' title="on or off in new dashboard tabs of this agent">';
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
      + mcpRow(spark + 'dashboard', 'built in', mcpUse(a.name, 'dashboard', a.dashboard), a.dashboard)
      + own.map(o => { const on = !hid.includes(o.name); return mcpRow(spark + esc(o.name), 'added by the dashboard', mcpUse(a.name, o.name, on), on); }).join('')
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

// Providers, in the style of Void: one card of rows (icon, name, account, buttons); a row in use is marked, click another to use it.
// "Add a provider" opens a search list; a gear (or the list) opens an agent's own pane: command, dashboard tools, add an account.
PATHS.trash = 'M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M10 11v6M14 11v6';
PATHS.userplus = 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM19 8v6M22 11h-6';
const P = {pane: '', q: ''};  // the open pane: '' = the list, 'add' = the search list, or an agent's name; q: the search text
const AI_EG = {claude: 'DISABLE_TELEMETRY=1 claude --model opus', codex: 'CODEX_HOME=~/.codex-work codex'};  // placeholders
const pbtn = (attr, icon, title) => `<button type=button class=pbtn ${attr} title="${title}">${ic(icon)}</button>`;
const provRow = (a, d, l) => {  // l: the Claude login this row is, else null
  const home = l && (l.dir || '~/.claude'), ac = l && l.account || {};
  const about = !a.installed ? 'not installed' + (a.login ? ` · <code>${esc(a.login)}</code> signs it in` : '')
    : !l ? esc(a.cmd || a.how || '')
    : ac.loggedIn ? esc([l.id && l.name, ac.email, ac.orgName, ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).join(' · '))
    : `${badge('bad', 'not logged in')} run <code>${esc(l.dir ? `CLAUDE_CONFIG_DIR=${home} claude auth login` : 'claude auth login')}</code> in a shell tab`;
  const on = a.installed && a.name === d.agent && (!l || l.active);
  const pick = !a.installed || on ? [] : [...(l && !l.active ? [['/ai/login/use', {id: l.id}]] : []), ...(a.name === d.agent ? [] : [['/agent/use', {agent: a.name}]])];
  const first = !l || l.id === '';
  return `<div class="prow${on ? ' on' : ''}${pick.length ? ' pick' : ''}"${pick.length ? ` data-pick="${esc(JSON.stringify(pick))}" title="use this in new tabs"` : ''}>`
    + `${ic(a.icon || 'spark', a.color)}<span class=pname>${esc(a.label)}</span><span class=pabout>${about}</span>${on ? badge('ok', 'in use') : ''}`
    + `<span class=pacts>${!a.installed || !first ? '' : (l ? pbtn(`data-pprov="${esc(a.name)}"`, 'userplus', 'add another account') : '') + pbtn(`data-pprov="${esc(a.name)}"`, 'settings', 'command and tools')}`
    + (l && l.id ? pbtn(`data-ailogindel="${esc(l.id)}"`, 'trash', 'remove from this list; its folder stays') : '') + '</span></div>';
};
const provPane = (a, d) => {
  const back = `<button type=button class=pback data-pprov="">${ic('chev')}${esc(a.label)}</button>`;
  if (!a.installed) return back + `<p class=dim>Not installed on this machine.${a.login ? ` After installing, run <code>${esc(a.login)}</code> in a shell tab.` : ''}</p>`;
  return back + (a.account ? '<p class=dim>Adds another account beside the one you have. New Claude tabs use the one in use; open tabs keep theirs.</p>'
    + `<form data-form=ailoginadd class="loginadd"><input name=name placeholder="name, e.g. Work" required><input name=dir placeholder="folder (default ~/.claude-name)"><button class=primary>${ic('plus')}Add account</button></form>`
    : a.login ? `<p class=dim>Signed in with ${esc(a.how || 'its own login')}: run <code>${esc(a.login)}</code> once in a shell tab; it keeps the login.</p>` : '')
    + `<form data-form=cmd data-aicmd="${esc(a.name)}" class=group>` + setRow('Dashboard tools', `new ${esc(a.label)} tabs get the dashboard's MCP server: tasks and pages`,
      `<input type=checkbox data-aimcp="${esc(a.name)}"${d.mcp_off.includes(a.name) ? '' : ' checked'}>`)
    + (a.name === 'claude' ? setRow('Share with mobile', 'new Claude tabs show in the Claude app and at claude.ai/code (Remote Control)',
      `<input type=checkbox data-airemote${d.remote_control ? ' checked' : ''}>`) : '')
    + setRow('Command', `env vars, the program and its flags for new tabs; models and providers are set in ${esc(a.label)}'s own settings`,
      `<input name=cmd value="${esc(a.cmd)}" placeholder="${esc(AI_EG[a.name] || a.name)}">`)
    + '<div class="srow end"><span class=cact><button class=primary>Save</button></span></div></form>';
};
const provPick = d => `<div class=pickbox><div class=psearch><input id=psearch placeholder="Search providers" autocomplete=off value="${esc(P.q)}">`
  + `<button type=button class=pbtn data-pprov="" title=close>${ic('x')}</button></div><div class=plist>`
  + d.agents.map(a => `<button type=button class=pitem data-pprov="${esc(a.name)}" data-n="${esc(a.label.toLowerCase())}"${a.label.toLowerCase().includes(P.q.trim().toLowerCase()) ? '' : ' hidden'}>`
    + `${esc(a.label)}<small class=dim>${a.installed ? 'Installed' : 'Recommended'}</small></button>`).join('') + '</div></div>';
SETTINGS.push({id: 'ai', label: 'Providers', icon: 'spark', order: 0, html: async () => {
  const d = await getJSON('/ai/status'), cur = d.agents.find(a => a.name === P.pane);
  return '<h3 class=ph3>Providers</h3><div class="group prov">' + (cur ? provPane(cur, d) : P.pane === 'add' ? provPick(d)
    : d.agents.filter(a => a.installed).flatMap(a => a.account && d.logins ? d.logins.map(l => provRow(a, d, l)) : [provRow(a, d, null)]).join('')
      + d.agents.filter(a => !a.installed).map(a => provRow(a, d, null)).join('')
      + `<button type=button class=padd data-pprov=add>${ic('plus')}Add a provider</button>`) + '</div>';
}});
setInterval(() => { if (view === 'settings') draw(); }, 3000);
const aiAct = (path, body) => post(path, body).then(r => { handle(r); for (const f of document.querySelectorAll('#view form[data-dirty]')) delete f.dataset.dirty; draw(true); });
$('#view').addEventListener('click', e => {
  const b = e.target.closest('[data-pprov]');
  if (b) { P.pane = b.dataset.pprov; P.q = ''; draw(true).then(() => $('#psearch')?.focus()); return; }
  const r = e.target.closest('[data-pick]');
  if (r && !e.target.closest('button')) Promise.all(JSON.parse(r.dataset.pick).map(([p, body]) => post(p, body))).then(rs => { rs.forEach(handle); draw(true); });
});
$('#view').addEventListener('input', e => {
  if (!e.target.matches('#psearch')) return;
  P.q = e.target.value;
  for (const i of document.querySelectorAll('#view .pitem')) i.hidden = !i.dataset.n.includes(P.q.trim().toLowerCase());
});
$('#view').addEventListener('submit', e => { const f = e.target.closest('form[data-form=cmd]'); if (f) { e.preventDefault(); f.elements.cmd.blur(); aiAct('/ai/cmd', {agent: f.dataset.aicmd, cmd: f.elements.cmd.value}); } });
$('#view').addEventListener('click', e => { const x = e.target.closest('[data-ailogindel]'); if (x) aiAct('/ai/login/del', {id: x.dataset.ailogindel}); });
$('#view').addEventListener('submit', e => { const f = e.target.closest('form[data-form=ailoginadd]'); if (f) { e.preventDefault(); P.pane = ''; aiAct('/ai/login/add', {name: f.elements.name.value, dir: f.elements.dir.value}); } });
$('#view').addEventListener('change', e => { if (e.target.matches('[data-aimcp]')) aiAct('/ai/mcp', {agent: e.target.dataset.aimcp, on: e.target.checked}); });

$('#view').addEventListener('change', e => { if (e.target.matches('[data-airemote]')) aiAct('/ai/remote', {on: e.target.checked}); });
