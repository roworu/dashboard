// MCP view: {at, checking, agents: [{name, label, dashboard?, servers: [{name, st, detail, where}] or error}]} (ai.mcp_servers). Settings: the agent cards, its dashboard
// tools, its command line (env vars, program, flags) and the Claude account, from /ai/status.
PATHS.mcp = 'M12 22v-5M9 8V2M15 8V2M18 8v5a6 6 0 0 1-12 0V8z';
// The last lists show at once; while the server checks them again (checking), the view asks again every 1.5 s.
const MCP_ST = {ok: ['ok', 'connected'], auth: ['warn', 'needs login'], bad: ['bad', 'failed']};
const since = t => { const s = Math.round(Date.now() / 1000 - t); return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`; };
VIEWS.push({id: 'mcp', label: 'MCP', icon: 'mcp', order: 60, src: 'ai.mcp', draw: d => {
  if (d.checking) setTimeout(() => { if (view === 'mcp') draw(); }, 1500);
  return head(ic('mcp') + 'MCP servers', (d.checking ? 'checking…' : d.at ? 'checked ' + since(d.at) : '')
    + ` <button data-mcpcheck${d.checking ? ' disabled' : ''} title="ask the agents again (slow: they connect to each server)">${ic('refresh')}Check now</button>`)
  + d.agents.map(a => {
    const ss = (a.servers || []).slice().sort((x, y) => (x.where === 'claude.ai') - (y.where === 'claude.ai') || x.name.localeCompare(y.name, undefined, {sensitivity: 'base'}));
    const n = st => ss.filter(s => s.st === st).length;
    const sum = a.servers ? [[n('ok'), 'connected'], [n('auth'), 'need login'], [n('bad'), 'failed']].filter(([k]) => k).map(([k, w]) => `${k} ${w}`).join(' · ') || 'none' : '';
    return `<h3 class=mcph>${esc(a.label)}<span class=dim>${esc(sum)}</span>`
      + (a.dashboard === undefined ? '' : `<span class="badge own${a.dashboard ? '' : ' off'}" title="${a.dashboard
        ? 'built in: the dashboard adds it to each new agent tab (tasks, pages, search); turn it off in Settings'
        : 'built in, off for this agent: turn it on in Settings'}">${ic('spark')}dashboard · built in${a.dashboard ? '' : ' · off'}</span>`) + '</h3>'
      + (a.error !== undefined ? `<pre class=err>${esc(a.error)}</pre>` : !a.servers ? '<p class=dim>checking…</p>' : !ss.length ? '' : '<div class="group mcp">' + ss.map(s => {
        const [cls, word] = MCP_ST[s.st] || MCP_ST.bad;
        return `<div class=srow title="${esc(s.detail)}"><span class=rh><span class=mname><i class="dot ${cls}"></i>${esc(s.name)}</span>`
          + `<small class=dim>${esc(s.where)}</small></span>${badge(cls, esc(s.st === 'bad' && s.detail ? s.detail : word))}</div>`;
      }).join('') + '</div>');
  }).join('');
}});
$('#view').addEventListener('click', e => { if (e.target.closest('[data-mcpcheck]')) draw(true); });

function aiCard(a, d) {  // [level, state, second line]
  if (!a.installed) return ['dim', 'not installed', ''];
  if (!a.account) return ['ok', 'ready', a.cmd];
  const ac = d.account || {}; return ac.loggedIn ? ['ok', 'ready', ['cloud', ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).join(' · ')] : ['bad', 'not logged in', 'cloud account'];
}
const kv = (k, v) => v ? infoRow(k, '', esc(v), 'kv') : '';
const AI_EG = {pi: 'PI_OFFLINE=1 pi --thinking high', claude: 'DISABLE_TELEMETRY=1 claude --model opus'};  // placeholders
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
    + (ac && sel.account ? '<h4>Account</h4>' + group(ac.loggedIn ? kv('Logged in', ac.email) + kv('Organization', ac.orgName) + kv('Plan', ac.subscriptionType)
        + kv('Valid until', ac.loginExpiresAt && new Date(ac.loginExpiresAt).toLocaleDateString()) + kv('Login method', ac.authMethod) + kv('Provider', ac.apiProvider)
      : `<div class=srow>${badge('bad', 'Not logged in')}<span class="dim grow">${esc(ac.error || '')} Run claude in a tab, then /login.</span></div>`) : '') + '</div>');
}});
setInterval(() => { if (view === 'settings') draw(); }, 3000);
const aiAct = (path, body) => post(path, body).then(r => { handle(r); for (const f of document.querySelectorAll('#view form[data-dirty]')) delete f.dataset.dirty; draw(true); });
$('#view').addEventListener('click', e => { const c = e.target.closest('[data-aiag]'); if (c && !c.classList.contains('on')) aiAct('/ai/agent', {agent: c.dataset.aiag}); });
$('#view').addEventListener('submit', e => { const f = e.target.closest('form[data-form=cmd]'); if (f) { e.preventDefault(); f.elements.cmd.blur(); aiAct('/ai/cmd', {agent: f.dataset.aicmd, cmd: f.elements.cmd.value}); } });
$('#view').addEventListener('change', e => { if (e.target.matches('[data-aimcp]')) aiAct('/ai/mcp', {agent: e.target.dataset.aimcp, on: e.target.checked}); });
