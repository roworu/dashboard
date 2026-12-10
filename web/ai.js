// MCP view: {at, checking, agents: [{name, label, dashboard?, servers: [{name, st, detail, where}] or error}]} (ai.mcp_servers). Settings: the agent cards, its dashboard
// tools, the Claude account or the local model server (start, stop, preset, command, presets, pi options), from /ai/status.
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

let aiTerm = null, aiD = null;  // the server's output tab: not in the bar until you open it
TERM_ADD.push((t, m) => { if (m.tag === 'ai:server') { t.hide = true; aiTerm = m.id; } });
const AI_ST = {up: ['ok', 'Running'], loading: ['warn', 'Loading the model'], starting: ['warn', 'Starting'], exited: ['bad', 'Stopped with an error'], down: ['dim', 'Stopped']};
function aiCard(a, d) {  // [level, state, second line]
  if (!a.installed) return ['dim', 'not installed', ''];
  if (!a.local) { const ac = d.account || {}; return ac.loggedIn ? ['ok', 'ready', ['cloud', ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).join(' · ')] : ['bad', 'not logged in', 'cloud account']; }
  const [lvl, txt] = AI_ST[d.state] || ['dim', '?'];
  return [lvl, 'server ' + txt.toLowerCase(), ['local', d.model || d.settings?.cmd].filter(Boolean).join(' · ')];
}
const kv = (k, v) => v ? infoRow(k, '', esc(v), 'kv') : '';
const aiActs = (...b) => `<div class="srow end"><span class=cact>${b.join('')}</span></div>`;
function aiServer(d, sel) {
  const run = d.state !== 'down' && d.state !== 'exited', [lvl, txt] = AI_ST[d.state] || ['dim', '?'], live = d.term && !d.elsewhere && d.state !== 'exited';
  const hint = !d.ok ? (d.settings.cmd ? `${d.settings.cmd} is not installed` : 'Set a preset or a command below.') : d.elsewhere ? 'Started outside this dashboard: stop it there.'
    : d.state === 'up' ? `${sel.label} tabs use it.` : d.state === 'exited' ? 'See the server output.' : run ? 'Wait until it runs.' : `${sel.label} tabs need it.`;
  const cur = d.presets.findIndex(p => p.cmd === d.settings.cmd && (p.args || '') === d.settings.args);
  const prow = p => `<tr><td><input data-f=name value="${esc(p.name || '')}" placeholder="${esc(p.label || '')}"></td><td><input data-f=cmd value="${esc(p.cmd || '')}"></td>`
    + `<td><input data-f=args value="${esc(p.args || '')}"></td><td><button type=button data-ai=pdel title="delete">${ic('x')}</button></td></tr>`;
  return `<h4>Local model server</h4><div class=group><div class="srow aibar">${badge(lvl, txt)}<span class="dim grow">${esc(hint)}</span><span class=cact>`
    + `${aiTerm != null ? '<button data-ai=output>Output</button>' : ''}<button data-ai=stop${!run || d.elsewhere ? ' disabled' : ''}>Stop</button>`
    + `<button class=primary data-ai=start${!d.ok || d.elsewhere ? ' disabled' : ''}>${run && !d.elsewhere ? 'Restart' : 'Start'}</button></span></div>`
    + kv('Model', d.model || d.settings.cmd) + kv('Context', d.ctx && d.ctx.toLocaleString() + ' tokens')
    + kv('Address', `127.0.0.1:${d.port} · model id local-model`) + kv('Serves', d.served.join(', ')) + '</div>'
    + '<form data-form=srv class=group>' + (d.presets.length ? setRow('Preset', 'a saved command and its arguments', `<select data-preset>${cur < 0 ? '<option value="" selected>custom</option>' : ''}`
      + d.presets.map((p, i) => `<option value=${i}${i === cur ? ' selected' : ''}>${esc(p.label)}</option>`).join('') + '</select>') : '')
    + setRow('Command', 'the server program', `<input name=cmd value="${esc(d.settings.cmd)}" placeholder="llama-server">`)
    + setRow('Arguments', '', `<input name=args value="${esc(d.settings.args)}" placeholder="-hf repo:quant --alias local-model --port ${d.port}">`)
    + aiActs('<button type=button data-ai=reset title="back to the first preset">Reset</button>', `<button type=button class=primary data-ai=save>Save${live ? ' and restart' : ''}</button>`) + '</form>'
    + `<details data-k=aipre class=more><summary>Edit presets</summary><form data-form=pre class=group><table class=kv><tr><th>Name</th><th>Command</th><th>Arguments</th><th></th></tr>`
    + d.presets.map(prow).join('') + `</table><template>${prow(d.settings)}</template>`
    + aiActs('<button type=button data-ai=padd>+ the current command</button>', '<button type=button class=primary data-ai=psave>Save presets</button>') + '</form></details>'
    + (d.pi && d.agent === 'pi' ? '<h4>pi options</h4><form data-form=pi class=group>'
      + infoRow('Thinking levels', 'the levels the model takes', '<span class=chips>' + d.levels.map(l => `<label class=chk><input type=checkbox data-lv=${l}${d.pi.thinking.includes(l) ? ' checked' : ''}>${l}</label>`).join('') + '</span>')
      + setRow('Default thinking level', '', `<select data-pl>${opt('', "pi's default", d.pi.level) + d.levels.map(l => opt(l, l, d.pi.level)).join('')}</select>`)
      + setRow('Extra arguments', 'added to new pi tabs', `<input data-pa value="${esc(d.pi.args)}" placeholder="--tools read,bash">`)
      + aiActs('<button type=button class=primary data-ai=pisave>Save pi options</button>') + '</form>' : '');
}
SETTINGS.push({id: 'ai', label: 'AI agent', icon: 'spark', order: 0, html: async () => {
  const d = aiD = await getJSON('/ai/status'), sel = d.agents.find(a => a.name === d.agent), ac = d.account;
  return '<h3>AI agent</h3><p class=dim>Used by the task and page buttons and new agent tabs.</p><div class=aiags>' + d.agents.map(a => {
    const [lvl, st, sub] = aiCard(a, d);
    return `<button class="aiag${a.name === d.agent ? ' on' : ''}" data-aiag="${esc(a.name)}"${a.installed ? '' : ' disabled'}>`
      + `${ic(a.icon || 'spark', a.color)}<span><b>${esc(a.label)}</b><small>${badge(lvl, esc(st))}${sub ? ' ' + esc(sub) : ''}</small></span></button>`;
  }).join('') + '</div>' + (!sel ? '' : `<div class=aipanel><h4>${esc(sel.label)} settings</h4>`
    + group(setRow('Dashboard tools', sel.tools ? `new ${esc(sel.label)} tabs get the dashboard's MCP server: tasks and pages` : `${esc(sel.label)} cannot get them`,
      `<input type=checkbox data-aimcp="${esc(sel.name)}"${d.mcp_off.includes(sel.name) ? '' : ' checked'}${sel.tools ? '' : ' disabled'}>`))
    + (ac && !sel.local ? '<h4>Account</h4>' + group(ac.loggedIn ? kv('Logged in', ac.email) + kv('Organization', ac.orgName) + kv('Plan', ac.subscriptionType)
        + kv('Valid until', ac.loginExpiresAt && new Date(ac.loginExpiresAt).toLocaleDateString()) + kv('Login method', ac.authMethod) + kv('Provider', ac.apiProvider)
      : `<div class=srow>${badge('bad', 'Not logged in')}<span class="dim grow">${esc(ac.error || '')} Run claude in a tab, then /login.</span></div>`) : '')
    + (sel.local && d.settings ? aiServer(d, sel) : '') + '</div>');
}});
setInterval(() => { if (view === 'settings') draw(); }, 3000);
const aiAct = (path, body) => post(path, body).then(r => { handle(r); for (const f of document.querySelectorAll('#view form[data-dirty]')) delete f.dataset.dirty; draw(true); });
$('#view').addEventListener('click', e => {
  const c = e.target.closest('[data-aiag]'); if (c && !c.classList.contains('on')) return aiAct('/ai/agent', {agent: c.dataset.aiag});
  const b = e.target.closest('[data-ai]'); if (!b) return;
  const a = b.dataset.ai, f = b.closest('form');
  if (a === 'start' || a === 'stop') aiAct('/ai/' + a);
  else if (a === 'reset') aiAct('/ai/reset');
  else if (a === 'save') aiAct('/ai/settings', Object.fromEntries(new FormData(f)));
  else if (a === 'output') { const k = 'term:' + aiTerm; if (terms[aiTerm]) { TABS[k] = terms[aiTerm]; show(k); } }
  else if (a === 'padd') { f.querySelector('table').insertAdjacentHTML('beforeend', f.querySelector('template').innerHTML); f.dataset.dirty = 1; }
  else if (a === 'pdel') { b.closest('tr').remove(); f.dataset.dirty = 1; }
  else if (a === 'psave') aiAct('/ai/presets', {presets: [...f.querySelectorAll('tr:has(input)')].map(tr => Object.fromEntries([...tr.querySelectorAll('[data-f]')].map(i => [i.dataset.f, i.value])))});
  else if (a === 'pisave') aiAct('/ai/pi', {thinking: [...f.querySelectorAll('[data-lv]:checked')].map(i => i.dataset.lv), level: f.querySelector('[data-pl]').value, args: f.querySelector('[data-pa]').value});
});
$('#view').addEventListener('change', e => {
  const el = e.target;
  if (el.matches('[data-aimcp]')) aiAct('/ai/mcp', {agent: el.dataset.aimcp, on: el.checked});
  else if (el.matches('[data-preset]')) { const p = aiD?.presets[el.value]; if (p) aiAct('/ai/settings', {cmd: p.cmd || '', args: p.args || ''}); }
});
