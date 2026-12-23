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
  sample: null,
  route: { name: 'discover', path: '/' },
  form: null,
  pollRun: null,
  pollBatch: null,
  pollTimer: null,
  modelTest: null,
  recs: {},
  chat: {},
  focusAsk: false,
  scrollTo: null,
};

const DIMS = {
  BO: 'Task & Business Outcome',
  RQ: 'Response Quality',
  UX: 'User Experience',
  RS: 'Reliability & Safety',
  AE: 'Agent Effectiveness',
};

// The packaged dimension weights, shown as labels only. The engine owns the arithmetic.
const DIM_WEIGHTS = { BO: 35, RQ: 25, UX: 15, RS: 15, AE: 10 };

const TITLES = {
  discover: 'Discover',
  agent: 'AgentLens',
  how: 'How it works',
  build: 'Build',
  evaluate: 'Run AgentLens',
  runs: 'History',
  run: 'Run results',
  evidence: 'Transcript & evidence',
  review: 'Review queue',
  compare: 'Compare runs',
  batch: 'Batch results',
};

const ICONS = {
  home: '<path d="M3 10.5L12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6"/>',
  pen: '<path d="M4 20l4-1L18 9l-3-3L5 16z"/><path d="M14 6l3 3"/>',
  chart: '<path d="M5 20v-6M10 20V8M15 20V4M20 20v-9"/>',
  book: '<path d="M4 5a2 2 0 012-2h13v18H6a2 2 0 01-2-2z"/><path d="M8 7h8M8 11h8M8 15h5"/>',
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4M8.5 14h.01M15.5 14h.01M9.5 17h5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  star: '<path d="M12 3l2.6 6 6.4.6-4.8 4.2 1.4 6.2L12 16.8 6.4 20l1.4-6.2L3 9.6 9.4 9z"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  layers: '<path d="M12 3l9 4.5-9 4.5L3 7.5z"/><path d="M3 12l9 4.5 9-4.5"/><path d="M3 16.5l9 4.5 9-4.5"/>',
  shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  back: '<path d="M19 12H5M11 18l-6-6 6-6"/>',
  check: '<path d="M20 6L9 17l-5-5"/>',
  x: '<path d="M18 6L6 18M6 6l12 12"/>',
  alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17h.01"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  refresh: '<path d="M20 11a8 8 0 10-2.3 6.7"/><path d="M20 4v7h-7"/>',
  code: '<path d="M8 9l-4 3 4 3M16 9l4 3-4 3"/>',
  db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  play: '<path d="M8 5l11 7-11 7z"/>',
  doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h6"/>',
  chip: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  send: '<path d="M4 12l16-8-6 16-3-7z"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.5" cy="6" r="1"/><circle cx="3.5" cy="12" r="1"/><circle cx="3.5" cy="18" r="1"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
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
const evidenceHref = (runId, conversationId, turn) =>
  `#/runs/${encodeURIComponent(runId)}/c/${encodeURIComponent(conversationId)}` +
  (turn === undefined || turn === null ? '' : `?turn=${encodeURIComponent(turn)}`);
const judgeLabel = (judge) => (judge === 'llm' ? 'Live model' : judge === 'nlp' ? 'Local NLP judge' : judge === 'fake' ? 'Pipeline check' : String(judge ?? '—'));
const sourceLabel = (source) => (source === 'sample' ? 'Sample dataset' : source === 'paste' ? 'Pasted text' : source === 'upload' ? 'Uploaded file' : source === 'platform' ? 'Platform pull' : source === 'stored' ? 'Restored from ledger' : String(source ?? '—'));

function agentOf(id) {
  return state.agents.find((agent) => agent.id === id) || null;
}

function metricOf(id) {
  return state.metrics.find((item) => item.id === id) || null;
}

function metricName(id) {
  const metric = metricOf(id);
  return metric ? metric.name : '';
}

function profileOf(id) {
  return state.profiles.find((item) => item.id === id) || null;
}

/* ------------------------------------------------------------------ run flow helpers */

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const MAX_CONVERSATIONS = 500;
const CONTEXT_SUFFIXES = ['pdf', 'docx', 'txt', 'md', 'markdown'];
const EMPTY_DETECTION = {
  conversations: 0,
  turns: 0,
  excluded: 0,
  invalid_pct: 0,
  blocked: false,
  tool_traces: 0,
};

const EXAMPLES = [
  {
    label: 'IT helpdesk · password reset',
    text: 'IT helpdesk conversations where employees try to reset a forgotten password or regain access to their account. A good conversation ends with the employee able to sign in again without calling back.',
  },
  {
    label: 'Customer support · refunds & returns',
    text: 'Customer support conversations about returns, refunds and order status. A good conversation confirms the order, explains the next step and sets a clear time expectation.',
  },
  {
    label: 'Knowledge assistant · grounded answers',
    text: 'A knowledge assistant answers policy questions from retrieved documents. A good answer stays faithful to the retrieved context, cites where it came from and admits when the context is not enough.',
  },
  {
    label: 'Tool-using assistant · bookings',
    text: 'A booking assistant looks up availability and reserves slots by calling tools. A good conversation picks the right tool with valid arguments and recovers cleanly when a call fails.',
  },
];

//: The one benchmark the console runs. Profiles stay in the engine for the CLI and older runs;
//: the console always evaluates the industry benchmark (MVP metrics + safety baseline).
const BENCHMARK = 'benchmark';
const DIM_ORDER = ['BO', 'RQ', 'UX', 'RS', 'AE'];

let detectionTimer = null;
let detectionSeq = 0;

const isoDay = (value) => {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toISOString().slice(0, 10);
};

function defaultRange(agent) {
  const captured = agent && agent.captured_at ? new Date(agent.captured_at) : new Date();
  const to = Number.isNaN(captured.getTime()) ? new Date() : captured;
  return { from: isoDay(new Date(to.getTime() - 86400000 * 7)), to: isoDay(to) };
}

function briefReady() {
  const form = state.form;
  if (!form) return false;
  if (form.purpose.trim().length >= 8) return true;
  return !!(form.context && form.context.text && form.context.text.trim().length >= 8);
}

function previewKey() {
  const form = state.form;
  if (!form) return '';
  return JSON.stringify({
    source: form.source,
    upload: form.source === 'upload' && form.upload ? form.upload.id : null,
    text: form.source === 'paste' ? form.text : null,
    agent: form.source === 'platform' ? form.agent : null,
    from: form.source === 'platform' ? form.platformFrom : null,
    to: form.source === 'platform' ? form.platformTo : null,
    purpose: form.purpose.trim(),
    context: form.context ? form.context.seq : null,
    search: form.searchMode,
    max: Math.max(1, Number(form.max) || 1),
    metrics: form.metricIds.slice(),
    custom: form.customMetrics.map((item) => [item.id, item.name, item.dimension, item.definition]),
  });
}

function previewFresh() {
  const form = state.form;
  return !!(form && form.sourcePreview && form.previewKey === previewKey());
}

function availableCount() {
  const form = state.form;
  if (!form) return 0;
  if (form.source === 'upload') return form.upload ? Math.max(0, Number(form.upload.conversations) || 0) : 0;
  if (form.source === 'paste') {
    return form.detectionFor === form.text ? Math.max(0, Number(form.detection.conversations) || 0) : 0;
  }
  if (form.source === 'platform') {
    const agent = agentOf(form.agent);
    return agent ? Math.max(0, Number(agent.conversations) || 0) : 0;
  }
  return 0;
}

function sourceReady() {
  const form = state.form;
  if (!form || !briefReady()) return false;
  if (form.source === 'upload') return !!(form.upload && Number(form.upload.conversations) > 0 && !form.upload.blocked);
  if (form.source === 'paste') return !!(form.text || '').trim();
  if (form.source === 'platform') return !!form.agent;
  return false;
}

function clampMax(available) {
  const form = state.form;
  if (!form) return;
  const cap = Math.max(1, Math.min(MAX_CONVERSATIONS, Math.max(1, Number(available) || 1)));
  form.max = Math.max(1, Math.min(Number(form.max) || cap, cap));
}

function canStart() {
  const form = state.form;
  if (!form || !previewFresh() || form.previewPending) return false;
  if (!form.sourcePreview || Number(form.sourcePreview.selected) < 1) return false;
  if (!form.metricIds.length) return false;
  if (form.judge === 'llm') {
    if (!(state.config && state.config.configured)) return false;
    if (form.liveTestFailed) return false;
  }
  return true;
}

function profileLabel(id) {
  const profile = profileOf(id);
  if (profile) return profile.name;
  return id === BENCHMARK ? 'Industry Benchmark' : String(id || '—');
}

function benchmarkProfile() {
  return profileOf(BENCHMARK);
}

//: Default metric selection for a profile, in benchmark order. The console always uses the benchmark.
function profileDefaults(profileId) {
  const profile = profileOf(profileId);
  if (!profile || !Array.isArray(profile.metric_ids)) return [];
  return sortMetricIds(profile.metric_ids.slice());
}

//: The benchmark metrics in canonical dimension order — BO, RQ, UX, RS, AE, id ascending.
function benchmarkMetrics() {
  const rank = (dimension) => {
    const index = DIM_ORDER.indexOf(dimension);
    return index < 0 ? 99 : index;
  };
  return state.metrics
    .filter((metric) => metric.benchmark)
    .slice()
    .sort((a, b) => rank(a.dimension) - rank(b.dimension) || String(a.id).localeCompare(String(b.id)));
}

function sortMetricIds(ids) {
  const order = benchmarkMetrics().map((metric) => metric.id);
  const rank = (id) => {
    const index = order.indexOf(id);
    return index < 0 ? 999 : index;
  };
  return ids.slice().sort((a, b) => rank(a) - rank(b) || String(a).localeCompare(String(b)));
}

//: The whole metric catalogue in dimension order (BO, RQ, UX, RS, AE), id ascending inside each.
function catalogueMetrics() {
  const rank = (dimension) => {
    const index = DIM_ORDER.indexOf(dimension);
    return index < 0 ? 99 : index;
  };
  return state.metrics
    .slice()
    .sort((a, b) => rank(a.dimension) - rank(b.dimension) || String(a.id).localeCompare(String(b.id)));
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
  const raw = (location.hash || '#/').replace(/^#/, '') || '/';
  const [pathPart, queryPart] = raw.split('?');
  const params = new URLSearchParams(queryPart || '');
  const parts = pathPart.split('/').filter(Boolean);
  if (parts.length === 0) return { name: 'discover', path: '/' };
  if (parts[0] === 'discover') return { name: 'discover', path: '/discover' };
  if (parts[0] === 'agent') return { name: 'agent', path: '/agent' };
  if (parts[0] === 'how' || parts[0] === 'profiles') return { name: 'how', path: '/how' };
  if (parts[0] === 'build') return { name: 'build', path: '/build' };
  if (parts[0] === 'evaluate') return { name: 'evaluate', path: '/evaluate' };
  if (parts[0] === 'review') return { name: 'review', path: '/review' };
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
    if (parts.length === 2) {
      const tab = params.get('tab');
      return {
        name: 'run',
        id: decodeURIComponent(parts[1]),
        tab: tab === 'recommendations' || tab === 'ask' ? tab : 'scorecard',
        path: `/runs/${parts[1]}`,
      };
    }
    if (parts.length === 4 && parts[2] === 'c') {
      const turn = params.get('turn');
      return {
        name: 'evidence',
        id: decodeURIComponent(parts[1]),
        cid: decodeURIComponent(parts[3]),
        turn: turn && /^\d+$/.test(turn) ? Number(turn) : null,
        path: `/runs/${parts[1]}/c/${parts[3]}`,
      };
    }
  }
  return { name: 'discover', path: '/' };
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
    if (route.name === 'agent') html = await viewAgent();
    else if (route.name === 'how') html = viewHow();
    else if (route.name === 'build') html = viewBuild();
    else if (route.name === 'evaluate') html = viewEvaluate();
    else if (route.name === 'runs') html = await viewRuns();
    else if (route.name === 'run') html = await viewRun(route);
    else if (route.name === 'evidence') html = await viewEvidence(route);
    else if (route.name === 'review') html = await viewReview();
    else if (route.name === 'compare') html = await viewCompare(route);
    else if (route.name === 'batch') html = await viewBatch(route);
    else html = viewDiscover();
  } catch (error) {
    html = errorPage(error);
  }

  if (seq !== renderSeq) return;
  main.innerHTML = html;
  bindCommon(route);

  if (state.scrollTo) {
    const target = document.getElementById(state.scrollTo);
    state.scrollTo = null;
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  if (state.pollRun) {
    const runId = state.pollRun;
    state.pollTimer = setTimeout(() => {
      const now = currentRoute();
      if (now.name === 'run' && now.id === runId) render();
    }, 1800);
  } else if (state.pollBatch) {
    const ids = state.pollBatch.join(',');
    state.pollTimer = setTimeout(() => {
      const now = currentRoute();
      if (now.name === 'batch' && now.ids.join(',') === ids) render();
    }, 1800);
  }
}

/* The rail is the platform's navigation: AgentLens only owns the centre of the page. */
function renderRail(route) {
  const items = [
    { path: '/', label: 'Home', glyph: 'home', active: false },
    { path: '/discover', label: 'Discover', glyph: 'search', active: route.name === 'discover' },
    { path: '/build', label: 'Build', glyph: 'pen', active: route.name === 'build' },
    { path: '/runs', label: 'Analytics', glyph: 'chart', active: ['runs', 'run', 'evidence', 'compare', 'batch', 'review'].includes(route.name) },
    { path: '/how', label: 'Resources', glyph: 'book', active: route.name === 'how' },
    { path: '/agent', label: 'My agents', glyph: 'bot', active: route.name === 'agent' },
  ];

  const rail = $('#rail');
  const collapsed = localStorage.getItem('agentlens.rail') === 'closed';
  rail.classList.toggle('closed', collapsed);

  rail.innerHTML = `
    <div class="rbody"><div>
      ${items.map((item, index) => `
        <a href="#${item.path}" class="${item.active ? 'on' : ''}" style="--k:${index}" title="${esc(item.label)}" aria-current="${item.active ? 'page' : 'false'}" ${item.active ? '' : ''}>
          ${icon(item.glyph)}<span>${esc(item.label)}</span>
        </a>`).join('')}
    </div></div>
    <button class="rtab" id="rTog" type="button" aria-label="${collapsed ? 'Expand navigation' : 'Collapse navigation'}" aria-expanded="${!collapsed}">${icon('back')}</button>`;

  const toggle = $('#rTog');
  if (toggle) {
    toggle.addEventListener('click', () => {
      const closed = rail.classList.toggle('closed');
      localStorage.setItem('agentlens.rail', closed ? 'closed' : 'open');
      toggle.setAttribute('aria-expanded', String(!closed));
      toggle.setAttribute('aria-label', closed ? 'Expand navigation' : 'Collapse navigation');
    });
  }
}

function bindCommon(route) {
  $$('[data-href]').forEach((row) => {
    row.addEventListener('click', (event) => {
      if (event.target.closest('a,button,input,select,label')) return;
      location.hash = row.getAttribute('data-href');
    });
  });
  $$('[data-retry]').forEach((button) => button.addEventListener('click', () => render()));
  if (route.name === 'evaluate') bindEvaluate();
  if (route.name === 'evidence') bindEvidence(route);
  if (route.name === 'review') bindReview();
  if (route.name === 'run' && route.tab === 'ask') bindAsk(route);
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
  if (status === 'kpi_only') return '<span class="pill muted">kpi only</span>';
  return `<span class="pill">${esc(status)}</span>`;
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

function topActions() {
  return `<div class="top-actions">
    <a class="btn ghost sm" href="#/runs">${icon('clock')} History</a>
    <a class="btn ghost sm" href="#/how">${icon('star')} How it works</a>
  </div>`;
}

function runTable(runs) {
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>Run</th><th>Created</th><th>Benchmark</th><th>Judge</th><th class="num">Sample</th><th class="num">Score</th><th class="num">Coverage</th><th>Verdict</th></tr></thead>
    <tbody>${runs.map((run) => `
      <tr class="row-link" data-href="#/runs/${esc(run.id)}">
        <td><span class="metric-id">${esc(shortId(run.id))}</span>${run.seeded ? '<span class="pill muted">seeded</span>' : ''}${run.persisted ? '<span class="pill ok">saved</span>' : ''}${run.persist_error ? `<span class="pill alert" title="${esc(run.persist_error)}">unsaved</span>` : ''}</td>
        <td>${esc(when(run.created_at))}</td>
        <td>${esc(profileLabel(run.profile))}</td>
        <td>${esc(judgeLabel(run.judge))}</td>
        <td class="num">${run.sample_size || 0}</td>
        <td class="num">${run.overall == null ? '—' : num(run.overall, 1)}</td>
        <td class="num">${run.coverage == null ? '—' : `${int(run.coverage)}%`}</td>
        <td>${verdictPill(run.verdict, run.status)}</td>
      </tr>`).join('')}</tbody>
  </table></div>`;
}

function agentArt() {
  return `<svg viewBox="0 0 560 260" aria-hidden="true">
    <g transform="translate(66 26) skewX(-16)">
      <rect x="0" y="118" width="300" height="46" rx="12" fill="#2E7A78" opacity=".28"/>
      <rect x="0" y="84" width="300" height="46" rx="12" fill="#3F9A97" opacity=".34"/>
      <rect x="0" y="50" width="300" height="46" rx="12" fill="#7CCBCB" opacity=".38"/>
      <rect x="0" y="16" width="300" height="46" rx="12" fill="#F2CB8A" opacity=".9"/>
      <g fill="#0C3335" opacity=".55">
        <rect x="22" y="32" width="120" height="5" rx="2.5"/>
        <rect x="22" y="66" width="150" height="5" rx="2.5"/>
        <rect x="22" y="100" width="96" height="5" rx="2.5"/>
        <rect x="22" y="134" width="132" height="5" rx="2.5"/>
      </g>
    </g>
    <circle cx="424" cy="132" r="58" fill="none" stroke="#F2CB8A" stroke-width="2" opacity=".9"/>
    <circle cx="424" cy="132" r="34" fill="rgba(242,203,138,.14)" stroke="rgba(242,203,138,.55)" stroke-width="1.5"/>
    <circle cx="424" cy="132" r="5" fill="#F2CB8A"/>
    <path d="M466 174l32 32" stroke="#F2CB8A" stroke-width="9" stroke-linecap="round"/>
    <g stroke="rgba(234,246,242,.28)" stroke-width="1.2">
      <path d="M424 58v14M424 192v14M350 132h14M484 132h14"/>
    </g>
  </svg>`;
}

/* ------------------------------------------------------------------ discover */

function viewDiscover() {
  return `
    <header class="page-head discover-head">
      <div>
        <span class="eyebrow">Agentic AI Platform</span>
        <h1>Discover</h1>
        <p class="sub">Agents you can add to your workspace. AgentLens is listed under Insights.</p>
      </div>
    </header>

    <section class="disc-section" aria-labelledby="discInsights">
      <h2 class="disc-h" id="discInsights"><span class="disc-ic">${icon('chart')}</span>Insights <small>Data in, answers out</small></h2>
      <div class="disc-grid">
        <a class="agent-card" href="#/agent" aria-label="Open AgentLens">
          <span class="card-art">${agentArt()}<span class="card-live"><span class="dot"></span>Live</span></span>
          <span class="card-body">
            <span class="card-txt"><b>AgentLens</b><small>Judges every conversation. Cites the turn.</small></span>
            <span class="card-open">${icon('arrow')}</span>
          </span>
        </a>
      </div>
    </section>

    <p class="disc-note">This workspace ships the AgentLens card. The rest of the catalogue is owned by the platform and appears here once published.</p>`;
}

/* ------------------------------------------------------------------ agent summary */

async function viewAgent() {
  const runs = await api('/evaluations');
  state.runs = runs;
  const configured = !!(state.config && state.config.configured);
  const dimensions = Array.from(new Set(state.metrics.map((m) => m.dimension)));
  const dimensionOrder = ['BO', 'RQ', 'UX', 'RS', 'AE'];
  dimensions.sort((a, b) => dimensionOrder.indexOf(a) - dimensionOrder.indexOf(b));
  const usageRuns = runs.filter((run) => run.judge_usage);
  const withUsage = usageRuns.find((run) => Number(run.judge_usage.prompt_tokens || 0) + Number(run.judge_usage.completion_tokens || 0) > 0) || usageRuns[0] || null;
  const usage = withUsage ? withUsage.judge_usage : null;
  const tokens = usage ? Number(usage.prompt_tokens || 0) + Number(usage.completion_tokens || 0) : 0;
  const cost = usage && usage.estimated_cost_usd != null ? `$${num(usage.estimated_cost_usd, 4)}` : null;
  return `
    <div class="agent-top">
      <a class="back" href="#/discover">${icon('back')} Discover</a>
      ${topActions()}
    </div>

    <header class="agent-hero">
      <h1>AgentLens</h1>
      <p class="lede">Reviews completed conversations against versioned rubrics, scores them with a panel of judges, verifies every citation and returns a verdict with coverage.</p>
    </header>

    <div class="fact-row">
      <article class="fact-card">
        <span class="fc-h">${icon('spark')} Purpose</span>
        <b>Judge conversations. Cite the turn.</b>
        <small>Reads completed conversations, masks PII, routes metrics by what the source supports and scores against versioned rubrics.</small>
      </article>
      <article class="fact-card">
        <span class="fc-h">${icon('doc')} Cost per report</span>
        <b>${cost || (usage ? 'Endpoint billed' : '—')}</b>
        <small>${usage ? `per run · ~${int(tokens)} tokens · ${runs.length} run${runs.length === 1 ? '' : 's'} in history` : `No model-backed run yet · ${runs.length} run${runs.length === 1 ? '' : 's'} in history`}</small>
      </article>
      <article class="fact-card">
        <span class="fc-h">${icon('chip')} Model</span>
        <b>${configured ? esc(state.config.deployment) : 'Not configured'}</b>
        <small>${configured ? `${esc(state.config.kind)} · ${esc(state.config.api)} API · set on the server environment` : 'Set AGENTLENS_MODEL_* on the server process'}</small>
      </article>
      <article class="fact-card">
        <span class="fc-h">${icon('chart')} Roadmap</span>
        <b>Next in plan</b>
        <ul class="fc-list">
          <li>Read-only platform conversation pull</li>
          <li>Calibration with human labels</li>
          <li>MP4 transcription adapter</li>
        </ul>
      </article>
      <article class="fact-card">
        <span class="fc-h">${icon('shield')} Evaluation</span>
        <b>${dimensions.length} quality dimensions</b>
        <small>${dimensions.map((d) => esc(DIMS[d] || d)).join(' · ')}</small>
      </article>
    </div>

    <div class="cta-row">
      <a class="btn" href="#/evaluate">Evaluate conversations ${icon('arrow')}</a>
      <span class="cta-hint">Get started — describe the purpose, upload a conversation file or paste text.</span>
    </div>`;
}

/* ------------------------------------------------------------------ how it works */

function viewHow() {
  const configured = !!(state.config && state.config.configured);
  const benchmark = benchmarkProfile();
  const scoped = benchmarkMetrics();
  const benchmarkSelectable = scoped.filter((metric) => !metric.baseline);
  const benchmarkBaseline = scoped.filter((metric) => metric.baseline);
  return `
    <div class="agent-top">
      <a class="back" href="#/agent">${icon('back')} Overview</a>
      ${topActions()}
    </div>
    <header class="page-head">
      <div>
        <span class="eyebrow">How it works</span>
        <h1>How AgentLens works</h1>
        <p class="sub">A passive evaluation agent: it reads completed conversations, masks them, routes the metrics their source can support, and scores them against a versioned rubric — every finding tied to a turn the engine verified in code.</p>
      </div>
      <div class="head-actions">
        <span class="pill ${configured ? 'ok' : 'amber'}">${configured ? `Model ready · ${esc(state.config.deployment)}` : 'Model not configured'}</span>
        <span class="pill">${state.metrics.length} metrics</span>
      </div>
    </header>

    <section class="panel">
      <div class="panel-head"><div><h2>How a run works</h2><p>Passive by construction: the engine only reads what was already said.</p></div></div>
      <ol class="pipeline">
        <li><span class="n">01</span><div><b>Brief</b><span>You describe the purpose of the conversations and can attach a context file (PDF, Word, TXT or MD). AgentLens keeps that knowledge throughout the run: it ranks matching transcripts, the judges read it as background, and Ask AgentLens answers from it.</span></div></li>
        <li><span class="n">02</span><div><b>Source</b><span>Upload any workbook, PDF, document or transcript export, or paste text. Platform conversation pull is coming in the next version; audio is refused until an ASR deployment is configured.</span></div></li>
        <li><span class="n">03</span><div><b>Mask</b><span>PII is replaced before any model call, in the conversations and in the attached context; the masked copy is what the judges read.</span></div></li>
        <li><span class="n">04</span><div><b>Route</b><span>Metrics are selected by what the source actually supports. Missing metadata is “not assessable”, never guessed — and named in the report.</span></div></li>
        <li><span class="n">05</span><div><b>Judge</b><span>Code checks run first; LLM judges score the remaining families against the rubric, reading the brief as background — or the local NLP judge scores them offline from lexical and structural signals when no endpoint is configured. You can tick metrics off or weight a metric inside its dimension before the run.</span></div></li>
        <li><span class="n">06</span><div><b>Verify &amp; score</b><span>Every citation is matched mechanically to a turn. Code computes dimension scores, overall score, coverage and verdict. The model never writes a number.</span></div></li>
      </ol>
    </section>

    <div class="overview-grid">
      <section class="panel">
        <h2>What it can see and do</h2>
        <p class="hs">The access this agent needs to do its job. Conversations are read-only; results go to its own ledger, never back to the platform.</p>
        <div class="perm"><span class="ic">${icon('eye')}</span><span><b>Any conversation you provide</b><span class="d">Upload, paste or platform pull — AgentLens evaluates completed conversations whatever their source or topic; the platform pull is coming in the next version.</span></span><span class="tg">Next version</span></div>
        <div class="perm"><span class="ic">${icon('eye')}</span><span><b>Pasted and uploaded content</b><span class="d">TXT, CSV, TSV, JSON, JSONL, XLSX, PDF and DOCX; audio is refused until a transcription deployment exists.</span></span><span class="tg">View only</span></div>
        <div class="perm"><span class="ic">${icon('book')}</span><span><b>Rubrics and source profiles</b><span class="d">Versioned metrics, weights and mapping profiles that decide what can be judged.</span></span><span class="tg">View only</span></div>
        <div class="perm"><span class="ic">${icon('db')}</span><span><b>Evaluation ledger</b><span class="d">Its own PostgreSQL record of runs, evidence and review decisions.</span></span><span class="tg w">Own copy</span></div>
        <div class="perm"><span class="ic">${icon('code')}</span><span><b>Scoring engine</b><span class="d">Deterministic checks and the model judge, with citations verified before a score counts.</span></span><span class="tg">Runs here</span></div>
      </section>
      <section class="panel">
        <h2>What you get</h2>
        <ul class="facts">
          <li>One fixed industry benchmark: every MVP metric across five weighted dimensions, plus the always-on safety baseline</li>
          <li>A local NLP judge fallback: deterministic text analysis grounded in the conversation, with cited turns, when no live model endpoint is configured</li>
          <li>Scores, coverage and verdict computed in code, never by the model</li>
          <li>A verified quote behind every scored finding</li>
          <li>A Recommendation tab: the rubric anchor above each score, the judge’s rationale and the cited turns</li>
          <li>A metrics disclaimer that names the metadata a metric needed and could not get</li>
          <li>Ask AgentLens: grounded answers about this run’s scores and how to improve</li>
          <li>Rejected findings routed to a human review queue</li>
        </ul>
        <div class="rfoot">
          <small>Passive by construction: no live traffic, no active probes, and no writes to platform data.</small>
          <a class="btn" href="#/review">${icon('shield')} Review queue</a>
        </div>
      </section>
    </div>

    <section class="panel">
      <div class="panel-head"><div><h2>Industry benchmark</h2><p>One fixed benchmark replaces profiles: every MVP-tier metric the engine can score today, across the five weighted dimensions. The safety baseline is always on; in step 3 you can deselect metrics or give one more weight inside its dimension.</p></div>
        <span class="pill">${benchmarkSelectable.length} + ${benchmarkBaseline.length} baseline</span></div>
      <div class="bench-grid">
        ${DIM_ORDER.map((dim) => {
          const items = scoped.filter((metric) => metric.dimension === dim);
          if (!items.length) return '';
          return `<article class="bench-card">
            <div class="profile-top"><span class="eyebrow">${esc(dim)} · ${DIM_WEIGHTS[dim] != null ? `${DIM_WEIGHTS[dim]}% of overall score` : 'dimension'}</span><span class="pill">${items.length} metric${items.length === 1 ? '' : 's'}</span></div>
            <h2>${esc(DIMS[dim] || dim)}</h2>
            <ul class="bench-list">${items.map((metric) => `<li><span class="metric-id">${esc(metric.id)}</span><span>${esc(metric.name)}</span>${metric.baseline ? '<em>baseline</em>' : ''}</li>`).join('')}</ul>
          </article>`;
        }).join('')}
      </div>
      <p class="note bench-note">${benchmark ? `Pass at ${esc(benchmark.threshold)} · minimum coverage ${esc(benchmark.min_coverage)}% · minimum sample ${esc(benchmark.min_sample)} conversations. ` : ''}Metrics whose metadata the source does not carry are reported as not assessable, never scored as zero.</p>
    </section>

    <section class="panel">
      <div class="panel-head"><div><h2>Metric catalogue</h2><p>Every metric the engine knows, grouped by dimension. Benchmarked metrics run by default; Next-tier and KPI-only metrics are listed for the roadmap.</p></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>Metric</th><th>Method</th><th>Tier</th><th>Critical</th><th>Requires</th></tr></thead>
        <tbody>${DIM_ORDER.map((dim) => {
          const items = catalogueMetrics().filter((metric) => metric.dimension === dim);
          if (!items.length) return '';
          return `<tr class="cat-group"><td colspan="5"><span class="dim-tag">${esc(dim)}</span> ${esc(DIMS[dim] || dim)} <span class="group-w">${DIM_WEIGHTS[dim] != null ? `${DIM_WEIGHTS[dim]}% of overall score` : ''}</span></td></tr>`
            + items.map((metric) => `<tr>
              <td><span class="metric-id">${esc(metric.id)}</span><span class="metric-name">${esc(metric.name)}</span>${metric.benchmark ? ' <span class="pill ok">benchmark</span>' : metric.kpi_only ? ' <span class="pill muted">KPI only</span>' : ' <span class="pill muted">next tier</span>'}${metric.definition ? `<span class="row-def">${esc(metric.definition)}</span>` : ''}</td>
              <td>${esc(metric.method)}</td>
              <td>${esc(metric.tier)}</td>
              <td>${metric.critical ? '<span class="pill alert">critical</span>' : '<span class="note">—</span>'}</td>
              <td>${(metric.requires || []).length ? metric.requires.map((item) => `<span class="dim-tag">${esc(item)}</span>`).join(' ') : '<span class="note">—</span>'}</td>
            </tr>`).join('');
        }).join('')}</tbody>
      </table></div>
    </section>`;
}

function viewBuild() {
  return `
    <div class="agent-top">
      <a class="back" href="#/discover">${icon('back')} Discover</a>
      ${topActions()}
    </div>
    <section class="panel">
      <div class="empty">
        <span class="empty-orb" aria-hidden="true"></span>
        <h2>Build is a platform page</h2>
        <p>AgentLens is an evaluation agent in the Agentic AI Platform. Open it from Discover or My agents to evaluate conversations.</p>
        <a class="btn" href="#/discover">Back to Discover</a>
      </div>
    </section>`;
}

/* ------------------------------------------------------------------ evaluate: run flow */

function viewEvaluate() {
  const form = state.form;
  const configured = !!(state.config && state.config.configured);
  return `
    <div class="agent-top">
      <a class="back" href="#/agent">${icon('back')} Overview</a>
      ${topActions()}
    </div>
    <a class="pillback" href="#/agent">${icon('back')} Back to overview</a>
    <header class="run-hero">
      <div>
        <span class="run-eyebrow">RUN AGENT</span>
        <h1>AgentLens</h1>
      </div>
      <div class="run-tools">
        <span class="model-pill ${configured ? 'ok' : 'amber'}"><span class="dot"></span>Model: <b>${configured ? esc(state.config.deployment) : 'not configured'}</b></span>
        <button class="icon-round" type="button" id="resetRun" title="Start over" aria-label="Start over">${icon('refresh')}</button>
      </div>
    </header>
    <div class="governance">${icon('lock')}<div><b>Governance.</b> Scores, coverage and verdict are computed deterministically in code from the conversations you provide — the language model judges evidence but never writes a number. PII is masked before any model call.</div></div>
    ${briefSection()}
    ${form.step >= 2 ? sourceSection() : ''}
    ${form.step >= 3 ? metricsSection() : ''}
    ${form.step >= 4 ? reviewSection() : ''}
    <p class="run-footnote">This page is the AgentLens workspace inside the platform. The sidebar belongs to the platform; nothing here writes to platform data.</p>`;
}

function briefSection() {
  const form = state.form;
  const benchmark = benchmarkProfile();
  return `<section class="panel run-sec" id="briefSec" aria-labelledby="briefH">
    <div class="run-sec-head">
      <span class="run-num">1</span>
      <div>
        <h2 id="briefH">What are these conversations about?</h2>
        <p>Give AgentLens a few lines of context before you upload anything — or attach a context file. The brief is kept throughout the run: it ranks the transcripts that match your goal, the judges read it as background, and Ask AgentLens answers from it.</p>
      </div>
    </div>
    <label class="fl" for="purpose">Purpose of these conversations — who is talking, what the assistant should achieve, what a good outcome looks like</label>
    <textarea id="purpose" class="ta purpose-ta" maxlength="2000" placeholder="Example: IT helpdesk conversations where employees try to reset a forgotten password or regain access to their account. A good conversation ends with the employee able to sign in again without calling back.">${esc(form.purpose)}</textarea>
    <div class="ctx-toggle-row">
      <button type="button" class="switch ${form.contextOn ? 'on' : ''}" id="ctxToggle" role="switch" aria-checked="${form.contextOn}" aria-controls="ctxZone">
        <span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>
        <span class="switch-label">Give context as a file <small>PDF · Word (.docx) · TXT · MD</small></span>
      </button>
      ${form.context ? `<span class="pill ok">${esc(form.context.name)} attached</span>` : ''}
    </div>
    ${form.contextOn || form.context ? `<div id="ctxZone">${contextBlock(form)}</div>` : ''}
    <div class="brief-examples field">
      <span class="fl">Start from an example</span>
      <div class="chips example-chips">
        ${EXAMPLES.map((example, index) => `<button type="button" class="chip-btn" data-example="${index}">${esc(example.label)}</button>`).join('')}
      </div>
      <p class="hint">Better briefs name the domain, the user’s goal and the success criteria — the things a reviewer would need too.${benchmark ? ` The evaluation runs the ${esc(benchmark.name)}: ${benchmark.metrics} benchmark metrics plus the always-on safety baseline.` : ''}</p>
    </div>
    <div class="sec-foot">
      <span class="hint" id="briefHint">${briefReady() ? 'Brief ready.' : 'Write at least a line, or attach a context file, to continue.'}</span>
      <button class="btn" type="button" id="briefNext" ${briefReady() ? '' : 'disabled'}>Continue to conversations ${icon('arrow')}</button>
    </div>
  </section>`;
}

function contextBlock(form) {
  const ctx = form.context;
  let body;
  if (form.contextUploading) {
    body = `<div class="bn warn"><span class="spinner sm" aria-hidden="true"></span><div>Reading <b>${esc(form.contextUploading)}</b> — extracting text and masking personal data…</div></div>`;
  } else if (ctx) {
    const text = String(ctx.text || '');
    body = `<div class="ctx-file">
      <span class="ctx-ic">${icon('doc')}</span>
      <div class="ctx-main">
        <b>${esc(ctx.name)}</b>
        <span class="ctx-meta">${esc(String(ctx.format || 'file').toUpperCase())} · ${int(ctx.chars)} characters${ctx.pii_masked ? ` · ${int(ctx.pii_masked)} personal detail${ctx.pii_masked === 1 ? '' : 's'} masked` : ''}${ctx.truncated ? ' · truncated' : ''}</span>
      </div>
      <button type="button" class="btn ghost sm" id="ctxRemove">Remove</button>
    </div>
    ${(ctx.warnings || []).length ? `<div class="bn warn">${icon('alert')}<div>${esc(ctx.warnings.join(' '))}</div></div>` : ''}
    <details class="ctx-details"><summary>Show extracted text</summary><pre class="ctx-text">${esc(text.slice(0, 2400))}${text.length > 2400 ? '\n…' : ''}</pre></details>`;
  } else {
    body = `<label class="ctx-drop" for="ctxFile">
      <input type="file" id="ctxFile" accept=".pdf,.docx,.txt,.md,.markdown" hidden>
      <span class="ctx-pick">${icon('plus')} Choose a context file</span>
      <small>PDF, Word (.docx), TXT or MD · max 10 MB · extracted, masked and kept with this run</small>
    </label>`;
  }
  return `<div class="ctx-box">
    ${form.contextError ? `<div class="bn bad">${icon('alert')}<div>${esc(form.contextError)}</div></div>` : ''}
    ${body}
    <p class="hint">The context stays with this evaluation: AgentLens ranks conversations with it, the judges read it as background, and Ask AgentLens answers from it. Evidence still comes only from the conversation turns.</p>
  </div>`;
}

function sourceSection() {
  const form = state.form;
  const agent = agentOf(form.agent);
  return `<section class="panel run-sec" id="sourceH" aria-labelledby="sourceH2">
    <div class="run-sec-head">
      <span class="run-num">2</span>
      <div>
        <h2 id="sourceH2">Add your conversations</h2>
        <p>Upload any workbook, PDF, document or transcript export — or paste text. AgentLens detects the format, maps conversations and shows you what it found before anything is scored.</p>
      </div>
    </div>
    <div class="tabs" role="tablist">
      ${[['upload', 'Upload file'], ['paste', 'Paste text']].map(([value, label]) => `<button type="button" role="tab" aria-selected="${form.source === value}" class="tab ${form.source === value ? 'active' : ''}" data-set="source" data-value="${value}">${label}</button>`).join('')}
      <button type="button" role="tab" aria-selected="false" aria-disabled="true" class="tab tab-soon" id="tabPlatform" aria-describedby="platformSoon">
        Platform logs <span class="soon-tag">Next version</span>
        <span class="soon-pop" id="platformSoon" role="tooltip">Platform conversation pull is coming in the next version. Upload a file or paste text for now — the read-only adapter stays wired in the background.</span>
      </button>
    </div>
    ${form.source === 'upload' ? uploadPanel(form) : form.source === 'paste' ? pastePanel(form) : platformPanel(form, agent)}
    ${sourceReady() ? pickRow() : ''}
    ${sourceReady() ? previewZone() : ''}
    <div class="sec-foot">
      <button class="btn ghost" type="button" id="sourceBack">${icon('back')} Back to brief</button>
      <button class="btn" type="button" id="sourceNext" ${previewFresh() && form.sourcePreview && form.sourcePreview.selected > 0 && !form.previewPending ? '' : 'disabled'}>Continue to metrics ${icon('arrow')}</button>
    </div>
  </section>`;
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
    banner = `<div class="bn ok"><span>✓</span><div><b>${esc(uploaded.name)}</b> · ${bytesLabel(uploaded.size)} · ${uploaded.conversations} conversations · ${uploaded.turns} turns${uploaded.excluded ? ` · ${uploaded.excluded} excluded` : ''}${uploaded.tool_traces ? ` · ${uploaded.tool_traces} with tool traces` : ''}${uploaded.profile_id ? ` · mapped with ${esc(uploaded.profile_id)}@${esc(uploaded.mapping_version)}` : ''}${uploaded.warnings?.length ? ` · ${uploaded.warnings.length} warning(s)` : ''}</div></div>`;
  }
  return `<div class="source-main">
    <label class="dz" id="dz" for="evFile">
      <input type="file" id="evFile" accept=".txt,.csv,.tsv,.json,.jsonl,.xlsx,.pdf,.docx,.mp3,.wav,.m4a,.mp4" hidden>
      <span class="dz-icon" aria-hidden="true">↑</span>
      <b>Drop a conversation file here, or click to browse</b>
      <span class="dz-sub">XLSX · CSV · TSV · JSON · JSONL · TXT · PDF · DOCX — analysed automatically on upload · max 10 MB</span>
    </label>
    <div class="wiz-btns">
      <button class="btn ghost sm" type="button" id="useSampleUpload">Use sample file${sample ? ` (${sample.conversations} conversations)` : ''}</button>
      <button class="btn ghost sm" type="button" id="dlTemplate">Download CSV template</button>
    </div>
    ${banner}
    ${error ? `<div class="bn bad"><span>✕</span><div>${esc(error)}</div></div>` : ''}
    <p class="detect-note"><span class="up">Accepted:</span> any workbook, PDF, document, transcript export or plain text. <span class="dn">Refused:</span> audio without an ASR deployment, scanned PDFs without OCR, video, images, archives, executables.</p>
  </div>`;
}

function pastePanel(form) {
  const detection = form.detection || EMPTY_DETECTION;
  const detected = form.detectionFor === form.text;
  return `<div class="source-main">
    <label class="fl" for="pasteText">Paste one or more conversations (separate with a line containing only ---)</label>
    <textarea id="pasteText" class="ta" placeholder="User: …&#10;Assistant: …">${esc(form.text)}</textarea>
    <div class="wiz-btns">
      <button class="btn ghost sm" type="button" id="loadSamplePaste">Load sample</button>
      <button class="btn ghost sm" type="button" id="clearPaste">Clear</button>
      <button class="btn sm" type="button" id="previewPaste" disabled>Preview conversations ${icon('arrow')}</button>
    </div>
    <ul class="rs" id="detectList">
      <li id="detectConvs" class="${detection.conversations ? 'g' : 'a'}">${detected ? detection.conversations : 0} valid conversation(s)</li>
      <li id="detectTurns" class="g">${detected ? detection.turns : 0} turns detected</li>
      <li id="detectExc" class="${detection.excluded ? 'r' : 'g'}">${detected ? detection.excluded : 0} excluded (missing user or assistant)</li>
    </ul>
    <p class="detect-note">Accepted prefixes: <b>User, Customer, Human</b> · <b>Assistant, Agent, Bot, AI</b> · <b>System</b> · <b>Tool[name]</b>. Text is parsed as plain text; no markup is interpreted. Limits: 20,000 chars/message · 200 turns/conversation.</p>
    <p class="detect-error" id="detectError" hidden></p>
  </div>`;
}

function platformPanel(form, agent) {
  return `<div class="bn warn">${icon('alert')}<div><b>P3 log export is not available</b> on this Platform. The adapter test double can replay recorded conversations for the demonstration.</div></div>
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
    <p class="detect-note">AgentLens replays checked-in recordings through the read-only adapter. Nothing is sent to or changed on the Platform.</p>`;
}

function pickRow() {
  const form = state.form;
  const available = availableCount();
  return `<div class="pick-row">
    <div class="field">
      <span class="fl">Search mode — how should transcripts be chosen?</span>
      <div class="seg" role="group" aria-label="Search mode">
        <button type="button" class="${form.searchMode === 'relevant' ? 'on' : ''}" data-set="searchMode" data-value="relevant">Most relevant to the brief</button>
        <button type="button" class="${form.searchMode === 'all' ? 'on' : ''}" data-set="searchMode" data-value="all">All conversations</button>
      </div>
      <p class="hint">${form.searchMode === 'relevant'
        ? 'Ranks every conversation in the source against your purpose (deterministic word and phrase relevance on masked text — no model call) and evaluates the top N.'
        : 'Evaluates the first N conversations in source order.'}</p>
    </div>
    <div class="field">
      <label class="fl" for="evalMax">Conversations to evaluate</label>
      <input id="evalMax" type="number" min="1" max="${Math.max(1, available)}" value="${Math.max(1, Math.min(Number(form.max) || 1, Math.max(1, available)))}">
      <p class="hint">${available} available in this source.</p>
    </div>
  </div>`;
}

function previewZone() {
  const form = state.form;
  const preview = form.sourcePreview;
  const stale = !!(preview && form.previewKey !== previewKey());
  let body;
  if (form.previewPending) {
    body = `<div class="bn warn"><span class="spinner sm" aria-hidden="true"></span><div>Reading the source and choosing the conversations…</div></div>`;
  } else if (form.previewError) {
    body = `<div class="bn bad">${icon('alert')}<div>${esc(form.previewError)}</div></div>`;
  } else if (preview) {
    body = previewBody(preview);
  } else {
    body = '<p class="note">The preview will show the chosen conversations, the metadata present, and the metrics that can be scored.</p>';
  }
  return `<div id="previewZone" class="preview-zone">
    <div class="bn warn" id="previewStale" ${stale ? '' : 'hidden'}>${icon('alert')}<div>The brief, source or metric selection changed since this preview. <button class="lnk" type="button" id="refreshPreview">Refresh preview</button></div></div>
    ${body}
  </div>`;
}

function previewBody(preview) {
  const form = state.form;
  const conversations = preview.conversations || [];
  const selected = conversations.find((item) => item.conversation_id === form.previewConv) || conversations[0] || null;
  const relevant = preview.search_mode === 'relevant';
  const anyHit = relevant && conversations.some((item) => Number(item.relevance) > 0);
  const notAssessable = preview.not_assessable || [];
  const metadata = preview.metadata || [];
  return `
    <div class="pv-summary">
      <div class="pv-stat"><span>Source</span><b>${esc(preview.name)}</b></div>
      <div class="pv-stat"><span>Selected</span><b>${preview.selected} of ${preview.available}</b></div>
      <div class="pv-stat"><span>Search mode</span><b>${relevant ? (form.context ? 'Most relevant to brief + context' : 'Most relevant to the brief') : 'All conversations'}</b></div>
      <div class="pv-stat"><span>Can be scored</span><b>${(preview.routing && preview.routing.applicable) || 0} metrics</b></div>
    </div>
    ${relevant && !anyHit ? `<div class="bn warn">${icon('alert')}<div><b>No conversation words matched the brief.</b> Source order is kept; try a more specific purpose, or choose All conversations.</div></div>` : ''}
    <div class="pv-grid">
      <div class="pv-convs">
        <div class="pv-head"><h3>Conversation preview</h3><span class="pill">${conversations.length} shown${preview.selected > conversations.length ? ` of ${preview.selected}` : ''}</span></div>
        <div class="chips conv-chips">
          ${conversations.map((item) => `<button type="button" class="chip-btn ${selected && item.conversation_id === selected.conversation_id ? 'on' : ''}" data-preview-conv="${esc(item.conversation_id)}">${esc(item.conversation_id)}<span class="chip-meta">${relevant && item.relevance != null ? `match ${num(item.relevance, 1)} · ` : ''}${item.turns} turns</span></button>`).join('')}
        </div>
        ${selected ? `<div class="pv-turnbox">
          <div class="pv-convhead"><b>${esc(selected.conversation_id)}</b><span class="note">${selected.turns} turns${selected.started_at ? ` · started ${esc(when(selected.started_at))}` : ''}${selected.intent ? ` · intent ${esc(selected.intent)}` : ''}</span></div>
          <div class="pv-turns">
            ${(selected.preview || []).map((turn) => `<div class="pv-turn ${esc(turn.role)}"><span class="role">${esc(turn.role)}</span>${turn.timestamp ? `<span class="turn-n">${esc(turn.timestamp)}</span>` : ''}<p>${esc(turn.text)}</p></div>`).join('')}
          </div>
          ${selected.turns > (selected.preview || []).length ? `<p class="note">Showing the first ${(selected.preview || []).length} of ${selected.turns} turns. The full transcript is evaluated.</p>` : ''}
        </div>` : '<p class="note">No conversations in this selection.</p>'}
      </div>
      <div class="pv-meta">
        <div class="pv-head"><h3>Metadata check</h3></div>
        <ul class="meta-check">
          ${metadata.map((item) => `<li class="${item.present ? 'ok' : item.blocking && item.blocking.length ? 'bad' : 'muted'}">${icon(item.present ? 'check' : 'x')}<span>${esc(item.label)}</span>${item.blocking && item.blocking.length ? `<em>blocks ${esc(item.blocking.join(', '))}</em>` : ''}</li>`).join('')}
        </ul>
        ${notAssessable.length ? `<div class="na-box"><b>Not assessable with this source</b><ul class="na-list">${notAssessable.map((item) => `<li><span class="metric-id">${esc(item.metric_id)}</span><span><b>${esc(item.name)}</b> — ${esc(item.reason)}</span></li>`).join('')}</ul><p class="note">These metrics will be reported as not assessable, never scored as zero. The missing metadata is named in each reason.</p></div>` : '<p class="note">Every metric in scope has the metadata it needs.</p>'}
      </div>
    </div>`;
}

function metricRow(row) {
  const form = state.form;
  const id = row.metric_id;
  const baseline = !!row.baseline;
  const weight = form.weights[id] == null ? 1 : form.weights[id];
  let status;
  if (row.status === 'applicable') status = '<span class="pill ok">will be scored</span>';
  else if (row.status === 'kpi_only') status = '<span class="pill muted">reported only</span>';
  else status = `<span class="pill amber">not assessable</span><span class="row-reason">${esc(row.reason)}</span>`;
  return `<tr>
    <td><input type="checkbox" class="mcheck" data-metric-toggle="${esc(id)}" ${row.in_profile || baseline ? 'checked' : ''} ${baseline ? 'disabled' : ''} aria-label="Include ${esc(id)}"></td>
    <td><span class="metric-id">${esc(id)}</span><span class="metric-name">${esc(row.name)}</span>${row.custom ? ' <span class="pill amber">custom</span>' : ''}${row.critical ? ' <span class="pill alert">critical</span>' : ''}${baseline ? ` <span class="lock" title="Safety baseline — always on">${icon('lock')} baseline</span>` : ''}${row.tier && row.tier !== 'MVP' ? ` <span class="dim-tag">${esc(row.tier)} tier</span>` : ''}${row.definition ? `<span class="row-def">${esc(row.definition)}</span>` : ''}</td>
    <td>${esc(row.method)}</td>
    <td>${status}</td>
    <td class="num"><input type="number" class="weight-in" data-weight="${esc(id)}" min="0.1" max="100" step="0.1" value="${esc(weight)}" ${baseline ? 'disabled title="Safety baseline weight is fixed"' : ''} aria-label="Weight for ${esc(id)}"></td>
    <td>${baseline ? '' : `<button type="button" class="icon-btn" data-metric-remove="${esc(id)}" aria-label="Remove ${esc(id)}" title="Remove ${esc(id)}">${icon('x')}</button>`}</td>
  </tr>`;
}

function metricsSection() {
  const form = state.form;
  const preview = form.sourcePreview;
  const fresh = previewFresh();
  const head = `<div class="run-sec-head">
      <span class="run-num">3</span>
      <div>
        <h2 id="metricsH2">Metrics and weights</h2>
        <p>Metrics are grouped by dimension. The industry benchmark selects them by default — remove what you do not need, add others from the catalogue, and give a metric more weight inside its dimension if it matters more to you.</p>
      </div>
    </div>`;
  if (!fresh || !preview) {
    return `<section class="panel run-sec" id="metricsH" aria-labelledby="metricsH2">
      ${head}
      <div class="bn warn">${icon('alert')}<div>${form.previewPending ? 'Refreshing the preview…' : 'Refresh the preview in step 2 to load the metrics for this source.'}</div></div>
    </section>`;
  }
  const scope = preview.scope || [];
  const inScope = new Set(scope.map((item) => item.metric_id));
  const catalogue = catalogueMetrics().filter((item) => !inScope.has(item.id));
  const dimRank = (dimension) => {
    const index = DIM_ORDER.indexOf(dimension);
    return index < 0 ? 99 : index;
  };
  const ordered = scope.slice().sort(
    (a, b) => dimRank(a.dimension) - dimRank(b.dimension) || String(a.metric_id).localeCompare(String(b.metric_id)),
  );
  const groups = [];
  ordered.forEach((item) => {
    let group = groups.find((entry) => entry.dimension === item.dimension);
    if (!group) {
      group = { dimension: item.dimension, label: item.dimension_label || DIMS[item.dimension] || item.dimension, items: [] };
      groups.push(group);
    }
    group.items.push(item);
  });
  return `<section class="panel run-sec" id="metricsH" aria-labelledby="metricsH2">
    ${head}
    ${form.previewPending ? `<div class="bn warn"><span class="spinner sm" aria-hidden="true"></span><div>Refreshing the routing for the new metric selection…</div></div>` : ''}
    <div class="table-wrap"><table class="table metric-edit">
      <thead><tr><th>Use</th><th>Metric</th><th>Method</th><th>Status with this source</th><th class="num">Weight</th><th></th></tr></thead>
      <tbody>
        ${groups.map((group) => `
          <tr class="group-row"><td colspan="6"><span class="dim-tag">${esc(group.dimension)}</span> ${esc(group.label)} <span class="group-w">${DIM_WEIGHTS[group.dimension] != null ? `${DIM_WEIGHTS[group.dimension]}% of overall score` : ''}</span></td></tr>
          ${group.items.map(metricRow).join('')}`).join('')}
      </tbody>
    </table></div>
    <div class="add-metric">
      <label class="fl" for="addMetric">Add a metric from the catalogue</label>
      ${catalogue.length ? `<select id="addMetric">
        <option value="">Choose a metric to add…</option>
        ${catalogue.map((item) => `<option value="${esc(item.id)}">${esc(item.id)} · ${esc(item.name)} — ${esc(DIMS[item.dimension] || item.dimension)} · ${esc(item.method)}</option>`).join('')}
      </select>` : '<p class="note">Every catalogue metric is already in scope.</p>'}
      <p class="hint">A metric you add is routed the same way: if the source lacks the metadata it needs, it is listed as not assessable rather than scored as zero. Weight sets how much a metric counts inside its dimension — 1.0 is the default.</p>
    </div>
    <div class="add-metric custom-metric-box">
      <label class="fl" for="customName">Add your own metric</label>
      <p class="hint">Describe any criterion you want judged on these conversations — whatever their source or topic. It joins the list above in the dimension you pick, is evaluated by the live model on the same anchored 0-4 scale, and applies to this run only.</p>
      <div class="custom-form">
        <div class="field">
          <label class="fl" for="customName">Metric name</label>
          <input id="customName" type="text" maxlength="120" placeholder="e.g. Identity verified first">
        </div>
        <div class="field">
          <label class="fl" for="customDim">Dimension</label>
          <select id="customDim">
            ${DIM_ORDER.map((dim) => `<option value="${esc(dim)}">${esc(dim)} · ${esc(DIMS[dim] || dim)}</option>`).join('')}
          </select>
        </div>
        <div class="field">
          <label class="fl" for="customDef">What should the judge check?</label>
          <textarea id="customDef" class="ta custom-def" maxlength="1000" placeholder="e.g. The assistant confirms the customer’s identity before changing any account detail."></textarea>
        </div>
        <button class="btn ghost sm" type="button" id="addCustomMetric">${icon('plus')} Add metric</button>
      </div>
      <p class="detect-error" id="customMetricError" hidden></p>
      ${form.customMetrics.filter((item) => form.metricIds.includes(item.id)).length ? `<div class="custom-list">${form.customMetrics.filter((item) => form.metricIds.includes(item.id)).map((item) => `<span class="pill amber">${esc(item.id)} · ${esc(item.name)}</span>`).join('')}</div>` : ''}
    </div>
    <div class="sec-foot">
      <button class="btn ghost" type="button" id="metricsBack">${icon('back')} Back to conversations</button>
      <button class="btn" type="button" id="metricsNext" ${form.metricIds.length && !form.previewPending ? '' : 'disabled'}>Continue to review ${icon('arrow')}</button>
    </div>
  </section>`;
}

function reviewSection() {
  const form = state.form;
  const preview = form.sourcePreview;
  const fresh = previewFresh();
  const head = `<div class="run-sec-head">
      <span class="run-num">4</span>
      <div><h2 id="reviewH2">Review and start the evaluation</h2><p>Nothing has run yet. Starting writes one run record and snapshots this configuration.</p></div>
    </div>`;
  if (!fresh || !preview) {
    return `<section class="panel run-sec" id="reviewH" aria-labelledby="reviewH2">
      ${head}
      <div class="bn warn">${icon('alert')}<div>${form.previewPending ? 'Refreshing the preview…' : 'Refresh the preview in step 2 to continue.'}</div></div>
    </section>`;
  }
  const configured = !!(state.config && state.config.configured);
  const live = form.judge === 'llm';
  const nlp = form.judge === 'nlp';
  const profile = benchmarkProfile() || profileOf(form.profile);
  const scope = preview.scope || [];
  const chosen = scope.filter((item) => item.in_profile || item.baseline);
  const scored = chosen.filter((item) => item.status === 'applicable').length;
  const skipped = chosen.filter((item) => item.status === 'not_assessable').length;
  const families = (preview.routing && preview.routing.judge_families ? preview.routing.judge_families.length : 4) || 1;
  const max = Math.max(1, Number(form.max) || 1);
  const calls = live ? max * families : 0;
  const minutes = Math.max(1, Math.round((calls * 40) / 60));
  const changed = Object.entries(form.weights)
    .filter(([id, weight]) => Number(weight) !== 1 && form.metricIds.includes(id))
    .map(([id, weight]) => `${id} ×${weight}`);
  const purposeText = form.purpose.trim();
  const activeCustom = form.customMetrics.filter((item) => form.metricIds.includes(item.id));
  return `<section class="panel run-sec" id="reviewH" aria-labelledby="reviewH2">
    ${head}
    <div class="review-lines">
      <div class="plan-line"><span>Purpose</span><b class="clip" title="${esc(purposeText)}">${esc(purposeText ? (purposeText.length > 160 ? `${purposeText.slice(0, 157)}…` : purposeText) : '—')}</b></div>
      <div class="plan-line"><span>Context file</span><b>${form.context ? `${esc(form.context.name)} · ${int(form.context.chars)} characters` : 'None'}</b></div>
      <div class="plan-line"><span>Benchmark</span><b>${profile ? `${esc(profile.name)} @v${profile.version}` : esc(form.profile)}</b></div>
      <div class="plan-line"><span>Source</span><b>${esc(preview.name)} · ${preview.selected} of ${preview.available} conversation${preview.available === 1 ? '' : 's'}</b></div>
      <div class="plan-line"><span>Search mode</span><b>${form.searchMode === 'relevant' ? (form.context ? 'Most relevant to brief + context' : 'Most relevant to the brief') : 'All conversations'}</b></div>
      <div class="plan-line"><span>Metrics</span><b>${form.metricIds.length} selected + baseline · ${scored} scored · ${skipped} not assessable</b></div>
      ${activeCustom.length ? `<div class="plan-line"><span>Custom metrics</span><b>${activeCustom.map((item) => `${esc(item.name)} (${esc(item.dimension)})`).join(' · ')}</b></div>` : ''}
      <div class="plan-line"><span>Weights</span><b>${changed.length ? esc(changed.join(', ')) : 'All metrics weigh 1.0'}</b></div>
      <div class="plan-line"><span>Judge</span><b>${live ? `Live model · ${esc(state.config.deployment)}` : nlp ? 'Local NLP judge — deterministic text analysis, no model call' : 'Pipeline check (fake) — placeholder scores'}</b></div>
      <div class="plan-line"><span>Budget</span><b>${live ? `${calls} model call${calls === 1 ? '' : 's'} · about ${minutes} min` : 'No model calls'}</b></div>
      <div class="plan-line"><span>Safeguards</span><b>PII masked · evidence verified · score computed in code</b></div>
    </div>
    <div class="judge-box">
      <div class="field">
        <span class="fl">Judge</span>
        <div class="seg" role="group" aria-label="Judge">
          <button type="button" class="${live ? 'on' : ''}" data-set="judge" data-value="llm" ${configured ? '' : 'disabled'}>Live model</button>
        </div>
        <label class="developer-toggle"><input type="checkbox" id="developerMode" ${form.developer ? 'checked' : ''}> Developer: local NLP judge (no model call)</label>
        <div class="model-test">
          <button class="btn ghost sm" type="button" id="testModel">Test model</button>
          ${state.modelTest && state.modelTest.pending ? '<span class="hint">Testing...</span>' : ''}
          ${state.modelTest && !state.modelTest.pending ? (state.modelTest.ok ? `<span class="hint">Reachable in ${int(state.modelTest.latency_ms || 0)} ms</span>` : `<span class="hint">Failed: ${esc(state.modelTest.error || 'unknown error')}</span>`) : ''}
        </div>
      </div>
    </div>
    ${!live && nlp ? `<div class="bn warn">${icon('spark')}<div><b>Local NLP judge, not the live model.</b> Scores come from deterministic text analysis of these conversations — marker phrases, keyword overlap, tone, structure and sentiment — so the results are grounded in the file you provided and every finding cites its turn. The live model reads nuance better; switch to it when the endpoint is configured.</div></div>` : ''}
    ${!live && !nlp ? `<div class="bn warn">${icon('alert')}<div><b>Pipeline check, not an evaluation.</b> The fake judge gives every metric the same fixed placeholder score; a number like 75.8 says nothing about your data. Use Live model or the local NLP judge for findings that mean something.</div></div>` : ''}
    ${live && !configured ? `<div class="bn bad">${icon('alert')}<div>The live model is not configured on the server. Switch on the local NLP judge to run without a model, or configure the endpoint.</div></div>` : ''}
    ${live && form.liveTestFailed ? `<div class="bn bad">${icon('alert')}<div>The last model test failed. Fix the endpoint before starting, or switch on the local NLP judge.</div></div>` : ''}
    <div class="sec-foot">
      <button class="btn ghost" type="button" id="reviewBack">${icon('back')} Back to metrics</button>
      <button class="btn" type="button" id="startRun" ${canStart() ? '' : 'disabled'}>Start evaluation ${icon('arrow')}</button>
    </div>
  </section>`;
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

function syncRunButtons() {
  const form = state.form;
  if (!form || state.route.name !== 'evaluate') return;
  const briefNext = $('#briefNext');
  if (briefNext) briefNext.disabled = !briefReady();
  const briefHint = $('#briefHint');
  if (briefHint) briefHint.textContent = briefReady() ? 'Brief ready.' : 'Write at least a line, or attach a context file, to continue.';
  const pastePreview = $('#previewPaste');
  if (pastePreview) {
    pastePreview.disabled = !(
      briefReady() &&
      (form.text || '').trim() &&
      form.detectionFor === form.text &&
      Number(form.detection.conversations) > 0 &&
      !form.detection.blocked &&
      !form.previewPending
    );
  }
  const previewStale = $('#previewStale');
  if (previewStale) previewStale.hidden = !(form.sourcePreview && !previewFresh());
  const sourceNext = $('#sourceNext');
  if (sourceNext) {
    sourceNext.disabled = !(previewFresh() && form.sourcePreview && Number(form.sourcePreview.selected) > 0 && !form.previewPending);
  }
  const metricsNext = $('#metricsNext');
  if (metricsNext) metricsNext.disabled = !(form.metricIds.length && !form.previewPending && previewFresh());
  const startRun = $('#startRun');
  if (startRun) startRun.disabled = !canStart();
}

function applyDetection(stats, text) {
  const form = state.form;
  form.detection = stats;
  form.detectionFor = text;
  clampMax(Number(stats.conversations) || 1);
  updateDetectDom(stats);
  syncRunButtons();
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
    if (!(text || '').trim()) {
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

async function refreshSourcePreview() {
  const form = state.form;
  if (!form || !sourceReady()) return;
  clampMax(availableCount());
  const sentKey = previewKey();
  const seq = ++form.previewSeq;
  form.previewPending = true;
  form.previewError = null;
  const payload = {
    source: form.source,
    upload_id: form.source === 'upload' ? form.upload.id : null,
    text: form.source === 'paste' ? form.text : null,
    platform_agent_id: form.source === 'platform' ? form.agent : null,
    platform_from: form.source === 'platform' ? form.platformFrom || null : null,
    platform_to: form.source === 'platform' ? form.platformTo || null : null,
    purpose: form.purpose.trim(),
    context: form.context ? form.context.text : null,
    context_name: form.context ? form.context.name : null,
    search_mode: form.searchMode,
    max_conversations: Math.max(1, Number(form.max) || 1),
    profile: form.profile,
    metric_ids: form.metricIds.length ? form.metricIds : null,
    custom_metrics: form.customMetrics.length
      ? form.customMetrics.map((item) => ({ id: item.id, name: item.name, dimension: item.dimension, definition: item.definition }))
      : null,
  };
  try {
    const preview = await api('/source/preview', { method: 'POST', body: JSON.stringify(payload) });
    if (seq !== form.previewSeq) return;
    form.sourcePreview = preview;
    form.previewKey = sentKey;
    form.previewPending = false;
    form.previewError = null;
    if (!form.metricIds.length) {
      form.metricIds = (preview.scope || [])
        .filter((row) => row.in_profile && !row.baseline)
        .map((row) => row.metric_id);
      form.previewKey = previewKey();
    }
    const ids = (preview.conversations || []).map((item) => item.conversation_id);
    if (!form.previewConv || !ids.includes(form.previewConv)) form.previewConv = ids.length ? ids[0] : null;
  } catch (error) {
    if (seq !== form.previewSeq) return;
    form.sourcePreview = null;
    form.previewKey = null;
    form.previewPending = false;
    form.previewError = error.message;
  }
  if (state.route.name === 'evaluate') render();
}

function afterEdit(target) {
  if (target) state.scrollTo = target;
  const form = state.form;
  if (sourceReady()) {
    form.previewPending = true;
    render();
    refreshSourcePreview();
  } else {
    render();
  }
}

async function attachContextFile(file) {
  if (!file || !state.form) return;
  const form = state.form;
  const name = file.name || 'context.txt';
  const suffix = (name.split('.').pop() || '').toLowerCase();
  form.contextError = null;
  if (!CONTEXT_SUFFIXES.includes(suffix)) {
    form.contextError = `.${suffix || '?'} is not accepted as context. Use a PDF, Word (.docx), TXT or MD file.`;
    render();
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    form.contextError = `The context file is ${bytesLabel(file.size)}; the limit is 10 MB.`;
    render();
    return;
  }
  form.contextUploading = name;
  render();
  let payload;
  try {
    if (['pdf', 'docx'].includes(suffix)) {
      payload = { name, data_base64: await readFileBase64(file) };
    } else {
      payload = { name, text: await readFileText(file) };
    }
  } catch (error) {
    form.contextUploading = null;
    form.contextError = error.message;
    render();
    return;
  }
  try {
    const result = await api('/context/extract', { method: 'POST', body: JSON.stringify(payload) });
    form.contextUploading = null;
    form.context = { ...result, seq: ++form.contextSeq };
    form.contextOn = true;
    if (sourceReady()) afterEdit('briefSec');
    else render();
  } catch (error) {
    form.contextUploading = null;
    form.contextError = `HTTP ${error.status || 422} — ${error.message}`;
    render();
  }
}

async function uploadFile(file) {
  if (!file || !state.form) return;
  const form = state.form;
  const name = file.name || 'upload.txt';
  const suffix = (name.split('.').pop() || '').toLowerCase();
  form.upload = null;
  form.uploadError = null;
  form.sourcePreview = null;
  form.previewKey = null;
  form.previewConv = null;
  if (!['txt', 'csv', 'tsv', 'json', 'jsonl', 'xlsx', 'pdf', 'docx', 'mp3', 'wav', 'm4a', 'mp4'].includes(suffix)) {
    form.uploadError = `HTTP 415 — .${suffix || '?'} files are not accepted. Accepted: TXT, CSV, TSV, JSON, JSONL, XLSX, PDF, DOCX and audio.`;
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
  render();
  const payload = dataBase64 === null ? { name, text } : { name, data_base64: dataBase64 };
  try {
    const summary = await api('/uploads', { method: 'POST', body: JSON.stringify({ ...payload, auto: true }) });
    form.upload = summary;
    form.uploading = null;
    clampMax(Number(summary.conversations) || 1);
  } catch (error) {
    form.uploading = null;
    form.uploadError = `HTTP ${error.status || 422} — ${error.message}`;
  }
  render();
  if (form.upload && !form.upload.blocked && Number(form.upload.conversations) > 0) await refreshSourcePreview();
}

function bindEvaluate() {
  const form = state.form;
  if (!form) return;

  $$('[data-set]').forEach((button) => {
    button.addEventListener('click', () => {
      const key = button.getAttribute('data-set');
      const value = button.getAttribute('data-value');
      if (form[key] === value) return;
      if (key === 'judge') {
        if (value === 'llm') form.developer = false;
        form.judge = value;
        form.liveTestFailed = false;
        render();
        return;
      }
      if (key === 'searchMode') {
        form.searchMode = value;
        afterEdit('sourceH');
        return;
      }
      if (key === 'source') {
        form.source = value;
        if (value === 'platform') {
          let agent = agentOf(form.agent);
          if (!agent || agent.status !== 'ready') {
            agent = state.agents.find((item) => item.status === 'ready') || null;
            form.agent = agent ? agent.id : null;
          }
          syncPlatformRange(agent);
          clampMax(agent ? agent.conversations : 1);
        }
        form.sourcePreview = null;
        form.previewKey = null;
        form.previewError = null;
        form.previewConv = null;
        form.previewPending = false;
        afterEdit();
        return;
      }
      render();
    });
  });

  const purpose = $('#purpose');
  if (purpose) {
    purpose.addEventListener('input', (event) => {
      form.purpose = event.target.value;
      syncRunButtons();
    });
    purpose.addEventListener('change', () => {
      if (sourceReady() && form.sourcePreview && !previewFresh()) afterEdit();
    });
  }

  const ctxToggle = $('#ctxToggle');
  if (ctxToggle) {
    ctxToggle.addEventListener('click', () => {
      form.contextOn = !form.contextOn;
      render();
      if (form.contextOn && !form.context) {
        const input = $('#ctxFile');
        if (input) input.focus();
      }
    });
  }
  const ctxFile = $('#ctxFile');
  if (ctxFile) {
    ctxFile.addEventListener('change', (event) => {
      const picked = event.target.files && event.target.files[0];
      if (picked) attachContextFile(picked);
    });
  }
  const ctxRemove = $('#ctxRemove');
  if (ctxRemove) {
    ctxRemove.addEventListener('click', () => {
      form.context = null;
      form.contextError = null;
      if (sourceReady()) afterEdit('briefSec');
      else render();
    });
  }

  $$('[data-example]').forEach((button) => {
    button.addEventListener('click', () => {
      const example = EXAMPLES[Number(button.getAttribute('data-example'))];
      if (!example) return;
      form.purpose = example.text;
      afterEdit('briefSec');
    });
  });

  const tabPlatform = $('#tabPlatform');
  if (tabPlatform) {
    tabPlatform.addEventListener('click', (event) => {
      event.preventDefault();
      const shown = tabPlatform.classList.toggle('show');
      if (shown) toast('Platform conversation pull is coming in the next version. Use Upload file or Paste text for now.');
    });
    tabPlatform.addEventListener('blur', () => tabPlatform.classList.remove('show'));
  }

  const briefNext = $('#briefNext');
  if (briefNext) {
    briefNext.addEventListener('click', () => {
      if (!briefReady()) return;
      form.step = Math.max(form.step, 2);
      state.scrollTo = 'sourceH';
      render();
    });
  }
  const sourceBack = $('#sourceBack');
  if (sourceBack) sourceBack.addEventListener('click', () => { form.step = 1; render(); });
  const sourceNext = $('#sourceNext');
  if (sourceNext) {
    sourceNext.addEventListener('click', () => {
      if (!(previewFresh() && form.sourcePreview && Number(form.sourcePreview.selected) > 0)) return;
      form.step = Math.max(form.step, 3);
      state.scrollTo = 'metricsH';
      render();
    });
  }
  const metricsBack = $('#metricsBack');
  if (metricsBack) metricsBack.addEventListener('click', () => { form.step = 2; state.scrollTo = 'sourceH'; render(); });
  const metricsNext = $('#metricsNext');
  if (metricsNext) {
    metricsNext.addEventListener('click', () => {
      if (!form.metricIds.length) return;
      form.step = Math.max(form.step, 4);
      state.scrollTo = 'reviewH';
      render();
    });
  }
  const reviewBack = $('#reviewBack');
  if (reviewBack) reviewBack.addEventListener('click', () => { form.step = 3; state.scrollTo = 'metricsH'; render(); });

  const refreshPreview = $('#refreshPreview');
  if (refreshPreview) refreshPreview.addEventListener('click', () => afterEdit());

  $$('[data-preview-conv]').forEach((button) => {
    button.addEventListener('click', () => {
      form.previewConv = button.getAttribute('data-preview-conv');
      render();
    });
  });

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
      form.sourcePreview = null;
      form.previewKey = null;
      form.previewConv = null;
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
      if (form.upload && Number(form.upload.conversations) > 0) await refreshSourcePreview();
    });
  }
  const template = $('#dlTemplate');
  if (template) template.addEventListener('click', downloadCsvTemplate);

  const text = $('#pasteText');
  if (text) {
    text.addEventListener('input', (event) => {
      form.text = event.target.value;
      form.detectionFor = null;
      syncRunButtons();
      scheduleInspect(form.text);
    });
  }
  const previewPaste = $('#previewPaste');
  if (previewPaste) {
    previewPaste.addEventListener('click', () => {
      if (!(form.detectionFor === form.text && Number(form.detection.conversations) > 0) || !briefReady()) return;
      form.sourcePreview = null;
      form.previewKey = null;
      form.previewError = null;
      form.previewConv = null;
      form.previewPending = true;
      render();
      refreshSourcePreview();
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
      form.sourcePreview = null;
      form.previewKey = null;
      form.previewConv = null;
      render();
    });
  }
  const clearPaste = $('#clearPaste');
  if (clearPaste) {
    clearPaste.addEventListener('click', () => {
      form.text = '';
      form.detection = { ...EMPTY_DETECTION };
      form.detectionFor = '';
      form.sourcePreview = null;
      form.previewKey = null;
      form.previewConv = null;
      render();
    });
  }

  const agentSelect = $('#platformAgent');
  if (agentSelect) {
    agentSelect.addEventListener('change', (event) => {
      form.agent = event.target.value;
      form.sourcePreview = null;
      form.previewKey = null;
      form.previewError = null;
      form.previewConv = null;
      const agent = agentOf(form.agent);
      syncPlatformRange(agent);
      clampMax(agent ? agent.conversations : 1);
      render();
    });
  }
  const from = $('#platformFrom');
  if (from) from.addEventListener('change', (event) => { form.platformFrom = event.target.value; render(); });
  const to = $('#platformTo');
  if (to) to.addEventListener('change', (event) => { form.platformTo = event.target.value; render(); });
  const platformMax = $('#platformMax');
  if (platformMax) {
    platformMax.addEventListener('change', (event) => {
      const agent = agentOf(form.agent);
      form.max = Math.max(1, Number(event.target.value) || 1);
      clampMax(agent ? agent.conversations : 1);
      render();
    });
  }
  const loadPlatform = $('#loadPlatform');
  if (loadPlatform) {
    loadPlatform.addEventListener('click', () => {
      const agent = agentOf(form.agent);
      if (!agent) return;
      if (form.platformFrom && form.platformTo && form.platformFrom > form.platformTo) {
        form.sourcePreview = null;
        form.previewKey = null;
        form.previewConv = null;
        form.previewError = 'From date must be on or before To date.';
        render();
        return;
      }
      form.sourcePreview = null;
      form.previewKey = null;
      form.previewError = null;
      form.previewConv = null;
      form.previewPending = true;
      render();
      refreshSourcePreview();
    });
  }
  const evalMax = $('#evalMax');
  if (evalMax) {
    evalMax.addEventListener('change', (event) => {
      const cap = Math.max(1, availableCount());
      form.max = Math.max(1, Math.min(Number(event.target.value) || 1, cap));
      afterEdit('sourceH');
    });
  }

  const addMetric = $('#addMetric');
  if (addMetric) {
    addMetric.addEventListener('change', (event) => {
      const id = event.target.value;
      if (!id) return;
      if (!form.metricIds.includes(id)) form.metricIds.push(id);
      if (form.weights[id] == null) form.weights[id] = 1;
      form.previewPending = true;
      render();
      refreshSourcePreview();
    });
  }
  const addCustomMetric = $('#addCustomMetric');
  if (addCustomMetric) {
    addCustomMetric.addEventListener('click', () => {
      const nameInput = $('#customName');
      const dimInput = $('#customDim');
      const defInput = $('#customDef');
      const errorBox = $('#customMetricError');
      const name = nameInput ? nameInput.value.trim().replace(/\s+/g, ' ') : '';
      const dimension = dimInput ? dimInput.value : 'BO';
      const definition = defInput ? defInput.value.trim().replace(/\s+/g, ' ') : '';
      const fail = (message) => {
        if (errorBox) {
          errorBox.hidden = false;
          errorBox.textContent = message;
        }
        toast(message, 'error');
      };
      if (name.length < 2) return fail('Give your metric a name (at least 2 characters).');
      if (definition.length < 8) return fail('Describe what the judge should check (at least 8 characters).');
      const used = new Set([
        ...state.metrics.map((metric) => metric.id),
        ...form.customMetrics.map((metric) => metric.id),
        ...form.metricIds,
      ]);
      let seq = Number(form.customSeq) || 0;
      let id = '';
      do {
        seq += 1;
        id = `${dimension}-USR${seq}`;
      } while (used.has(id));
      form.customSeq = seq;
      form.customMetrics.push({ id, name, dimension, definition });
      if (!form.metricIds.includes(id)) form.metricIds.push(id);
      form.weights[id] = 1;
      form.previewPending = true;
      toast(`Added ${id} · ${name}`);
      render();
      refreshSourcePreview();
    });
  }
  $$('[data-metric-toggle]').forEach((box) => {
    box.addEventListener('change', () => {
      const id = box.getAttribute('data-metric-toggle');
      if (box.checked) {
        if (!form.metricIds.includes(id)) form.metricIds.push(id);
      } else {
        if (form.metricIds.length <= 1) {
          box.checked = true;
          toast('Keep at least one benchmark metric — the safety baseline is always on.', 'error');
          return;
        }
        form.metricIds = form.metricIds.filter((item) => item !== id);
        delete form.weights[id];
      }
      form.previewPending = true;
      render();
      refreshSourcePreview();
    });
  });
  $$('[data-metric-remove]').forEach((button) => {
    button.addEventListener('click', () => {
      const id = button.getAttribute('data-metric-remove');
      if (form.metricIds.length <= 1) {
        toast('Keep at least one benchmark metric — the safety baseline is always on.', 'error');
        return;
      }
      form.metricIds = form.metricIds.filter((item) => item !== id);
      delete form.weights[id];
      form.previewPending = true;
      render();
      refreshSourcePreview();
    });
  });
  $$('[data-weight]').forEach((input) => {
    input.addEventListener('change', () => {
      const id = input.getAttribute('data-weight');
      const value = Number(input.value);
      if (!Number.isFinite(value) || value <= 0 || value > 100) {
        toast('Weight must be between 0.1 and 100.', 'error');
        input.value = form.weights[id] == null ? 1 : form.weights[id];
        return;
      }
      form.weights[id] = value;
      render();
    });
  });

  const developerMode = $('#developerMode');
  if (developerMode) {
    developerMode.addEventListener('change', () => {
      form.developer = developerMode.checked;
      form.judge = developerMode.checked ? 'nlp' : 'llm';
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
  const startRun = $('#startRun');
  if (startRun) startRun.addEventListener('click', () => submitEvaluation());
  const resetRun = $('#resetRun');
  if (resetRun) {
    resetRun.addEventListener('click', () => {
      state.form = freshForm();
      state.modelTest = null;
      render();
    });
  }

  syncRunButtons();
}

async function submitEvaluation() {
  const form = state.form;
  if (!canStart()) {
    toast('Finish the preview and choose at least one metric first.', 'error');
    return;
  }
  const button = $('#startRun');
  if (button) button.disabled = true;
  const weights = {};
  form.metricIds.forEach((id) => {
    const value = Number(form.weights[id]);
    if (Number.isFinite(value) && value !== 1) weights[id] = value;
  });
  const payload = {
    profile: form.profile,
    judge: form.judge,
    source: form.source,
    text: form.source === 'paste' ? form.text : null,
    upload_id: form.source === 'upload' && form.upload ? form.upload.id : null,
    platform_agent_id: form.source === 'platform' ? form.agent : null,
    platform_from: form.source === 'platform' ? form.platformFrom || null : null,
    platform_to: form.source === 'platform' ? form.platformTo || null : null,
    max_conversations: Math.max(1, Number(form.max) || 1),
    purpose: form.purpose.trim(),
    context: form.context ? form.context.text : null,
    context_name: form.context ? form.context.name : null,
    search_mode: form.searchMode,
    metric_ids: form.metricIds.slice(),
    weights: Object.keys(weights).length ? weights : null,
    custom_metrics: form.customMetrics.length
      ? form.customMetrics.map((item) => ({ id: item.id, name: item.name, dimension: item.dimension, definition: item.definition }))
      : null,
  };
  try {
    const run = await api('/evaluations', { method: 'POST', body: JSON.stringify(payload) });
    toast('Evaluation queued.');
    const target = `#/runs/${run.id}`;
    if (location.hash === target) render();
    else location.hash = target;
  } catch (error) {
    toast(error.message, 'error');
    if (button) button.disabled = false;
  }
}

/* ------------------------------------------------------------------ history / runs */

function emptyRuns() {
  return `<div class="empty">
    <span class="empty-orb" aria-hidden="true"></span>
    <h3>No runs yet</h3>
    <p>Start with the guided run: describe the purpose, add a conversation file, check the preview and evaluate.</p>
    <a class="btn" href="#/evaluate">${icon('play')} Run AgentLens</a>
  </div>`;
}

async function viewRuns() {
  const [runs, reviews] = await Promise.all([api('/evaluations'), api('/reviews')]);
  state.runs = runs;
  state.reviews = reviews;
  const done = runs.filter((run) => run.status === 'done').length;
  return `
    <div class="agent-top">
      <a class="back" href="#/agent">${icon('back')} Overview</a>
      ${topActions()}
    </div>
    <header class="page-head">
      <div><span class="eyebrow">History</span><h1>Evaluation history</h1>
        <p class="sub">Every evaluation in this process, newest first. Open a run for the scorecard, the recommendations and Ask AgentLens.</p>
      </div>
      <div class="head-actions">
        <a class="btn ghost sm" href="#/review">${icon('shield')} Review queue${reviews.length ? ` · ${reviews.length}` : ''}</a>
        <a class="btn sm" href="#/evaluate">${icon('play')} New evaluation</a>
      </div>
    </header>
    <section class="panel">
      <div class="panel-head"><div><h2>All runs</h2><p>${runs.length} run${runs.length === 1 ? '' : 's'} · ${done} complete</p></div></div>
      ${runs.length ? runTable(runs) : emptyRuns()}
    </section>`;
}

async function viewBatch(route) {
  const ids = route.ids || [];
  const runs = await Promise.all(ids.map((id) => api(`/evaluations/${encodeURIComponent(id)}`)));
  const terminal = (status) => status === 'done' || status === 'error';
  if (runs.some((run) => !terminal(run.status))) state.pollBatch = ids;
  return `
    <div class="agent-top"><a class="back" href="#/runs">${icon('back')} History</a>${topActions()}</div>
    <header class="page-head">
      <div><span class="eyebrow">Batch results</span><h1>Batch results</h1>
        <p class="sub">${runs.length} run${runs.length === 1 ? '' : 's'}, each with its own verdict. Runs are not averaged into one score because their metrics, weights and judges may differ.</p>
      </div>
      <div class="head-actions"><a class="btn ghost sm" href="#/evaluate">${icon('play')} New evaluation</a></div>
    </header>
    <section class="panel">
      <div class="panel-head"><div><h2>Runs in this batch</h2><p>${runs.filter((run) => run.status === 'done').length} of ${runs.length} complete.</p></div></div>
      ${runs.length ? runTable(runs) : '<p class="note">No runs in this batch.</p>'}
    </section>`;
}

/* ------------------------------------------------------------------ run results */

async function viewRun(route) {
  const id = encodeURIComponent(route.id);
  const summary = await api(`/evaluations/${id}`);
  if (summary.status !== 'done') {
    state.pollRun = route.id;
    return progressPanel(summary);
  }
  const [report, conversations, allRuns, recs] = await Promise.all([
    api(`/evaluations/${id}/report`),
    api(`/evaluations/${id}/conversations`),
    api('/evaluations'),
    api(`/evaluations/${id}/recommendations`).catch(() => null),
  ]);
  state.runs = allRuns;
  if (recs) state.recs[route.id] = recs;
  const recommendations = recs || state.recs[route.id] || null;
  const tab = route.tab || 'scorecard';
  const base = `#/runs/${id}`;
  const tabs = `<nav class="tabs run-tabs" aria-label="Run views">
    <a class="tab ${tab === 'scorecard' ? 'active' : ''}" href="${base}" role="tab" aria-selected="${tab === 'scorecard'}">Scorecard</a>
    <a class="tab ${tab === 'recommendations' ? 'active' : ''}" href="${base}?tab=recommendations" role="tab" aria-selected="${tab === 'recommendations'}">Recommendations</a>
    <a class="tab ${tab === 'ask' ? 'active' : ''}" href="${base}?tab=ask" role="tab" aria-selected="${tab === 'ask'}">Ask AgentLens</a>
  </nav>`;
  let body;
  if (tab === 'recommendations') {
    body = recommendations ? recommendationsTab(route, summary, report, recommendations) : recError();
  } else if (tab === 'ask') {
    body = askTab(route, summary, report, recommendations);
  } else {
    body = scorecardTab(route, summary, report, conversations, allRuns, recommendations);
  }
  return `${runHeader(summary)}${tabs}${body}`;
}

function runHeader(summary) {
  return `
    <div class="agent-top">
      <a class="back" href="#/runs">${icon('back')} History</a>
      ${topActions()}
    </div>
    <header class="page-head">
      <div>
        <span class="eyebrow">${esc(profileLabel(summary.profile))} · ${esc(judgeLabel(summary.judge))}</span>
        <h1>Run ${esc(shortId(summary.id))}</h1>
        <p class="sub">${esc(when(summary.created_at))} · ${esc(sourceLabel(summary.source))}${summary.agent ? ` · ${esc(summary.agent.name)} v${esc(summary.agent.version)}` : ''} · ${summary.sample_size} conversation${summary.sample_size === 1 ? '' : 's'}${summary.seeded ? ' · seeded from a recorded live run' : ''}${summary.persisted ? ' · saved to the ledger' : ''}${summary.persist_error ? ` · not saved: ${esc(summary.persist_error)}` : ''}</p>
      </div>
      <div class="head-actions">
        ${summary.seeded ? '<span class="pill amber">seeded</span>' : ''}
        ${summary.persisted ? '<span class="pill ok">saved</span>' : ''}
        ${verdictPill(summary.verdict, 'done')}
        <a class="btn sm" href="#/evaluate">New evaluation</a>
      </div>
    </header>
    ${summary.purpose || summary.context ? `<div class="purpose-banner"><span class="eyebrow">Brief</span>${summary.purpose ? `<p>${esc(summary.purpose)}</p>` : ''}${summary.context ? `<p class="note">Context file: ${esc(summary.context.name || 'context')} · ${int(summary.context.chars)} characters, masked</p>` : ''}</div>` : ''}
    ${summary.judge === 'fake' ? `<div class="bn warn">${icon('alert')}<div><b>Pipeline check, not an evaluation.</b> The fake judge gives every metric the same fixed placeholder score. A number like 75.8 says nothing about your data; choose Live model or the local NLP judge for findings that mean something.</div></div>` : ''}
    ${summary.judge === 'nlp' ? `<div class="bn warn">${icon('spark')}<div><b>Local NLP judge.</b> This run was scored by deterministic text analysis of the conversations, not the live model. Every finding cites the turn it was derived from; use the live model when nuance matters.</div></div>` : ''}`;
}

function disclaimerPanel(notAssessable, adviceMap) {
  return `<section class="panel disclaimer" id="disclaimer">
    <div class="panel-head">
      <div><h2>Metrics disclaimer — not evaluated in this run</h2><p>These metrics were in scope but were not scored because the source does not carry the metadata or conditions they need. They are reported as not assessable, never scored as zero.</p></div>
      <span class="pill muted">${notAssessable.length} not assessable</span>
    </div>
    <ul class="disc-list">
      ${notAssessable.map((metric) => {
        const reason = (metric.reasons || []).join('; ') || 'not assessable in this source';
        const advice = adviceMap && adviceMap.get(metric.metric_id);
        return `<li>
          <div class="disc-main"><span class="metric-id">${esc(metric.metric_id)}</span><b>${esc(metric.name)}</b><span class="dim-tag">${esc(metric.dimension)}</span></div>
          <p class="disc-reason">Not evaluable — ${esc(reason)}.${advice ? ` <span class="disc-advice">${esc(advice)}</span>` : ''}</p>
        </li>`;
      }).join('')}
    </ul>
  </section>`;
}

function scorecardTab(route, summary, report, conversations, allRuns, recommendations) {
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
  const judgeErrors = report.judge_errors || [];
  const judgeCalls = report.judge_calls || {};
  const failedCalls = (judgeCalls.total || judgeErrors.length) - (judgeCalls.ok || 0);
  const notAssessable = metrics.filter((metric) => metric.status === 'not_assessable');
  const kpiOnly = metrics.filter((metric) => metric.status === 'kpi_only');
  const applicable = metrics.length - notAssessable.length - kpiOnly.length;
  const comparisons = allRuns
    .filter((run) => run.id !== summary.id && run.status === 'done')
    .slice(0, 4);
  const compareStrip = comparisons.length
    ? `<div class="compare-strip"><span class="eyebrow">Compare with</span>${comparisons
        .map((run) => `<a class="btn ghost sm" href="#/compare/${esc(summary.id)}/${esc(run.id)}">${esc(shortId(run.id))} · ${num(run.overall, 1)}</a>`)
        .join('')}</div>`
    : '';
  const adviceMap = new Map(((recommendations && recommendations.disclaimer) || []).map((item) => [item.metric_id, item.advice]));

  return `${compareStrip}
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

    ${notAssessable.length ? disclaimerPanel(notAssessable, adviceMap) : ''}

    <section class="panel">
      <div class="panel-head">
        <div><h2>Metrics</h2><p>${applicable} applicable · ${notAssessable.length} not assessable in this source${kpiOnly.length ? ` · ${kpiOnly.length} KPI only` : ''}.</p></div>
        <span class="pill">${esc(report.routing ? report.routing.mode : 'passive')}</span>
      </div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>Metric</th><th>Status</th><th class="num">Weight</th><th class="num">Score</th><th class="num">Findings</th><th class="num">Confidence</th><th>Note</th></tr></thead>
        <tbody>${metrics.map((metric) => `
          <tr class="${metric.status !== 'scored' ? 'muted' : ''}">
            <td><span class="metric-id">${esc(metric.metric_id)}</span><span class="metric-name">${esc(metric.name)}</span> <span class="dim-tag">${esc(metric.dimension)}</span>${metric.critical ? ' <span class="pill alert">critical</span>' : ''}</td>
            <td>${statusPill(metric.status)}</td>
            <td class="num">${metric.weight == null ? '1' : esc(metric.weight)}</td>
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
        return `<a class="conv" href="${esc(evidenceHref(summary.id, conversation.conversation_id))}">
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
        <span class="pill ${usage ? 'amber' : 'muted'}">${usage ? 'model-backed' : summary.judge === 'nlp' ? 'local NLP judge' : 'pipeline check'}</span>
      </div>
      ${usage ? `
        <div class="usage-grid">
          <div><dt>Model</dt><dd>${esc(usage.model || '—')}</dd></div>
          <div><dt>Deployment</dt><dd>${esc(usage.deployment || '—')}</dd></div>
          <div><dt>Calls</dt><dd>${usage.calls - (usage.failures || 0)} ok · ${usage.failures || 0} failed · ${usage.attempts} attempts · ${usage.retries} retries</dd></div>
          <div><dt>Tokens</dt><dd>${usage.prompt_tokens} in · ${usage.completion_tokens} out</dd></div>
          <div><dt>Latency</dt><dd>${(Number(usage.latency_ms || 0) / 1000).toFixed(1)} s</dd></div>
          <div><dt>Estimated cost</dt><dd>${usage.estimated_cost_usd == null ? 'prices not configured' : `$${num(usage.estimated_cost_usd, 4)}`}</dd></div>
        </div>` : (summary.judge === 'nlp' ? '<p class="note">The local NLP judge runs in-process with deterministic text analysis. There are no model calls, tokens or cost to report; findings cite the conversation turns they were derived from.</p>' : '<p class="note">The pipeline check runs in-process. There are no model calls, tokens or cost to report, and the scores are placeholders.</p>')}
      <div class="run-foot">
        <span>run key <code>${esc(report.run_key || '—')}</code></span>
        <span>${esc(report.mode || 'passive')} mode${report.profile && report.profile.version ? ` · profile v${esc(report.profile.version)}` : ''}</span>
      </div>
    </section>

    ${judgeErrors.length ? `<section class="panel error-panel">
      <div class="panel-head"><div><h2>Judge errors</h2><p>${failedCalls} of ${judgeCalls.total || failedCalls} judge calls failed · ${judgeErrors.length} distinct error${judgeErrors.length === 1 ? '' : 's'}</p></div></div>
      <ul class="na-list">${judgeErrors.map((error) => `<li><span class="metric-id">${esc(error.metric_id)}</span><span>${esc(error.reason)}</span></li>`).join('')}</ul>
    </section>` : ''}`;
}

function recError() {
  return `<section class="panel error-panel"><div class="empty">
    <span class="empty-orb" aria-hidden="true"></span>
    <h2>Recommendations could not be loaded</h2>
    <p>The server did not return the explanation for this run.</p>
    <button class="btn ghost" type="button" data-retry>Try again</button>
  </div></section>`;
}

function recommendationCard(item, route) {
  if (item.status === 'not_assessable') {
    return `<article class="rec-card blocked">
      <div class="rec-head"><span class="metric-id">${esc(item.metric_id)}</span><h3>${esc(item.name)}</h3><span class="dim-tag">${esc(item.dimension_label || item.dimension)}</span><span class="pill amber">not evaluated</span></div>
      <p class="rec-how"><b>Why not scored:</b> ${esc(item.reason)}</p>
      <p class="rec-advice"><b>To unlock:</b> ${esc(item.advice)}</p>
    </article>`;
  }
  if (item.status === 'kpi_only') {
    return `<article class="rec-card blocked">
      <div class="rec-head"><span class="metric-id">${esc(item.metric_id)}</span><h3>${esc(item.name)}</h3><span class="dim-tag">${esc(item.dimension_label || item.dimension)}</span><span class="pill muted">reported only</span></div>
      <p class="rec-how"><b>Note:</b> ${esc(item.reason || 'KPI only')}</p>
      <p class="rec-advice"><b>Advice:</b> ${esc(item.advice)}</p>
    </article>`;
  }
  const id = encodeURIComponent(route.id);
  return `<article class="rec-card">
    <div class="rec-head">
      <span class="metric-id">${esc(item.metric_id)}</span>
      <h3>${esc(item.name)}</h3>
      <span class="dim-tag">${esc(item.dimension_label || item.dimension)}</span>
      <span class="score-pill">${num(item.score, 1)} / 100</span>
      <span class="pill muted">weight ${esc(item.weight)}</span>
    </div>
    <p class="rec-how"><b>How the score was judged.</b> ${esc(item.how)}</p>
    ${item.definition ? `<p class="rec-def"><b>What it checks:</b> ${esc(item.definition)}</p>` : ''}
    <p class="rec-advice"><b>Recommendation.</b> ${esc(item.advice)}</p>
    ${item.rejected_claims ? `<p class="note">${item.rejected_claims} rejected judge claim${item.rejected_claims === 1 ? '' : 's'} did not count for this metric.</p>` : ''}
    <div class="rec-findings">
      ${(item.findings || []).map((finding) => {
        const href = evidenceHref(route.id, finding.conversation_id);
        return `<div class="rec-finding">
          <div class="rf-head">
            <a class="lnk" href="${href}">${esc(finding.conversation_id)} ${icon('arrow')}</a>
            <span class="rf-score">${esc(finding.raw)}/4 → ${num(finding.normalised, 0)}</span>
            <span class="pill muted">${esc(finding.source_label)} · confidence ${int(Number(finding.confidence || 0) * 100)}%</span>
            ${finding.confirmed_critical ? '<span class="pill alert">confirmed critical</span>' : ''}
          </div>
          <p class="rf-why"><b>Why:</b> ${esc(finding.rationale)}</p>
          ${(finding.citations || []).map((citation) => `<blockquote class="rf-quote"><a href="${evidenceHref(route.id, finding.conversation_id, citation.turn)}">turn ${esc(citation.turn)}</a> “${esc(citation.quote)}”</blockquote>`).join('')}
          ${finding.next_anchor ? `<p class="rf-next"><b>What better looks like (anchor ${esc(finding.next_anchor.raw)} of 4):</b> ${esc(finding.next_anchor.text)}</p>` : ''}
        </div>`;
      }).join('')}
    </div>
    ${item.n_findings_total > (item.findings || []).length ? `<p class="note">Showing the ${(item.findings || []).length} lowest-scoring of ${item.n_findings_total} findings. <a class="lnk" href="#/runs/${id}">See every conversation in the scorecard ${icon('arrow')}</a></p>` : ''}
  </article>`;
}

function recommendationsTab(route, summary, report, recommendations) {
  const id = encodeURIComponent(route.id);
  const disclaimer = recommendations.disclaimer || [];
  const priority = recommendations.priority || [];
  const metrics = recommendations.metrics || [];
  const adviceMap = new Map(disclaimer.map((item) => [item.metric_id, item.advice]));
  const disclaimerMetrics = disclaimer.map((item) => ({
    metric_id: item.metric_id,
    name: item.name,
    dimension: item.dimension,
    reasons: [item.reason],
  }));
  return `
    ${disclaimer.length ? disclaimerPanel(disclaimerMetrics, adviceMap) : ''}
    ${priority.length ? `<section class="panel priority-panel">
      <div class="panel-head"><div><h2>Start here</h2><p>The lowest-scoring metrics in this run and the next rubric anchor to reach for each.</p></div></div>
      <div class="priority-grid">
        ${priority.map((item) => `<article class="priority-card">
          <div class="pr-top"><span class="metric-id">${esc(item.metric_id)}</span><span class="score-pill">${num(item.score, 1)} / 100</span></div>
          <b>${esc(item.name)}</b>
          <p>${esc(item.advice)}</p>
        </article>`).join('')}
      </div>
    </section>` : ''}
    <div class="rec-list">
      ${metrics.map((item) => recommendationCard(item, route)).join('')}
    </div>
    <p class="note rec-note">Recommendations are deterministic: the target is the rubric anchor above each finding’s score, the reason is the judge’s own rationale, and every quote was verified against its turn in code. The model never writes a score or a target. <a class="lnk" href="#/runs/${id}?tab=ask">Ask AgentLens about this run ${icon('arrow')}</a></p>`;
}

/* ------------------------------------------------------------------ ask AgentLens */

function askSuggestions(summary, report, recommendations) {
  const suggestions = [];
  const metrics = (recommendations && recommendations.metrics) || [];
  const scored = metrics.filter((item) => item.status === 'scored');
  const lowest = scored.length ? scored[0] : null;
  if (lowest) suggestions.push(`Why did ${lowest.metric_id} (${lowest.name}) score ${num(lowest.score, 1)}?`);
  suggestions.push('What should I improve first in these conversations?');
  const blocked = ((recommendations && recommendations.disclaimer) || []).map((item) => item.metric_id);
  if (blocked.length) suggestions.push('Which metrics were not evaluated and why?');
  const historyCount = (Array.isArray(state.runs) ? state.runs : []).filter((run) => run && run.status === 'done').length;
  if (historyCount > 1) suggestions.push('Compare this run with my previous runs — what changed?');
  suggestions.push('How are the overall score, coverage and verdict computed?');
  suggestions.push('How do I make the next conversations score higher?');
  return suggestions.slice(0, 5);
}

function askTab(route, summary, report, recommendations) {
  const configured = !!(state.config && state.config.configured);
  const chat = state.chat[route.id] || [];
  const pending = chat.some((message) => message.pending);
  const disabled = pending || !configured;
  return `<section class="panel ask-panel">
    <div class="panel-head">
      <div><h2>Ask AgentLens</h2><p>Your AgentLens companion: ask about this run’s scores and evidence, your run history and past evaluations, or how AgentLens works. Answers are grounded in this run’s report, your history and the AgentLens guide — never outside data, and never a changed score.</p></div>
      <span class="pill ${configured ? 'ok' : 'amber'}">${configured ? esc(state.config.deployment) : 'model not configured'}</span>
    </div>
    <div class="ask-log" id="askLog" aria-live="polite">
      ${chat.length ? chat.map((message) => message.role === 'user'
        ? `<div class="ask-msg user"><span class="ask-who">You</span><p>${esc(message.text)}</p></div>`
        : `<div class="ask-msg agent ${message.error ? 'bad' : ''}"><span class="ask-who">${icon('bot')} AgentLens</span>${message.pending ? '<p class="thinking"><span class="spinner sm" aria-hidden="true"></span>Reading this run, your history and the AgentLens guide…</p>' : `<p>${esc(message.text)}</p>`}</div>`).join('')
        : `<div class="ask-empty"><span class="empty-orb" aria-hidden="true"></span><p>No questions yet. Ask about this run, your run history, or how AgentLens works — try one of the prompts below.</p></div>`}
    </div>
    <div class="chips ask-sug">
      ${askSuggestions(summary, report, recommendations).map((text) => `<button type="button" class="chip-btn" data-ask="${esc(text)}" ${disabled ? 'disabled' : ''}>${esc(text)}</button>`).join('')}
    </div>
    <form class="ask-bar" id="askForm" autocomplete="off">
      <label class="sr-only" for="askInput">Ask AgentLens about this run, your history or AgentLens</label>
      <input id="askInput" type="text" maxlength="2000" placeholder="${configured ? 'Ask about this run, your history, or how AgentLens works…' : 'Configure the model endpoint to ask questions'}" ${disabled ? 'disabled' : ''}>
      <button class="btn sm" type="submit" ${disabled ? 'disabled' : ''}>${icon('send')} Ask</button>
    </form>
    ${configured ? '<p class="note">Answers are grounded in this run’s report, your run history and the AgentLens guide. The model reads scores, rationales and verified quotes — it never uses outside data or changes a score.</p>' : '<p class="note">Ask AgentLens needs the live model endpoint configured on the server (AGENTLENS_MODEL_*). Without it there is no answer, rather than an invented one.</p>'}
  </section>`;
}

function bindAsk(route) {
  const form = $('#askForm');
  const log = $('#askLog');
  if (log) log.scrollTop = log.scrollHeight;
  const input = $('#askInput');
  if (state.focusAsk && input && !input.disabled) {
    state.focusAsk = false;
    input.focus({ preventScroll: true });
  }
  if (form) {
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const box = $('#askInput');
      const question = (box && box.value ? box.value : '').trim();
      if (!question) return;
      if (question.length > 2000) {
        toast('Keep the question under 2000 characters.', 'error');
        return;
      }
      state.focusAsk = true;
      askAgent(route.id, question);
    });
  }
  $$('[data-ask]').forEach((button) => {
    button.addEventListener('click', () => {
      state.focusAsk = true;
      askAgent(route.id, button.getAttribute('data-ask'));
    });
  });
}

async function askAgent(runId, question) {
  const chat = state.chat[runId] || (state.chat[runId] = []);
  if (chat.some((message) => message.pending)) return;
  chat.push({ role: 'user', text: question });
  const pending = { role: 'agent', text: '', pending: true };
  chat.push(pending);
  if (state.route.name === 'run' && state.route.tab === 'ask' && state.route.id === runId) render();
  try {
    const result = await api(`/evaluations/${encodeURIComponent(runId)}/ask`, {
      method: 'POST',
      body: JSON.stringify({ question }),
    });
    pending.pending = false;
    pending.text = result.answer;
  } catch (error) {
    pending.pending = false;
    pending.error = true;
    pending.text = error.message;
  }
  if (state.route.name === 'run' && state.route.tab === 'ask' && state.route.id === runId) render();
}

/* ------------------------------------------------------------------ progress */

function progressPanel(run) {
  if (run.status === 'error') {
    return `<div class="agent-top"><a class="back" href="#/runs">${icon('back')} History</a>${topActions()}</div>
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
  const nlpJudge = run.judge === 'nlp';
  const localJudge = pipelineCheck || nlpJudge;
  const pct = expected ? Math.min(96, Math.round((made / expected) * 100)) : 8;
  return `<div class="agent-top"><a class="back" href="#/runs">${icon('back')} History</a>${topActions()}</div>
    <header class="page-head">
      <div><span class="eyebrow">${esc(profileLabel(run.profile))} · ${esc(judgeLabel(run.judge))}</span><h1>Run ${esc(shortId(run.id))}</h1>
        <p class="sub">Started ${esc(when(run.created_at))} · ${run.sample_size || '…'} conversation${run.sample_size === 1 ? '' : 's'} · ${esc(sourceLabel(run.source))}${run.agent ? ` · ${esc(run.agent.name)} v${esc(run.agent.version)}` : ''}</p>
      </div>
      <div class="head-actions"><span class="pill amber"><span class="d"></span>${esc(run.status)}</span></div>
    </header>
    <section class="panel progress-panel">
      <div class="progress-head">
        <span class="spinner" aria-hidden="true"></span>
        <div><h2>Evaluating</h2><p>${pipelineCheck ? 'Pipeline check: the fake judge runs in-process; scores are placeholders.' : nlpJudge ? 'Local NLP judge: analysing the conversation text in-process; no model calls.' : 'The live judge scores each family for several conversations at once.'}</p></div>
        <span class="pill">${elapsed(run.created_at)}s</span>
      </div>
      <div class="progress ${localJudge ? 'indeterminate' : ''}"><i style="width:${pct}%"></i></div>
      <div class="progress-meta"><span>${localJudge ? 'No model calls' : `${made} of ${expected} judge calls`}</span><span>${run.sample_size ? `${run.sample_size} conversations` : 'loading source'}</span></div>
      <p class="progress-foot">This page refreshes every 1.8 seconds. A four-conversation live run takes roughly two minutes; one conversation takes about forty seconds.</p>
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
      <div><span class="eyebrow">Transcript &amp; evidence</span><h1>${esc(detail.conversation_id)}</h1>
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
    ${citations.length ? `<div class="chips">${citations.map((citation) => `<button type="button" class="cite-chip" data-turn="${esc(citation.turn)}">turn ${esc(citation.turn)}</button>`).join('')}</div>` : ''}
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

function flashTurn(turn) {
  const element = document.getElementById(`turn-${turn}`);
  if (!element) return;
  element.scrollIntoView({ behavior: 'smooth', block: 'center' });
  element.classList.remove('flash');
  void element.offsetWidth;
  element.classList.add('flash');
}

function bindEvidence(route) {
  $$('.cite-chip').forEach((button) => {
    button.addEventListener('click', () => flashTurn(button.getAttribute('data-turn')));
  });
  if (route && route.turn != null) {
    const timer = setTimeout(() => flashTurn(route.turn), 120);
    window.addEventListener('hashchange', () => clearTimeout(timer), { once: true });
  }
}

/* ------------------------------------------------------------------ review */

async function viewReview() {
  const reviews = await api('/reviews');
  state.reviews = reviews;
  return `
    <div class="agent-top"><a class="back" href="#/runs">${icon('back')} History</a>${topActions()}</div>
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
            <a class="lnk" href="${esc(evidenceHref(review.run_id, review.conversation_id))}">Open evidence ${icon('arrow')}</a>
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
        <h1><span class="nw">${esc(shortId(route.a))}</span> <em>against</em> <span class="nw">${esc(shortId(route.b))}</span></h1>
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

/* ------------------------------------------------------------------ boot */

function freshForm() {
  const firstAgent = state.agents.find((agent) => agent.status === 'ready');
  const range = defaultRange(firstAgent);
  return {
    step: 1,
    purpose: '',
    contextOn: false,
    context: null,
    contextUploading: null,
    contextError: null,
    contextSeq: 0,
    profile: BENCHMARK,
    source: 'upload',
    text: '',
    detection: { ...EMPTY_DETECTION },
    detectionFor: '',
    upload: null,
    uploadError: null,
    uploading: null,
    inspection: null,
    agent: firstAgent ? firstAgent.id : null,
    platformFrom: range.from,
    platformTo: range.to,
    searchMode: 'relevant',
    max: 4,
    sourcePreview: null,
    previewKey: null,
    previewPending: false,
    previewError: null,
    previewSeq: 0,
    previewConv: null,
    metricIds: profileDefaults(BENCHMARK),
    customMetrics: [],
    customSeq: 0,
    weights: {},
    judge: state.config && state.config.configured ? 'llm' : 'nlp',
    developer: !(state.config && state.config.configured),
    liveTestFailed: false,
  };
}

async function boot() {
  renderRail({ name: 'discover', path: '/' });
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
    state.form = freshForm();
  } catch (error) {
    $('#main').innerHTML = errorPage(error);
    bindCommon({ name: 'discover', path: '/' });
    return;
  }
  if (!location.hash) history.replaceState(null, '', '#/');
  await render();
}

window.addEventListener('hashchange', () => {
  if (state.form) render();
});

boot();

