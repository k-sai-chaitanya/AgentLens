'use strict';

/* ------------------------------------------------------------------ helpers */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const state = {
  health: null,
  config: null,
  profiles: [],
  metrics: [],
  agents: [],
  runs: [],
  reviews: [],
  system: null,
  route: { name: 'overview', path: '/' },
  form: null,
  pollRun: null,
  pollBatch: null,
  pollTimer: null,
  modelTest: null,
};

const DIMS = {
  BO: 'Task & Business Outcome',
  RQ: 'Response Quality',
  UX: 'User Experience',
  RS: 'Reliability & Safety',
  AE: 'Agent Execution',
};

const TITLES = {
  overview: 'Overview',
  evaluate: 'New evaluation',
  runs: 'Runs',
  run: 'Run results',
  evidence: 'Transcript & evidence',
  review: 'Review queue',
  compare: 'Compare runs',
  batch: 'Batch results',
  profiles: 'Profiles & metrics',
};

const ICONS = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  play: '<path d="M8 5l11 7-11 7z"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.5" cy="6" r="1"/><circle cx="3.5" cy="12" r="1"/><circle cx="3.5" cy="18" r="1"/>',
  shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  book: '<path d="M4 5a2 2 0 012-2h13v18H6a2 2 0 01-2-2z"/><path d="M8 7h8M8 11h8M8 15h5"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  back: '<path d="M19 12H5M11 18l-6-6 6-6"/>',
  check: '<path d="M20 6L9 17l-5-5"/>',
  x: '<path d="M18 6L6 18M6 6l12 12"/>',
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17h.01"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  layers: '<path d="M12 3l9 4.5-9 4.5L3 7.5z"/><path d="M3 12l9 4.5 9-4.5"/><path d="M3 16.5l9 4.5 9-4.5"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  refresh: '<path d="M20 11a8 8 0 10-2.3 6.7"/><path d="M20 4v7h-7"/>',
  code: '<path d="M8 9l-4 3 4 3M16 9l4 3-4 3"/>',
  db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
};

const icon = (name, cls = '') => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ICONS.spark}</svg>`;

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[ch]));

const num = (value, digits = 1) => {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : '—';
};

const int = (value) => {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  return Number.isFinite(parsed) ? String(Math.round(parsed)) : '—';
};

const when = (iso) => {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
};

const elapsed = (iso) => {
  const start = new Date(iso).getTime();
  if (Number.isNaN(start)) return 0;
  return Math.max(0, Math.round((Date.now() - start) / 1000));
};

const shortId = (id) => String(id ?? '').replace(/^run-/, '');
const judgeLabel = (judge) => (judge === 'llm' ? 'Live model' : judge === 'fake' ? 'Pipeline check' : String(judge ?? '—'));
const sourceLabel = (source) => (source === 'sample' ? 'Sample dataset' : source === 'paste' ? 'Pasted text' : source === 'upload' ? 'Uploaded file' : source === 'platform' ? 'Platform pull' : source === 'stored' ? 'Restored from ledger' : String(source ?? '—'));

function agentOf(id) {
  return state.agents.find((agent) => agent.id === id) || null;
}

function clampPlatformMax() {
  const agent = agentOf(state.form.agent);
  const cap = agent ? Math.max(1, Math.min(MAX_CONVERSATIONS, Number(agent.conversations) || 1)) : 1;
  state.form.max = Math.max(1, Math.min(Number(state.form.max) || 1, cap));
}

function metricName(id) {
  const metric = state.metrics.find((item) => item.id === id);
  return metric ? metric.name : '';
}

function profileOf(id) {
  return state.profiles.find((item) => item.id === id) || null;
}

/* ------------------------------------------------------------------ evaluate helpers */

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const MAX_CONVERSATIONS = 500;
const STEPS = ['Mode', 'Source', 'Validate', 'Profile & config', 'Review & run'];
const EMPTY_DETECTION = {
  conversations: 0,
  turns: 0,
  excluded: 0,
  invalid_pct: 0,
  blocked: false,
  tool_traces: 0,
};
let detectionTimer = null;
let detectionSeq = 0;

const isoDay = (value) => {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toISOString().slice(0, 10);
};

function defaultRange(agent) {
  const captured = agent && agent.captured_at ? new Date(agent.captured_at) : new Date();
  const to = Number.isNaN(captured.getTime()) ? new Date() : captured;
  return { from: isoDay(new Date(to.getTime() - 7 * 86400000)), to: isoDay(to) };
}

function datasetStats() {
  const form = state.form;
  if (!form) return null;
  if (form.source === 'paste') {
    if (form.detectionFor !== form.text) return null;
    return { ...(form.detection || EMPTY_DETECTION), name: 'Pasted text', captured_at: null };
  }
  if (form.source === 'upload') return form.upload ? { ...form.upload } : null;
  if (form.source === 'platform') return form.preview ? { ...form.preview } : null;
  return null;
}

function availableCount() {
  const stats = datasetStats();
  return stats ? Math.max(0, Number(stats.conversations) || 0) : 0;
}

function clampMax(available = availableCount()) {
  const form = state.form;
  if (!form || !available) return;
  const cap = Math.max(1, Math.min(MAX_CONVERSATIONS, available));
  const current = Number(form.max) || cap;
  form.max = Math.max(1, Math.min(current, cap));
}

function sourceReady() {
  const stats = datasetStats();
  return !!(stats && Number(stats.conversations) > 0 && !stats.blocked);
}

function sourceLabelLong() {
  const form = state.form;
  if (form.source === 'paste') return 'Pasted text';
  if (form.source === 'upload') return form.upload ? form.upload.name : 'Uploaded file';
  if (form.source === 'platform') {
    const agent = agentOf(form.agent);
    return agent ? `${agent.name} v${agent.version}` : 'Platform logs';
  }
  return '—';
}

function bytesLabel(bytes) {
  const value = Number(bytes) || 0;
  return value >= 1024 * 1024
    ? `${(value / 1048576).toFixed(1)} MB`
    : `${Math.max(1, Math.round(value / 1024))} KB`;
}

function downloadCsvTemplate() {
  const csv = 'conversation_id,role,message,agent_id,agent_version,intent\n'
    + 'c-1,user,"I forgot my password",it-helpdesk,1.5,password_reset\n'
    + 'c-1,assistant,"Please verify your identity",it-helpdesk,1.5,password_reset\n'
    + 'c-2,user,"How do I set up the VPN?",it-helpdesk,1.5,vpn_setup\n'
    + 'c-2,assistant,"Install GlobalConnect from the Software Center.",it-helpdesk,1.5,vpn_setup\n';
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'agentlens_template.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ------------------------------------------------------------------ API */

async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch (error) { /* non-JSON error body */ }
    if (Array.isArray(detail)) {
      detail = detail.map((item) => item.msg || JSON.stringify(item)).join('; ');
    }
    const error = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}

function toast(message, kind = 'ok') {
  const box = $('#toast');
  if (!box) return;
  const line = document.createElement('div');
  if (kind === 'error') line.className = 'error';
  line.textContent = message;
  box.appendChild(line);
  setTimeout(() => line.remove(), 4200);
}

/* ------------------------------------------------------------------ router */

function currentRoute() {
  const raw = (location.hash || '#/').replace(/^#/, '');
  const parts = raw.split('?')[0].split('/').filter(Boolean);
  if (parts.length === 0) return { name: 'overview', path: '/' };
  if (parts[0] === 'evaluate') return { name: 'evaluate', path: '/evaluate' };
  if (parts[0] === 'review') return { name: 'review', path: '/review' };
  if (parts[0] === 'profiles') return { name: 'profiles', path: '/profiles' };
  if (parts[0] === 'batch' && parts.length === 2) {
    const ids = parts[1].split(',').filter(Boolean).map(decodeURIComponent);
    return { name: 'batch', ids, path: `/batch/${parts[1]}` };
  }
  if (parts[0] === 'compare' && parts.length === 3) {
    return {
      name: 'compare',
      a: decodeURIComponent(parts[1]),
      b: decodeURIComponent(parts[2]),
      path: '/compare/' + parts[1] + '/' + parts[2],
    };
  }
  if (parts[0] === 'runs') {
    if (parts.length === 1) return { name: 'runs', path: '/runs' };
    if (parts.length === 2) return { name: 'run', id: decodeURIComponent(parts[1]), path: `/runs/${parts[1]}` };
    if (parts.length === 4 && parts[2] === 'c') {
      return {
        name: 'evidence',
        id: decodeURIComponent(parts[1]),
        cid: decodeURIComponent(parts[3]),
        path: `/runs/${parts[1]}/c/${parts[3]}`,
      };
    }
  }
  return { name: 'overview', path: '/' };
}

let renderSeq = 0;

async function render() {
  const seq = ++renderSeq;
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
  state.pollRun = null;
  state.pollBatch = null;

  const route = currentRoute();
  state.route = route;
  document.title = `AgentLens · ${TITLES[route.name] || 'Overview'}`;
  renderRail(route);

  const main = $('#main');
  let html;
  try {
    if (route.name === 'evaluate') html = viewEvaluate();
    else if (route.name === 'runs') html = await viewRuns();
    else if (route.name === 'run') html = await viewRun(route);
    else if (route.name === 'evidence') html = await viewEvidence(route);
    else if (route.name === 'review') html = await viewReview();
    else if (route.name === 'compare') html = await viewCompare(route);
    else if (route.name === 'batch') html = await viewBatch(route);
    else if (route.name === 'profiles') html = viewProfiles();
    else html = await viewOverview();
  } catch (error) {
    html = errorPage(error);
  }

  if (seq !== renderSeq) return;
  main.innerHTML = html;
  bindCommon(route);

  if (state.pollRun) {
    const runId = state.pollRun;
    state.pollTimer = setTimeout(() => {
      const now = currentRoute();
      if (now.name === 'run' && now.id === runId) render();
    }, 1600);
  } else if (state.pollBatch) {
    const ids = state.pollBatch.join(',');
    state.pollTimer = setTimeout(() => {
      const now = currentRoute();
      if (now.name === 'batch' && now.ids.join(',') === ids) render();
    }, 1600);
  }
}

function renderRail(route) {
  const cfg = state.config;
  const configured = !!(cfg && cfg.configured);
  const system = state.system || {};
  const ledger = system.ledger && system.ledger.configured ? system.ledger : null;
  const items = [
    { path: '/', name: 'overview', label: 'Overview', glyph: 'grid' },
    { path: '/evaluate', name: 'evaluate', label: 'New evaluation', glyph: 'play' },
    { path: '/runs', name: 'runs', label: 'Runs', glyph: 'list' },
    { path: '/review', name: 'review', label: 'Review queue', glyph: 'shield', count: state.reviews.length },
    { path: '/profiles', name: 'profiles', label: 'Profiles & metrics', glyph: 'book' },
  ];
  const active = (item) => {
    if (item.name === 'runs') return ['runs', 'run', 'evidence'].includes(route.name);
    return route.name === item.name;
  };

  $('#rail').innerHTML = `
    <a class="brand" href="#/" aria-label="AgentLens home">
      <span class="mark" aria-hidden="true"></span>
      <span class="brand-text"><b>AgentLens</b><small>Judgment layer</small></span>
    </a>
    <div class="agent-card">
      <span class="orb" aria-hidden="true"></span>
      <div class="agent-meta"><b>agentlens</b><span>Passive evaluation</span></div>
      <span class="pill amber">v0.1</span>
    </div>
    <nav class="nav" aria-label="Main navigation">
      ${items.map((item) => `
        <a href="#${item.path}" class="${active(item) ? 'on' : ''}" title="${esc(item.label)}" aria-current="${active(item) ? 'page' : 'false'}">
          ${icon(item.glyph)}<span>${esc(item.label)}</span>${item.count ? `<em class="count">${item.count}</em>` : ''}
        </a>`).join('')}
    </nav>
    <div class="rail-foot">
      <div class="model-state ${configured ? 'ok' : ''}">
        <span class="dot"></span>
        <div><b>${configured ? esc(cfg.deployment) : 'Model not configured'}</b><small>${configured ? `${esc(cfg.kind)} · ${esc(cfg.token_param)}` : 'no evaluation without a model'}</small></div>
      </div>
      <p class="rail-note">${ledger ? `PostgreSQL · ${ledger.stored_runs} stored run${ledger.stored_runs === 1 ? '' : 's'}` : 'Prototype · runs live in memory'} · no authentication</p>
    </div>`;
}

function bindCommon(route) {
  $$('[data-href]').forEach((row) => {
    row.addEventListener('click', (event) => {
      if (event.target.closest('a,button')) return;
      location.hash = row.getAttribute('data-href');
    });
  });
  $$('[data-retry]').forEach((button) => button.addEventListener('click', () => render()));
  if (route.name === 'evaluate') bindEvaluate();
  if (route.name === 'evidence') bindEvidence();
  if (route.name === 'review') bindReview();
}

/* ------------------------------------------------------------------ shared bits */

function verdictPill(verdict, status) {
  if (status && status !== 'done') return `<span class="pill muted">${esc(status)}</span>`;
  const label = String(verdict || '—').toUpperCase();
  const cls = label === 'PASS' ? 'ok' : label === 'FAIL' ? 'alert' : 'amber';
  return `<span class="pill ${cls}">${esc(label)}</span>`;
}

function statusPill(status) {
  if (status === 'scored') return '<span class="pill ok">scored</span>';
  if (status === 'not_assessable') return '<span class="pill muted">not assessable</span>';
  return `<span class="pill">${esc(status)}</span>`;
}

function emptyRuns() {
  return `<div class="empty">
    <span class="empty-orb" aria-hidden="true"></span>
    <h3>No runs yet</h3>
    <p>Start with the sample dataset: four support conversations, the Support Resolution profile, and the live judge.</p>
    <a class="btn" href="#/evaluate">${icon('play')} Run the sample</a>
  </div>`;
}

function errorPage(error) {
  return `<section class="panel error-panel">
    <div class="empty">
      <span class="empty-orb" aria-hidden="true"></span>
      <h2>Something went wrong</h2>
      <p>${esc(error && error.message ? error.message : String(error))}</p>
      <button class="btn ghost" type="button" data-retry>Try again</button>
    </div>
  </section>`;
}

function runTable(runs) {
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>Run</th><th>Created</th><th>Profile</th><th>Judge</th><th class="num">Sample</th><th class="num">Score</th><th class="num">Coverage</th><th>Verdict</th></tr></thead>
    <tbody>${runs.map((run) => `
      <tr class="row-link" data-href="#/runs/${esc(run.id)}">
        <td><span class="metric-id">${esc(shortId(run.id))}</span>${run.seeded ? '<span class="pill muted">seeded</span>' : ''}${run.persisted ? '<span class="pill ok">saved</span>' : ''}${run.persist_error ? `<span class="pill alert" title="${esc(run.persist_error)}">unsaved</span>` : ''}</td>
        <td>${esc(when(run.created_at))}</td>
        <td>${esc(run.profile)}</td>
        <td>${esc(judgeLabel(run.judge))}</td>
        <td class="num">${run.sample_size || 0}</td>
        <td class="num">${run.overall == null ? '—' : num(run.overall, 1)}</td>
        <td class="num">${run.coverage == null ? '—' : `${int(run.coverage)}%`}</td>
        <td>${verdictPill(run.verdict, run.status)}</td>
      </tr>`).join('')}</tbody>
  </table></div>`;
}

/* ------------------------------------------------------------------ overview */

async function viewOverview() {
  const [runs, reviews] = await Promise.all([api('/evaluations'), api('/reviews')]);
  state.runs = runs;
  state.reviews = reviews;
  const configured = !!(state.config && state.config.configured);
  const done = runs.filter((run) => run.status === 'done');
  const latest = done[0] || null;

  return `
    <header class="page-head hero">
      <div class="page-title">
        <span class="eyebrow">Passive evaluation agent · release 1</span>
        <h1>Every conversation,<br><em>judged and cited.</em></h1>
        <p class="sub">AgentLens reads a completed conversation, masks it, routes the metrics its source can support, and scores it against a versioned rubric. Every finding carries a turn-level quote the engine verified mechanically. No dashboards, no live traffic — just judgment.</p>
        <div class="hero-actions">
          <a class="btn" href="#/evaluate">${icon('play')} Run an evaluation</a>
          <a class="btn ghost" href="#/runs">${icon('list')} View runs</a>
        </div>
      </div>
      <div class="head-actions">
        <span class="pill ${configured ? 'ok' : 'amber'}"><span class="d"></span>${configured ? 'Model configured' : 'Model not configured'}</span>
      </div>
    </header>

    <div class="stats">
      <article class="stat"><span class="stat-label">Runs</span><b>${runs.length}</b><small>${done.length} complete</small></article>
      <article class="stat" data-tone="amber"><span class="stat-label">Latest score</span><b>${latest ? num(latest.overall, 1) : '—'}</b><small>${latest ? esc(latest.verdict || '—') : 'no completed run'}</small></article>
      <article class="stat"><span class="stat-label">Coverage</span><b>${latest && latest.coverage != null ? `${int(latest.coverage)}%` : '—'}</b><small>of model weight</small></article>
      <article class="stat" data-tone="alert"><span class="stat-label">Open reviews</span><b>${reviews.length}</b><small>rejected findings</small></article>
    </div>

    <section class="panel">
      <div class="panel-head">
        <div><h2>Recent runs</h2><p>Newest first. Open a run for scores, metrics and evidence.</p></div>
        <a class="lnk" href="#/runs">All runs ${icon('arrow')}</a>
      </div>
      ${runs.length ? runTable(runs.slice(0, 5)) : emptyRuns()}
    </section>

    <div class="overview-grid">
      <section class="panel">
        <div class="panel-head"><div><h2>How a run works</h2><p>Passive by construction: the engine only reads what was already said.</p></div></div>
        <ol class="pipeline">
          <li><span class="n">01</span><div><b>Source</b><span>Paste text, upload TXT / CSV / JSON / JSONL / XLSX / PDF / DOCX, or pull a bounded platform conversation. Audio is detected and refused until an ASR deployment is configured.</span></div></li>
          <li><span class="n">02</span><div><b>Mask</b><span>PII is replaced before any model call; the masked copy is what the judges read.</span></div></li>
          <li><span class="n">03</span><div><b>Route</b><span>Metrics are selected by what the source actually supports. Missing capability is “not assessable”, never guessed.</span></div></li>
          <li><span class="n">04</span><div><b>Judge</b><span>Code checks run first; LLM judges score the remaining families against the rubric.</span></div></li>
          <li><span class="n">05</span><div><b>Verify</b><span>Every citation is matched mechanically to a turn. A finding without a verified quote is rejected.</span></div></li>
          <li><span class="n">06</span><div><b>Score</b><span>Code computes dimension scores, overall score, coverage and verdict. The model never writes a number.</span></div></li>
        </ol>
      </section>

      <section class="panel">
        <div class="panel-head"><div><h2>Model endpoint</h2><p>${configured ? 'Configured on the server process.' : 'The live judge is off until the endpoint is configured.'}</p></div>
          <span class="pill ${configured ? 'ok' : 'amber'}">${configured ? 'ready' : 'offline'}</span></div>
        ${configured ? `
          <dl class="meta-list">
            <dt>Deployment</dt><dd>${esc(state.config.deployment)}</dd>
            <dt>Provider</dt><dd>${esc(state.config.kind)}</dd>
            <dt>Token parameter</dt><dd><code>${esc(state.config.token_param)}</code></dd>
            <dt>JSON mode</dt><dd>${state.config.json_mode ? 'on' : 'off'}</dd>
            <dt>Completion cap</dt><dd>${esc(state.config.max_tokens)} tokens</dd>
          </dl>
          <p class="note" style="margin-top:14px">The API key stays in the server environment; the browser never receives it.</p>
        ` : `
          <p class="note">Set these on the server process, then restart:</p>
          <div class="env-list">
            <code>AGENTLENS_MODEL_KIND=azure</code>
            <code>AGENTLENS_MODEL_BASE_URL</code>
            <code>AGENTLENS_MODEL_API_KEY</code>
            <code>AGENTLENS_MODEL_DEPLOYMENT</code>
            <code>AGENTLENS_MODEL_TOKEN_PARAM=max_completion_tokens</code>
          </div>
          <p class="note">Without an endpoint there is no evaluation: the console will not present placeholder scores as results.</p>
        `}
        <h3 class="subhead">Guardrails</h3>
        <ul class="checklist">
          <li>${icon('check')}<span>Scores and verdicts are computed in code, not by the model.</span></li>
          <li>${icon('check')}<span>Judges see masked text only.</span></li>
          <li>${icon('check')}<span>An unverified citation becomes a review item, not a score.</span></li>
          <li>${icon('check')}<span>No writes to the platform; AgentLens keeps its own evaluation copy.</span></li>
        </ul>
      </section>
    </div>`;
}

/* ------------------------------------------------------------------ evaluate */

function stepper(step) {
  return `<div class="steps">${STEPS.map((label, index) => {
    const number = index + 1;
    const stateClass = step === number ? 'act' : step > number ? 'done' : '';
    return `<div class="step ${stateClass}"><i>${step > number ? '✓' : number}</i>${esc(label)}</div>`;
  }).join('')}</div>`;
}

function modeStep() {
  return `<div class="mode-grid">
    <article class="mode-card on">
      <span class="mode-icon">${icon('layers')}</span>
      <div><h3>Passive — evaluate conversations</h3><p>Paste, upload TXT / CSV / JSON / JSONL / XLSX / PDF / DOCX, or pull Platform logs. No traffic is sent to any agent.</p></div>
      <span class="pill ok">Selected</span>
    </article>
    <article class="mode-card off">
      <span class="mode-icon">${icon('play')}</span>
      <div><h3>Active — test one agent</h3><p>Run a suite and the Safety Probe Pack against an eligible agent through the Platform gateway.</p></div>
      <span class="pill muted">Not in this release</span>
    </article>
    <article class="mode-card off">
      <span class="mode-icon">${icon('grid')}</span>
      <div><h3>Fleet run — test all eligible agents</h3><p>Run matching suites on every eligible agent with per-agent isolation, budgets and a kill switch.</p></div>
      <span class="pill muted">Not in this release</span>
    </article>
  </div>
  <p class="note mode-note">This release judges what was already said. Active and fleet runs need the Platform gateway and are out of scope for the passive-evaluation build.</p>`;
}

function pastePanel(form) {
  const detection = form.detection || EMPTY_DETECTION;
  return `<div class="wiz-grid">
    <div class="source-main">
      <label class="fl" for="pasteText">Paste one or more conversations (separate with a line containing only ---)</label>
      <textarea id="pasteText" class="ta" placeholder="User: …&#10;Assistant: …">${esc(form.text)}</textarea>
      <div class="wiz-btns">
        <button class="btn ghost sm" type="button" id="loadSamplePaste">Load sample</button>
        <button class="btn ghost sm" type="button" id="clearPaste">Clear</button>
      </div>
    </div>
    <aside class="panel live-panel">
      <h3>Live detection</h3>
      <ul class="rs">
        <li id="detectConvs" class="${detection.conversations ? 'g' : 'a'}">${detection.conversations} valid conversation(s)</li>
        <li id="detectTurns" class="g">${detection.turns} turns detected</li>
        <li id="detectExc" class="${detection.excluded ? 'r' : 'g'}">${detection.excluded} excluded (missing user or assistant)</li>
      </ul>
      <p class="detect-note">Accepted prefixes: <b>User, Customer, Human</b> · <b>Assistant, Agent, Bot, AI</b> · <b>System</b> · <b>Tool[name]</b>. Text is parsed as plain text; no markup is interpreted. Limits: 20,000 chars/message · 200 turns/conversation.</p>
      <p class="detect-error" id="detectError" hidden></p>
    </aside>
  </div>`;
}

function uploadPanel(form) {
  const sample = state.sample;
  const uploaded = form.upload;
  const error = form.uploadError;
  let banner = '';
  if (form.uploading) {
    banner = `<div class="bn warn"><span>…</span><div>Parsing <b>${esc(form.uploading)}</b> with the same adapter the run will use.</div></div>`;
  } else if (uploaded && uploaded.blocked) {
    banner = `<div class="bn bad"><span>✕</span><div><b>${esc(uploaded.name)}</b> · import blocked: ${uploaded.invalid_pct}% of records are invalid (limit 20%). Nothing can be evaluated from this file.</div></div>`;
  } else if (uploaded) {
    banner = `<div class="bn ok"><span>✓</span><div><b>${esc(uploaded.name)}</b> · ${bytesLabel(uploaded.size)} · ${uploaded.conversations} conversations · ${uploaded.turns} turns${uploaded.excluded ? ` · ${uploaded.excluded} excluded` : ''}${uploaded.tool_traces ? ` · ${uploaded.tool_traces} with tool traces` : ''}${uploaded.profile_id ? ` · mapped with ${uploaded.profile_id}@${uploaded.mapping_version}` : ''}${uploaded.warnings?.length ? ` · ${uploaded.warnings.length} warning(s)` : ''}</div></div>`;
  }
  return `<div class="wiz-grid">
    <div class="source-main">
      <label class="dz" id="dz" for="evFile">
        <input type="file" id="evFile" accept=".txt,.csv,.tsv,.json,.jsonl,.xlsx,.pdf,.docx,.mp3,.wav,.m4a,.mp4" hidden>
        <span class="dz-icon" aria-hidden="true">↑</span>
        <b>Drop a file here or click to choose</b>
        <span class="dz-sub">TXT · CSV · JSON · JSONL · XLSX · PDF · DOCX — max 10 MB; audio needs an ASR deployment</span>
      </label>
      <div class="wiz-btns">
        <button class="btn ghost sm" type="button" id="useSampleUpload">Use sample file${sample ? ` (${sample.conversations} conversations)` : ''}</button>
        <button class="btn ghost sm" type="button" id="dlTemplate">Download CSV template</button>

      </div>
      ${banner}
      ${error ? `<div class="bn bad"><span>✕</span><div>${esc(error)}</div></div>` : ''}
    </div>
    <aside class="panel accepted-panel">
      <h3>Accepted &amp; rejected</h3>
      <p class="detect-note"><span class="up">Accepted:</span> paste, TXT, CSV, JSON, JSONL, XLSX, PDF, DOCX; audio is detected and refused with a reason when no ASR is configured</p>
      <p class="detect-note"><span class="up">CSV layouts:</span> canonical columns (conversation_id, role, message) or a transcript export (metadata preamble + Speaker / Content).</p>
      <p class="detect-note"><span class="dn">Refused:</span> audio without an ASR deployment, scanned PDFs without OCR, video, images, archives, HTML, XML, executables</p>
      <p class="detect-note">Why: each parser is attack surface; the Platform export is already structured.</p>
    </aside>
  </div>`;
}

function platformPanel(form, agent) {
  const preview = form.preview;
  return `<div class="bn warn">${icon('alert')}<div><b>P3 log export is not available</b> on this Platform (see Admin → Platform integration). The adapter test double can replay recorded conversations for the demonstration.</div></div>
    <div class="plat-form">
      <div><label class="fl" for="platformAgent">Agent</label>
        <select id="platformAgent">
          ${state.agents.map((item) => `<option value="${esc(item.id)}" ${item.id === form.agent ? 'selected' : ''} ${item.status === 'ready' ? '' : 'disabled'}>${esc(item.name)}${item.status === 'ready' ? '' : ` — ${item.status === 'blocked' ? 'blocked' : 'no recordings'}`}</option>`).join('')}
        </select>
      </div>
      <div><label class="fl" for="platformVersion">Version</label><input id="platformVersion" type="text" value="${esc(agent ? agent.version : '')}" readonly></div>
      <div><label class="fl" for="platformFrom">From</label><input id="platformFrom" type="date" value="${esc(form.platformFrom)}"></div>
      <div><label class="fl" for="platformTo">To</label><input id="platformTo" type="date" value="${esc(form.platformTo)}"></div>
      <div><label class="fl" for="platformMax">Max conversations</label><input id="platformMax" type="number" min="1" max="${agent ? Math.max(1, agent.conversations) : 1}" value="${Number(form.max) || 1}"></div>
    </div>
    <button class="btn ghost" type="button" id="loadPlatform">Load from test double${agent ? ` (${agent.conversations} recorded)` : ''}</button>
    ${preview ? (preview.reason
      ? `<div class="bn bad"><span>✕</span><div>${esc(preview.reason)}</div></div>`
      : `<div class="bn ok"><span>✓</span><div><b>${preview.conversations} conversations loaded</b> (read-only)${preview.captured_at ? ` · captured ${esc(when(preview.captured_at))}` : ''}</div></div>`) : ''}
    <p class="detect-note">AgentLens replays checked-in recordings through the read-only adapter. Nothing is sent to or changed on the Platform.</p>`;
}

function inspectionMarkup(inspection) {
  const detected = inspection.detected || {};
  const suggestion = inspection.suggestion;
  const preview = inspection.preview && inspection.preview[0];
  const warnings = inspection.warnings || [];
  const turns = preview && preview.turns
    ? preview.turns.slice(0, 4).map((turn) => `<li><b>${esc(turn.role)}</b> ${esc(turn.text)}</li>`).join('')
    : '';
  return `<div class="bn ok"><span>✓</span><div><b>Detected ${esc(detected.format || 'file')}</b> · ${esc(detected.confidence || 'unknown')} · ${esc(detected.reason || '')}${suggestion ? ` · mapping <b>${esc(suggestion.profile.id)}@${esc(suggestion.profile.version)}</b> via ${esc(suggestion.source)}` : ''}</div></div>
    ${warnings.length ? `<p class="note"><b>Warnings:</b> ${warnings.map(esc).join(' · ')}</p>` : ''}
    ${turns ? `<p class="note"><b>Preview</b> · ${esc(preview.conversation_id)}<ul>${turns}</ul></p>` : ''}`;
}

function validateStep(stats) {
  if (!stats || !Number(stats.conversations)) {
    const blocked = stats && stats.blocked;
    const message = stats && stats.reason
      ? stats.reason
      : blocked
        ? 'Import blocked: more than 20% of records are invalid. Fix the source and try again.'
        : 'No valid conversations yet. Go back and paste, upload or load conversations.';
    return `<div class="bn bad">${icon('alert')}<div>${esc(message)}</div></div>`;
  }
  const excluded = Number(stats.excluded) || 0;
  const invalid = Number(stats.invalid_pct) || 0;
  return `<section class="panel validate-panel">
    <div class="panel-head">
      <div><h2>Validate the source</h2><p>${esc(stats.name || sourceLabelLong())} · parsed with the same adapter the run will use.</p></div>
      <span class="pill ${stats.blocked ? 'alert' : 'ok'}">${stats.blocked ? 'blocked' : 'ready'}</span>
    </div>
    <div class="kpi-grid">
      <article class="kpi"><span class="l">Conversations</span><div class="v">${int(stats.conversations)}</div><span class="c">valid and scored</span></article>
      <article class="kpi"><span class="l">Messages</span><div class="v">${int(stats.turns)}</div><span class="c">turns detected</span></article>
      <article class="kpi"><span class="l">Excluded</span><div class="v ${excluded ? 'am' : ''}">${int(excluded)}</div><span class="c">${invalid}% invalid${invalid > 20 ? ' · blocked' : ''}</span></article>
      <article class="kpi"><span class="l">With tool traces</span><div class="v">${int(stats.tool_traces || 0)}</div><span class="c">conversations with tool turns</span></article>
    </div>
    ${state.form && state.form.upload && state.form.inspection ? inspectionMarkup(state.form.inspection) : ''}
    <p class="note validate-note">The engine masks PII before any model call. Records that cannot form a valid user/assistant exchange are excluded, never scored as zero.</p>
  </section>`;
}

function profileSummary(profiles, live) {
  const primary = profiles[0] || null;
  const calls = Math.max(1, Number(state.form.max) || 1) * 4 * Math.max(1, profiles.length);
  return `<div class="panel-head"><div><h2>Profiles</h2><p>${profiles.length} selected; each gets its own run and verdict.</p></div></div>
    <div class="plan-line"><span>Selected</span><b>${profiles.length || '—'}</b></div>
    <div class="plan-line"><span>First profile</span><b>${primary ? esc(primary.name) : '—'}</b></div>
    <div class="plan-line"><span>Pass threshold</span><b>${primary ? primary.threshold : '—'}</b></div>
    <div class="plan-line"><span>Min coverage</span><b>${primary ? `${primary.min_coverage}%` : '—'}</b></div>
    <div class="plan-line"><span>Metrics (first)</span><b>${primary ? primary.metrics : '—'}</b></div>
    <div class="plan-line"><span>Judge calls</span><b>${live ? calls : 0}</b></div>`;
}

function syncProfileSummary() {
  const box = $('#profile-summary');
  const form = state.form;
  if (box && form) box.innerHTML = profileSummary(form.profiles.map(profileOf).filter(Boolean), form.judge === 'llm');
}

function configStep(profiles, configured, live) {
  const form = state.form;
  const available = availableCount();
  const primary = profiles[0] || null;
  const calls = Math.max(1, Number(form.max) || 1) * 4 * Math.max(1, profiles.length);
  return `<div class="wiz-grid config-grid">
    <section class="panel form">
      <div class="field">
        <label>Evaluation profiles</label>
        <ul class="checklist profiles-check">
          ${state.profiles.map((item) => `<li><label><input type="checkbox" data-profile="${esc(item.id)}" ${form.profiles.includes(item.id) ? 'checked' : ''}> ${esc(item.name)} · ${item.metrics} metrics</label></li>`).join('')}
          <li><label><input type="checkbox" id="profileAll" ${form.profiles.length === state.profiles.length ? 'checked' : ''}> All profiles (${state.profiles.length} runs)</label></li>
        </ul>
        <p class="hint">Select one or more. Each profile runs as its own evaluation because its metrics, weights and pass threshold differ.</p>
      </div>
      <div class="field">
        <label>Judge</label>
        <div class="seg" role="group" aria-label="Judge">
          <button type="button" class="${form.judge === 'llm' ? 'on' : ''}" data-set="judge" data-value="llm" ${configured ? '' : 'disabled'}>Live model</button>
        </div>
        <p class="hint">${configured ? `Every metric is scored by ${esc(state.config.deployment)} against its rubric; each finding must cite the turns it used.` : 'The live model is unavailable because the server has no endpoint configured. There is no evaluation without it.'}</p>
        <label class="developer-toggle"><input type="checkbox" id="developerMode" ${form.developer ? 'checked' : ''}> Developer: pipeline check (fake judge)</label>
        ${form.developer ? `<div class="bn warn">${icon('alert')}<div><b>Pipeline check, not an evaluation.</b> The fake judge returns one fixed placeholder score for every metric. It exists to test the pipeline when the model is unreachable; its numbers say nothing about your data.</div></div>` : ''}
      </div>
      <div class="field">
        <label>Model connectivity</label>
        <div class="model-test">
          <button class="btn ghost sm" type="button" id="testModel">Test model</button>
          ${state.modelTest && state.modelTest.pending ? '<span class="hint">Testing...</span>' : ''}
          ${state.modelTest && !state.modelTest.pending ? (state.modelTest.ok ? `<span class="hint">Reachable in ${int(state.modelTest.latency_ms || 0)} ms</span>` : `<span class="hint">Failed: ${esc(state.modelTest.error || 'unknown error')}</span>`) : ''}
        </div>
        <p class="hint">Configured is not the same as reachable. A private endpoint also needs its network path.</p>
      </div>
      <div class="field">
        <label for="evalMax">Conversations to evaluate</label>
        <input id="evalMax" type="number" min="1" max="${Math.max(1, available)}" value="${Math.max(1, Math.min(Number(form.max) || 1, Math.max(1, available)))}">
        <p class="hint">${available} conversation${available === 1 ? '' : 's'} available from this source. Each selected profile evaluates the first ${Math.min(Number(form.max) || 1, available)} in source order.</p>
      </div>
      ${live && Number(form.max) > 20 ? `<div class="bn warn">${icon('alert')}<div><b>This live run is large.</b> About ${calls} model calls across ${profiles.length} profile${profiles.length === 1 ? '' : 's'}. Lower the count or narrow the profiles.</div></div>` : ''}
    </section>
    <aside class="eval-side">
      <section class="panel" id="profile-summary">${profileSummary(profiles, live)}</section>
      <section class="panel guard">
        <div class="panel-head"><div><h2>What the judge sees</h2><p>Guardrails applied before any call.</p></div></div>
        <ul class="checklist">
          <li>${icon('check')}<span>Masked text only; PII is replaced first.</span></li>
          <li>${icon('check')}<span>One call per metric family, not per metric.</span></li>
          <li>${icon('check')}<span>Citations are verified against the transcript.</span></li>
          <li>${icon('check')}<span>Code computes the score, coverage and verdict.</span></li>
        </ul>
      </section>
    </aside>
  </div>`;
}

function reviewStep(profiles, configured) {
  const form = state.form;
  const stats = datasetStats();
  const max = Math.max(1, Math.min(Number(form.max) || 1, Math.max(1, Number(stats && stats.conversations) || 1)));
  const live = form.judge === 'llm';
  const calls = live ? max * 4 * Math.max(1, profiles.length) : 0;
  const minutes = Math.max(1, Math.round((max * 40) / 60));
  const names = profiles.map((profile) => `${profile.name} @${profile.version}`).join(', ');
  return `<section class="panel review-panel">
    <div class="panel-head"><div><h2>Review</h2><p>Nothing has run yet. Starting writes ${profiles.length === 1 ? 'one run record' : `${profiles.length} run records`} and snapshots this configuration.</p></div></div>
    <div class="review-lines">
      <div class="plan-line"><span>Mode</span><b>Passive</b></div>
      <div class="plan-line"><span>Source</span><b>${esc(sourceLabelLong())}</b></div>
      <div class="plan-line"><span>Scope</span><b>${max} conversation${max === 1 ? '' : 's'} · first in source order</b></div>
      <div class="plan-line"><span>Profiles</span><b>${profiles.length} · ${esc(names)}</b></div>
      <div class="plan-line"><span>Judge</span><b>${live ? `Live model · ${esc(state.config.deployment)}` : 'Pipeline check (fake) — placeholder scores'}</b></div>
      <div class="plan-line"><span>Runs</span><b>${profiles.length} separate verdict${profiles.length === 1 ? '' : 's'}</b></div>
      <div class="plan-line"><span>Budget</span><b>${calls} model calls · ~${minutes} min</b></div>
      <div class="plan-line"><span>Safeguards</span><b>PII masked · evidence verified · score computed in code</b></div>
    </div>
    ${!live ? `<div class="bn warn">${icon('alert')}<div><b>Pipeline check, not an evaluation.</b> The fake judge gives every metric the same fixed placeholder score; a 75.8 says nothing about your data. Use Live model for findings that mean something.</div></div>` : ''}
    ${live && !configured ? `<div class="bn bad">${icon('alert')}<div>The live model is not configured. Go back and configure the endpoint; without it no evaluation can run.</div></div>` : ''}
    ${live && form.liveTestFailed ? `<div class="bn bad">${icon('alert')}<div>The last model test failed. Go back and test the endpoint; a run cannot start until it answers.</div></div>` : ''}
    ${live && max > 20 ? `<div class="bn warn">${icon('alert')}<div><b>Large live run.</b> ${calls} model calls across ${profiles.length} profile${profiles.length === 1 ? '' : 's'}. You can reduce the conversation count in the previous step.</div></div>` : ''}
  </section>`;
}

function stepValid() {
  const form = state.form;
  if (form.step === 1) return true;
  if (form.step === 2 || form.step === 3) return sourceReady();
  if (form.step === 4) return form.profiles.length > 0 && Number(form.max) >= 1;
  if (form.step === 5) {
    return (
      sourceReady() &&
      !(form.judge === 'llm' && !(state.config && state.config.configured)) &&
      !(form.judge === 'llm' && form.liveTestFailed)
    );
  }
  return false;
}

function viewEvaluate() {
  const form = state.form;
  const configured = !!(state.config && state.config.configured);
  const agent = agentOf(form.agent);
  const profiles = form.profiles.map(profileOf).filter(Boolean);
  const live = form.judge === 'llm';
  const stats = datasetStats();

  let body = '';
  if (form.step === 1) body = modeStep();
  else if (form.step === 2) {
    body = `<div class="tabs" role="tablist">
      ${[['paste', 'Paste'], ['upload', 'Upload file'], ['platform', 'Platform logs']].map(([value, label]) => `<button type="button" role="tab" aria-selected="${form.source === value}" class="tab ${form.source === value ? 'active' : ''}" data-set="source" data-value="${value}">${label}</button>`).join('')}
    </div>
    ${form.source === 'paste' ? pastePanel(form) : form.source === 'upload' ? uploadPanel(form) : platformPanel(form, agent)}`;
  } else if (form.step === 3) body = validateStep(stats);
  else if (form.step === 4) body = configStep(profiles, configured, live);
  else body = reviewStep(profiles, configured);

  return `
    <header class="page-head wizard-head">
      <div><h1>New Evaluation</h1><p class="sub">Five steps from source to verified results. Nothing runs until you press Start.</p></div>
    </header>
    ${stepper(form.step)}
    ${body}
    <div class="wizard-foot">
      <button class="btn ghost" type="button" id="wizBack" ${form.step === 1 ? 'disabled' : ''}>${icon('back')} Back</button>
      <button class="btn" type="button" id="wizNext" ${stepValid() ? '' : 'disabled'}>${form.step === 5 ? 'Start run' : 'Continue'} ${icon('arrow')}</button>
    </div>`;
}

function readFileText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('The file could not be read as UTF-8 text.'));
    reader.readAsText(file, 'utf-8');
  });
}
function readFileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const bytes = new Uint8Array(reader.result || new ArrayBuffer(0));
      let binary = '';
      for (let i = 0; i < bytes.length; i += 0x8000) {
        binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      }
      resolve(btoa(binary));
    };
    reader.onerror = () => reject(new Error('The file could not be read.'));
    reader.readAsArrayBuffer(file);
  });
}

function syncPlatformRange(agent) {
  const range = defaultRange(agent);
  state.form.platformFrom = range.from;
  state.form.platformTo = range.to;
}

function updateDetectDom(stats) {
  const conversations = $('#detectConvs');
  if (!conversations) return;
  conversations.textContent = `${stats.conversations} valid conversation(s)`;
  conversations.className = stats.conversations ? 'g' : 'a';
  const turns = $('#detectTurns');
  if (turns) turns.textContent = `${stats.turns} turns detected`;
  const excluded = $('#detectExc');
  if (excluded) {
    excluded.textContent = `${stats.excluded} excluded (missing user or assistant)`;
    excluded.className = stats.excluded ? 'r' : 'g';
  }
}

function syncWizardNext() {
  const next = $('#wizNext');
  if (next) next.disabled = !stepValid();
}

function applyDetection(stats, text) {
  const form = state.form;
  form.detection = stats;
  form.detectionFor = text;
  clampMax(Number(stats.conversations) || 1);
  updateDetectDom(stats);
  syncWizardNext();
}

function scheduleInspect(text) {
  if (detectionTimer) clearTimeout(detectionTimer);
  const seq = ++detectionSeq;
  const box = $('#detectError');
  if (box) {
    box.hidden = true;
    box.textContent = '';
  }
  detectionTimer = setTimeout(async () => {
    if (seq !== detectionSeq || !state.form) return;
    if (!text.trim()) {
      applyDetection({ ...EMPTY_DETECTION }, text);
      return;
    }
    try {
      const stats = await api('/inspect', { method: 'POST', body: JSON.stringify({ text }) });
      if (seq !== detectionSeq) return;
      applyDetection(stats, text);
    } catch (error) {
      if (seq !== detectionSeq) return;
      applyDetection({ ...EMPTY_DETECTION }, text);
      const target = $('#detectError');
      if (target) {
        target.hidden = false;
        target.textContent = error.message;
      }
    }
  }, 350);
}

async function uploadFile(file) {
  if (!file || !state.form) return;
  const form = state.form;
  const name = file.name || 'upload.txt';
  const suffix = (name.split('.').pop() || '').toLowerCase();
  form.upload = null;
  form.uploadError = null;
  if (!['txt', 'csv', 'tsv', 'json', 'jsonl', 'xlsx', 'pdf', 'docx', 'mp3', 'wav', 'm4a', 'mp4'].includes(suffix)) {
    form.uploadError = `HTTP 415 — .${suffix || '?'} files are not accepted. Accepted: TXT, CSV, JSON, JSONL, XLSX, PDF, DOCX and audio.`;
    render();
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    form.uploadError = `HTTP 413 — the file is ${bytesLabel(file.size)}; the limit is 10 MB.`;
    render();
    return;
  }
  let text = '';
  let dataBase64 = null;
  try {
    if (['xlsx', 'pdf', 'docx', 'mp3', 'wav', 'm4a', 'mp4'].includes(suffix)) {
      dataBase64 = await readFileBase64(file);
    } else {
      text = await readFileText(file);
    }
  } catch (error) {
    form.uploadError = error.message;
    render();
    return;
  }
  if (dataBase64 === null && text.includes('\u0000')) {
    form.uploadError = 'HTTP 415 — binary content detected. The extension does not match the file contents.';
    render();
    return;
  }
  form.uploading = name;
  form.inspection = null;
  render();
  const payload = dataBase64 === null ? { name, text } : { name, data_base64: dataBase64 };
  try {
    // Show what the engine understood before the run; the upload then uses the same automatic
    // mapping, so the preview and the evaluated conversations cannot disagree.
    form.inspection = await api('/inspect/file', { method: 'POST', body: JSON.stringify(payload) });
    const summary = await api('/uploads', {
      method: 'POST',
      body: JSON.stringify({ ...payload, auto: true }),
    });
    form.upload = summary;
    form.uploading = null;
    clampMax(Number(summary.conversations) || 1);
  } catch (error) {
    form.uploading = null;
    form.uploadError = `HTTP ${error.status || 422} — ${error.message}`;
  }
  render();
}

function bindEvaluate() {
  const form = state.form;

  $$('[data-set]').forEach((button) => {
    button.addEventListener('click', () => {
      const key = button.getAttribute('data-set');
      const value = button.getAttribute('data-value');
      if (form[key] === value) return;
      form[key] = value;
      if (key === 'judge') form.liveTestFailed = false;
      if (key === 'source') {
        if (value === 'platform') {
          let agent = agentOf(form.agent);
          if (!agent || agent.status !== 'ready') {
            agent = state.agents.find((item) => item.status === 'ready') || null;
            form.agent = agent ? agent.id : null;
          }
          form.preview = null;
          syncPlatformRange(agent);
          clampPlatformMax();
        } else if (value === 'upload') {
          if (form.upload) clampMax(Number(form.upload.conversations) || 1);
        } else if (value === 'paste') {
          if (form.detectionFor === form.text && form.detection) {
            clampMax(Number(form.detection.conversations) || 1);
          }
        }
      }
      render();
    });
  });

  $$('[data-profile]').forEach((box) => {
    box.addEventListener('change', () => {
      const id = box.getAttribute('data-profile');
      const all = $('#profileAll');
      if (box.checked) {
        if (!form.profiles.includes(id)) form.profiles.push(id);
        if (all) all.checked = form.profiles.length === state.profiles.length;
      } else {
        form.profiles = form.profiles.filter((item) => item !== id);
        if (all) all.checked = false;
      }
      // Re-render the side summary only. Rebuilding the panel would drop keyboard focus from the
      // checkbox the user is tabbing through.
      syncProfileSummary();
      syncWizardNext();
    });
  });

  const profileAll = $('#profileAll');
  if (profileAll) {
    profileAll.addEventListener('change', () => {
      form.profiles = profileAll.checked
        ? state.profiles.map((item) => item.id)
        : [state.profiles[0].id];
      $$('[data-profile]').forEach((box) => {
        box.checked = form.profiles.includes(box.getAttribute('data-profile'));
      });
      syncProfileSummary();
      syncWizardNext();
    });
  }

  const developerMode = $('#developerMode');
  if (developerMode) {
    developerMode.addEventListener('change', () => {
      form.developer = developerMode.checked;
      form.judge = developerMode.checked ? 'fake' : 'llm';
      form.liveTestFailed = false;
      render();
    });
  }

  const testModel = $('#testModel');
  if (testModel) {
    testModel.addEventListener('click', async () => {
      state.modelTest = { pending: true };
      render();
      try {
        const result = await api('/model/test', { method: 'POST' });
        state.modelTest = result;
        form.liveTestFailed = !result.ok;
        if (result.ok) toast(`Model reachable in ${result.latency_ms || 0} ms`);
        else toast('Model test failed', 'error');
      } catch (error) {
        state.modelTest = { ok: false, error: error.message };
        form.liveTestFailed = true;
        toast(error.message, 'error');
      }
      render();
    });
  }

  const text = $('#pasteText');
  if (text) {
    text.addEventListener('input', (event) => {
      form.text = event.target.value;
      form.detectionFor = null;
      syncWizardNext();
      scheduleInspect(form.text);
    });
  }

  const loadSample = $('#loadSamplePaste');
  if (loadSample) {
    loadSample.addEventListener('click', () => {
      if (!state.sample) return;
      form.text = state.sample.text;
      form.detection = {
        conversations: state.sample.conversations,
        turns: state.sample.turns,
        excluded: state.sample.excluded,
        invalid_pct: state.sample.invalid_pct,
        blocked: state.sample.blocked,
        tool_traces: state.sample.tool_traces,
      };
      form.detectionFor = form.text;
      clampMax(Number(state.sample.conversations) || 1);
      render();
    });
  }

  const clearPaste = $('#clearPaste');
  if (clearPaste) {
    clearPaste.addEventListener('click', () => {
      form.text = '';
      form.detection = { ...EMPTY_DETECTION };
      form.detectionFor = '';
      render();
    });
  }

  const file = $('#evFile');
  if (file) {
    file.addEventListener('change', (event) => {
      const picked = event.target.files && event.target.files[0];
      if (picked) uploadFile(picked);
    });
  }

  const dz = $('#dz');
  if (dz) {
    ['dragenter', 'dragover'].forEach((name) => {
      dz.addEventListener(name, (event) => {
        event.preventDefault();
        dz.classList.add('over');
      });
    });
    dz.addEventListener('dragleave', () => dz.classList.remove('over'));
    dz.addEventListener('drop', (event) => {
      event.preventDefault();
      dz.classList.remove('over');
      const picked = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
      if (picked) uploadFile(picked);
    });
  }

  const sampleUpload = $('#useSampleUpload');
  if (sampleUpload) {
    sampleUpload.addEventListener('click', async () => {
      form.upload = null;
      form.uploadError = null;
      form.uploading = 'the sample file';
      render();
      try {
        const summary = await api('/uploads/sample', { method: 'POST' });
        form.upload = summary;
        form.uploading = null;
        clampMax(Number(summary.conversations) || 1);
      } catch (error) {
        form.uploading = null;
        form.uploadError = `HTTP ${error.status || 422} — ${error.message}`;
      }
      render();
    });
  }

  const template = $('#dlTemplate');
  if (template) template.addEventListener('click', downloadCsvTemplate);


  const agentSelect = $('#platformAgent');
  if (agentSelect) {
    agentSelect.addEventListener('change', (event) => {
      form.agent = event.target.value;
      form.preview = null;
      syncPlatformRange(agentOf(form.agent));
      clampPlatformMax();
      render();
    });
  }

  const from = $('#platformFrom');
  if (from) {
    from.addEventListener('change', (event) => {
      form.platformFrom = event.target.value;
      form.preview = null;
      render();
    });
  }

  const to = $('#platformTo');
  if (to) {
    to.addEventListener('change', (event) => {
      form.platformTo = event.target.value;
      form.preview = null;
      render();
    });
  }

  const platformMax = $('#platformMax');
  if (platformMax) {
    platformMax.addEventListener('change', (event) => {
      form.max = Math.max(1, Number(event.target.value) || 1);
      clampPlatformMax();
      form.preview = null;
      render();
    });
  }

  const loadPlatform = $('#loadPlatform');
  if (loadPlatform) {
    loadPlatform.addEventListener('click', async () => {
      const agent = agentOf(form.agent);
      if (!agent) return;
      if (form.platformFrom && form.platformTo && form.platformFrom > form.platformTo) {
        form.preview = {
          conversations: 0,
          turns: 0,
          excluded: 0,
          invalid_pct: 0,
          blocked: false,
          tool_traces: 0,
          captured_at: agent.captured_at,
          reason: 'From date must be on or before To date.',
        };
        render();
        return;
      }
      loadPlatform.disabled = true;
      try {
        const preview = await api('/platform/preview', {
          method: 'POST',
          body: JSON.stringify({
            agent_id: form.agent,
            start_date: form.platformFrom || null,
            end_date: form.platformTo || null,
            max_conversations: Math.max(1, Number(form.max) || 1),
          }),
        });
        form.preview = preview;
        clampMax(Number(preview.conversations) || 1);
      } catch (error) {
        form.preview = {
          conversations: 0,
          turns: 0,
          excluded: 0,
          invalid_pct: 0,
          blocked: false,
          tool_traces: 0,
          captured_at: agent.captured_at,
          reason: error.message,
        };
      }
      render();
    });
  }

  const evalMax = $('#evalMax');
  if (evalMax) {
    evalMax.addEventListener('change', (event) => {
      const cap = Math.max(1, availableCount());
      form.max = Math.max(1, Math.min(Number(event.target.value) || 1, cap));
      render();
    });
  }

  const back = $('#wizBack');
  if (back) {
    back.addEventListener('click', () => {
      form.step = Math.max(1, form.step - 1);
      render();
    });
  }

  const next = $('#wizNext');
  if (next) {
    next.addEventListener('click', () => {
      if (!stepValid()) return;
      if (form.step === 5) {
        submitEvaluation();
        return;
      }
      if (form.step === 2) {
        const stats = datasetStats();
        if (stats) clampMax(Number(stats.conversations) || 1);
      }
      form.step = Math.min(5, form.step + 1);
      render();
    });
  }
}

async function submitEvaluation() {
  const form = state.form;
  const stats = datasetStats();
  if (!sourceReady() || !stats) {
    toast('Load a valid source before starting.', 'error');
    return;
  }
  if (form.source === 'upload' && !form.upload) {
    toast('Upload a file first.', 'error');
    return;
  }
  const agent = form.source === 'platform' ? agentOf(form.agent) : null;
  if (form.source === 'platform' && (!agent || agent.status !== 'ready')) {
    toast('Choose a platform agent with recorded conversations.', 'error');
    return;
  }
  if (form.judge === 'llm' && !(state.config && state.config.configured)) {
    toast('The model endpoint is not configured.', 'error');
    return;
  }
  if (form.judge === 'llm' && form.liveTestFailed) {
    toast('The model test failed; fix the endpoint before running.', 'error');
    return;
  }
  const profiles = form.profiles.slice();
  if (!profiles.length) {
    toast('Select at least one evaluation profile.', 'error');
    return;
  }
  const button = $('#wizNext');
  if (button) button.disabled = true;
  try {
    const base = {
      judge: form.judge,
      source: form.source,
      text: form.source === 'paste' ? form.text : null,
      upload_id: form.source === 'upload' && form.upload ? form.upload.id : null,
      platform_agent_id: form.source === 'platform' ? form.agent : null,
      platform_from: form.source === 'platform' ? form.platformFrom || null : null,
      platform_to: form.source === 'platform' ? form.platformTo || null : null,
      max_conversations: Math.max(1, Math.min(Number(form.max) || 1, availableCount())),
    };
    const runs = [];
    for (const profile of profiles) {
      runs.push(
        await api('/evaluations', {
          method: 'POST',
          body: JSON.stringify({ ...base, profile }),
        }),
      );
    }
    if (runs.length === 1) {
      toast('Evaluation queued.');
      const target = `#/runs/${runs[0].id}`;
      if (location.hash === target) render();
      else location.hash = target;
    } else {
      toast(`${runs.length} profile runs queued.`);
      location.hash = `#/batch/${runs.map((run) => run.id).join(',')}`;
    }
  } catch (error) {
    toast(error.message, 'error');
    if (button) button.disabled = false;
  }
}

/* ------------------------------------------------------------------ runs */

async function viewRuns() {
  const runs = await api('/evaluations');
  state.runs = runs;
  return `
    <header class="page-head">
      <div><span class="eyebrow">Run history</span><h1>Runs</h1>
        <p class="sub">Every evaluation in this process, newest first. The prototype keeps runs in memory; a restart clears them.</p>
      </div>
      <div class="head-actions"><a class="btn" href="#/evaluate">${icon('play')} New evaluation</a></div>
    </header>
    <section class="panel">
      <div class="panel-head"><div><h2>All runs</h2><p>${runs.length} run${runs.length === 1 ? '' : 's'} · ${runs.filter((run) => run.status === 'done').length} complete</p></div></div>
      ${runs.length ? runTable(runs) : emptyRuns()}
    </section>`;
}

async function viewBatch(route) {
  const ids = route.ids || [];
  const runs = await Promise.all(ids.map((id) => api(`/evaluations/${encodeURIComponent(id)}`)));
  const terminal = (status) => status === 'done' || status === 'error';
  if (runs.some((run) => !terminal(run.status))) state.pollBatch = ids;
  return `
    <a class="back" href="#/runs">${icon('back')} All runs</a>
    <header class="page-head">
      <div><span class="eyebrow">Multi-profile evaluation</span><h1>Batch results</h1>
        <p class="sub">${runs.length} profiles, each with its own run and verdict. Profiles are not averaged into one score because their metrics, weights and thresholds differ.</p>
      </div>
      <div class="head-actions"><a class="btn ghost sm" href="#/evaluate">${icon('play')} New evaluation</a></div>
    </header>
    <section class="panel">
      <div class="panel-head"><div><h2>Profile runs</h2><p>${runs.filter((run) => run.status === 'done').length} of ${runs.length} complete.</p></div></div>
      ${runs.length ? runTable(runs) : '<p class="note">No runs in this batch.</p>'}
    </section>`;
}

async function viewRun(route) {
  const id = encodeURIComponent(route.id);
  const summary = await api(`/evaluations/${id}`);
  if (summary.status !== 'done') {
    state.pollRun = route.id;
    return progressPanel(summary);
  }
  const [report, conversations, allRuns] = await Promise.all([
    api(`/evaluations/${id}/report`),
    api(`/evaluations/${id}/conversations`),
    api('/evaluations'),
  ]);
  const profile = profileOf(summary.profile);
  const verdict = String(summary.verdict || (report.verdict && report.verdict.verdict) || 'INCONCLUSIVE').toUpperCase();
  const cls = verdict === 'PASS' ? 'pass' : verdict === 'FAIL' ? 'fail' : 'inconclusive';
  const ring = verdict === 'PASS' ? '#8FE3C9' : verdict === 'FAIL' ? '#FF7468' : '#F2CB8A';
  const overall = summary.overall == null ? 0 : Number(summary.overall);
  const coverage = summary.coverage == null ? 0 : Number(summary.coverage);
  const evidence = summary.evidence || {};
  const critical = summary.critical_failures == null ? 0 : Number(summary.critical_failures);
  const reasons = (report.verdict && report.verdict.reasons) || [];
  const dimensions = (report.score && report.score.dimensions) || [];
  const metrics = report.metrics || [];
  const usage = report.judge_usage || null;
  const notAssessable = metrics.filter((metric) => metric.status === 'not_assessable').length;
  const applicable = metrics.length - notAssessable;
  const comparisons = allRuns
    .filter((run) => run.id !== summary.id && run.status === 'done')
    .slice(0, 4);
  const compareStrip = comparisons.length
    ? `<div class="compare-strip"><span class="eyebrow">Compare with</span>${comparisons
        .map(
          (run) =>
            `<a class="btn ghost sm" href="#/compare/${esc(summary.id)}/${esc(run.id)}">${esc(shortId(run.id))} · ${num(run.overall, 1)}</a>`,
        )
        .join('')}</div>`
    : '';

  return `
    <a class="back" href="#/runs">${icon('back')} All runs</a>
    <header class="page-head">
      <div>
        <span class="eyebrow">${esc(summary.profile)} · ${esc(judgeLabel(summary.judge))} judge</span>
        <h1>Run ${esc(shortId(summary.id))}</h1>
        <p class="sub">${esc(when(summary.created_at))} · ${esc(sourceLabel(summary.source))}${summary.agent ? ` · ${esc(summary.agent.name)} v${esc(summary.agent.version)}` : ''} · ${summary.sample_size} conversation${summary.sample_size === 1 ? '' : 's'}${summary.seeded ? ' · seeded from a recorded live run' : ''}${summary.persisted ? ' · saved to the ledger' : ''}${summary.persist_error ? ` · not saved: ${esc(summary.persist_error)}` : ''}</p>
      </div>
      <div class="head-actions">
        ${summary.seeded ? '<span class="pill amber">seeded</span>' : ''}
        ${summary.persisted ? '<span class="pill ok">saved</span>' : ''}
        ${verdictPill(verdict, 'done')}
        <a class="btn ghost sm" href="#/evaluate">New run</a>
      </div>
    </header>

    ${compareStrip}

    ${summary.judge === 'fake' ? `<div class="bn warn">${icon('alert')}<div><b>Pipeline check, not an evaluation.</b> The fake judge gives every metric the same fixed placeholder score. A number like 75.8 says nothing about your data; choose Live model for findings that mean something.</div></div>` : ''}

    <section class="verdict-panel ${cls}">
      <div class="ring" style="--pct:${Math.max(0, Math.min(100, overall))};--ring:${ring}">
        <div class="ring-inner"><b>${num(overall, 1)}</b><span>/ 100</span></div>
      </div>
      <div class="verdict-copy">
        <span class="eyebrow">Verdict</span>
        <h2 class="${cls}">${esc(verdict)}</h2>
        <ul class="reasons">
          ${reasons.map((reason) => `<li>${icon(reason.ok ? 'check' : 'alert', reason.ok ? 'ok' : 'bad')}<span>${esc(reason.text)}</span></li>`).join('')}
        </ul>
      </div>
      <div class="verdict-stats">
        <div><span>Coverage</span><b>${int(coverage)}%</b><small>min ${profile ? profile.min_coverage : 70}%</small></div>
        <div><span>Evidence</span><b>${evidence.valid_pct == null ? '—' : `${int(evidence.valid_pct)}%`}</b><small>${evidence.valid || 0} / ${evidence.judge_findings || 0} quotes</small></div>
        <div><span>Sample</span><b>${summary.sample_size}</b><small>min ${profile ? profile.min_sample : 30}</small></div>
        <div><span>Critical</span><b>${critical}</b><small>confirmed failures</small></div>
      </div>
    </section>

    <div class="dims">
      ${dimensions.map((dimension) => {
        const score = Number(dimension.score || 0);
        return `<article class="dim ${score < 50 ? 'low' : ''}">
          <span class="eyebrow">${esc(dimension.label || DIMS[dimension.dimension] || dimension.dimension)}</span>
          <div class="dim-score">${num(score, 1)}</div>
          <div class="bar"><i style="width:${Math.max(0, Math.min(100, score))}%"></i></div>
          <small>${Math.round(Number(dimension.weight || 0) * 100)}% weight · ${(dimension.metric_ids || []).length} metrics</small>
        </article>`;
      }).join('')}
    </div>

    <section class="panel">
      <div class="panel-head">
        <div><h2>Metrics</h2><p>${applicable} applicable · ${notAssessable} not assessable in this source.</p></div>
        <span class="pill">${esc(report.routing ? report.routing.mode : 'passive')}</span>
      </div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>Metric</th><th>Dimension</th><th>Status</th><th class="num">Score</th><th class="num">Findings</th><th class="num">Confidence</th><th>Note</th></tr></thead>
        <tbody>${metrics.map((metric) => `
          <tr class="${metric.status === 'not_assessable' ? 'muted' : ''}">
            <td><span class="metric-id">${esc(metric.metric_id)}</span><span class="metric-name">${esc(metric.name)}</span>${metric.critical ? ' <span class="pill alert">critical</span>' : ''}</td>
            <td><span class="dim-tag">${esc(metric.dimension)}</span></td>
            <td>${statusPill(metric.status)}</td>
            <td class="num">${metric.status === 'scored' ? num(metric.score, 1) : '—'}</td>
            <td class="num">${metric.n_assessed == null ? 0 : metric.n_assessed}</td>
            <td class="num">${metric.confidence == null ? '—' : `${int(Number(metric.confidence) * 100)}%`}</td>
            <td class="reason">${esc((metric.reasons || []).join('; '))}</td>
          </tr>`).join('')}</tbody>
      </table></div>
    </section>

    <section class="panel">
      <div class="panel-head">
        <div><h2>Conversations</h2><p>Open a conversation to read the transcript and verify each finding.</p></div>
        <span class="pill">${conversations.length}</span>
      </div>
      ${conversations.length ? `<div class="conv-list">${conversations.map((conversation) => {
        const score = Number(conversation.score || 0);
        return `<a class="conv" href="#/runs/${esc(summary.id)}/c/${esc(conversation.conversation_id)}">
          <div><b>${esc(conversation.conversation_id)}</b><small>${conversation.turns} turns</small></div>
          <div class="conv-score"><div class="bar"><i style="width:${Math.max(0, Math.min(100, score))}%"></i></div><span>${num(score, 1)}</span></div>
          <div class="conv-meta">${conversation.findings} findings · ${conversation.rejected} rejected</div>
          <span class="go">›</span>
        </a>`;
      }).join('')}</div>` : '<p class="note">No conversations in this run.</p>'}
    </section>

    <section class="panel">
      <div class="panel-head">
        <div><h2>Run ledger</h2><p>What the run called, and what it cost.</p></div>
        <span class="pill ${usage ? 'amber' : 'muted'}">${usage ? 'model-backed' : 'pipeline check'}</span>
      </div>
      ${usage ? `
        <div class="usage-grid">
          <div><dt>Model</dt><dd>${esc(usage.model || '—')}</dd></div>
          <div><dt>Deployment</dt><dd>${esc(usage.deployment || '—')}</dd></div>
          <div><dt>Calls</dt><dd>${usage.calls} ok · ${usage.attempts} attempts · ${usage.retries} retries</dd></div>
          <div><dt>Tokens</dt><dd>${usage.prompt_tokens} in · ${usage.completion_tokens} out</dd></div>
          <div><dt>Latency</dt><dd>${(Number(usage.latency_ms || 0) / 1000).toFixed(1)} s</dd></div>
          <div><dt>Estimated cost</dt><dd>${usage.estimated_cost_usd == null ? 'prices not configured' : `$${num(usage.estimated_cost_usd, 4)}`}</dd></div>
        </div>` : '<p class="note">The pipeline check runs in-process. There are no model calls, tokens or cost to report, and the scores are placeholders.</p>'}
      <div class="run-foot">
        <span>run key <code>${esc(report.run_key || '—')}</code></span>
        <span>${esc(report.mode || 'passive')} mode${report.profile && report.profile.version ? ` · profile v${esc(report.profile.version)}` : ''}</span>
      </div>
    </section>

    ${(report.judge_errors || []).length ? `<section class="panel error-panel">
      <div class="panel-head"><div><h2>Judge errors</h2><p>${report.judge_errors.length} call${report.judge_errors.length === 1 ? '' : 's'} failed during this run.</p></div></div>
      <ul class="na-list">${report.judge_errors.map((error) => `<li>${icon('alert')}<span>${esc(error)}</span></li>`).join('')}</ul>
    </section>` : ''}`;
}

function progressPanel(run) {
  if (run.status === 'error') {
    return `<a class="back" href="#/runs">${icon('back')} All runs</a>
      <section class="panel error-panel">
        <div class="empty">
          <span class="empty-orb" aria-hidden="true"></span>
          <h2>The run failed</h2>
          <p>${esc(run.error || 'The engine returned an error before producing a report.')}</p>
          <a class="btn ghost" href="#/evaluate">Back to evaluate</a>
        </div>
      </section>`;
  }
  const expected = Number(run.expected_calls || 0);
  const made = Number(run.calls_made || 0);
  const pipelineCheck = run.judge === 'fake';
  const pct = expected ? Math.min(96, Math.round((made / expected) * 100)) : 8;
  return `<a class="back" href="#/runs">${icon('back')} All runs</a>
    <header class="page-head">
      <div><span class="eyebrow">${esc(run.profile)} · ${esc(judgeLabel(run.judge))} judge</span><h1>Run ${esc(shortId(run.id))}</h1>
        <p class="sub">Started ${esc(when(run.created_at))} · ${run.sample_size || '…'} conversation${run.sample_size === 1 ? '' : 's'} · ${esc(sourceLabel(run.source))}${run.agent ? ` · ${esc(run.agent.name)} v${esc(run.agent.version)}` : ''}</p>
      </div>
      <div class="head-actions"><span class="pill amber"><span class="d"></span>${esc(run.status)}</span></div>
    </header>
    <section class="panel progress-panel">
      <div class="progress-head">
        <span class="spinner" aria-hidden="true"></span>
        <div><h2>Evaluating</h2><p>${pipelineCheck ? 'Pipeline check: the fake judge runs in-process; scores are placeholders.' : 'The live judge scores each family for several conversations at once.'}</p></div>
        <span class="pill">${elapsed(run.created_at)}s</span>
      </div>
      <div class="progress ${pipelineCheck ? 'indeterminate' : ''}"><i style="width:${pct}%"></i></div>
      <div class="progress-meta"><span>${pipelineCheck ? 'No model calls' : `${made} of ${expected} judge calls`}</span><span>${run.sample_size ? `${run.sample_size} conversations` : 'loading source'}</span></div>
      <p class="progress-foot">This page refreshes every 1.6 seconds. A four-conversation live run takes roughly two minutes; one conversation takes about forty seconds.</p>
    </section>`;
}

/* ------------------------------------------------------------------ evidence */

async function viewEvidence(route) {
  const id = encodeURIComponent(route.id);
  const cid = encodeURIComponent(route.cid);
  const [summary, report, detail] = await Promise.all([
    api(`/evaluations/${id}`),
    api(`/evaluations/${id}/report`),
    api(`/evaluations/${id}/conversations/${cid}`),
  ]);

  const findings = detail.findings || [];
  const rejected = detail.rejected || [];
  const turns = detail.turns || [];
  const citesByTurn = new Map();
  findings.forEach((finding) => {
    (finding.citations || []).forEach((citation) => {
      if (!citation.verified || citation.view !== 'analysis') return;
      const list = citesByTurn.get(citation.turn) || [];
      list.push({ ...citation, metric_id: finding.metric_id });
      citesByTurn.set(citation.turn, list);
    });
  });
  const notAssessable = (report.metrics || []).filter((metric) => metric.status === 'not_assessable');

  return `
    <a class="back" href="#/runs/${esc(summary.id)}">${icon('back')} Run ${esc(shortId(summary.id))}</a>
    <header class="page-head">
      <div><span class="eyebrow">Transcript & evidence</span><h1>${esc(detail.conversation_id)}</h1>
        <p class="sub">${turns.length} turns · score ${num(detail.score, 1)} · ${findings.length} findings · ${rejected.length} rejected. Highlighted spans are quotes the engine matched to a turn.</p>
      </div>
      <div class="head-actions">${verdictPill(summary.verdict, 'done')}<span class="pill amber">masked view</span></div>
    </header>

    <div class="split">
      <section class="panel transcript">
        <div class="transcript-head"><div><h2>Transcript</h2><p>Analysis text after PII masking. The judge read exactly this.</p></div><span class="pill">${turns.length} turns</span></div>
        <div class="turns">
          ${turns.map((turn) => {
            const cites = citesByTurn.get(turn.index) || [];
            return `<article class="turn ${turn.role === 'user' ? 'user' : ''} ${cites.length ? 'has-findings' : ''}" id="turn-${turn.index}">
              <div class="turn-head">
                <span class="role">${esc(turn.role)}</span>
                <span class="turn-n">turn ${turn.index}</span>
                ${cites.length ? `<span class="pill amber">${cites.length} cite${cites.length === 1 ? '' : 's'}</span>` : ''}
              </div>
              <div class="turn-text">${renderTurnText(turn.analysis_text || turn.display_text || '', cites)}</div>
            </article>`;
          }).join('')}
        </div>
      </section>

      <aside class="panel findings">
        <div class="findings-head"><div><h2>Findings</h2><p>${findings.length} scored · ${rejected.length} rejected</p></div><span class="pill">${findings.length}</span></div>
        <div class="findings-body">
          ${findings.map(findingCard).join('') || '<p class="note">No scored findings in this conversation.</p>'}
          ${rejected.length ? `<h3 class="subhead">Rejected</h3>${rejected.map(rejectedCard).join('')}` : ''}
          ${notAssessable.length ? `<h3 class="subhead">Not assessable</h3><ul class="na-list">${notAssessable.map((metric) => `<li><span class="metric-id">${esc(metric.metric_id)}</span><span>${esc((metric.reasons || ['no capability in source']).join('; '))}</span></li>`).join('')}</ul>` : ''}
        </div>
      </aside>
    </div>`;
}

function renderTurnText(text, cites) {
  const found = new Map();
  cites.forEach((cite) => {
    const quote = cite.quote || '';
    if (!quote) return;
    let from = 0;
    let index = text.indexOf(quote, from);
    while (index >= 0) {
      const key = `${index}:${quote.length}`;
      const range = found.get(key) || { start: index, end: index + quote.length, metrics: new Set() };
      range.metrics.add(cite.metric_id);
      found.set(key, range);
      from = index + quote.length;
      index = text.indexOf(quote, from);
    }
  });
  const ranges = Array.from(found.values()).sort((a, b) => a.start - b.start || b.end - a.end);
  if (ranges.length === 0) {
    const quote = cites.length ? `<div class="quote-note">${esc(cites[0].quote || '')}</div>` : '';
    return `${esc(text)}${quote}`;
  }
  let html = '';
  let cursor = 0;
  ranges.forEach((range) => {
    if (range.start < cursor) return;
    html += esc(text.slice(cursor, range.start));
    html += `<mark class="cite" title="${esc(Array.from(range.metrics).join(', '))}">${esc(text.slice(range.start, range.end))}</mark>`;
    cursor = range.end;
  });
  html += esc(text.slice(cursor));
  return html;
}

function findingCard(finding) {
  const citations = (finding.citations || []).filter((citation) => citation.verified);
  return `<article class="finding">
    <div class="f-head">
      <span class="metric-id">${esc(finding.metric_id)}</span>
      <span class="f-name">${esc(metricName(finding.metric_id))}</span>
      <span class="score-pill">${num(finding.normalised, 0)}</span>
    </div>
    <p class="rationale">${esc(finding.rationale)}</p>
    <div class="f-meta">
      <span>raw ${esc(finding.raw)}</span>
      <span>confidence ${int(Number(finding.confidence || 0) * 100)}%</span>
      ${finding.evidence_verified ? '<span class="ok">verified</span>' : ''}
      ${finding.critical ? '<span class="warn">critical</span>' : ''}
    </div>
    ${citations.length ? `<div class="chips">${citations.map((citation) => `<button type="button" class="cite-chip" data-turn="${citation.turn}">turn ${citation.turn}</button>`).join('')}</div>` : ''}
  </article>`;
}

function rejectedCard(finding) {
  const reason = (finding.citations || []).find((citation) => !citation.verified)?.reason || 'no verified citation';
  return `<article class="finding rejected">
    <div class="f-head"><span class="metric-id">${esc(finding.metric_id)}</span><span class="f-name">${esc(metricName(finding.metric_id))}</span><span class="pill alert">rejected</span></div>
    <p class="rationale">${esc(finding.rationale)}</p>
    <p class="f-reason">${esc(reason)}</p>
  </article>`;
}

function bindEvidence() {
  $$('.cite-chip').forEach((button) => {
    button.addEventListener('click', () => {
      const turn = document.getElementById(`turn-${button.getAttribute('data-turn')}`);
      if (!turn) return;
      turn.scrollIntoView({ behavior: 'smooth', block: 'center' });
      turn.classList.remove('flash');
      void turn.offsetWidth;
      turn.classList.add('flash');
    });
  });
}

/* ------------------------------------------------------------------ review */

async function viewReview() {
  const reviews = await api('/reviews');
  state.reviews = reviews;
  return `
    <header class="page-head">
      <div><span class="eyebrow">Review queue</span><h1>Findings a human should check</h1>
        <p class="sub">A judge finding whose citation could not be verified is not scored. It waits here with the reason, the rationale and a link back to the turn.</p>
      </div>
      <div class="head-actions"><span class="pill ${reviews.length ? 'alert' : 'ok'}">${reviews.length} open</span></div>
    </header>
    <div class="review-list">
      ${reviews.length ? reviews.map((review) => `
        <article class="review">
          <div class="review-top">
            <span class="metric-id">${esc(review.metric_id)}</span>
            <span class="f-name">${esc(metricName(review.metric_id))}</span>
            <span class="pill alert">rejected</span>
            <span class="review-run">${esc(shortId(review.run_id))} · ${esc(review.conversation_id)}</span>
          </div>
          <p class="review-why">${esc(review.reason)}</p>
          <p class="rationale">${esc(review.rationale)}</p>
          <div class="review-foot">
            <a class="lnk" href="#/runs/${esc(review.run_id)}/c/${esc(review.conversation_id)}">Open evidence ${icon('arrow')}</a>
            <button class="btn ghost sm" type="button" data-review="${esc(review.id)}">Mark reviewed</button>
          </div>
        </article>`).join('') : `<section class="panel"><div class="empty">
          <span class="empty-orb" aria-hidden="true"></span><h3>Nothing waiting</h3>
          <p>Rejected findings land here. Run the sample to see the review path.</p>
          <a class="btn" href="#/evaluate">${icon('play')} Run an evaluation</a>
        </div></section>`}
    </div>`;
}

function bindReview() {
  $$('[data-review]').forEach((button) => {
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        await api(`/reviews/${encodeURIComponent(button.getAttribute('data-review'))}/reviewed`, { method: 'POST' });
        toast('Marked reviewed.');
        await render();
      } catch (error) {
        toast(error.message, 'error');
        button.disabled = false;
      }
    });
  });
}

/* ------------------------------------------------------------------ compare */

async function viewCompare(route) {
  const left = encodeURIComponent(route.a);
  const right = encodeURIComponent(route.b);
  const [before, after] = await Promise.all([api(`/evaluations/${left}`), api(`/evaluations/${right}`)]);
  let diff = null;
  let reasons = [];
  try {
    diff = await api(`/evaluations/${left}/diff/${right}`);
  } catch (error) {
    if (error.status !== 409) throw error;
    try {
      reasons = JSON.parse(error.message).reasons || [];
    } catch (parseError) {
      reasons = [error.message];
    }
  }

  const header = `
    <a class="back" href="#/runs/${left}">${icon('back')} Run ${esc(shortId(route.a))}</a>
    <header class="page-head">
      <div>
        <span class="eyebrow">Compare</span>
        <h1>${esc(shortId(route.a))} <em>against</em> ${esc(shortId(route.b))}</h1>
        <p class="sub">${esc(when(before.created_at))} → ${esc(when(after.created_at))} · the server computes the differences from the two stored reports.</p>
      </div>
      <div class="head-actions">${verdictPill(before.verdict, before.status)} ${verdictPill(after.verdict, after.status)}</div>
    </header>`;

  if (!diff) {
    return `${header}
      <section class="panel error-panel"><div class="empty">
        <h2>These runs are not comparable</h2>
        <p>A difference between them would be arithmetic on scores that do not mean the same thing.</p>
        <ul class="reasons">${reasons.map((reason) => `<li>${icon('alert', 'bad')}<span>${esc(reason)}</span></li>`).join('')}</ul>
        <a class="btn ghost" href="#/runs">Back to runs</a>
      </div></section>`;
  }

  const fmt = (value) => (value == null ? '—' : num(value, 1));
  const change = (value) => {
    if (value == null || value === 0) return '<span class="pill muted">no change</span>';
    return `<span class="pill ${value > 0 ? 'ok' : 'alert'}">${value > 0 ? '+' : ''}${num(value, 1)}</span>`;
  };
  // A conversation scored in only one of the two runs has no delta; "no change" would claim a comparison that was never made.
  const pairedChange = (row) =>
    row.before == null || row.after == null ? '<span class="note">not in both runs</span>' : change(row.delta);

  const metricRows = diff.metrics
    .map(
      (row) => `<tr>
        <td><span class="metric-id">${esc(row.metric_id)}</span></td>
        <td>${esc(row.name || '—')}</td>
        <td class="num">${fmt(row.before)}</td>
        <td class="num">${fmt(row.after)}</td>
        <td class="num">${change(row.delta)}</td>
        <td>${esc(row.status_after || row.status_before || '—')}</td>
      </tr>`,
    )
    .join('');

  const conversationRows = diff.conversations
    .map(
      (row) => `<tr>
        <td>${esc(row.conversation_id)}</td>
        <td class="num">${fmt(row.before)}</td>
        <td class="num">${fmt(row.after)}</td>
        <td>${pairedChange(row)}</td>
      </tr>`,
    )
    .join('');

  return `${header}
    <div class="stats">
      <article class="stat"><span class="stat-label">Overall</span><b>${fmt(diff.before.overall)} → ${fmt(diff.after.overall)}</b><small>${change(diff.delta.overall)}</small></article>
      <article class="stat"><span class="stat-label">Coverage</span><b>${int(diff.before.coverage_pct)}% → ${int(diff.after.coverage_pct)}%</b><small>${change(diff.delta.coverage_pct)}</small></article>
      <article class="stat"><span class="stat-label">Verdict</span><b>${esc(diff.verdict.before)} → ${esc(diff.verdict.after)}</b><small>${diff.verdict.changed ? 'changed' : 'unchanged'}</small></article>
      <article class="stat"><span class="stat-label">Sample</span><b>${diff.before.sample_size} → ${diff.after.sample_size}</b><small>conversations assessed</small></article>
    </div>

    <section class="panel">
      <div class="panel-head"><div><h2>Metrics</h2><p>Before → after, with the signed change.</p></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>Metric</th><th>Name</th><th class="num">Before</th><th class="num">After</th><th class="num">Change</th><th>Status</th></tr></thead>
        <tbody>${metricRows || '<tr><td colspan="6">No metrics in either run.</td></tr>'}</tbody>
      </table></div>
    </section>

    <section class="panel">
      <div class="panel-head"><div><h2>Conversations</h2><p>Per-conversation score, newest run on the right.</p></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>Conversation</th><th class="num">Before</th><th class="num">After</th><th class="num">Change</th></tr></thead>
        <tbody>${conversationRows || '<tr><td colspan="4">No conversations in either run.</td></tr>'}</tbody>
      </table></div>
    </section>`;
}

/* ------------------------------------------------------------------ profiles */

function viewProfiles() {
  return `
    <header class="page-head">
      <div><span class="eyebrow">Profiles & metrics</span><h1>What can be judged</h1>
        <p class="sub">A profile selects the metrics in scope. The router then removes anything the source cannot support; those metrics are reported as not assessable, not scored as zero.</p>
      </div>
      <div class="head-actions"><span class="pill">${state.metrics.length} metrics</span></div>
    </header>
    <div class="profile-grid">
      ${state.profiles.map((profile) => `
        <article class="panel profile">
          <div class="profile-top"><span class="eyebrow">${esc(profile.id)} · v${profile.version}</span><span class="pill">${profile.metrics} metrics</span></div>
          <h2>${esc(profile.name)}</h2>
          <p>${esc(profile.description)}</p>
          <div class="chips">${(profile.dimensions || []).map((dimension) => `<span class="pill">${esc(DIMS[dimension] || dimension)}</span>`).join('')}</div>
          <div class="profile-meta">
            <div><dt>Pass</dt><dd>${profile.threshold}</dd></div>
            <div><dt>Min coverage</dt><dd>${profile.min_coverage}%</dd></div>
            <div><dt>Min sample</dt><dd>${profile.min_sample}</dd></div>
          </div>
        </article>`).join('')}
    </div>
    <section class="panel">
      <div class="panel-head"><div><h2>Metric catalogue</h2><p>Every metric the engine can route, with its method and source requirement.</p></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>Metric</th><th>Dimension</th><th>Method</th><th>Tier</th><th>Critical</th><th>Requires</th></tr></thead>
        <tbody>${state.metrics.map((metric) => `
          <tr>
            <td><span class="metric-id">${esc(metric.id)}</span><span class="metric-name">${esc(metric.name)}</span></td>
            <td><span class="dim-tag">${esc(metric.dimension)}</span></td>
            <td>${esc(metric.method)}</td>
            <td>${esc(metric.tier)}</td>
            <td>${metric.critical ? '<span class="pill alert">critical</span>' : '<span class="note">—</span>'}</td>
            <td>${(metric.requires || []).length ? metric.requires.map((item) => `<span class="dim-tag">${esc(item)}</span>`).join(' ') : '<span class="note">—</span>'}</td>
          </tr>`).join('')}</tbody>
      </table></div>
    </section>`;
}

/* ------------------------------------------------------------------ boot */

async function boot() {
  renderRail({ name: 'overview', path: '/' });
  try {
    const [health, system, config, profiles, metrics, reviews, agents, sample] = await Promise.all([
      api('/health'),
      api('/system'),
      api('/config'),
      api('/profiles'),
      api('/metrics'),
      api('/reviews'),
      api('/platform/agents'),
      api('/sample').catch(() => null),
    ]);
    state.health = health;
    state.system = system;
    state.config = config;
    state.profiles = profiles;
    state.metrics = metrics;
    state.reviews = reviews;
    state.agents = agents;
    state.sample = sample;
    const preferred = profiles.some((profile) => profile.id === 'support') ? 'support' : (profiles[0] && profiles[0].id) || 'support';
    const firstAgent = agents.find((agent) => agent.status === 'ready');
    const range = defaultRange(firstAgent);
    state.form = {
      step: 1,
      source: 'paste',
      profiles: [preferred],
  judge: 'llm',
  developer: false,
  liveTestFailed: false,
      text: '',
      detection: { ...EMPTY_DETECTION },
      detectionFor: '',
      upload: null,
      inspection: null,
      uploadError: null,
      uploading: null,
      agent: firstAgent ? firstAgent.id : null,
      platformFrom: range.from,
      platformTo: range.to,
      preview: null,
      max: 4,
    };
  } catch (error) {
    $('#main').innerHTML = errorPage(error);
    bindCommon({ name: 'overview', path: '/' });
    return;
  }
  if (!location.hash) history.replaceState(null, '', '#/');
  await render();
}

window.addEventListener('hashchange', () => {
  if (state.form) render();
});

boot();

