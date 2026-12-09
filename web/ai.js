
// AI agent (first Settings section): agent cards with their state, then the Claude account and the local model server.
// The server terminal is a hidden tab whose element lives in the section (moved in on every Settings visit).
let aiTid = null, aiTimer = null, aiFit, aiD = null;
const aiTerm = () => aiTid != null && terms[aiTid];
const aiOn = () => active === 'settings' && $('#aiagents');
hooks.termAdd.push((t, m) => {
  if (m.tag !== 'ai:server') return;
  t.tab.classList.add('hide'); aiTid = String(m.id);
  if (aiOn()) aiShowTerm();
});
function aiShowTerm() {
  const t = aiTerm(); if (!t || !$('#aiterm')) return;
  $('#aiterm').replaceChildren(t.el); t.el.hidden = false;
  requestAnimationFrame(() => { t.fit.fit(); if (!t.done) post('/term/redraw', {id: +aiTid}); });
}
hooks.settings.unshift({title: 'AI agent', about: 'The agent for the Ask box, task and page buttons and new tabs: its account or its local model server.', render: el => {
  el.id = 'aiprov'; el.innerHTML = AI_HTML; aiD = null;
  el.querySelector('#aimcp').onchange = e => aiAct('/ai/mcp', {agent: e.target.dataset.ag, on: e.target.checked});
  el.querySelector('#aiagents').onclick = e => { const b = e.target.closest('[data-ag]'); if (b && !b.classList.contains('on')) aiAct('/ai/agent', {agent: b.dataset.ag}); };
  new ResizeObserver(() => { clearTimeout(aiFit); aiFit = setTimeout(() => { const t = aiTerm(); if (aiOn() && t) t.fit.fit(); }, 80); }).observe(el.querySelector('#aiterm'));
  queueMicrotask(() => { aiShowTerm(); aiLoad(); });  // once Settings has put the section in the page
}});
hooks.show.push(id => { clearInterval(aiTimer); if (id === 'settings') aiTimer = setInterval(aiLoad, 2000); });
hooks.agentChange.push(() => aiLoad());
function aiAct(path, body) {
  const off = [...document.querySelectorAll('#aiprov .btn, #aiprov .aiag, #aiform input, #aiform select')].filter(b => !b.disabled);
  for (const b of off) b.disabled = true;
  if (path === '/ai/start' || path === '/ai/settings') $('#aiout').open = true;  // show how the start goes
  return post(path, body).then(handle).finally(() => {  // enable them again: a block with unsaved edits is not redrawn
    for (const b of off) b.disabled = false;
    aiD = null; $('#aiagents').dataset.v = ''; aiLoad();
  });
}
const AI_ST = {up: ['on', 'Running'], loading: ['mid', 'Loading the model'], starting: ['mid', 'Starting'], exited: ['bad', 'Stopped with an error'], down: ['', 'Stopped']};
function aiForm(d) {  // built once per server settings change, so typing is not lost to the poll
  const live = d.term && !d.elsewhere && d.state !== 'exited', key = JSON.stringify([d.settings, live, d.presets]);
  if (aiD === key || document.activeElement?.matches('#aiform input, #aiform select')) return;
  const f = $('#aiform'), open = f.querySelector('details')?.open;
  aiD = key;
  const cur = d.presets.findIndex(p => p.cmd === d.settings.cmd && (p.args || '') === d.settings.args);
  const presets = d.presets.map((p, i) => `<option value=${i}${i === cur ? ' selected' : ''}>${esc(p.label)}</option>`).join('');
  f.innerHTML = (presets ? `<label class=wide title="saving${live ? ' restarts the server' : ' applies on the next start'}">Preset<select data-preset>`
      + (cur < 0 ? '<option value="" selected>custom (command and arguments below)</option>' : '') + `${presets}</select></label>` : '')
    + `<details${open || !d.settings.cmd ? ' open' : ''}><summary class=meta>Command and arguments</summary>`
    + `<label class=wide>Command<input name=cmd value="${esc(d.settings.cmd)}" placeholder="llama-server"></label>`
    + `<label class=wide title="serve the model as local-model at ${esc(d.url)}">Arguments`
    + `<input name=args value="${esc(d.settings.args)}" placeholder="-hf repo:quant --alias local-model --port ${d.port} -c 65536"></label>`
    + `<div class=row><button class=btn data-save>Save${live ? ' and restart' : ''}</button>`
    + `<button class=btn data-reset title="back to the first preset">Reset</button></div></details>`;
  f.querySelector('[data-preset]')?.addEventListener('change', e => {
    const p = d.presets[e.target.value]; if (p) aiAct('/ai/settings', {cmd: p.cmd || '', args: p.args || ''});
  });
  f.querySelector('[data-save]').onclick = () => aiAct('/ai/settings', Object.fromEntries(new FormData(f)));
  f.querySelector('[data-reset]').onclick = () => aiAct('/ai/reset');
}
// A block rebuilt from data only when that data changed and nobody is typing in it (data-dirty: unsaved edits).
function aiBlock(el, key, html, bind) {
  if (el.dataset.k === key || el.dataset.dirty || el.contains(document.activeElement)) return;
  el.dataset.k = key; el.innerHTML = html; bind(el);
  el.oninput = el.onclick = e => { if (e.type === 'input' || e.target.closest('[data-dirty-on]')) el.dataset.dirty = 1; };
}
function aiSaveBlock(el, path, body) { delete el.dataset.dirty; el.dataset.k = ''; return aiAct(path, body); }
function aiPresets(d) {  // the presets as rows to edit: name, command, arguments, delete; add the current command; save all
  const el = $('#aipre > div'), row = p => `<tr><td><input data-f=name value="${esc(p.name || '')}" placeholder="${esc(p.label || '')}"></td>`
    + `<td><input data-f=cmd value="${esc(p.cmd || '')}"></td><td><input data-f=args value="${esc(p.args || '')}"></td>`
    + `<td><button class=ib data-del data-dirty-on title="delete this preset">✕</button></td></tr>`;
  aiBlock(el, JSON.stringify(d.presets), `<table class=aipt><thead><tr><th>Name</th><th>Command</th><th>Arguments</th><th></th></tr></thead>`
      + `<tbody>${d.presets.map(row).join('')}</tbody></table>${d.presets.length ? '' : '<p class=meta>No presets.</p>'}`
      + `<div class=row><button class=btn data-add data-dirty-on>+ Add the current command</button><button class='btn primary' data-psave>Save presets</button></div>`, el => {
    el.querySelector('[data-add]').onclick = () => el.querySelector('tbody').insertAdjacentHTML('beforeend', row(d.settings));
    el.querySelector('tbody').addEventListener('click', e => e.target.closest('[data-del]')?.closest('tr').remove());
    el.querySelector('[data-psave]').onclick = () => aiSaveBlock(el, '/ai/presets', {presets: [...el.querySelectorAll('tbody tr')].map(tr =>
      Object.fromEntries([...tr.querySelectorAll('[data-f]')].map(i => [i.dataset.f, i.value])))});
  });
}
function aiPi(d) {  // pi options: thinking levels the model takes, default level, extra arguments
  $('#aipi').hidden = !d.pi || d.agent !== 'pi';
  if (!d.pi) return;
  const el = $('#aipi > div'), po = d.pi;
  aiBlock(el, JSON.stringify(po), `<p class=meta>For new pi tabs on the local model server.</p><div class=aipiform>`
      + `<label class=wide>Thinking levels the model takes <span class=meta>(none picked: pi's own list)</span><span class=ailv>`
      + d.levels.map(l => `<button type=button data-lv=${l} data-dirty-on class="${po.thinking.includes(l) ? 'on' : ''}">${l}</button>`).join('') + '</span></label>'
      + `<label>Default thinking level<select data-pl><option value="">pi's default</option>`
      + d.levels.map(l => `<option${l === po.level ? ' selected' : ''}>${l}</option>`).join('') + '</select></label>'
      + `<label>Extra arguments<input data-pa value="${esc(po.args)}" placeholder="--tools read,bash"></label>`
      + `<div class=row><button class='btn primary' data-pisave>Save pi options</button></div></div>`, el => {
    el.querySelector('.ailv').onclick = e => e.target.closest('[data-lv]')?.classList.toggle('on');
    el.querySelector('[data-pisave]').onclick = () => aiSaveBlock(el, '/ai/pi', {thinking: [...el.querySelectorAll('[data-lv].on')].map(b => b.dataset.lv),
      level: el.querySelector('[data-pl]').value, args: el.querySelector('[data-pa]').value});
  });
}
function aiCardState(a, d) {  // [dot class, state, second line] on an agent's card
  if (!a.installed) return ['', 'not installed', ''];
  if (!a.local) {
    const ac = d.account || {};
    return ac.loggedIn ? ['on', 'ready', ['cloud', ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).join(' · ')] : ['bad', 'not logged in', 'cloud account'];
  }
  const [lvl, txt] = AI_ST[d.state] || ['', '?'];
  return [lvl, 'server ' + txt.toLowerCase(), ['local', d.model || d.settings?.cmd].filter(Boolean).join(' · ')];
}
function aiLoad() {
  if (!aiOn()) return;
  fetch('/ai/status').then(r => r.json()).then(d => {
    if (!aiOn()) return;
    const cards = d.agents.map(a => {
      const [lvl, st, sub] = aiCardState(a, d);
      return `<button class="aiag${a.name === d.agent ? ' on' : ''}" data-ag="${esc(a.name)}"${a.installed ? '' : ' disabled'}`
        + ` style="--c:${a.color || '#6366f1'}" title="${a.name === d.agent ? 'the agent in use' : 'use ' + esc(a.label)}"><span class=agi><svg viewBox="0 0 24 24"><path d="${a.icon || SPARK}"/></svg></span>`
        + `<span class=tt><b>${esc(a.label)}</b><span class=ast><span class="aidot ${lvl}"></span>${esc(st)}</span>${sub ? `<span class="meta sub">${esc(sub)}</span>` : ''}</span>`
        + `${a.name === d.agent ? '<i class="i i-check"></i>' : ''}</button>`;
    }).join('') || '<span class=meta>no agent extensions</span>';
    if ($('#aiagents').dataset.v !== cards) { $('#aiagents').dataset.v = cards; $('#aiagents').innerHTML = cards; }
    const ac = d.account, locals = d.agents.filter(a => a.local).map(a => a.label), sel = d.agents.find(a => a.name === d.agent);
    $('#aipanel').hidden = !sel;  // the selected agent's settings, in its color
    if (!sel) return;
    $('#aipanel').style.setProperty('--c', sel.color || '#6366f1');
    $('#aiph').textContent = `${sel.label} settings`;
    const ck = $('#aimcp');
    ck.checked = !d.mcp_off.includes(sel.name); ck.disabled = !sel.tools; ck.dataset.ag = sel.name;
    $('#aimcpt').textContent = sel.tools ? `New ${sel.label} tabs get the dashboard's MCP server: tasks and knowledge base pages.` : `${sel.label} cannot get them.`;
    $('#aiacct').hidden = !ac || sel.local; $('#aisrv').hidden = !sel.local;
    if (ac && !sel.local) {
      const when = ac.loginExpiresAt && new Date(ac.loginExpiresAt).toLocaleDateString(undefined, {day: 'numeric', month: 'short', year: 'numeric'});
      const row = (k, v) => v ? `<li><span class=nm>${k}</span><span class=meta>${esc(v)}</span></li>` : '';
      const html = ac.loggedIn
        ? `<div class=aibar><span class="aidot on"></span><b>Logged in</b><span class=meta>${esc(ac.email || '')}</span></div>`
          + `<div class="meta aisum">${[ac.orgName, ac.subscriptionType && ac.subscriptionType + ' plan'].filter(Boolean).map(esc).join(' · ')}`
          + `${when ? `<br>login valid until ${esc(when)}` : ''}</div>`
          + (ac.authMethod || ac.apiProvider ? `<details><summary class=meta>Details</summary><ul class="kv aikv">${row('Login method', ac.authMethod) + row('Provider', ac.apiProvider)}</ul></details>` : '')
        : `<div class=aibar><span class="aidot bad"></span><b>Not logged in</b></div><div class="meta aisum">${esc(ac.error || '')}<br>Run claude in a tab, then /login.</div>`;
      if ($('#aiacctbody').dataset.v !== html) { $('#aiacctbody').dataset.v = html; $('#aiacctbody').innerHTML = html; }
    }
    $('#aipi').hidden = true;
    if (!sel.local) return;
    aiPi(d);
    const run = d.state !== 'down' && d.state !== 'exited', [lvl, txt] = AI_ST[d.state], who = locals.join(' and ') + ' tabs';
    $('#aidot').className = 'aidot ' + lvl;
    $('#aistate').textContent = txt;
    $('#aihint').textContent = !d.ok ? (d.settings.cmd ? `${d.settings.cmd} is not installed` : 'Set a preset or a command below.')
      : d.elsewhere ? 'Started outside this dashboard: stop it there.'
      : d.state === 'up' ? `${who} use it.` : d.state === 'exited' ? 'See the server output.' : run ? 'Wait until it runs.' : `${who} need it.`;
    $('#aistart').textContent = run && !d.elsewhere ? 'Restart' : 'Start';
    $('#aistart').disabled = !d.ok || d.elsewhere;
    $('#aistop').disabled = !run || d.elsewhere;
    const kv = (k, v, t) => v ? `<li title="${esc(t || '')}"><span class=nm>${k}</span><span class=meta>${esc(v)}</span></li>` : '';
    const srv = kv('Model', d.model || d.settings.cmd) + kv('Context', d.ctx && d.ctx.toLocaleString() + ' tokens', 'from -c, --ctx-size or --max-model-len')
      + kv('Address', `127.0.0.1:${d.port} · model id local-model`, d.url) + kv('Serves', d.served.join(', '));
    if ($('#aisrvkv').dataset.v !== srv) { $('#aisrvkv').dataset.v = srv; $('#aisrvkv').innerHTML = srv; }
    aiForm(d);
    aiPresets(d);
  }).catch(() => {});
}
// MCP servers panel: {agents: [{label, servers: [{name, ok, detail}] or error}]} (ai.mcp_servers): a row per agent,
// connected servers first, the rest folded.
hooks.viz.mcp = {label: 'MCP servers', render(el, d) {
  const badge = s => `<span class="badge ${s.ok ? 'ok' : 'dim'}" title="${attr(s.detail)}">${esc(s.name)}</span>`;
  el.innerHTML = d.agents.map(a => {
    const other = (a.servers || []).filter(s => !s.ok).map(badge);
    const body = a.error !== undefined ? `<pre class=err>${esc(a.error)}</pre>` : !a.servers.length ? '<span class=meta>none</span>'
      : a.servers.filter(s => s.ok).map(badge).join('') + (other.length ? `<details><summary class=meta>${other.length} not connected</summary>${other.join('')}</details>` : '');
    return `<div class=mcpag><b>${esc(a.label)}</b><div>${body}</div></div>`;
  }).join('');
}};
