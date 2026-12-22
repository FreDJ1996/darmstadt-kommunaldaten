'use strict';

const $ = id => document.getElementById(id);
/* Diagrammfarben: Stadtblau zuerst, dann feste Reihenfolge. Auf Farbfehlsichtigkeit und Kontrast (>= 3:1 auf Weiß) geprüft. */
const COLORS = {
  blue: '#2348b8', gold: '#b58100', violet: '#86488b', sky: '#3f97d8', rust: '#c9501c',
  peer: '#a3b3d9', grid: '#d5dcec', axis: '#66718f'
};
const dash = '–';
const num = value => Number.isFinite(value) ? value.toLocaleString('de-DE') : dash;
const decimal = value => Number.isFinite(value)
  ? value.toLocaleString('de-DE', {minimumFractionDigits: 1, maximumFractionDigits: 1}) : dash;
const fmtVal = (value, decimals = 1) => Number.isFinite(value)
  ? value.toLocaleString('de-DE', {minimumFractionDigits: decimals, maximumFractionDigits: decimals}) : dash;
const percent = value => Number.isFinite(value)
  ? value.toLocaleString('de-DE', {style: 'percent', maximumFractionDigits: 1}) : dash;
const mio = value => Number.isFinite(value) ? fmtVal(value / 1e6, 2) + ' Mio. €' : dash;
const collator = new Intl.Collator('de', {numeric: true});
const fmtDate = new Intl.DateTimeFormat('de-DE', {timeZone: 'Europe/Berlin', dateStyle: 'medium'});
const fmtTime = new Intl.DateTimeFormat('de-DE', {timeZone: 'Europe/Berlin', dateStyle: 'medium', timeStyle: 'short'});

function date(value, formatter = fmtTime) {
  const d = new Date(value);
  return value != null && Number.isFinite(d.getTime()) ? formatter.format(d) : dash;
}
function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value ?? dash;
  if (className) node.className = className;
  return node;
}
function svg(tag, attrs, value) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
  if (value !== undefined) node.textContent = value;
  return node;
}

const statusLabels = new Map(Object.entries({
  ok: 'Verfügbar',
  no_slots: 'Keine Termine',
  error: 'Ohne Vorschau (error)',
  maintenance: 'Wartung',
  blocked: 'Gesperrt (blocked)',
  unmeasured: 'Unbemessen'
}));

const live = 'https://raw.githubusercontent.com/FreDJ1996/darmstadt-kommunaldaten/main/data/';
const onPages = window.location.hostname.endsWith('.github.io');
const local = (!onPages && window.location.pathname.includes('/site/')) ? ['../data/', './data/'] : ['./data/'];
const preference = new URLSearchParams(window.location.search).get('source');
const liveFirst = preference === 'live' || (preference !== 'local' && onPages);
const bases = liveFirst ? [live, ...local] : [...local, live];

const primaryTabs = ['ueberblick', 'buergerservice', 'finanzen', 'klima', 'politik', 'datenqualitaet'];
const subtabsByPrimary = {
  buergerservice: ['termine', 'maengelmelder'],
  finanzen: ['haushalt', 'sdg', 'stadtwirtschaft'],
  politik: ['ris', 'presse']
};
const routeAliases = {
  ueberblick: {tab: 'ueberblick'},
  buergerservice: {tab: 'buergerservice', sub: 'termine'},
  termine: {tab: 'buergerservice', sub: 'termine'},
  dienste: {tab: 'buergerservice', sub: 'termine', scrollTo: 'dienste'},
  maengelmelder: {tab: 'buergerservice', sub: 'maengelmelder'},
  finanzen: {tab: 'finanzen', sub: 'haushalt'},
  haushalt: {tab: 'finanzen', sub: 'haushalt'},
  sdg: {tab: 'finanzen', sub: 'sdg'},
  stadtwirtschaft: {tab: 'finanzen', sub: 'stadtwirtschaft'},
  klima: {tab: 'klima'},
  politik: {tab: 'politik', sub: 'ris'},
  ris: {tab: 'politik', sub: 'ris'},
  presse: {tab: 'politik', sub: 'presse'},
  datenqualitaet: {tab: 'datenqualitaet'},
  roadmap: {tab: 'datenqualitaet'}
};

const sourcePrefix = {termine: '', maengelmelder: 'report-', ris: 'ris-', presse: 'presse-', sdg: 'sdg-', haushalt: 'haushalt-', stadtwirtschaft: 'stadtwirtschaft-', klima: 'klima-'};
const tabDataDir = {termine: 'termine', maengelmelder: 'maengelmelder', ris: 'ris', presse: 'presse_kpi', sdg: 'sdg', haushalt: 'haushalt', stadtwirtschaft: 'stadtwirtschaft', klima: 'klima'};

const state = {
  termine: null,
  termineServices: null,
  maengelmelder: null,
  haushalt: null,
  stadtwirtschaft: null,
  sdg: null,
  klima: null,
  ris: null,
  presse: null,
  instagram: null
};

const primaryBtn = id => $('tab-' + id);
const subBtn = id => $('subtab-' + id);
const activeSubtab = Object.fromEntries(Object.entries(subtabsByPrimary).map(([k, list]) => [k, list[0]]));

function selectPrimary(selected, updateUrl = true) {
  const list = primaryBtn(selected).parentElement; // auf schmalen Bildschirmen den aktiven Reiter ins Bild holen
  document.fonts.ready.then(() => { list.scrollLeft = primaryBtn(selected).offsetLeft - 16; });
  for (const id of primaryTabs) {
    const active = id === selected;
    primaryBtn(id).setAttribute('aria-selected', String(active));
    primaryBtn(id).tabIndex = active ? 0 : -1;
    $('panel-' + id).hidden = !active;
  }
  if (updateUrl) {
    const sub = subtabsByPrimary[selected] ? activeSubtab[selected] : selected;
    const url = new URL(window.location.href);
    url.hash = sub;
    url.searchParams.set('tab', sub);
    window.history.replaceState(null, '', url);
  }
}

function selectSubtab(primary, sub, updateUrl = true) {
  const list = subtabsByPrimary[primary];
  if (!list || !list.includes(sub)) return;
  activeSubtab[primary] = sub;
  for (const id of list) {
    const active = id === sub;
    subBtn(id).setAttribute('aria-selected', String(active));
    subBtn(id).tabIndex = active ? 0 : -1;
    $('subpanel-' + id).hidden = !active;
  }
  if (updateUrl) {
    const url = new URL(window.location.href);
    url.hash = sub;
    url.searchParams.set('tab', sub);
    window.history.replaceState(null, '', url);
  }
}

function navigateTo(routeKey, updateUrl = true) {
  const target = routeAliases[routeKey] ?? routeAliases.ueberblick;
  if (target.sub) selectSubtab(target.tab, target.sub, false);
  selectPrimary(target.tab, updateUrl);
  if (target.scrollTo === 'dienste') {
    const drawer = $('dienste');
    if (drawer) {
      drawer.open = true;
      drawer.scrollIntoView();
    }
  } else if (updateUrl) {
    window.scrollTo({top: 0, behavior: 'smooth'});
  }
}

function routeFromUrl() {
  const url = new URL(window.location.href);
  const hash = url.hash.slice(1);
  if (Object.hasOwn(routeAliases, hash)) return hash;
  const param = url.searchParams.get('tab');
  if (Object.hasOwn(routeAliases, param)) return param;
  return 'ueberblick';
}

function bindTabKeyboard(ids, getBtn, onSelect) {
  ids.forEach((id, index) => {
    const btn = getBtn(id);
    btn.onclick = () => onSelect(id);
    btn.onkeydown = event => {
      const targets = {
        Home: 0,
        End: ids.length - 1,
        ArrowLeft: (index + ids.length - 1) % ids.length,
        ArrowRight: (index + 1) % ids.length
      };
      if (!Object.hasOwn(targets, event.key)) return;
      event.preventDefault();
      const next = ids[targets[event.key]];
      onSelect(next);
      getBtn(next).focus();
    };
  });
}

bindTabKeyboard(primaryTabs, primaryBtn, id => selectPrimary(id, true));
for (const [primary, list] of Object.entries(subtabsByPrimary)) {
  bindTabKeyboard(list, subBtn, sub => selectSubtab(primary, sub, true));
}

document.addEventListener('click', event => {
  const nav = event.target.closest('[data-nav]');
  if (!nav) return;
  event.preventDefault();
  navigateTo(nav.dataset.nav, true);
});

function updateGlobalSource(base) {
  const isLive = base === live;
  $('global-source').textContent = isLive ? 'Live (GitHub main)' : 'Lokal';
  const toggle = new URL(window.location.href);
  toggle.searchParams.set('source', isLive ? 'local' : 'live');
  const sw = $('global-switch');
  sw.href = toggle.href;
  sw.textContent = isLive ? 'Lokal laden' : 'Live laden';
}
updateGlobalSource(bases[0]);

function setSource(tab, base, loaded) {
  const prefix = sourcePrefix[tab];
  const toggle = new URL(window.location.href);
  toggle.hash = tab;
  toggle.searchParams.set('tab', tab);
  toggle.searchParams.set('source', base === live ? 'local' : 'live');
  const sw = $(prefix + 'switch');
  sw.href = toggle.href;
  sw.textContent = base === live ? 'Lokal laden' : 'Live laden';
  sw.onclick = event => {
    const target = new URL(sw.href);
    const current = window.location;
    if (target.origin === current.origin && target.pathname === current.pathname && target.search === current.search) {
      event.preventDefault();
      window.history.replaceState(null, '', target);
      current.reload();
    }
  };
  if (loaded) {
    const raw = $(prefix + 'raw');
    raw.href = base + (tabDataDir[tab] ?? tab) + '/kpi_summary.json';
    raw.removeAttribute('aria-disabled');
    $(prefix + 'source').textContent = base === live ? 'Live (GitHub main)' : 'Lokal';
    updateGlobalSource(base);
  }
}

function sourceFailed(tab) {
  const prefix = sourcePrefix[tab];
  $(prefix + 'source').textContent = 'Nicht verfügbar';
  const links = [$(prefix + 'raw')];
  if (tab === 'sdg') links.push($('sdg-catalog'));
  for (const link of links) {
    link.removeAttribute('href');
    link.setAttribute('aria-disabled', 'true');
  }
}

for (const id of Object.keys(sourcePrefix)) setSource(id, bases[0], false);

navigateTo(routeFromUrl(), false);
window.addEventListener('hashchange', () => {
  const hash = window.location.hash.slice(1);
  if (!hash || Object.hasOwn(routeAliases, hash)) navigateTo(routeFromUrl(), false);
});

async function load(file, parse, candidates = bases) {
  for (const base of candidates) {
    try {
      const response = await fetch(base + file, {signal: AbortSignal.timeout(12000)});
      if (response.ok) return {base, data: parse(await response.text())};
    } catch { /* Try next source. */ }
  }
  throw new Error(file);
}

/* ==================== SHARED UI HELPERS ==================== */
/* Ampel nur bei belegtem Richtwert (official = true: Gesetz, Satzung, EU-Recht).
   Eigene Orientierungswerte werden ohne Farbwertung ausgewiesen. */
function targetBadge(value, limit, unit, note = '', official = false, colored = true) {
  const suffix = note ? ' · ' + note : '';
  if (!official) {
    return {text: 'Orientierungswert ≤ ' + num(limit) + ' ' + unit + ' (eigene Setzung, nicht amtlich)' + suffix, state: ''};
  }
  if (!Number.isFinite(value)) return {text: 'Frist ≤ ' + num(limit) + ' ' + unit + ' · offen' + suffix, state: ''};
  const ok = value <= limit;
  return {
    text: 'Frist ≤ ' + num(limit) + ' ' + unit + ' · ' + (ok ? 'eingehalten (Median)' : 'überschritten (Median)') + suffix,
    state: colored ? (ok ? 'ok' : 'bad') : ''
  };
}

function renderCards(container, items) {
  container.replaceChildren();
  for (const item of items) {
    const [label, value, hint, badge, stage] = item;
    const card = el('article', undefined, 'card');
    if (stage) {
      const head = el('div', undefined, 'card-head');
      head.append(el('h3', label), el('span', stage.text, 'badge ' + stage.cls));
      card.append(head);
    } else {
      card.append(el('h3', label));
    }
    card.append(el('strong', value), el('small', hint));
    if (badge) card.append(el('span', badge.text, 'badge target' + (badge.state ? ' ' + badge.state : '') + (badge.cls ? ' ' + badge.cls : '')));
    container.append(card);
  }
}

function compareValues(x, y, direction) {
  if (x == null || y == null) return Number(x == null) - Number(y == null);
  return direction * (typeof x === 'number' ? x - y : collator.compare(x, y));
}

function markSort(header, columns, sortKey, direction) {
  columns.forEach(([key], index) => {
    const th = header.children[index];
    if (key === sortKey) th.setAttribute('aria-sort', direction === 1 ? 'ascending' : 'descending');
    else th.removeAttribute('aria-sort');
    th.firstChild.lastChild.textContent = key === sortKey ? (direction === 1 ? ' ↑' : ' ↓') : ' ↕';
  });
}

function option(select, value, label) {
  const node = el('option', label);
  node.value = value;
  select.append(node);
}

function sortHeaders(header, columns, onSort) {
  header.replaceChildren();
  for (const [key, label] of columns) {
    const th = el('th'), button = el('button', label);
    button.type = 'button';
    const arrow = el('span');
    arrow.setAttribute('aria-hidden', 'true');
    button.append(arrow);
    button.onclick = () => onSort(key);
    th.append(button);
    header.append(th);
  }
}

function chart(label) {
  return svg('svg', {class: 'chart', viewBox: '0 0 540 156', role: 'img', 'aria-label': label});
}

function grid(plot, max) {
  for (const [y, value] of [[22, max], [118, 0]]) {
    plot.append(svg('line', {x1: 30, x2: 524, y1: y, y2: y, stroke: COLORS.grid}),
      svg('text', {x: 24, y: y + 4, 'text-anchor': 'end'}, num(value)));
  }
}

function chartArea(label, width, height) {
  const scroll = el('div', undefined, 'scroll');
  const plot = svg('svg', {class: 'report-chart', viewBox: '0 0 ' + width + ' ' + height,
    role: 'img', 'aria-label': label});
  plot.style.minWidth = width + 'px';
  plot.style.maxWidth = width + 'px';
  scroll.append(plot);
  return {scroll, plot};
}

function valueTable(caption, headers, rows) {
  const details = el('details'), scroll = el('div', undefined, 'scroll');
  const table = el('table'), head = el('thead'), header = el('tr'), body = el('tbody');
  for (const label of headers) {
    const th = el('th', label);
    th.scope = 'col';
    header.append(th);
  }
  for (const values of rows) {
    const row = el('tr');
    for (const value of values) row.append(el('td', value));
    body.append(row);
  }
  head.append(header);
  table.append(el('caption', caption), head, body);
  scroll.append(table);
  details.append(el('summary', 'Wertetabelle anzeigen'), scroll);
  return details;
}

function seriesLegend(series) {
  const legend = el('p', undefined, 'legend');
  for (const [, label, color, dashed] of series) {
    const item = el('span'), swatch = el('i', undefined, dashed ? 'dashed' : undefined);
    swatch.style.color = color;
    item.append(swatch, label);
    legend.append(item);
  }
  return legend;
}

function median(values) {
  if (!values.length) return null;
  values.sort((a, b) => a - b);
  const mid = Math.floor(values.length / 2);
  return values.length % 2 ? values[mid] : (values[mid - 1] + values[mid]) / 2;
}

/* ==================== EBENE 1: EXECUTIVE OVERVIEW & SYNTHESIS ==================== */
function makeExecCard(cfg) {
  const card = el('article', undefined, 'exec-card state-' + (cfg.state || 'neutral'));
  const top = el('div', undefined, 'exec-top');
  top.append(el('h3', cfg.topic, 'exec-label'), el('span', cfg.badge, 'badge ' + (cfg.state || 'neutral')));
  const flags = [];
  if (cfg.limited) flags.push(el('span', 'Basis begrenzt: ' + cfg.limited, 'badge limited'));
  const btn = el('button', 'Details & Verlauf', 'exec-cta');
  btn.type = 'button';
  btn.setAttribute('aria-label', 'Details & Verlauf: ' + cfg.topic);
  btn.onclick = () => navigateTo(cfg.target, true);
  const footer = el('div', undefined, 'exec-footer');
  footer.append(el('span', cfg.meta + (cfg.asOf ? ' · Stand ' + cfg.asOf : ''), 'exec-meta'), btn);
  // Zahl mit Einheit groß, beschreibender Zusatz („offene Vorlagen“) klein darunter.
  const [, figure, unit] = cfg.value.match(/^([^a-zäöü°]*(?:Mio\. €|Tage|°C)?)\s*(.*)$/i) ?? [null, cfg.value, ''];
  const value = el('div', unit && !figure ? unit : figure.trim(), 'exec-value');
  if (unit && figure) value.append(' ', el('span', unit, 'exec-unit'));
  const story = el('div', undefined, 'exec-story'), notes = el('div', undefined, 'exec-notes');
  story.append(el('p', cfg.context, 'exec-context'));
  if (cfg.trend) story.append(makeTrend(cfg.trend));
  for (const b of [].concat(cfg.basis ?? [])) {
    const basis = el('p', undefined, 'exec-basis');
    basis.append(el('span', BASIS_KINDS[b.kind] ?? BASIS_KINDS.none, 'basis-kind basis-' + b.kind), ' ' + b.text);
    notes.append(basis);
  }
  notes.append(...flags, footer);
  card.append(top, value, story, notes);
  return card;
}

/* Herkunft des Maßstabs je Kennzahl: nur belegte Normen als „Gesetz/Frist“ ausweisen (vgl. docs/dashboard-audit.md). */
const BASIS_KINDS = {
  legal: 'Rechtliche Frist / Grenzwert',
  science: 'Wissenschaftliche Empfehlung',
  own: 'Eigene Setzung',
  none: 'Kein Richtwert'
};

/* Kompakter Verlauf (Sparkline) mit ausgewiesenem Zeitraum und Einheit; bewusst ohne Farbwertung. */
function makeTrend({points, label, unit, digits = 1, note, delta: showDelta = true, summary}) {
  const valid = points.filter(p => Number.isFinite(p.value));
  const wrap = el('div', undefined, 'exec-trend');
  if (valid.length < 3) return wrap;
  const first = valid[0], last = valid[valid.length - 1];
  const min = Math.min(...valid.map(p => p.value)), max = Math.max(...valid.map(p => p.value));
  const w = 120, h = 28, pad = 3, span = max - min || 1;
  const x = i => pad + i * (w - 2 * pad) / (valid.length - 1);
  const y = v => h - pad - (v - min) * (h - 2 * pad) / span;
  const chart = svg('svg', {viewBox: '0 0 ' + w + ' ' + h, width: w, height: h, class: 'sparkline', role: 'img',
    'aria-label': label + ': ' + valid.map(p => p.label + ' ' + fmtVal(p.value, digits)).join(', ') + ' ' + unit});
  chart.append(svg('polyline', {points: valid.map((p, i) => x(i).toFixed(1) + ',' + y(p.value).toFixed(1)).join(' '), fill: 'none', stroke: 'currentColor', 'stroke-width': 1.6, 'stroke-linejoin': 'round'}));
  chart.append(svg('circle', {cx: x(valid.length - 1).toFixed(1), cy: y(last.value).toFixed(1), r: 2.6, fill: 'currentColor'}));
  const delta = last.value - first.value;
  const arrow = Math.abs(delta) < Math.pow(10, -digits) / 2 ? '→' : delta > 0 ? '↗' : '↘';
  const text = el('span', undefined, 'trend-text');
  if (showDelta) {
    text.append(el('strong', arrow + ' ' + (delta > 0 ? '+' : '') + fmtVal(delta, digits) + ' ' + unit), ' ' + first.label + ' → ' + last.label + ' · ' + label + (note ? ' · ' + note : ''));
  } else {
    // Ohne Differenz Anfang/Ende (saisonal bzw. Einzeljahr-Rauschen): nur Zeitraum und Einheit; optional Kennzahl im Klartext.
    if (summary) text.append(el('strong', summary), ' · ');
    text.append(label + ' (' + unit + ') ' + first.label + '–' + last.label + (note ? ' · ' + note : ''));
  }
  wrap.append(chart, text);
  return wrap;
}

function makeSynthesisCard(title, body, links) {
  const card = el('article', undefined, 'synthesis-card');
  card.append(el('h3', title), el('p', body));
  const row = el('div', undefined, 'synthesis-links');
  for (const [label, target] of links) {
    const btn = el('button', label);
    btn.type = 'button';
    btn.onclick = () => navigateTo(target, true);
    row.append(btn);
  }
  card.append(row);
  return card;
}

// Dezernatsverteilungsplan vom 08.07.2026
const leadership = {
  'Dezernat I': 'OB Hanno Benz (SPD)',
  'Dezernat II': 'BM Barbara Akdeniz (Bündnis 90/Die Grünen)',
  'Dezernat III': 'StR Michael Kolmer (Bündnis 90/Die Grünen)',
  'Dezernat IV': 'StK André Schellenberg (CDU)',
  'Dezernat V': 'StR Holger Klötzner (Volt)',
  'Dezernat VI': 'StR Paul Georg Wandrey (CDU)',
  Querschnitt: 'mehrere Dezernate'
};

const PRODUCT_AREA_DEZERNAT = {
  '01': 'Querschnitt', '02': 'Dezernat VI', '03': 'Dezernat V', '04': 'Querschnitt',
  '05': 'Dezernat II', '06': 'Dezernat II', '07': 'Dezernat IV', '08': 'Dezernat I',
  '09': 'Dezernat VI', '10': 'Querschnitt', '11': 'Dezernat IV', '12': 'Querschnitt',
  '13': 'Dezernat III', '14': 'Dezernat III', '15': 'Dezernat I', '16': 'Dezernat IV'
};
const sharedAreas = {
  '01': 'Dez. I / V (Personal, Recht, IT)',
  '04': 'Dez. I / V (Kultur, Mathildenhöhe, VHS, Bibliothek)',
  '10': 'Dez. II / IV / VI (Wohnen, IDA, Bauaufsicht)',
  '12': 'Dez. VI / IV (Mobilitätsamt 66, Straßenunterhaltung EAD 70)'
};

function assignmentBadge(status) {
  return el('span', status ?? dash, 'badge ' + (status === 'eindeutig' ? 'ok' : status ?? ''));
}

function responsibilityTable(label, headers, rows) {
  const scroll = el('div', undefined, 'scroll responsibilities');
  scroll.tabIndex = 0;
  scroll.setAttribute('role', 'region');
  scroll.setAttribute('aria-label', label);
  const table = el('table'), head = table.createTHead().insertRow(), body = table.createTBody();
  for (const title of headers) {
    const th = el('th', title);
    th.scope = 'col';
    head.append(th);
  }
  for (const {shared, cells} of rows) {
    const tr = body.insertRow();
    if (shared) tr.className = 'shared';
    cells.forEach((value, i) => {
      const cell = el(i ? 'td' : 'th');
      if (!i) cell.scope = 'row';
      cell.append(value ?? dash);
      tr.append(cell);
    });
  }
  scroll.append(table);
  return scroll;
}

function renderDepartments() {
  const o = state.termine?.overview;
  const offices = Object.entries(state.termine?.by_office ?? {});
  const areas = state.haushalt?.produktbereiche ?? [];
  const rows = Object.entries(leadership).map(([name, lead]) => {
    const shared = name === 'Querschnitt';
    const title = el('div', name);
    title.append(el('small', lead));
    const waits = el('div');
    for (const [office, info] of offices) {
      if (info.dezernat !== name || !info.measurable_service_count) continue;
      const median = o?.latest_run_has_valid_data ? info.latest_median_days_until_next : info.last_valid_median_days_until_next;
      if (Number.isFinite(median)) waits.append(el('div', office + ' · ' + num(median) + ' T.'));
    }
    const report = state.maengelmelder?.by_dezernat?.[name];
    const metrics = report ? [num(report.report_count), percent(report.resolution_rate),
      num(report.open_gt_90d), decimal(report.median_resolution_days)].join(' / ') : dash;
    const items = areas.filter(a => PRODUCT_AREA_DEZERNAT[a.code] === name);
    const budget = el('div', dash);
    if (items.length) {
      if (items.every(a => Number.isFinite(a.ergebnis_2026_ansatz))) {
        budget.textContent = mio(items.reduce((sum, a) => sum + a.ergebnis_2026_ansatz, 0));
      }
      budget.append(el('small', 'PB ' + items.map(a => a.code).join(', ')));
    }
    const warming = state.klima?.temperature_kpis?.warming_delta_c;
    let note = dash;
    if (name === 'Dezernat III' && Number.isFinite(warming)) {
      note = 'Erwärmung gegenüber 1961–1990 · ' + decimal(warming) + ' °C';
    } else if (!report && !waits.childElementCount) note = '– (keine direkte Live-KPI)';
    return {shared, cells: [title, waits.childElementCount ? waits : dash, metrics, budget, note]};
  });
  const stand = o?.latest_run_has_valid_data ? state.termine.date_range?.max_timestamp_local : o?.last_valid_run_local;
  $('exec-dezernate').replaceChildren(responsibilityTable('Kennzahlen nach Dezernat', [
    'Dezernat / Leitung', 'Termine (Median je Amt)', 'Mängelmelder (Meldungen / Lösungsquote / >90 T. offen / Median in Tagen)',
    'Haushalt 2026 Ansatz (Ergebnis)', 'Weitere Kennzahlen / Hinweis'
  ], rows), el('p', (stand ? 'Termine vom ' + date(stand) + '. ' : '') +
    'Pro Dezernat sind nur eindeutige Produktbereiche (PB) summiert. Gemeinsame PB stehen unter Querschnitt.', 'caption'));
}

function renderReportDepartments(data) {
  const entries = Object.entries(data.by_dezernat ?? {});
  const shared = r => r.zuordnung_status === 'querschnitt';
  function table(groups, byOffice) {
    const headers = byOffice ? ['Amt', 'Dezernat'] : ['Dezernat'];
    const rows = groups.sort(([a, x], [b, y]) => shared(x) - shared(y) || collator.compare(a, b))
      .map(([name, r]) => ({
        shared: shared(r),
        cells: [name, ...(byOffice ? [r.dezernat] : []), num(r.report_count), percent(r.resolution_rate),
          num(r.open_gt_90d), decimal(r.median_resolution_days), num(r.resolution_sample_count),
          assignmentBadge(r.zuordnung_status)]
      }));
    return responsibilityTable('Mängel nach ' + headers[0], [...headers, 'Meldungen', 'Lösungsquote',
      '>90 Tage offen', 'Median (Tage)', 'Stichprobe', 'Status'], rows);
  }
  const details = el('details');
  details.append(el('summary', 'Nach Amt aufschlüsseln'), table(Object.entries(data.by_amt ?? {}), true));
  const box = $('maengel-dezernate');
  box.replaceChildren(table(entries, false));
  const medians = entries.filter(([, r]) => r.zuordnung_status === 'eindeutig')
    .map(([, r]) => r.median_resolution_days).filter(Number.isFinite);
  const cross = data.by_dezernat?.Querschnitt?.median_resolution_days;
  if (medians.length && Number.isFinite(cross)) {
    const low = Math.min(...medians), high = Math.max(...medians);
    box.append(el('p', 'Bei datierten Erledigungen liegt der Median je eindeutig zugeordnetem Dezernat bei ' +
      decimal(low) + (low === high ? '' : ' bis ' + decimal(high)) + ' Tagen, bei Querschnittsaufgaben bei ' +
      decimal(cross) + ' Tagen.', 'caption'));
  }
  box.append(details);
}

function renderExecutiveOverview() {
  renderDepartments();
  $('print-meta').textContent = 'Kommunaldaten Darmstadt – Lagebild · Ausdruck vom ' + date(new Date().toISOString(), fmtDate) +
    ' · Stand der Daten je Zeile angegeben · Unabhängiges Projekt, kein Angebot der Stadt Darmstadt · ' + window.location.origin + window.location.pathname;
  $('print-brief').onclick = () => window.print();
  const cards = [];

  if (state.termine) {
    const t = state.termine, o = t.overview ?? {};
    const valid = o.latest_run_has_valid_data === true;
    const med = valid ? o.latest_median_days_until_next : (o.last_valid_median_days_until_next ?? o.all_ok_median_days_until_next);
    const p90 = valid ? o.latest_p90_days_until_next : (o.last_valid_p90_days_until_next ?? o.all_ok_p90_days_until_next);
    const totalServices = Object.keys(t.by_service ?? {}).length;
    const measurable = o.measurable_service_count ?? Object.values(t.by_service ?? {}).filter(s => (s.ok_count + s.no_slots_count) > 0).length;
    const measurableOffices = Object.values(t.by_office ?? {}).filter(x => (x.measurable_service_count ?? 0) > 0).length;
    cards.push(makeExecCard({
      topic: 'Bürgertermine (TEVIS)',
      value: num(med) + ' Tage',
      badge: 'Median bis frühester Termin',
      state: 'neutral',
      context: 'Median über ' + num(measurable) + ' messbare Dienste (P90: ' + num(p90) + ' Tage), gemessen als Tage bis zum frühesten freien Termin. ' +
        (valid ? 'Aktueller Lauf.' : 'Letzter gültiger Lauf (der jüngste Abruf lieferte keine Terminvorschau).'),
      basis: {kind: 'own', text: 'Orientierung ≤ 14 Tage ist keine amtliche Frist – daher keine Ampel. Kein Verlauf: erst ' + num(t.run_count) + ' Messläufe.'},
      limited: num(t.run_count) + ' Läufe seit ' + date(t.date_range?.min_timestamp_local, fmtDate) + (valid ? '' : ', die jüngsten ohne Terminvorschau'),
      meta: num(measurableOffices) + ' Ämter · ' + num(measurable) + '/' + num(totalServices) + ' Dienste messbar',
      asOf: date(valid ? t.date_range?.max_timestamp_local : o.last_valid_run_local, fmtDate),
      target: 'termine'
    }));
  }

  if (state.maengelmelder) {
    const m = state.maengelmelder, o = m.overview ?? {};
    // Nur vollständige Kalendermonate (laufender Monat ausgeschlossen), letzte 12.
    const nowMonth = String(m.generated_at_local ?? '').slice(0, 7);
    const months = Object.entries(m.by_month ?? {}).filter(([k]) => k < nowMonth).sort(([a], [b]) => collator.compare(a, b)).slice(-12);
    cards.push(makeExecCard({
      trend: {points: months.map(([k, v]) => ({label: k, value: v.created_count})), label: 'neue Meldungen pro Monat', unit: 'Meldungen', digits: 0, delta: false,
        summary: months.length ? months[months.length - 1][0] + ': ' + num(months[months.length - 1][1].created_count) + ' · Ø 12 Monate: ' +
          num(Math.round(months.reduce((a, [, v]) => a + v.created_count, 0) / months.length)) : undefined, note: 'ohne laufenden Monat'},
      basis: {kind: 'own', text: 'Richtwerte von 3–5 Tagen sind keine amtlichen Fristen – daher keine Ampel.'},
      topic: 'Mängelmelder („DA ist was!“)',
      value: num(o.open_count + o.in_progress_count) + ' offen / in Arbeit',
      badge: 'Lösungsquote ' + percent(o.resolution_rate),
      state: 'neutral',
      context: num(o.open_gt_90d) + ' davon seit mehr als 90 Tagen im Portal. Median-Bearbeitungsdauer ' +
        decimal(o.median_resolution_days) + ' Tage – nur für die datierten Erledigungen.',
      limited: 'Bearbeitungsdauer nur für ' + num(o.resolution_sample_count) + ' von ' + num(o.resolved_count) + ' Erledigungen (' +
        percent(o.resolved_count ? o.resolution_sample_count / o.resolved_count : null) + ')',
      meta: num(m.report_count) + ' Meldungen seit ' + date(m.date_range?.min_created_date, fmtDate),
      asOf: date(m.date_range?.last_run_local, fmtDate),
      target: 'maengelmelder'
    }));
  }

  if (state.haushalt) {
    const h = state.haushalt, o = h.overview ?? {};
    const defizit = (o.latest_ist_ordentliches_ergebnis ?? 0) < 0;
    // Je Jahr endgültiges Ist, nur ohne Ist das vorläufige Ist; nur gleichartige Größe.
    const istByYear = new Map();
    const istRows = h.series?.ordentliches_ergebnis_ist ?? [];
    for (const r of istRows) if (r.stage !== 'Ist') istByYear.set(r.year, r.value);   // vorläufiges Ist nur als Rückfall
    for (const r of istRows) if (r.stage === 'Ist') istByYear.set(r.year, r.value);   // endgültiges Ist hat Vorrang
    cards.push(makeExecCard({
      trend: {points: [...istByYear].sort(([a], [b]) => a - b).map(([y, v]) => ({label: String(y), value: v / 1e6})), label: 'ordentliches Ergebnis (Ist)', unit: 'Mio. €', digits: 1},
      basis: {kind: 'none', text: 'Defizit/Überschuss ist beschreibend; es gibt keine belegte Zielvorgabe.'},
      topic: 'Kernhaushalt',
      value: mio(o.latest_ist_ordentliches_ergebnis),
      badge: (defizit ? 'Defizit' : 'Überschuss') + ' · IST ' + o.latest_ist_year,
      state: 'neutral',
      context: 'Ordentliches Ergebnis im Jahresabschluss ' + o.latest_ist_year + '. Ansatz ' +
        o.latest_ansatz_year + ': ' + mio(o.ansatz_ordentliches_ergebnis) + ' · Investitionen ' +
        mio(o.investitionsauszahlungen_2026_ansatz) + '.',
      meta: 'IST ' + o.latest_ist_year + ' vs. ANSATZ ' + o.latest_ansatz_year + ' (jüngster verfügbarer Abschluss)',
      asOf: date(h.generated_at_local, fmtDate),
      target: 'haushalt'
    }));
  }

  if (state.stadtwirtschaft) {
    const sw = state.stadtwirtschaft, h = stadtwirtschaftHeadline(sw);
    cards.push(makeExecCard({
      topic: 'Stadtwirtschaft & Beteiligungen',
      value: teurMioRound(h.bank?.value) + ' Mio. € Bankverbindlichkeiten',
      badge: 'Geschäftsjahr ' + h.year,
      state: 'neutral',
      context: 'Ausgewählte Beteiligungen und Eigenbetriebe (überschneidungsfrei summiert); Investitionen dort ' + teurMioRound(h.inv?.value) +
        ' Mio. €. Zusätzlich Stadtbürgschaften von ' + teurMioRound(h.bondsTeur) + ' Mio. €. Der Kernhaushalt (Investitionen 2023: ' +
        mio(sw.comparison_kernhaushalt?.investitionen?.kernhaushalt_2023?.value_eur) + ') bildet nur einen Teil der städtischen Wirtschaft ab.',
      basis: {kind: 'none', text: 'Beschreibend; weder Gesamtbilanz noch Schuldenstand der Stadt, kein Verhältnis zum Kernhaushalt.'},
      limited: 'Auswahl von ' + num(h.n) + ' Einheiten laut Beteiligungsbericht, ohne Kernhaushalt-Schuldenstand',
      meta: '27. Beteiligungsbericht 2024 · Seitenbelege in der JSON',
      asOf: date(sw.generated_at_utc, fmtDate),
      target: 'stadtwirtschaft'
    }));
  }

  if (state.sdg) {
    const s = state.sdg, o = s.overview ?? {};
    const totalTrend = (o.improved_5y_count ?? 0) + (o.worsened_5y_count ?? 0) + (o.stable_5y_count ?? 0);
    cards.push(makeExecCard({
      basis: {kind: 'none', text: 'Rang unter 5 Großstädten und 5-Jahres-Trend (1-%-Schwelle) sind Vergleiche, keine Ziele.'},
      topic: 'Nachhaltigkeit (SDG)',
      value: num(o.improved_5y_count) + ' / ' + num(totalTrend) + ' verbessert',
      badge: 'Platz 1–2 von 5 Großstädten bei ' + num(o.hessian_cities_top2_count) + ' / ' + num(o.hessian_cities_ranked_count),
      state: 'neutral',
      context: '5-Jahres-Trend der bewertbaren Typ-I-Indikatoren (' + num(o.worsened_5y_count) + ' verschlechtert, ' +
        num(o.stable_5y_count) + ' stabil; alle Indikatoren zählen gleich). ' + num(o.better_than_hessen_count) + ' besser, ' +
        num(o.worse_than_hessen_count) + ' schlechter als Hessen-Schnitt.',
      limited: 'Stichjahre 2021–' + (o.darmstadt_latest_year ?? '') + ' gemischt',
      meta: num(o.catalog_type_i_live) + '/' + num(o.catalog_type_i_total) + ' Typ-I-Indikatoren live',
      asOf: date(s.generated_at_local, fmtDate),
      target: 'sdg'
    }));
  }

  if (state.klima) {
    const k = state.klima, t = k.temperature_kpis, a = k.air_latest;
    const roadNo2 = a.NO2.stations['668']?.value;
    const o3Mean = a.O3.stations['629']?.days_over_120_3y;
    const anyWhoFail = Object.entries(a).some(([name, comp]) => name !== 'O3' &&
      Object.values(comp.stations).some(st => st.who_ok === false));
    const anyEuFail = Object.values(a).some(comp => Object.values(comp.stations).some(st => st.eu_ok === false));
    const recentTemps = (k.temperature_series ?? []).filter(r => Number.isFinite(r.tmean_c)).slice(-20);
    cards.push(makeExecCard({
      trend: {points: recentTemps.map(r => ({label: String(r.year), value: r.tmean_c})), label: 'Jahresmitteltemperatur', unit: '°C', delta: false},
      basis: [
        {kind: 'legal', text: 'EU-Grenzwerte bestimmen die Farbe der Zeile.'},
        {kind: 'science', text: 'WHO-Richtwerte 2021 (strenger) nur zur Einordnung, ohne Farbwertung.'}
      ],
      topic: 'Klima & Luftqualität',
      value: '+' + fmtVal(t.warming_delta_c, 1) + ' °C',
      badge: (anyEuFail ? 'EU-Grenzwert überschritten' : 'EU-Grenzwerte eingehalten') +
        (anyWhoFail ? ' · WHO-Richtwerte teils überschritten' : ''),
      state: anyEuFail ? 'bad' : 'ok',
      context: 'Erwärmung 2016–2025 gegenüber 1961–1990. NO₂ Hügelstraße: ' + num(roadNo2) +
        ' µg/m³ (EU ≤ 40, WHO ≤ 10) · O₃ 3J-Mittel: ' + fmtVal(o3Mean, 1) + ' Tage.',
      meta: 'Luft-Bilanzjahr ' + a.NO2.latest_year + ' · Open Data + UBA',
      asOf: date(k.timestamp_utc, fmtDate),
      target: 'klima'
    }));
  }

  if (state.ris) {
    const r = state.ris, m = r.motions_overview, inq = r.inquiries_overview;
    const nInq = (inq.kleine_anfragen?.total ?? 0) + (inq.grosse_anfragen?.total ?? 0);
    const unknown = m.by_motion_status?.unknown ?? 0;
    cards.push(makeExecCard({
      basis: {kind: 'legal', text: 'Antwortfristen für Anfragen nach GO Stavo (§§ 21, 23); wegen Proxy-Antwortdatum nicht farbig gewertet. Anträge ohne Frist.'},
      topic: 'Rathaus & Stavo',
      value: num(m.open_motions_total) + ' offene Vorlagen',
      badge: num(m.open_or_referred_gt_365d) + ' älter als 1 Jahr',
      state: 'neutral',
      context: 'Offene bzw. verwiesene Anträge sowie angenommene Prüfaufträge ohne Folgebericht (' + num(m.open_or_referred_gt_90d) +
        ' > 90 Tage). Bei ' + num(unknown) + ' von ' + num(m.total) + ' Anträgen (' + percent(m.total ? unknown / m.total : null) +
        ') ist der Status in der OParl-Schnittstelle unklar.',
      limited: 'Anfragen nur n = ' + num(nInq) + ' seit 2021 (nur über RIS/OParl auffindbare Fälle, nicht alle gestellten Anfragen); Status unklar bei ' + percent(m.total ? unknown / m.total : null),
      meta: num(r.paper_count) + ' OParl-Vorlagen',
      asOf: date(r.generated_at_local, fmtDate),
      target: 'ris'
    }));
  }

  if (cards.length) $('exec-cards').replaceChildren(...cards);

  const synth = [];
  if (state.termine && state.maengelmelder) {
    const to = state.termine.overview ?? {};
    const mo = state.maengelmelder.overview ?? {};
    const medT = to.latest_run_has_valid_data ? to.latest_median_days_until_next : (to.last_valid_median_days_until_next ?? to.all_ok_median_days_until_next);
    const meldeOffen = (mo.open_count ?? 0) + (mo.in_progress_count ?? 0);
    synth.push(makeSynthesisCard(
      'Bürgerservice: Terminlage und Mängelmelder im Überblick',
      'Im Melde-, Zulassungs- und Sicherheitswesen liegt der Median bis zum frühesten freien Termin bei ' + num(medT) +
      ' Tagen (kurze Messreihe, siehe Basis). Im Mängelmelder sind ' + num(meldeOffen) + ' Meldungen offen oder in Arbeit, ' +
      num(mo.open_gt_90d) + ' davon seit mehr als 90 Tagen im Portal. Die Bearbeitungsdauer (Median ' +
      decimal(mo.median_resolution_days) + ' Tage) gilt nur für datierte Erledigungen (' +
      percent(mo.resolution_sample_count / mo.resolved_count) + ' der erledigten Meldungen).',
      [['Terminlage prüfen', 'termine'], ['Mängelmelder öffnen', 'maengelmelder']]
    ));
  }

  if (state.haushalt && state.sdg) {
    const ho = state.haushalt.overview ?? {};
    synth.push(makeSynthesisCard(
      'Finanzen: Ergebnis, Zinsaufwand und Investitionen',
      'Das ordentliche Ergebnis lag im Ist ' + ho.latest_ist_year + ' bei ' + mio(ho.latest_ist_ordentliches_ergebnis) +
      ' (Vorjahr ' + mio(ho.prev_ist_ordentliches_ergebnis) + '); der Ansatz ' + ho.latest_ansatz_year + ' sieht ' +
      mio(ho.ansatz_ordentliches_ergebnis) + ' vor. Die Zinsaufwendungen werden von ' + mio(ho.zinsen_2023_vorl) +
      ' (vorl. Ist 2023) auf ' + mio(ho.zinsen_2026_ansatz) + ' (Ansatz 2026) veranschlagt, die Investitionsauszahlungen auf ' +
      mio(ho.investitionsauszahlungen_2026_ansatz) + '. Die abgeleitete Zins-Steuer-Quote (SDG 16 Nr. 94) wird nicht verglichen, weil sich ihre Datenbasis zwischen 2023 und 2026 unterscheidet.',
      [['Kernhaushalt & Investitionen', 'haushalt'], ['SDG-Vergleich', 'sdg']]
    ));
  }

  if (state.klima) {
    const k = state.klima, t = k.temperature_kpis, a = k.air_latest;
    const stations = Object.entries(a).flatMap(([name, comp]) => Object.values(comp.stations).map(st => ({name, st})));
    const euFail = stations.filter(x => x.st.eu_ok === false), euOk = stations.every(x => x.st.eu_ok !== false);
    const whoFail = [...new Set(stations.filter(x => x.name !== 'O3' && x.st.who_ok === false).map(x => x.name))];
    const peak = name => Math.max(...Object.values(a[name].stations).map(st => st.value));
    synth.push(makeSynthesisCard(
      'Klima & Luft: Temperaturentwicklung und Schadstoffwerte',
      'Das Jahrzehnt ' + t.recent_10y_years[0] + '–' + t.recent_10y_years.at(-1) + ' ist im Mittel ' + fmtVal(t.warming_delta_c, 2) +
      ' °C wärmer als 1961–1990 (wärmstes Jahr ' + t.warmest_year.year + ' mit ' + fmtVal(t.warmest_year.tmean_c, 1) + ' °C). ' +
      (euOk ? 'Alle geprüften EU-Grenz- bzw. -Zielwerte werden eingehalten.'
        : 'EU-Grenz- bzw. -Zielwert überschritten bei: ' + [...new Set(euFail.map(x => x.name))].join(', ') + '.') +
      (whoFail.length ? ' Die WHO-2021-Richtwerte liegen unter den gemessenen Höchstwerten bei ' +
        whoFail.map(n => n + ' (' + num(peak(n)) + ' vs. ' + num(a[n].who_threshold) + ' µg/m³)').join(', ') + '.' : ' Die WHO-2021-Richtwerte werden eingehalten.') +
      ' Für Ozon erfolgt keine WHO-Bewertung.',
      [['Klima & Messstellen ansehen', 'klima']]
    ));
  }

  if (state.termine || state.sdg || state.ris) {
    const parts = [];
    if (state.termine) {
      const total = Object.keys(state.termine.by_service ?? {}).length, measurable = state.termine.overview?.measurable_service_count ?? 0;
      parts.push(num(measurable) + ' von ' + num(total) + ' Termin-Diensten sind automatisiert auswertbar (' +
        num(total - measurable) + ' nicht: Fahrerlaubnisbehörde ohne Terminvorschau, Standesamt verlangt Personendaten)');
    }
    if (state.sdg) {
      const o = state.sdg.overview ?? {};
      parts.push(num(o.catalog_type_i_live) + ' von ' + num(o.catalog_type_i_total) + ' Typ-I-SDG-Indikatoren liegen vor');
    }
    if (state.ris) {
      const inq = state.ris.inquiries_overview;
      parts.push('im OParl-Bestand sind nur ' + num((inq.kleine_anfragen?.total ?? 0) + (inq.grosse_anfragen?.total ?? 0)) + ' Anfragen seit 2021 erfasst');
    }
    if (state.maengelmelder) {
      const m = state.maengelmelder;
      const unk = m.by_district?.Unbekannt?.report_count ?? 0;
      parts.push('bei ' + percent(m.report_count ? unk / m.report_count : null) + ' der Mängelmeldungen fehlt der Stadtteil');
    }
    synth.push(makeSynthesisCard(
      'Datenabdeckung: Was heute messbar ist – und was nicht',
      parts.join('; ').replace(/^./, c => c.toUpperCase()) + '. Weitere Lücken (fehlende APIs auf datenplattform.darmstadt.de) sind unter Datenqualität & Roadmap dokumentiert.',
      [['Alle Datenlücken & Roadmap', 'datenqualitaet']]
    ));
  }

  if (synth.length) $('exec-synthesis').replaceChildren(...synth);
  renderDataQualitySummary();
  renderBindings();
}

/* Zahlen in Legenden/Hinweisen werden aus den Daten berechnet statt fest im HTML zu stehen. */
function bindText(id, text) {
  const node = $(id);
  if (node && text != null) node.textContent = text;
}

function renderBindings() {
  if (state.termine) {
    const names = Object.entries(state.termine.by_office ?? {})
      .filter(([, x]) => (x.measurable_service_count ?? 0) > 0).map(([name]) => name);
    bindText('bind-termine-offices', names.join(', '));
  }
  if (state.maengelmelder) {
    const m = state.maengelmelder, unk = m.by_district?.Unbekannt?.report_count ?? 0;
    if (m.report_count) bindText('bind-unk-pct', percent(unk / m.report_count));
  }
  if (state.ris) {
    const inq = state.ris.inquiries_overview;
    bindText('bind-ris-k', num(inq.kleine_anfragen?.total));
    bindText('bind-ris-g', num(inq.grosse_anfragen?.total));
  }
  if (state.sdg) {
    const o = state.sdg.overview ?? {};
    bindText('bind-sdg-live', num(o.catalog_type_i_live));
    bindText('bind-sdg-ii', num(o.catalog_type_ii_total));
    bindText('bind-sdg-ii2', num(o.catalog_type_ii_total));
    bindText('bind-sdg-ii-filled', num(o.type_ii_local_filled_count));
    bindText('bind-sdg-missing', num(o.catalog_type_i_missing));
    bindText('bind-sdg-missing2', num(o.catalog_type_i_missing));
    bindText('bind-bnk', num(o.bnk_core_live_count) + ' Kern- und ' + num(o.bnk_recommended_live_count) + ' empfohlene Indikatoren mit Daten');
    const bnk = $('sdg-filter-bnk');
    if (bnk) {
      const labels = {kern: 'BNK-Kern (' + num(o.bnk_core_live_count) + ' mit Daten)',
        empfohlen: 'BNK-Empfohlen (' + num(o.bnk_recommended_live_count) + ' mit Daten)',
        any: 'Alle BNK (' + num((o.bnk_core_live_count ?? 0) + (o.bnk_recommended_live_count ?? 0)) + ' mit Daten)'};
      for (const opt of bnk.options) if (labels[opt.value]) opt.textContent = labels[opt.value];
    }
  }
}

function renderDataQualitySummary() {
  const dqCards = [];
  if (state.termine) {
    const total = Object.keys(state.termine.by_service ?? {}).length;
    const measurable = state.termine.overview?.measurable_service_count ?? 0;
    dqCards.push([
      'Termin-Dienste messbar',
      num(measurable) + ' / ' + num(total),
      num(total - measurable) + ' Dienste (Fahrerlaubnis & Standesamt) technisch nicht messbar',
      {text: percent(total ? measurable / total : null) + ' abgedeckt', cls: 'limited'}
    ]);
    const unmRows = [];
    for (const [office, info] of Object.entries(state.termine.by_office ?? {})) {
      const mCount = info.measurable_service_count ?? 0;
      const officeServices = services.filter(s => s.office === office);
      const svcCount = officeServices.length || (state.termine.run_count ? Math.round((info.measurements ?? 0) / state.termine.run_count) : 0);
      if (mCount === 0 && svcCount > 0) {
        const reason = info.blocked_count > 0
          ? 'Traukalender verlangt Personendaten vor Terminauswahl (blocked)'
          : 'TEVIS liefert keine öffentliche Datumsvorschau (error)';
        unmRows.push([office, num(svcCount), info.blocked_count > 0 ? 'Gesperrt (blocked)' : 'Ohne Vorschau (error)', reason]);
      }
    }
    const tbody = $('dq-termine-unmeasurable');
    tbody.replaceChildren(...unmRows.map(cells => {
      const tr = el('tr');
      cells.forEach((c, idx) => {
        const td = el('td');
        if (idx === 2) td.append(el('span', c, 'badge ' + (c.includes('blocked') ? 'blocked' : 'error')));
        else td.textContent = c;
        tr.append(td);
      });
      return tr;
    }));
  }
  if (state.maengelmelder) {
    const m = state.maengelmelder, o = m.overview ?? {};
    const unk = m.by_district?.Unbekannt?.report_count ?? 0;
    dqCards.push([
      'Mängelmelder-Stichprobe',
      percent(o.resolved_count ? o.resolution_sample_count / o.resolved_count : null),
      num(o.resolution_sample_count) + ' datiert von ' + num(o.resolved_count) + ' gelösten · ' +
        percent(m.report_count ? unk / m.report_count : null) + ' ohne Stadtteil',
      {text: 'Teilweise datiert', cls: 'limited'}
    ]);
  }
  if (state.ris) {
    const inq = state.ris.inquiries_overview;
    const total = (inq.kleine_anfragen?.total ?? 0) + (inq.grosse_anfragen?.total ?? 0);
    dqCards.push([
      'OParl-Anfragen-Abdeckung',
      'n = ' + num(total),
      'Seit 2021 nur ' + num(inq.kleine_anfragen?.total) + ' Kleine und ' + num(inq.grosse_anfragen?.total) + ' Große Anfragen veröffentlicht',
      {text: 'OParl-Schnittstellenlücke', cls: 'limited'}
    ]);
  }
  if (state.sdg) {
    const o = state.sdg.overview ?? {};
    dqCards.push([
      'SDG-Katalogabdeckung',
      num(o.catalog_type_i_live) + ' / ' + num(o.catalog_type_i_total) + ' Typ I',
      num(o.catalog_type_i_missing) + ' Typ I statistisch offen · ' + num(o.catalog_type_ii_total) + ' Typ II nur lokal erhebbar',
      {text: num(o.type_ii_local_filled_count ?? 0) + ' Typ II aus Haushaltsdaten abgeleitet', cls: 'limited'}
    ]);
  }
  if (dqCards.length) renderCards($('dq-summary-cards'), dqCards);
}

/* ==================== TERMINE ==================== */
let services = [];
let sortKey = 'office';
let direction = 1;
const columns = [
  ['office', 'Amt'], ['service_name', 'Dienst'], ['status', 'Status'],
  ['next_available_date', 'Nächster Termin'], ['days_until_next', 'Wartezeit (Tage)'],
  ['median_days_until_next', 'Hist. Median'], ['p90_days_until_next', 'Hist. P90'], ['maintenance_count', 'Wartung'], ['location', 'Standort']
];

function isMeasurableService(s) {
  return ((s.ok_count ?? 0) + (s.no_slots_count ?? 0)) > 0;
}

function renderTable() {
  const query = $('search').value.trim().toLocaleLowerCase('de');
  const includeUnmeasurable = $('termine-show-unmeasurable').checked;
  const baseRows = includeUnmeasurable ? services : services.filter(isMeasurableService);
  const rows = baseRows.filter(s =>
    (!$('office').value || $('office').value === s.office) &&
    (!$('status').value || $('status').value === s.status) &&
    [s.service_name, s.office, s.location, s.service_slug].some(v => String(v ?? '').toLocaleLowerCase('de').includes(query))
  );
  const sortValue = s => sortKey === 'status' ? statusLabels.get(s.status) : s[sortKey];
  rows.sort((a, b) => compareValues(sortValue(a), sortValue(b), direction));
  const body = document.createDocumentFragment();
  for (const row of rows) {
    const tr = el('tr');
    for (const [key] of columns) {
      const td = el('td');
      if (key === 'status') td.append(el('span', statusLabels.get(row.status) ?? dash, 'badge ' + (statusLabels.has(row.status) ? row.status : '')));
      else if (key === 'next_available_date') td.textContent = date(row[key], fmtDate);
      else td.textContent = typeof row[key] === 'number' ? num(row[key]) : row[key] ?? dash;
      tr.append(td);
    }
    body.append(tr);
  }
  $('services').replaceChildren(body);
  $('count').textContent = rows.length + ' von ' + baseRows.length + ' angezeigten Diensten' +
    (includeUnmeasurable ? '' : ' (' + (services.length - baseRows.length) + ' nicht messbare ausgeblendet)');
  $('termine-drawer-count').textContent = baseRows.length + ' messbare Dienste';
  markSort($('columns'), columns, sortKey, direction);
}

function initControls() {
  for (const [key, label] of statusLabels) option($('status'), key, label);
  sortHeaders($('columns'), columns, key => {
    direction = key === sortKey ? -direction : 1;
    sortKey = key;
    renderTable();
  });
  $('filters').oninput = renderTable;
  $('filters').onchange = renderTable;
  $('filters').onreset = () => setTimeout(renderTable, 0);
  $('filters').onsubmit = event => event.preventDefault();
}

function counts(rows) {
  const result = Object.fromEntries([...statusLabels.keys()].map(k => [k, 0]));
  for (const row of rows) if (statusLabels.has(row.status)) result[row.status]++;
  return result;
}

function renderOverview(summary) {
  const o = summary.overview ?? {}, current = counts(services);
  const measurable = services.filter(isMeasurableService);
  const unmeasurableCount = services.length - measurable.length;
  const valid = o.latest_run_has_valid_data === true;
  const med = valid ? o.latest_median_days_until_next : (o.last_valid_median_days_until_next ?? o.all_ok_median_days_until_next);
  const p90 = valid ? o.latest_p90_days_until_next : (o.last_valid_p90_days_until_next ?? o.all_ok_p90_days_until_next);
  const standLabel = valid ? 'Letzter Lauf' : 'Letzter gültiger Lauf (' + date(o.last_valid_run_local, fmtDate) + ')';

  const notice = $('termine-notice');
  if (!valid || current.maintenance || current.error || o.maintenance_count) {
    notice.hidden = false;
    notice.replaceChildren(
      el('strong', current.maintenance ? 'Portal-Wartung' : 'Abrufstatus'),
      document.createTextNode(' · Letzter Lauf vom ' + date(summary.date_range?.max_timestamp_local) +
        ' · ' + num(current.maintenance) + ' Dienste in Wartung, ' + num(current.error) + ' Abruffehler, ' +
        num(current.blocked) + ' gesperrte Dienste. Insgesamt ' + num(o.maintenance_count) +
        ' Messungen in Wartung und ' + num(o.error_count) + ' Abruffehler.' +
        (!valid && o.last_valid_run_local ? ' Die Wartezeiten stammen aus dem letzten gültigen Lauf vom ' +
          date(o.last_valid_run_local) + '.' : ''))
    );
  } else {
    notice.hidden = true;
  }

  renderCards($('kpis'), [
    ['Median-Wartezeit', num(med) + ' Tage',
      standLabel + ' · Gesamthistorie: ' + num(o.all_ok_median_days_until_next) + ' Tage · Tage bis zum frühesten freien Termin, nicht Wartezeit realer Buchungen',
      targetBadge(med, 14, 'Tage')],
    ['P90-Wartezeit', num(p90) + ' Tage',
      '90 % aller messbaren Dienste liegen innerhalb dieser Frist · Historie: ' + num(o.all_ok_p90_days_until_next) + ' Tage'],
    ['Messbare Dienste', num(measurable.length) + ' / ' + num(services.length),
      num(unmeasurableCount) + ' nicht messbare Dienste (Fahrerlaubnisbehörde, Standesamt) ausgelagert'],
    ['0-Termine-Quote¹', (o.no_slots_count ?? 0) === 0 ? 'nicht beobachtet' : percent(o.zero_slots_rate),
      num(o.no_slots_count ?? 0) + ' ausdrückliche Ausbuchungsmeldungen in ' + num((o.ok_count ?? 0) + (o.no_slots_count ?? 0)) + ' auswertbaren Messungen (' + num(summary.run_count) + ' Läufe). Ausgebuchte Dienste ohne Meldung zählen als „ohne Vorschau“.']
  ]);
}

function renderOffices(data, summary) {
  const validLatest = summary?.overview?.latest_run_has_valid_data === true;
  const allNames = [...new Set([...Object.keys(data), ...services.map(s => s.office).filter(Boolean)])].sort(collator.compare);
  const measurableNames = allNames.filter(name => {
    const off = data[name] ?? {};
    return (off.measurable_service_count ?? (off.ok_count + off.no_slots_count)) > 0;
  });
  $('termine-measurable-count').textContent = num(measurableNames.length);
  const omitted = allNames.filter(name => !measurableNames.includes(name));
  const medOf = office => validLatest
    ? office.latest_median_days_until_next
    : (office.last_valid_median_days_until_next ?? office.median_days_until_next);
  const p90Of = office => validLatest
    ? office.latest_p90_days_until_next
    : (office.last_valid_p90_days_until_next ?? office.p90_days_until_next);

  const max = measurableNames.reduce((m, k) => Math.max(m, medOf(data[k] ?? {}) ?? 0), 1);
  $('offices').replaceChildren();
  $('office').length = 1;
  for (const name of allNames) option($('office'), name, name + (omitted.includes(name) ? ' (nicht messbar)' : ''));

  for (const name of measurableNames) {
    const office = data[name] ?? {}, medianVal = medOf(office);
    const tr = el('tr'), th = el('th'), button = el('button', name, 'office-link');
    button.type = 'button';
    button.onclick = () => {
      $('office').value = name;
      const drawer = $('dienste');
      drawer.open = true;
      renderTable();
      drawer.scrollIntoView();
      $('office').focus({preventScroll: true});
    };
    th.append(button);
    const cell = el('td');
    const bar = svg('svg', {class: 'meter', viewBox: '0 0 70 7', 'aria-hidden': 'true'});
    bar.append(svg('rect', {width: 70, height: 7, fill: COLORS.grid, rx: 3}));
    if (Number.isFinite(medianVal)) bar.append(svg('rect', {width: 70 * medianVal / max, height: 7, fill: COLORS.blue, rx: 3}));
    cell.append(bar, num(medianVal));
    const totals = counts(services.filter(s => s.office === name && isMeasurableService(s)));
    const mCount = office.measurable_service_count ?? totals.ok + totals.no_slots + totals.error + totals.maintenance;
    const owner = el('td', [office.amt, office.dezernat].filter(Boolean).join(' · ') || dash);
    if (office.hinweis) owner.append(el('small', office.hinweis));
    tr.append(
      th, owner,
      cell,
      el('td', num(p90Of(office))),
      el('td', percent(office.zero_slots_rate)),
      el('td', num(mCount)),
      el('td', num(office.ok_count)),
      el('td', num(office.no_slots_count)),
      el('td', num(office.maintenance_count)),
      el('td', num(office.error_count))
    );
    $('offices').append(tr);
  }
  $('termine-omitted-note').textContent = omitted.length
    ? 'Ausgeblendet mangels technischer Messbarkeit: ' + omitted.join(', ') +
      ' (Details siehe Datenqualität & Roadmap). Spalten Verfügbar/Keine Termine/Ohne Vorschau zählen kumulierte Einzelmessungen über alle Läufe.'
    : '';
}

function renderHours(profile) {
  const entries = Object.entries(profile)
    .map(([h, v]) => ({hour: Number(h), ...v}))
    .filter(h => (h.measurements ?? 0) > 0 && Number.isFinite(h.median_days_until_next))
    .sort((a, b) => a.hour - b.hour);
  const box = $('hourly');
  if (!entries.length) {
    box.replaceChildren(el('p', 'Noch keine auswertbaren Tageszeit-Profile vorhanden.', 'empty'));
    return;
  }
  const plot = chart('Median-Wartezeit nach gemessener Tagesstunde');
  const max = Math.max(1, ...entries.map(h => h.median_days_until_next ?? 0));
  grid(plot, max);
  const step = Math.min(62, 470 / entries.length);
  entries.forEach((h, i) => {
    const val = h.median_days_until_next;
    const x = 42 + i * step;
    const w = Math.min(28, step * 0.58);
    const label = String(h.hour).padStart(2, '0') + 'h';
    const group = svg('g', {});
    group.append(
      svg('title', {}, String(h.hour).padStart(2, '0') + ' Uhr · ' + num(h.measurements) + ' Messungen · Median ' + num(val) + ' Tage · 0-Termine-Quote ' + percent(h.zero_slots_rate)),
      svg('rect', {x, y: 8, width: w + 8, height: 135, fill: 'transparent'})
    );
    const height = Math.max(3, val / max * 96);
    group.append(svg('rect', {x, y: 118 - height, width: w, height, rx: 3, fill: COLORS.blue}));
    group.append(svg('text', {x: x + w / 2, y: 140, 'text-anchor': 'middle'}, label));
    plot.append(group);
  });
  box.replaceChildren(
    plot,
    el('p', entries.length + ' Stunden mit vorliegenden Messungen (Aufbauphase; Stunden ohne Messlauf werden nicht als Leer-Spalte gezeigt).', 'caption'),
    valueTable('Tageszeit-Profil (gemessene Stunden)', ['Stunde', 'Messungen', 'Median (Tage)', '0-Termine-Quote'],
      entries.map(h => [String(h.hour).padStart(2, '0') + ' Uhr', num(h.measurements), num(h.median_days_until_next), percent(h.zero_slots_rate)]))
  );
}

function parseHistory(text, expectRecords) {
  const records = [];
  let skippedLines = 0;
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) continue;
    let row;
    try { row = JSON.parse(line); } catch { /* Count malformed rows. */ }
    if (row && typeof row === 'object' && !Array.isArray(row) &&
        typeof row.service_slug === 'string' && row.service_slug.trim() &&
        typeof row.status === 'string' && row.status.trim()) {
      const time = [row.timestamp_utc, row.timestamp_local]
        .filter(stamp => typeof stamp === 'string').map(stamp => Date.parse(stamp)).find(Number.isFinite);
      if (time !== undefined) {
        records.push({...row, time});
        continue;
      }
    }
    skippedLines++;
  }
  if (!records.length && (text.length || expectRecords)) throw new Error('Keine gültigen Messungen');
  return {records, skippedLines};
}

function renderHistory(records) {
  const grouped = new Map();
  for (const row of records) {
    const t = row.time;
    const key = row.run_id || t;
    const run = grouped.get(key) ?? {time: t, waits: [], count: 0};
    run.time = Math.min(t, run.time);
    run.count++;
    if (row.status === 'ok' && Number.isFinite(row.days_until_next)) run.waits.push(row.days_until_next);
    grouped.set(key, run);
  }
  const runs = [...grouped.values()].sort((a, b) => a.time - b.time);
  for (const run of runs) run.value = median(run.waits);
  const box = $('history');
  box.replaceChildren();
  const schedule = 'Die Zeitreihe wächst mit jedem GitHub-Actions-Lauf (Mo–Fr 4× täglich).';
  const table = runs.length && valueTable('Zeitverlauf', ['Messbeginn', 'Messungen', 'Median (Tage)'],
    runs.map(r => [date(r.time), num(r.count), r.value == null ? 'Wartung / kein Wert' : num(r.value)]));
  if (runs.length < 2) {
    const r = runs[0];
    const stateBox = el('div', undefined, 'empty');
    stateBox.append(el('strong', r ? 'Erster Messlauf erfasst' : 'Noch kein Messlauf erfasst'));
    if (r) stateBox.append(el('div', date(r.time) + ' · ' + num(r.count) + ' Messungen · Median ' + num(r.value) + ' Tage'));
    box.append(stateBox, el('p', schedule, 'caption'));
    if (r) box.append(table);
    return;
  }
  const plot = chart('Median je Messlauf in chronologischer Reihenfolge');
  const max = runs.reduce((m, r) => Math.max(m, r.value ?? 0), 1);
  grid(plot, max);
  let previous;
  const span = runs.at(-1).time - runs[0].time;
  runs.forEach((r, i) => {
    const x = 33 + 485 * (span ? (r.time - runs[0].time) / span : i / (runs.length - 1));
    if (r.value == null) {
      previous = undefined;
      const mark = svg('circle', {cx: x, cy: 118, r: 3.5, fill: '#fff', stroke: COLORS.gold, 'stroke-width': 1.5});
      mark.append(svg('title', {}, date(r.time) + ' · Keine auswertbaren Termine (z. B. Wartung)'));
      plot.append(mark);
      return;
    }
    const y = 118 - 96 * r.value / max;
    if (previous) plot.append(svg('line', {x1: previous.x, y1: previous.y, x2: x, y2: y, stroke: COLORS.blue, 'stroke-width': 2}));
    const dot = svg('circle', {cx: x, cy: y, r: 3.5, fill: COLORS.blue});
    dot.append(svg('title', {}, date(r.time) + ' · Median ' + num(r.value) + ' Tage'));
    plot.append(dot);
    previous = {x, y};
  });
  plot.append(svg('text', {x: 30, y: 140}, date(runs[0].time)),
    svg('text', {x: 524, y: 140, 'text-anchor': 'end'}, date(runs.at(-1).time)));
  box.append(plot, el('p', num(runs.filter(r => r.value != null).length) + ' von ' + num(runs.length) +
    ' Läufen mit auswertbarer Wartezeit (offene Kreise = Wartungs-/Fehlerläufe)', 'caption'), table);
}

async function startTermine() {
  const {data: summary, base} = await load('termine/kpi_summary.json', JSON.parse);
  state.termine = summary;
  const candidates = [base, ...bases.filter(b => b !== base)];
  $('stand').textContent = summary.snapshot_count > 0 ? date(summary.date_range?.max_timestamp_local) : dash;
  $('runs').textContent = num(summary.run_count);
  $('measurements').textContent = num(summary.snapshot_count);
  setSource('termine', base, true);
  const byService = Object.entries(summary.by_service ?? {});
  function updateServices(metadata) {
    services = byService.map(([slug, values]) => {
      const info = metadata.get(slug) ?? {};
      return {...values, service_slug: slug,
        office: values.office?.trim() || info.office?.trim() || 'Unbekannt',
        service_name: values.service_name?.trim() || info.service_name?.trim() || 'Unbekannt'};
    });
    const selected = $('office').value;
    renderOffices(summary.by_office ?? {}, summary);
    $('office').value = selected;
    renderTable();
    renderOverview(summary);
    renderExecutiveOverview();
  }
  initControls();
  updateServices(new Map());
  renderHours(summary.hourly_profile ?? {});
  const catalog = load('termine/services.json', body => {
    const rows = JSON.parse(body);
    state.termineServices = rows;
    return new Map(rows.map(row => [row.service_slug, row]));
  }, candidates).then(({data}) => updateServices(data)).catch(() => {});
  try {
    const {data, base: historyBase} = await load('termine/snapshots.jsonl',
      body => parseHistory(body, summary.snapshot_count > 0 || summary.run_count > 0), candidates);
    renderHistory(data.records);
    if (data.skippedLines > 0) $('history').append(el('p',
      'Unvollständige Messreihe. Übersprungene ungültige Zeilen: ' + num(data.skippedLines), 'empty'));
    if (historyBase !== base) $('history').append(el('p', 'Quelle der Messreihe: ' + (historyBase === live ? 'Live (GitHub main)' : 'Lokal'), 'caption'));
  } catch {
    $('history').replaceChildren(el('div', 'Die Messreihe konnte nicht geladen werden. Die Kennzahlen stammen aus der KPI-Zusammenfassung.', 'empty'));
  }
  await catalog;
}
startTermine().catch(() => {
  sourceFailed('termine');
  $('history').textContent = 'Die KPI-Zusammenfassung konnte nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.';
});

/* ==================== MAENGELMELDER ==================== */
function openCount(row) {
  return Number.isFinite(row.open_count) && Number.isFinite(row.in_progress_count)
    ? row.open_count + row.in_progress_count : null;
}
const DARMSTADT_POP = 169948; // Melderegister, Stand 30.09.2026 (Dadabla-10-2026, siehe data/statistik/kennzahlen_darmstadt.md)

function reportOverview(summary) {
  const o = summary.overview ?? {};
  const status = [num(o.open_count) + ' ungeprüft', num(o.in_progress_count) + ' in Bearbeitung'];
  if (o.archived_count > 0) status.push(num(o.archived_count) + ' archiviert');
  const samplePct = o.resolved_count ? percent(o.resolution_sample_count / o.resolved_count) : dash;
  const months = Object.entries(summary.by_month ?? {}).sort(([a], [b]) => collator.compare(a, b));
  const maxDate = summary.date_range?.max_created_date ?? '';
  const complete = months.length > 1 && maxDate.startsWith(months.at(-1)[0]) && Number(maxDate.slice(8, 10)) < 28
    ? months.slice(0, -1) : months;
  const latestMonth = complete.at(-1);
  const per1000Latest = latestMonth ? latestMonth[1].created_count / (DARMSTADT_POP / 1000) : null;
  const last12 = complete.slice(-12);
  const per1000Avg = last12.length
    ? last12.reduce((sum, [, r]) => sum + (r.created_count ?? 0), 0) / last12.length / (DARMSTADT_POP / 1000) : null;
  const surfaceKeys = ['Gehwegschäden > Kleinere Gehwegschäden', 'Radverkehr > Oberflächenschäden'];
  const cats = summary.by_category ?? {};
  const surfaceRows = surfaceKeys.map(k => cats[k]).filter(Boolean);
  const surfaceCount = surfaceRows.reduce((s, r) => s + (r.report_count ?? 0), 0);
  const surfaceOpen = surfaceRows.reduce((s, r) => s + (openCount(r) ?? 0), 0);
  const sampled = surfaceRows.filter(r => (r.resolution_sample_count ?? 0) > 0 && Number.isFinite(r.median_resolution_days));
  const surfaceSample = sampled.reduce((s, r) => s + r.resolution_sample_count, 0);
  const surfaceMedian = surfaceSample
    ? sampled.reduce((s, r) => s + r.median_resolution_days * r.resolution_sample_count, 0) / surfaceSample : null;

  renderCards($('report-kpis'), [
    ['Meldungen gesamt', num(summary.report_count),
      num(o.resolved_count) + ' gelöst · Lösungsquote ' + percent(o.resolution_rate)],
    ['Aktuell offen / in Arbeit', num(openCount(o)),
      status.join(' · ')],
    ['Aktiver Rückstand', num(o.open_gt_30d) + ' > 30 T.',
      num(o.open_gt_90d) + ' > 90 Tage · ' + num(o.open_gt_180d) + ' > 180 Tage'],
    ['Bearbeitungsdauer', decimal(o.median_resolution_days) + ' Tage',
      'Median · P90 ' + decimal(o.p90_resolution_days) + ' Tage · Stichprobe: ' +
      num(o.resolution_sample_count) + ' / ' + num(o.resolved_count) + ' (' + samplePct + ')',
      targetBadge(o.median_resolution_days, 5, 'Tage', 'Stichprobe ' + samplePct + ' der Erledigungen')],
    ['Meldungen / 1.000 EW', decimal(per1000Latest),
      (latestMonth ? latestMonth[0] + ' (' + num(latestMonth[1].created_count) + ' Eingänge) · Ø 12M: ' + decimal(per1000Avg) : 'Keine Monatsdaten')],
    ['Oberflächenschäden (Geh-/Radweg)', Number.isFinite(surfaceMedian) ? decimal(surfaceMedian) + ' Tage' : dash,
      num(surfaceCount) + ' Meldungen (' + num(surfaceOpen) + ' offen) · Stichprobe ' + num(surfaceSample),
      targetBadge(surfaceMedian, 3, 'Tage', surfaceSample > 0 && surfaceSample < 10 ? 'kleine Stichprobe (n = ' + surfaceSample + ')' : '')]
  ]);
}

const monthSeries = [
  ['created_count', 'Eingang', COLORS.blue],
  ['open_still_count', 'Noch offen', COLORS.gold],
  ['resolved_count', 'Datierte Erledigungen', COLORS.violet]
];
function monthNumber(month) {
  const [year, part] = month.split('-').map(Number);
  return year * 12 + part - 1;
}
function renderMonths(data, lastRun) {
  const all = Object.entries(data).sort(([a], [b]) => collator.compare(a, b));
  const end = lastRun?.slice(0, 7) ?? all.at(-1)?.[0];
  const range = $('month-range').value;
  const rows = all.filter(([month]) => range === 'all' ||
    (monthNumber(month) <= monthNumber(end) && monthNumber(month) > monthNumber(end) - Number(range)));
  if (!rows.length) {
    $('month-chart').replaceChildren(el('p', 'Keine Monatsdaten im gewählten Zeitraum.', 'empty'));
    return;
  }
  const width = Math.max(400, 50 + rows.length * 52);
  const {scroll, plot} = chartArea('Monatliche Meldungen und Erledigungen', width, 188);
  const max = rows.reduce((m, [, row]) => Math.max(m, ...monthSeries.map(([key]) => row[key] ?? 0)), 1);
  for (const [y, tick] of [[22, max], [150, 0]]) {
    plot.append(svg('line', {x1: 40, x2: width, y1: y, y2: y, stroke: COLORS.grid}),
      svg('text', {x: 34, y: y + 4, 'text-anchor': 'end'}, num(tick)));
  }
  rows.forEach(([month, row], index) => {
    const x = 44 + 52 * index;
    monthSeries.forEach(([key, label, color], i) => {
      const height = 128 * (row[key] ?? 0) / max;
      const group = svg('g', {});
      group.append(svg('title', {}, month + ' · ' + label + ' · ' + num(row[key])),
        svg('rect', {x: x + i * 14, y: 22, height: 128, width: 13, fill: 'transparent'}),
        svg('rect', {x: x + i * 14, y: 150 - height, width: 12, height, fill: color}));
      if (row[key] == null) group.append(svg('text', {x: x + i * 14, y: 147}, dash));
      plot.append(group);
    });
    plot.append(svg('text', {x: x + 17, y: 175, 'text-anchor': 'middle'}, month.slice(5) + '/' + month.slice(2, 4)));
  });
  $('month-chart').replaceChildren(seriesLegend(monthSeries), scroll, valueTable('Monatsverlauf',
    ['Monat', ...monthSeries.map(([, label]) => label)],
    rows.map(([month, row]) => [month, ...monthSeries.map(([key]) => num(row[key]))])));
}

function renderDistricts(data, totalReports, geoCount) {
  const unknown = data.Unbekannt;
  const unknownBox = $('district-unknown-note');
  if (unknown && unknown.report_count > 0) {
    unknownBox.hidden = false;
    unknownBox.replaceChildren(
      el('strong', 'Ohne Stadtteilzuordnung („Unbekannt“):'),
      document.createTextNode(num(unknown.report_count) + ' von ' + num(totalReports) + ' Meldungen (' +
        percent(totalReports ? unknown.report_count / totalReports : null) + ', Lösungsquote ' +
        percent(unknown.resolution_rate) + ', > 90 Tage offen: ' + num(unknown.open_gt_90d) +
        '). Zur besseren Vergleichbarkeit zeigt die Skala unten ausschließlich die zugeordneten Stadtteile.')
    );
  } else {
    unknownBox.hidden = true;
  }

  if (Number.isFinite(geoCount)) {
    if (unknownBox.hidden) unknownBox.replaceChildren();
    unknownBox.hidden = false;
    unknownBox.append(' Insgesamt wurden ' + num(geoCount) +
      ' Meldungen per Geokoordinaten automatisch zugeordnet (Open Data Stadtteilgrenzen).');
  }

  const rows = Object.entries(data)
    .filter(([district]) => district !== 'Unbekannt')
    .sort(([a, x], [b, y]) => compareValues(x.report_count, y.report_count, -1) || collator.compare(a, b));
  if (!rows.length) {
    $('district-chart').replaceChildren(el('p', 'Keine zugeordneten Stadtteildaten vorhanden.', 'empty'));
    return;
  }
  const {scroll, plot} = chartArea('Meldungen, Lösungsquote und aktiver Rückstand je Stadtteil', 660, 40 + rows.length * 30);
  const headers = ['Stadtteil', 'Meldungen', 'Lösungsquote', '> 90 Tage'];
  [8, 175, 454, 565].forEach((x, i) => plot.append(svg('text', {x, y: 18, 'font-weight': 700}, headers[i])));
  const max = Math.max(1, ...rows.map(([, row]) => row.report_count ?? 0));
  const values = rows.map(([district, row], index) => {
    const y = 44 + index * 30;
    const cells = [district, num(row.report_count), percent(row.resolution_rate), num(row.open_gt_90d)];
    const bar = svg('rect', {x: 175, y: y - 12, height: 15, width: 205 * (row.report_count ?? 0) / max, fill: COLORS.blue, rx: 2});
    bar.append(svg('title', {}, district + ' · ' + cells[1] + ' Meldungen'));
    plot.append(bar);
    [8, 390, 454, 565].forEach((x, i) => plot.append(svg('text', {x, y}, cells[i])));
    return cells;
  });
  const allRows = unknown ? [...values, ['Unbekannt (nicht skaliert)', num(unknown.report_count), percent(unknown.resolution_rate), num(unknown.open_gt_90d)]] : values;
  $('district-chart').replaceChildren(scroll, valueTable('Stadtteile (inkl. Unbekannt)', headers, allRows));
}

function initCategories(data) {
  const fields = [['name', 'Kategorie'], ['amt', 'Amt / Dezernat'], ['report_count', 'Meldungen'], ['active', 'Offen / In Bearb.'],
    ['resolved_count', 'Gelöst'], ['resolution_rate', 'Lösungsquote'], ['open_gt_30d', '> 30 Tage'],
    ['open_gt_90d', '> 90 Tage'], ['median_resolution_days', 'Median (Tage)'],
    ['p90_resolution_days', 'P90 (Tage)'], ['resolution_sample_count', 'Stichprobe']];
  const all = Object.entries(data).map(([name, row]) => ({...row, name, active: openCount(row)}));
  let key = 'report_count', order = -1;
  function render() {
    const query = $('category-search').value.trim().toLocaleLowerCase('de');
    const rows = all.filter(row => row.name.toLocaleLowerCase('de').includes(query))
      .sort((a, b) => compareValues(a[key], b[key], order) || collator.compare(a.name, b.name));
    const body = document.createDocumentFragment();
    for (const row of rows) {
      const tr = el('tr');
      const hasSample = (row.resolution_sample_count ?? 0) > 0;
      for (const [field] of fields) {
        let value = num(row[field]);
        if (field === 'amt') {
          const owner = el('td');
          owner.append(row.zuordnung_status === 'querschnitt' ? assignmentBadge(row.zuordnung_status)
            : [row.amt, row.dezernat].filter(Boolean).join(' · ') || dash);
          tr.append(owner);
          continue;
        }
        if (field === 'name') value = row.name;
        else if (field === 'active') value = num(row.open_count) + ' / ' + num(row.in_progress_count);
        else if (field === 'resolution_rate') value = percent(row[field]);
        else if (field.endsWith('_days')) value = hasSample ? decimal(row[field]) : 'keine Datierung';
        tr.append(el('td', value));
      }
      body.append(tr);
    }
    $('categories').replaceChildren(body);
    $('category-count').textContent = num(rows.length) + ' von ' + num(all.length) + ' Kategorien';
    markSort($('category-columns'), fields, key, order);
  }
  sortHeaders($('category-columns'), fields, field => {
    order = key === field ? -order : field === 'name' ? 1 : -1;
    key = field;
    render();
  });
  $('category-filter').oninput = render;
  $('category-filter').onreset = () => setTimeout(render, 0);
  $('category-filter').onsubmit = event => event.preventDefault();
  render();
}

async function startReports() {
  const {data, base} = await load('maengelmelder/kpi_summary.json', JSON.parse);
  state.maengelmelder = data;
  const range = data.date_range ?? {};
  $('report-run').textContent = date(range.last_run_local);
  $('report-period').textContent = date(range.min_created_date, fmtDate) + ' bis ' + date(range.max_created_date, fmtDate);
  $('report-export').textContent = date(data.generated_at_local);
  setSource('maengelmelder', base, true);
  reportOverview(data);
  const updateMonths = () => renderMonths(data.by_month ?? {}, range.last_run_local);
  $('month-range').onchange = updateMonths;
  updateMonths();
  renderReportDepartments(data);
  renderDistricts(data.by_district ?? {}, data.report_count, data.overview?.district_geo_resolved_count);
  initCategories(data.by_category ?? {});
  renderExecutiveOverview();
}
startReports().catch(() => {
  sourceFailed('maengelmelder');
  $('report-kpis').replaceChildren(el('p', 'Die Mängelmelder-Kennzahlen konnten nicht geladen werden.', 'empty'));
});

/* ==================== RIS / STAVO ==================== */
const motionStatuses = new Map(Object.entries({
  open: 'Offen', referred: 'Verwiesen', decided_adopted: 'Angenommen', decided_rejected: 'Abgelehnt',
  reported_done: 'Erledigt', withdrawn: 'Zurückgezogen', unknown: 'Unklar'
}));
const motionTypes = new Map([['antrag', 'Antrag'], ['pruefauftrag', 'Prüfauftrag']]);

function renderRisCards(inquiries, motions) {
  function inquiryCard(label, row, showOpen, limitDays) {
    return [
      label,
      num(row?.median_answer_days) + ' Tage',
      'Median · P90 ' + num(row?.p90_answer_days) + ' Tage · ' + percent(row?.on_time_rate) + ' fristgerecht (Antwortdatum teils = Sitzungsdatum der Kenntnisnahme) · ' +
        num(row?.answered_count) + ' von ' + num(row?.total) + ' beantwortet · ' +
        num(row?.overdue_open_count) + ' offen und überfällig' + (showOpen ? ' · ' + num(row?.open_count) + ' insgesamt offen' : ''),
      targetBadge(row?.median_answer_days, limitDays, 'Tage', 'n = ' + num(row?.total) + ' OParl', true, false),
      {text: 'Basis begrenzt: OParl-Stichprobe n = ' + num(row?.total), cls: 'limited'}
    ];
  }
  renderCards($('ris-kpis'), [
    inquiryCard('Kleine Anfragen · § 23 GO Stavo · 21 T.', inquiries.kleine_anfragen, false, 21),
    inquiryCard('Große Anfragen · § 21 GO Stavo · 28 T.', inquiries.grosse_anfragen, true, 28),
    ['Anträge und Prüfaufträge', num(motions.total),
      num(motions.antraege_total) + ' Anträge · ' + num(motions.pruefauftraege_total) + ' Prüfaufträge · ' +
      num(motions.with_followup_report_count) + ' mit Folgebericht · ' + num(motions.by_motion_status?.withdrawn) + ' zurückgezogen'],
    ['Offener Rückstand', num(motions.open_motions_total),
      [90, 180, 365].map(days => num(motions['open_or_referred_gt_' + days + 'd']) + ' älter als ' + days + ' Tage').join(' · '),
      {text: 'Rückstand > 365 Tage: ' + num(motions.open_or_referred_gt_365d) + ' · Status unklar bei ' + num(motions.by_motion_status?.unknown) + ' von ' + num(motions.total), cls: 'limited'}]
  ]);
}

function renderRisYears(byYear) {
  const years = Object.entries(byYear).sort(([a], [b]) => collator.compare(a, b));
  const box = $('ris-years');
  if (!years.length) {
    box.replaceChildren(el('p', 'Keine Jahresdaten zu Antwortzeiten vorhanden.', 'empty'));
    return;
  }
  const headers = ['Jahr', 'Median (Tage)', 'P90 (Tage)', 'Anfragen (n)', 'Datierte Antworten', 'Verspätet', 'Fristgerecht'];
  const width = Math.max(280, 50 + years.length * 62);
  const {plot, scroll} = chartArea('Median und P90 in Tagen je Eingangsjahr', width, 180);
  const max = Math.max(1, ...years.flatMap(([, r]) => [r?.median_answer_days ?? 0, r?.p90_answer_days ?? 0]));
  for (const [y, tick] of [[24, max], [144, 0]]) {
    plot.append(svg('line', {x1: 40, x2: width, y1: y, y2: y, stroke: COLORS.grid}),
      svg('text', {x: 35, y: y + 4, 'text-anchor': 'end'}, num(tick)));
  }
  const rows = years.map(([year, r], i) => {
    const values = [year, num(r?.median_answer_days), num(r?.p90_answer_days), num(r?.total),
      num(r?.answered_dated_count), num(r?.overdue_answered_count), percent(r?.on_time_rate)];
    const x = 46 + i * 62;
    const group = svg('g', {});
    group.append(svg('title', {}, values.map((v, j) => headers[j] + ' ' + v).join(' · ')),
      svg('rect', {x, y: 10, width: 50, height: 155, fill: 'transparent'}));
    [r?.median_answer_days, r?.p90_answer_days].forEach((value, j) => {
      const left = x + j * 20;
      if (value == null) group.append(svg('text', {x: left, y: 140}, dash));
      else {
        const height = 120 * value / max;
        group.append(svg('rect', {x: left, y: 144 - height, width: 17, height, fill: j ? COLORS.gold : COLORS.blue}));
        if (value === 0) group.append(svg('text', {x: left, y: 140}, '0'));
      }
    });
    group.append(svg('text', {x: x + 17, y: 166, 'text-anchor': 'middle'}, year));
    plot.append(group);
    return values;
  });
  box.replaceChildren(
    seriesLegend([[0, 'Median', COLORS.blue], [1, 'P90', COLORS.gold]]),
    scroll,
    valueTable('Antwortzeiten nach Eingangsjahr', headers, rows)
  );
}

function renderMotionStatuses(status) {
  const {plot, scroll} = chartArea('Anzahl der Vorlagen je Status', 355, motionStatuses.size * 28);
  const max = Math.max(1, ...[...motionStatuses.keys()].map(key => status[key] ?? 0));
  const rows = [];
  for (const [key, label] of motionStatuses) {
    const count = status[key], y = rows.length * 28 + 19;
    plot.append(svg('text', {x: 3, y}, label), svg('text', {x: 305, y}, num(count)));
    if (Number.isFinite(count)) plot.append(svg('rect', {x: 116, y: y - 12, width: 180 * count / max, height: 13, fill: COLORS.blue}));
    rows.push([label, num(count)]);
  }
  $('ris-status-chart').replaceChildren(scroll, valueTable('Vorlagen nach Status', ['Status', 'Anzahl'], rows));
}

function risUrl(raw) {
  const origin = 'https://darmstadt.gremien.info';
  if (typeof raw !== 'string' || /[\s?#@]|%40/i.test(raw) || !raw.startsWith(origin + '/')) return null;
  try {
    const url = new URL(raw);
    if (url.origin === origin && !url.username && !url.password && !url.port &&
        raw === origin + url.pathname && /^\/oparl\/(?:paper|meeting|organization|agendaItem)\/[\w%|.-]+$/.test(url.pathname)) {
      return url.href;
    }
  } catch { /* Invalid URL. */ }
  return null;
}

function paperValues(row) {
  const web = risUrl(row.web_url), oparl = risUrl(row.oparl_url);
  return {...row, paper: [row.reference, row.title].filter(Boolean).join(' · ') || null,
    origin: row.originators?.filter(Boolean).join(', ') || null,
    type: motionTypes.get(row.category) ?? row.paper_type,
    status: motionStatuses.get(row.motion_status), link: web ?? oparl};
}

function paperRow(row, columns) {
  const tr = el('tr');
  for (const [key] of columns) {
    const td = el('td');
    if (key === 'link' && row.link) {
      const link = el('a', 'OParl');
      link.setAttribute('aria-label', 'OParl-Vorlage: ' + (row.reference || row.title || row.link));
      link.setAttribute('href', row.link);
      td.append(link);
    } else if (key === 'date') td.textContent = date(row.date, fmtDate);
    else td.textContent = row[key] ?? dash;
    tr.append(td);
  }
  return tr;
}

function renderOverdue(rows) {
  if (!rows.length) {
    $('ris-overdue').replaceChildren(el('p', 'Keine überfälligen offenen Anfragen im Export.', 'empty'));
    return;
  }
  const columns = [['paper', 'Vorlage / Titel'], ['type', 'Typ'], ['origin', 'Einbringer'], ['date', 'Datum'],
    ['days_open', 'Tage offen'], ['days_overdue', 'Tage überfällig'], ['link', 'Link']];
  const table = el('table'), head = el('thead'), labels = el('tr'), body = el('tbody');
  for (const [, label] of columns) labels.append(el('th', label));
  for (const row of rows) body.append(paperRow(paperValues(row), columns));
  head.append(labels);
  table.append(head, body);
  $('ris-overdue').replaceChildren(table);
}

function initOpenMotions(motions) {
  const all = motions.open_motions.map(paperValues);
  const columns = [['date', 'Datum'], ['paper', 'Vorlage / Titel'], ['type', 'Typ'], ['origin', 'Einbringer'],
    ['status', 'Status'], ['days_open', 'Tage offen'], ['link', 'Link']];
  let key = 'date', order = 1, quick = 'all';
  $('ris-drawer-count').textContent = num(motions.open_motions_total ?? all.length) + ' offene Vorlagen';

  function render() {
    const status = $('ris-status').value, category = $('ris-category').value;
    const query = $('ris-search').value.trim().toLocaleLowerCase('de');
    const rows = all.filter(row => {
      if (quick === 'gt365' && !(Number.isFinite(row.days_open) && row.days_open > 365)) return false;
      if (quick === 'pruefauftrag' && row.category !== 'pruefauftrag') return false;
      return (!status || row.motion_status === status) && (!category || row.category === category) &&
        [row.paper, row.origin].some(value => (value ?? '').toLocaleLowerCase('de').includes(query));
    });
    rows.sort((a, b) => compareValues(a[key], b[key], order));
    $('ris-motions').replaceChildren(...rows.map(row => paperRow(row, columns)));
    const cap = motions.open_motions_total > all.length
      ? ' · Der Export enthält die ältesten ' + num(all.length) + ' von insgesamt ' + num(motions.open_motions_total) + '.' : '';
    $('ris-count').textContent = num(rows.length) + ' von ' + num(all.length) + ' offenen Vorlagen' + cap;
    markSort($('ris-columns'), columns, key, order);
  }
  sortHeaders($('ris-columns'), columns, field => {
    order = key === field ? -order : 1;
    key = field;
    render();
  });
  for (const btn of $('ris-quick-filters').querySelectorAll('[data-ris-quick]')) {
    btn.onclick = () => {
      quick = btn.dataset.risQuick;
      for (const b of $('ris-quick-filters').querySelectorAll('[data-ris-quick]')) {
        b.classList.toggle('active', b === btn);
      }
      render();
    };
  }
  $('ris-filters').oninput = render;
  $('ris-filters').onreset = () => {
    quick = 'all';
    for (const b of $('ris-quick-filters').querySelectorAll('[data-ris-quick]')) {
      b.classList.toggle('active', b.dataset.risQuick === 'all');
    }
    setTimeout(render, 0);
  };
  $('ris-filters').onsubmit = event => event.preventDefault();
  render();
}

function parseRis(text) {
  const data = JSON.parse(text);
  const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const isRowList = value => Array.isArray(value) && value.every(isObject);
  const inquiries = data?.inquiries_overview, motions = data?.motions_overview;
  if (!isObject(data) || !isObject(inquiries) || !isObject(inquiries.kleine_anfragen) ||
      !isObject(inquiries.grosse_anfragen) || !isObject(inquiries.by_year) ||
      !isRowList(inquiries.open_overdue_inquiries) || !isObject(motions) ||
      !isObject(motions.by_motion_status) || !isRowList(motions.open_motions)) {
    throw new Error('Ungültiger RIS-Export');
  }
  return data;
}

async function startRis() {
  const {base, data} = await load('ris/kpi_summary.json', parseRis);
  state.ris = data;
  const range = data.date_range ?? {}, inquiries = data.inquiries_overview, motions = data.motions_overview;
  $('ris-run').textContent = date(range.last_run_local);
  $('ris-period').textContent = date(range.min_date, fmtDate) + ' – ' + date(range.max_date, fmtDate);
  $('ris-export').textContent = date(data.generated_at_local);
  renderRisCards(inquiries, motions);
  renderRisYears(inquiries.by_year);
  renderMotionStatuses(motions.by_motion_status);
  renderOverdue(inquiries.open_overdue_inquiries);
  initOpenMotions(motions);
  setSource('ris', base, true);
  renderExecutiveOverview();
}
startRis().catch(() => {
  sourceFailed('ris');
  $('ris-kpis').replaceChildren(el('p', 'Die RIS-Kennzahlen konnten nicht geladen werden.', 'empty'));
});

/* ==================== PRESSE / INSTAGRAM ==================== */
function parsePresse(text) {
  const data = JSON.parse(text);
  const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  if (!isObject(data) || !isObject(data.overview) || !isObject(data.by_person) ||
      !isObject(data.by_year) || !isObject(data.by_month)) {
    throw new Error('Ungültiger Presseportal-Export');
  }
  return data;
}

function renderPresseCards(summary) {
  const o = summary.overview ?? {}, range = summary.date_range ?? {};
  const periodHint = (range.min_date && range.max_date)
    ? date(range.min_date, fmtDate) + ' – ' + date(range.max_date, fmtDate) : 'Noch kein Zeitraum';
  renderCards($('presse-kpis'), [
    ['Erfasste Artikel', num(summary.article_count), periodHint],
    ['Artikel mit Magistratsnennung', num(o.articles_with_any_dezernent),
      percent(summary.article_count ? o.articles_with_any_dezernent / summary.article_count : null) + ' aller Artikel'],
    ['Artikel mit Nennung des OB', num(o.ob_articles),
      percent(o.ob_share_of_all_articles) + ' aller Artikel · ' + num(o.ob_exclusive_articles) + ' ohne weitere Mitglieder'],
    ['Artikel mit weiteren Mitgliedern', num(o.non_ob_articles),
      num(o.non_ob_exclusive_articles) + ' ohne OB · ' + num(o.both_ob_and_non_ob_articles) + ' mit OB gemeinsam']
  ]);
}

const pressePersonSeries = [
  ['articles_mentioned', 'Nennungen', COLORS.blue],
  ['articles_quoted', 'Zitate', COLORS.gold],
  ['exclusive_articles', 'Exklusiv', COLORS.violet]
];

function renderComparisonChart(id, caption, rows, series, headers, tableRow, annotation) {
  if (!rows.length) {
    $(id).replaceChildren(el('p', 'Keine Daten vorhanden.', 'empty'));
    return;
  }
  const width = 560, height = 34 + rows.length * 34;
  const {scroll, plot} = chartArea(caption, width, height);
  const max = Math.max(1, ...rows.flatMap(row => series.map(([key]) => row[key] ?? 0)));
  const tableRows = rows.map((r, index) => {
    const y = 26 + index * 34;
    plot.append(svg('text', {x: 4, y: y + 4}, r.name ?? dash));
    series.forEach(([key, label, color], sIdx) => {
      const val = r[key] ?? 0;
      const barY = y - 10 + sIdx * 8;
      const w = 280 * val / max;
      const bar = svg('rect', {x: 165, y: barY, width: Math.max(0, w), height: 6, rx: 2, fill: color});
      bar.append(svg('title', {}, (r.name ?? '') + ' · ' + label + ': ' + num(val)));
      plot.append(bar);
    });
    plot.append(svg('text', {x: 455, y: y + 4}, annotation(r)));
    return tableRow(r);
  });
  $(id).replaceChildren(seriesLegend(series), scroll, valueTable(caption, headers, tableRows));
}

const obSeries = [
  ['ob_articles', 'Nennung des OB', COLORS.blue],
  ['non_ob_articles', 'Nennung weiterer Magistratsmitglieder', COLORS.violet]
];

function renderMonthlyChart(id, caption, byMonth, series, shareHint, headers, tableRow) {
  const rows = Object.entries(byMonth).sort(([a], [b]) => collator.compare(a, b));
  if (!rows.length) {
    $(id).replaceChildren(el('p', 'Keine Monatsdaten vorhanden.', 'empty'));
    return;
  }
  const width = Math.max(360, 52 + rows.length * 52);
  const {scroll, plot} = chartArea(caption, width, 188);
  const max = Math.max(1, ...rows.flatMap(([, r]) => series.map(([k]) => r?.[k] ?? 0)));
  for (const [y, tick] of [[22, max], [150, 0]]) {
    plot.append(svg('line', {x1: 40, x2: width, y1: y, y2: y, stroke: COLORS.grid}),
      svg('text', {x: 34, y: y + 4, 'text-anchor': 'end'}, num(tick)));
  }
  rows.forEach(([month, row], index) => {
    const x = 46 + 52 * index;
    series.forEach(([key, label, color], i) => {
      const val = row?.[key] ?? 0;
      const height = 128 * val / max;
      const group = svg('g', {});
      group.append(svg('title', {}, month + ' · ' + label + ' · ' + num(val) + shareHint(key, row)),
        svg('rect', {x: x + i * 16, y: 22, width: 15, height: 128, fill: 'transparent'}),
        svg('rect', {x: x + i * 16, y: 150 - height, width: 14, height, fill: color}));
      plot.append(group);
    });
    plot.append(svg('text', {x: x + 15, y: 175, 'text-anchor': 'middle'}, month.slice(5) + '/' + month.slice(2, 4)));
  });
  $(id).replaceChildren(seriesLegend(series), scroll, valueTable(caption, headers,
    rows.map(([month, row]) => [month, ...tableRow(row)])));
}

function renderObMonths(id, months, totalKey) {
  renderMonthlyChart(id, 'Artikel je Monat mit Nennung des OB bzw. weiterer Magistratsmitglieder', months, obSeries,
    () => '',
    ['Monat', 'Gesamt', 'Mit Magistratsnennung', 'Nennung OB', 'Nennung weitere Mitglieder'],
    r => [num(r[totalKey]), num(r.articles_with_any_dezernent), num(r.ob_articles), num(r.non_ob_articles)]);
}

const presseColumns = [
  ['name', 'Name'], ['role', 'Funktion'], ['party', 'Partei'],
  ['articles_mentioned', 'Artikel'], ['share_of_dezernent_articles', 'Anteil Dez.-Artikel'],
  ['articles_quoted', 'Zitiert'], ['articles_in_title', 'Im Titel/Teaser'],
  ['exclusive_articles', 'Exklusiv'], ['total_mentions', 'Nennungen gesamt']
];

function initPressePersons(prefix, all, columns, initialKey = 'articles_mentioned') {
  let key = initialKey, order = -1;
  function render() {
    const rows = [...all].sort((a, b) => compareValues(a?.[key], b?.[key], order) || collator.compare(a?.name ?? '', b?.name ?? ''));
    const body = document.createDocumentFragment();
    for (const row of rows) {
      const tr = el('tr');
      for (const [col] of columns) {
        let val = row?.[col];
        if (col.startsWith('share_of_')) val = percent(val);
        else if (typeof val === 'number') val = num(val);
        tr.append(el('td', val ?? dash));
      }
      body.append(tr);
    }
    $(prefix + '-persons').replaceChildren(body);
    markSort($(prefix + '-columns'), columns, key, order);
  }
  sortHeaders($(prefix + '-columns'), columns, field => {
    order = key === field ? -order : (['name', 'role', 'party'].includes(field) ? 1 : -1);
    key = field;
    render();
  });
  render();
}

async function startPresse() {
  const {base, data} = await load('presse_kpi/kpi_summary.json', parsePresse);
  state.presse = data;
  const range = data.date_range ?? {};
  const periodText = (range.min_date && range.max_date)
    ? date(range.min_date, fmtDate) + ' – ' + date(range.max_date, fmtDate) : dash;
  $('presse-run').textContent = date(range.last_run_local);
  $('presse-period').textContent = periodText;
  $('strip-presse').textContent = periodText + ' · ' + num(data.article_count) + ' Artikel';
  renderPresseCards(data);
  const people = Object.values(data.by_person).sort((a, b) =>
    compareValues(a.articles_mentioned, b.articles_mentioned, -1) || collator.compare(a.name ?? '', b.name ?? ''));
  renderComparisonChart('presse-persons-chart', 'Personen im Vergleich', people, pressePersonSeries,
    ['Name', 'Amt/Rolle', 'Artikel', 'Zitate', 'Exklusiv'],
    r => [r.name ?? dash, r.role ?? dash, num(r.articles_mentioned), num(r.articles_quoted), num(r.exclusive_articles)],
    r => num(r.articles_mentioned) + ' (' + percent(r.share_of_dezernent_articles) + ')');
  renderObMonths('presse-months-chart', data.by_month, 'total_articles');
  initPressePersons('presse', people, presseColumns);
  setSource('presse', base, true);
}
startPresse().catch(() => {
  sourceFailed('presse');
  $('strip-presse').textContent = 'Nicht verfügbar';
  $('presse-kpis').replaceChildren(el('p', 'Die Presseportal-Kennzahlen konnten nicht geladen werden.', 'empty'));
});

function parseInstagram(text) {
  const d = JSON.parse(text);
  if (d?.account !== '@wissenschaftsstadt_darmstadt' || !Number.isInteger(d.post_count) ||
      !d.date_range || !d.overview || !Array.isArray(d.by_person) || !Array.isArray(d.by_month)) {
    throw new Error('Ungültiger Instagram-Export');
  }
  return d;
}

function renderIgCharts(d) {
  const people = [...d.by_person].sort((a, b) => b.posts - a.posts || collator.compare(a.name, b.name));
  renderComparisonChart('ig-persons-chart', 'Beiträge mit Personennennung', people,
    [['posts', 'Beiträge', COLORS.blue], ['exclusive_posts', 'Allein genannt', COLORS.violet]],
    ['Name', 'Beiträge', 'Allein genannt'], r => [r.name, num(r.posts), num(r.exclusive_posts)], r => num(r.posts));
  renderMonthlyChart('ig-months-chart', 'Instagram-Beiträge je Monat mit Nennung des OB bzw. weiterer Magistratsmitglieder',
    Object.fromEntries(d.by_month.map(r => [r.month, r])),
    [['ob_posts', 'Nennung des OB', COLORS.blue], ['non_ob_posts', 'Nennung weiterer Magistratsmitglieder', COLORS.violet]],
    () => '', ['Monat', 'Beiträge', 'Nennung OB', 'Nennung weitere Mitglieder'], r => [num(r.post_count), num(r.ob_posts), num(r.non_ob_posts)]);
}

async function initInstagram() {
  const file = 'presse_kpi/instagram_summary.json';
  const {base, data} = await load(file, parseInstagram);
  state.instagram = data;
  const o = data.overview;
  const periodText = data.post_count ? date(data.date_range.min, fmtDate) + ' – ' + date(data.date_range.max, fmtDate) : dash;
  $('ig-export').textContent = date(data.generated_at_local);
  $('ig-period').textContent = periodText;
  $('ig-posts').textContent = num(data.post_count);
  $('ig-source').textContent = base === live ? 'Live (GitHub main)' : 'Lokal';
  $('ig-raw').href = base + file;
  $('ig-raw').removeAttribute('aria-disabled');
  $('strip-ig').textContent = periodText + ' · ' + num(data.post_count) + ' Beiträge';
  renderCards($('ig-kpis'), [
    ['Beiträge mit Magistratsnennung', num(o.posts_with_any_dezernent),
      percent(data.post_count ? o.posts_with_any_dezernent / data.post_count : null) + ' aller ' + num(data.post_count) + ' Beiträge · ' +
        num(o.both_ob_and_non_ob_posts) + ' nennen OB und weitere Mitglieder'],
    ['Beiträge mit Nennung des OB', num(o.ob_posts),
      percent(o.ob_share_of_all_posts) + ' aller Beiträge · ' + percent(o.ob_share_of_dezernent_posts) + ' der Beiträge mit Magistratsnennung'],
    ['Beiträge mit weiteren Mitgliedern', num(o.non_ob_posts),
      num(o.non_ob_exclusive_posts) + ' nennen ausschließlich weitere Magistratsmitglieder']
  ]);
  renderIgCharts(data);
  initPressePersons('ig', data.by_person, [
    ['name', 'Name'], ['role', 'Funktion'], ['party', 'Partei'], ['posts', 'Beiträge'],
    ['exclusive_posts', 'Allein genannt'], ['mentions', 'Nennungen'],
    ['share_of_dezernent_posts', 'Anteil an Beiträgen mit Magistratsnennung']
  ], 'posts');
  $('ig-section').hidden = false;
}
initInstagram().catch(() => { $('strip-ig').textContent = 'Nicht verfügbar'; });

/* ==================== SDG ==================== */
const sdgTrendLabels = new Map([
  ['improved', ['Verbessert', 'ok']], ['worsened', ['Verschlechtert', 'no_slots']],
  ['stable', ['Stabil', '']], ['neutral', ['Neutral', '']]
]);
const sdgHessenLabels = new Map([
  ['better', ['Besser', 'ok']], ['worse', ['Schlechter', 'no_slots']],
  ['equal', ['Gleichauf', '']], ['neutral', ['Neutral', '']]
]);
const bnkLabels = new Map([['kern', 'BNK-Kern'], ['empfohlen', 'BNK']]);

function parseSdg(text) {
  const data = JSON.parse(text);
  const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  if (!isObject(data) || !isObject(data.overview) || !Array.isArray(data.by_sdg) ||
      !Array.isArray(data.indicators) || !Array.isArray(data.type_ii_gaps) ||
      ['missing_type_i', 'index_questionnaires'].some(key => key in data && !Array.isArray(data[key]))) {
    throw new Error('Ungültiger SDG-Export');
  }
  return data;
}

function appendBnkBadge(node, status) {
  if (bnkLabels.has(status)) {
    const badge = el('span', bnkLabels.get(status), 'badge sdg-bnk');
    badge.title = status === 'empfohlen' ? 'BNK-Empfohlen' : 'BNK-Kern';
    node.append(badge);
  }
}

function renderSdgCards(data) {
  const o = data.overview ?? {};
  const years = (data.indicators ?? []).map(i => i.latest_year).filter(Number.isFinite);
  const upTo2024 = years.filter(y => y <= 2024).length;
  const newer = years.filter(y => y > 2024).length;
  const standHint = upTo2024 + ' Indikatoren bis 2024' + (newer ? ' · ' + newer + ' Open-Data-Zusätze ' + (o.darmstadt_latest_year ?? '') : '');
  renderCards($('sdg-kpis'), [
    ['Katalogabdeckung (Typ I)', (o.catalog_type_i_total == null ? num(o.indicator_count) :
      num(o.catalog_type_i_live) + ' / ' + num(o.catalog_type_i_total)) + ' live',
      num(o.sdgs_covered_count) + ' von 17 SDGs mit Daten · ' + standHint],
    ['5-Jahres-Trend', num(o.improved_5y_count) + ' verbessert',
      num(o.worsened_5y_count) + ' verschlechtert · ' + num(o.stable_5y_count) + ' stabil'],
    ['Vergleich mit Hessen', num(o.better_than_hessen_count) + ' besser',
      num(o.worse_than_hessen_count) + ' schlechter als Landesschnitt · ' +
      num((o.indicator_count ?? 0) - (o.better_than_hessen_count ?? 0) - (o.worse_than_hessen_count ?? 0)) + ' ohne Wertung (kein Hessen-Wert, neutral oder gleich) · Großstadt vs. Flächenland nur bedingt vergleichbar'],
    ['Vergleich mit 4 Großstädten', num(o.hessian_cities_top2_count) + ' von ' + num(o.hessian_cities_ranked_count) + ' auf Platz 1–2',
      'Rang unter Darmstadt, Frankfurt, Wiesbaden, Kassel und Offenbach; gezählt werden nur die ' + num(o.hessian_cities_ranked_count) + ' Indikatoren mit Werten aller 5 Städte (nicht: Rang in Hessen)'],
    ...(o.bnk_core_live_count == null ? [] : [['BNK 2.0 (Berichtsrahmen)', num(o.bnk_core_live_count) + ' Kern live',
      num(o.bnk_recommended_live_count) + ' empfohlene Indikatoren live']])
  ]);
}

function renderSdgDetail(ind) {
  if (!ind) {
    $('sdg-detail-title').textContent = 'Indikatordetails';
    $('sdg-detail-desc').textContent = '';
    $('sdg-detail').replaceChildren(el('p', 'Keine Indikatoren für diese Filterauswahl.', 'empty'));
    return;
  }
  $('sdg-detail-title').textContent = 'SDG ' + ind.sdg + ': ' + ind.name + (ind.unit ? ' (' + ind.unit + ')' : '');
  $('sdg-detail-desc').textContent = [ind.catalog_nr ? 'Katalog-Nr. ' + ind.catalog_nr : '',
    ind.bnk_status === 'empfohlen' ? 'BNK-Empfohlen' : bnkLabels.get(ind.bnk_status), ind.explanation,
    ind.source_kind === 'extra' ? 'Open-Data-Zusatzquelle' : '', ind.source ? 'Quelle: ' + ind.source : ''].filter(Boolean).join(' · ');
  const dec = Math.min(2, ind.decimal_places ?? 1);
  const years = ind.series?.years ?? [];
  const lines = [
    ['darmstadt', 'Darmstadt', COLORS.blue],
    ['hessen', 'Hessen', COLORS.gold],
    ['deutschland', 'Deutschland', COLORS.violet]
  ].filter(([key]) => ind.series?.[key]?.some(Number.isFinite));
  const points = lines.flatMap(([k]) => (ind.series?.[k] ?? []).filter(Number.isFinite));
  const box = $('sdg-detail');
  const panels = [];

  if (points.length) {
    const min = Math.min(...points), max = Math.max(...points);
    const spanY = max - min || 1;
    const low = min > 0 && min < max * 0.3 ? 0 : min - spanY * 0.1;
    const high = max + spanY * 0.1;
    const wrap = el('section');
    wrap.append(el('h3', 'Zeitverlauf ' + years[0] + '–' + years.at(-1)));
    const plot = chart('Zeitverlauf ' + ind.name);
    for (const [y, val] of [[22, high], [118, low]]) {
      plot.append(svg('line', {x1: 48, x2: 524, y1: y, y2: y, stroke: COLORS.grid}),
        svg('text', {x: 42, y: y + 4, 'text-anchor': 'end'}, fmtVal(val, dec)));
    }
    const minYear = Math.min(...years), maxYear = Math.max(...years);
    for (const [key, label, color] of lines) {
      const vals = ind.series?.[key] ?? [];
      let prev = null;
      vals.forEach((v, i) => {
        if (!Number.isFinite(v)) { prev = null; return; }
        const x = 52 + 465 * (years[i] - minYear) / (maxYear - minYear || 1);
        const y = 118 - 96 * ((v - low) / (high - low || 1));
        if (prev) plot.append(svg('line', {x1: prev.x, y1: prev.y, x2: x, y2: y, stroke: color, 'stroke-width': key === 'darmstadt' ? 2.6 : 1.7}));
        const dot = svg('circle', {cx: x, cy: y, r: key === 'darmstadt' ? 3 : 2, fill: color});
        dot.append(svg('title', {}, label + ' ' + years[i] + ': ' + fmtVal(v, dec) + ' ' + (ind.unit ?? '')));
        plot.append(dot);
        prev = {x, y};
      });
    }
    plot.append(svg('text', {x: 52, y: 140}, String(years[0])),
      svg('text', {x: 517, y: 140, 'text-anchor': 'end'}, String(years.at(-1))));
    wrap.append(seriesLegend(lines), plot);
    panels.push(wrap);
  }

  const cities = Object.entries(ind.hessian_cities ?? {}).filter(([, v]) => Number.isFinite(v));
  if (cities.length) {
    cities.sort(([, a], [, b]) => ind.better === 'lower' ? a - b : b - a);
    const wrap = el('section');
    wrap.append(el('h3', 'Hessische Großstädte (' + (ind.latest_year ?? dash) + ')' +
      (ind.hessian_rank ? ' · Rang ' + ind.hessian_rank + '/' + cities.length : '')));
    const vals = cities.map(([, v]) => v);
    const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    const span = hi - lo || 1;
    const zeroX = 175 + 230 * (0 - lo) / span;
    const plot = svg('svg', {class: 'chart', viewBox: '0 0 540 ' + (22 + cities.length * 28), role: 'img', 'aria-label': 'Städtevergleich'});
    if (lo < 0 && hi > 0) plot.append(svg('line', {x1: zeroX, x2: zeroX, y1: 6, y2: cities.length * 28, stroke: COLORS.grid}));
    cities.forEach(([city, v], i) => {
      const y = 20 + i * 28;
      const isDa = city === 'Darmstadt';
      const valX = 175 + 230 * (v - lo) / span;
      plot.append(svg('text', {x: 4, y: y + 4, 'font-weight': isDa ? 700 : 400}, city),
        svg('rect', {x: Math.min(zeroX, valX), y: y - 8, width: Math.max(2, Math.abs(valX - zeroX)), height: 14, rx: 2, fill: isDa ? COLORS.blue : COLORS.peer}),
        svg('text', {x: 416, y: y + 4, 'font-weight': isDa ? 700 : 400}, fmtVal(v, dec) + (ind.unit === '%' ? ' %' : '')));
    });
    wrap.append(plot);
    panels.push(wrap);
  }
  box.replaceChildren(...panels);
}

function renderGaps(entries, missingTypeI) {
  const rows = entries.map(g => {
    const tr = el('tr'), status = el('td');
    appendBnkBadge(status, g.bnk_status);
    if (g.v4_change_note) status.append(el('span', g.v4_change_note, 'sdg-change'));
    const description = missingTypeI
      ? [g.source_institution, g.source_spatial_level, g.source_period]
      : [g.definition ?? g.note, g.is_index ? 'Index-Fragebogen' : 'Typ II'];
    if (!missingTypeI && g.local_value != null) {
      status.append(el('span', 'Lokal: ' + fmtVal(g.local_value, 2) + ' ' + (g.local_unit ?? '%') +
        ' (' + g.local_year + ' ' + (g.local_stage ?? '') + ')', 'badge ok sdg-local'));
      description.push(g.local_note, g.local_source);
    }
    if (missingTypeI && g.connector_hint && !description.join(' · ').includes(g.connector_hint)) {
      description.push(g.connector_hint);
    }
    tr.append(el('td', 'SDG ' + g.sdg), el('td', g.nr ?? dash), el('td', g.name), status,
      el('td', description.filter(Boolean).join(' · ')));
    return tr;
  });
  $(missingTypeI ? 'sdg-missing-type-i' : 'sdg-gaps').replaceChildren(...rows);
  $(missingTypeI ? 'sdg-missing-count' : 'sdg-gaps-count').textContent = num(rows.length) + ' Indikatoren';
}

function renderQuestionnaires(entries) {
  $('sdg-questionnaires-box').hidden = !entries.length;
  $('sdg-questionnaires').replaceChildren(...entries.map(q => {
    const details = el('details');
    const summary = el('summary', 'SDG ' + q.sdg + ' · Nr. ' + q.nr + ' · ' + q.title);
    appendBnkBadge(summary, q.bnk_status);
    summary.append(' · ' + num(q.items.length) + ' Fragen');
    const list = el('ol');
    for (const item of q.items) {
      const li = el('li', item.text);
      li.value = item.item_nr;
      list.append(li);
    }
    details.append(summary, list);
    return details;
  }));
}

function initSdg(data) {
  const liveCount = data.indicators.length;
  const missingCount = (data.missing_type_i ?? []).length;
  const total = data.overview?.catalog_type_i_total ?? liveCount + missingCount;
  $('sdg-live-heading').textContent = 'Ebene 3 · ' + liveCount + ' von ' + total + ' Typ-I-Indikatoren filtern & vergleichen';
  $('sdg-missing-heading').textContent = missingCount + ' fehlende Typ-I-Indikatoren (4. Auflage, statistisch nachziehbar)';
  let activeId = (data.indicators.find(r => r.id === 96) ?? data.indicators[0])?.id;

  function renderGrid() {
    const nodes = data.by_sdg.map(s => {
      const hasData = (s.type_i_count ?? 0) > 0;
      const btn = el('button', undefined, 'sdg-tile' + (hasData ? '' : ' muted'));
      btn.type = 'button';
      btn.dataset.sdg = String(s.sdg);
      btn.style.borderTop = '4px solid ' + s.color;
      btn.disabled = !hasData;
      btn.append(el('strong', 'SDG ' + s.sdg), el('span', s.title),
        el('small', hasData
          ? (s.type_i_count + ' Typ I live' + (s.type_ii_gap_count ? ' · ' + s.type_ii_gap_count + ' Typ II' : ''))
          : 'Keine Typ-I-Daten'));
      if (hasData) {
        btn.onclick = () => {
          const filter = $('sdg-filter-sdg');
          filter.value = filter.value === btn.dataset.sdg ? '' : btn.dataset.sdg;
          renderTable();
        };
      }
      return btn;
    });
    $('sdg-grid').replaceChildren(...nodes);
  }

  for (const s of data.by_sdg) {
    if ((s.type_i_count ?? 0) > 0) option($('sdg-filter-sdg'), String(s.sdg), 'SDG ' + s.sdg + ' · ' + s.title);
  }

  const columns = [
    ['sdg', 'SDG'], ['name', 'Indikator'], ['latest_year', 'Jahr'],
    ['darmstadt_latest', 'Darmstadt'], ['trend_5y', '5J-Trend'],
    ['hessen_latest', 'Hessen'], ['vs_hessen', 'Vs. Hessen'], ['hessian_rank', 'Rang (5 Städte)']
  ];
  let sortKey = 'sdg', order = 1;

  function renderTable() {
    const q = $('sdg-search').value.trim().toLocaleLowerCase('de');
    const fSdg = $('sdg-filter-sdg').value;
    const fTrend = $('sdg-filter-trend').value;
    const fHessen = $('sdg-filter-hessen').value;
    const bnk = $('sdg-filter-bnk').value;
    const rows = data.indicators.filter(r => {
      if (fSdg && String(r.sdg) !== fSdg) return false;
      if (bnk && (bnk === 'any' ? !bnkLabels.has(r.bnk_status) : r.bnk_status !== bnk)) return false;
      if (fTrend && r.trend_5y !== fTrend) return false;
      if (fHessen && r.vs_hessen !== fHessen) return false;
      return [r.name, r.sdg_title, 'SDG ' + r.sdg, '#' + (r.catalog_nr ?? ''),
        r.source, r.explanation].some(value => String(value ?? '').toLocaleLowerCase('de').includes(q));
    }).sort((a, b) => compareValues(a[sortKey], b[sortKey], order) || a.sdg - b.sdg || collator.compare(a.name, b.name));

    for (const tile of $('sdg-grid').children) {
      const active = tile.dataset.sdg === fSdg;
      tile.classList.toggle('active', active);
      tile.setAttribute('aria-pressed', String(active));
    }
    if (!rows.some(r => r.id === activeId)) {
      activeId = rows[0]?.id;
      renderSdgDetail(rows[0]);
    }

    const body = document.createDocumentFragment();
    for (const r of rows) {
      const dec = Math.min(2, r.decimal_places ?? 1);
      const tr = el('tr');
      if (r.id === activeId) tr.className = 'active-row';
      tr.append(el('td', 'SDG ' + r.sdg));
      const nameTd = el('td'), btn = el('button', r.name + (r.unit ? ' (' + r.unit + ')' : ''), 'office-link');
      btn.type = 'button';
      btn.onclick = () => {
        activeId = r.id;
        renderSdgDetail(r);
        renderTable();
        $('sdg-detail-panel').scrollIntoView();
      };
      nameTd.append(btn);
      if (r.catalog_nr != null) nameTd.append(el('small', '#' + r.catalog_nr, 'sdg-number'));
      appendBnkBadge(nameTd, r.bnk_status);
      if (r.source_kind === 'extra') nameTd.append(el('span', 'Open Data', 'badge sdg-extra'));
      tr.append(nameTd, el('td', r.latest_year ? String(r.latest_year) : dash),
        el('td', fmtVal(r.darmstadt_latest, dec)));
      const tInfo = sdgTrendLabels.get(r.trend_5y) ?? [dash, ''];
      const tTd = el('td');
      tTd.append(el('span', tInfo[0] + (Number.isFinite(r.delta_5y) ? ' (' + (r.delta_5y > 0 ? '+' : '') + fmtVal(r.delta_5y, dec) + ')' : ''), 'badge ' + tInfo[1]));
      const hInfo = sdgHessenLabels.get(r.vs_hessen) ?? [dash, ''];
      const hTd = el('td');
      hTd.append(el('span', hInfo[0], 'badge ' + hInfo[1]));
      tr.append(tTd, el('td', fmtVal(r.hessen_latest, dec)), hTd,
        el('td', r.hessian_rank ? r.hessian_rank + ' / ' + r.hessian_city_count : dash));
      body.append(tr);
    }
    $('sdg-rows').replaceChildren(body);
    $('sdg-count').textContent = num(rows.length) + ' von ' + num(data.indicators.length) + ' Indikatoren';
    markSort($('sdg-columns'), columns, sortKey, order);
  }

  sortHeaders($('sdg-columns'), columns, field => {
    order = sortKey === field ? -order : (['darmstadt_latest', 'hessen_latest', 'latest_year'].includes(field) ? -1 : 1);
    sortKey = field;
    renderTable();
  });
  $('sdg-filters').oninput = renderTable;
  $('sdg-filters').onreset = () => setTimeout(renderTable, 0);
  $('sdg-filters').onsubmit = event => event.preventDefault();

  renderGrid();
  renderSdgDetail(data.indicators.find(r => r.id === activeId));
  renderTable();
  renderGaps(data.missing_type_i ?? [], true);
  renderGaps(data.type_ii_gaps ?? [], false);
  renderQuestionnaires(data.index_questionnaires ?? []);
}

async function startSdg() {
  const {base, data} = await load('sdg/kpi_summary.json', parseSdg);
  state.sdg = data;
  $('sdg-run').textContent = date(data.last_run_local);
  $('sdg-period').textContent = data.years?.length ? data.years[0] + '–' + data.years.at(-1) : dash;
  $('sdg-export').textContent = date(data.generated_at_local);
  renderSdgCards(data);
  initSdg(data);
  setSource('sdg', base, true);
  $('sdg-catalog').href = base + 'sdg/catalog_v4.json';
  $('sdg-catalog').removeAttribute('aria-disabled');
  renderExecutiveOverview();
}
startSdg().catch(() => {
  sourceFailed('sdg');
  $('sdg-kpis').replaceChildren(el('p', 'Die SDG-Kennzahlen konnten nicht geladen werden.', 'empty'));
});

/* ==================== HAUSHALT ==================== */
function parseHaushalt(text) {
  const data = JSON.parse(text);
  if (!data?.overview || !data.series ||
      !['produktbereiche', 'plan_vs_ist', 'investitionen'].every(key => Array.isArray(data[key])) ||
      !['ordentliches_ergebnis_ist', 'ordentliches_ergebnis_plan', 'zinsen', 'finanzierungssaldo',
        'kreditfinanzierungsquote', 'zins_steuer_quote', 'investitionsquote'].every(key => Array.isArray(data.series[key]))) {
    throw new Error('Ungültiger Haushaltsexport');
  }
  return data;
}

function renderHaushaltCards(o) {
  const pct = value => fmtVal(value, 2) + ' %';
  renderCards($('haushalt-kpis'), [
    ['Ordentliches Ergebnis', mio(o.latest_ist_ordentliches_ergebnis),
      'Ist ' + o.prev_ist_year + ': ' + mio(o.prev_ist_ordentliches_ergebnis) + ' · Ansatz ' + o.latest_ansatz_year + ': ' + mio(o.ansatz_ordentliches_ergebnis),
      null, {text: 'IST ' + o.latest_ist_year, cls: 'stage-ist'}],
    ['Ordentliches Ergebnis (Plan)', mio(o.ansatz_ordentliches_ergebnis),
      'Erträge ' + mio(o.ansatz_ordentliche_ertraege) + ' · Aufwendungen ' + mio(o.ansatz_ordentliche_aufwendungen),
      null, {text: 'ANSATZ ' + o.latest_ansatz_year, cls: 'stage-plan'}],
    ['Laufender Zahlungssaldo', mio(o.laufender_zahlungssaldo_2023_vorl),
      'Ansatz 2026: ' + mio(o.laufender_zahlungssaldo_2026_ansatz) + ' · Planung 2029: ' + mio(o.laufender_zahlungssaldo_2029_plan),
      null, {text: 'VORL. IST 2023', cls: 'stage-ist'}],
    ['Zinsaufwendungen', mio(o.zinsen_2023_vorl),
      'Ansatz 2026: ' + mio(o.zinsen_2026_ansatz) + ' · Planung 2029: ' + mio(o.zinsen_2029_plan),
      null, {text: 'VORL. IST 2023', cls: 'stage-ist'}],
    ['Investitionsauszahlungen', mio(o.investitionsauszahlungen_2026_ansatz),
      'Investitionsquote ' + pct(o.investitionsquote_2026_ansatz) + ' · Vorl. Ist 2023: ' + mio(o.investitionsauszahlungen_2023_vorl),
      null, {text: 'ANSATZ 2026', cls: 'stage-plan'}],
    ['Personalaufwand & SDG 16', pct(o.personalaufwandsquote_2024_controlling),
      'Aufwandsdeckung ' + pct(o.aufwanddeckungsgrad_2024_controlling) + ' (Controlling 2024) · Abgeleitete Zins-Steuer-Quote (SDG 16 Nr. 94, vorl. Ist 2023): ' + pct(o.zins_steuer_quote_2023_vorl),
      null, {text: 'CONTROLLING 2024', cls: 'stage-ist'}]
  ]);
}

function renderHaushaltCharts(series) {
  const stages = ['Ist', 'vorläufiges Ist', 'Planvorlage', 'Ansatz', 'Finanzplanung'];
  const results = [...series.ordentliches_ergebnis_ist, ...series.ordentliches_ergebnis_plan];
  const charts = [
    ['Ordentliches Ergebnis', 'Mio. €', stages.map(stage => [stage, results.filter(p => p.stage === stage)])],
    ['Zinsen & Finanzierungssaldo', 'Mio. €', [['Zinsaufwendungen', series.zinsen], ['Finanzierungssaldo', series.finanzierungssaldo]]],
    ['Finanzquoten (inkl. SDG 16)', '%', [['SDG 16 Nr. 93 Kreditfinanzierungsquote', series.kreditfinanzierungsquote],
      ['SDG 16 Nr. 94 Zins-Steuer-Quote', series.zins_steuer_quote], ['Investitionsquote', series.investitionsquote]]]
  ];
  const colors = [COLORS.blue, COLORS.gold, COLORS.violet, COLORS.sky, COLORS.rust];
  $('haushalt-charts').replaceChildren();
  for (const [name, unit, groups] of charts) {
    const title = name + ' (' + unit + ')';
    const panel = el('section', undefined, 'panel');
    panel.append(el('h3', title));
    const {scroll, plot} = chartArea(title, 560, 220);
    const points = groups.flatMap(([, rows]) => rows).filter(p => Number.isFinite(p.value));
    if (!points.length) {
      panel.append(el('p', 'Keine Daten vorhanden.'));
      $('haushalt-charts').append(panel);
      continue;
    }
    const years = [...new Set(points.map(p => p.year))].sort((a, b) => a - b);
    const min = Math.min(0, ...points.map(p => p.value));
    const max = Math.max(0, ...points.map(p => p.value));
    const x = year => 54 + 486 * (year - years[0]) / (years.at(-1) - years[0] || 1);
    const y = value => 183 - 165 * (value - min) / (max - min || 1);
    const format = value => fmtVal(value / (unit === '%' ? 1 : 1e6), 2);
    for (const tick of new Set([min, 0, max])) {
      plot.append(svg('line', {x1: 50, x2: 540, y1: y(tick), y2: y(tick), stroke: COLORS.grid}),
        svg('text', {x: 46, y: y(tick) + 4, 'text-anchor': 'end'}, format(tick)));
    }
    for (const year of years.filter(year => years.length <= 9 || year % 3 === 0 || year === years[0])) {
      plot.append(svg('text', {x: x(year), y: 207, 'text-anchor': 'middle'}, year));
    }
    const tableRows = [];
    groups.forEach(([label, rows], index) => {
      let prev;
      for (const p of rows) {
        if (!Number.isFinite(p.value)) continue;
        if (prev && p.year === prev.year + 1) {
          plot.append(svg('line', {x1: x(prev.year), y1: y(prev.value), x2: x(p.year), y2: y(p.value), stroke: colors[index], 'stroke-width': 2}));
        }
        const dot = svg('circle', {cx: x(p.year), cy: y(p.value), r: 3.5, fill: colors[index]});
        dot.append(svg('title', {}, [label, p.year, p.stage, format(p.value) + ' ' + unit].join(' · ')));
        plot.append(dot);
        tableRows.push([p.year, label, p.stage, format(p.value)]);
        prev = p;
      }
    });
    panel.append(seriesLegend(groups.map(([label], i) => [i, label, colors[i]])), scroll,
      valueTable(title, ['Jahr', 'Reihe', 'Stand', unit], tableRows));
    $('haushalt-charts').append(panel);
  }
}

function initHaushalt(data) {
  const amount = value => el('td', fmtVal(value, 2), 'num');
  $('haushalt-plan-ist').replaceChildren();
  for (const r of data.plan_vs_ist) {
    const tr = el('tr'), refs = el('td');
    for (const key of ['plan', 'ist']) {
      const link = el('a', r[key + '_version']);
      if (/^https?:\/\//i.test(r[key + '_source'])) link.href = r[key + '_source'];
      if (key === 'ist') refs.append(' / ');
      refs.append(link);
    }
    tr.append(el('td', r.year), amount(r.plan_value), amount(r.ist_value), amount(r.diff_eur), refs);
    $('haushalt-plan-ist').append(tr);
  }
  const fields = [['code', 'Code'], ['title', 'Bezeichnung'],
    ['dezernat', 'Dezernat (Stand 08.07.2026)'], ['ertraege_2023_vorl', 'Erträge 2023 vorl. Ist'],
    ['aufwendungen_2023_vorl', 'Aufwendungen 2023 vorl. Ist'], ['ergebnis_2023_vorl', 'Ergebnis 2023 vorl. Ist'],
    ['ergebnis_2026_ansatz', 'Ergebnis 2026 Ansatz'], ['ergebnis_2029_plan', 'Ergebnis 2029 Planung'],
    ['invest_2026_ansatz', 'Investitionen 2026 Ansatz']];
  const header = $('haushalt-bereiche-columns');
  let sort = 'code', order = 1;
  function showAreas() {
    const rows = data.produktbereiche.map(r => ({...r, dezernat: PRODUCT_AREA_DEZERNAT[r.code]}))
      .sort((a, b) => compareValues(a[sort], b[sort], order));
    $('haushalt-bereiche').replaceChildren(...rows.map(r => {
      const tr = el('tr');
      for (const [key] of fields) {
        if (key === 'dezernat' && r.dezernat) {
          const shared = r.dezernat === 'Querschnitt';
          const owner = el('td', shared ? sharedAreas[r.code] : r.dezernat + ' · ' + leadership[r.dezernat]);
          owner.append(' ', assignmentBadge(shared ? 'querschnitt' : 'eindeutig'));
          tr.append(owner);
        } else tr.append(['code', 'title', 'dezernat'].includes(key) ? el('td', r[key]) : amount(r[key]));
      }
      return tr;
    }));
    markSort(header, fields, sort, order);
  }
  sortHeaders(header, fields, key => {
    order = key === sort ? -order : 1;
    sort = key;
    showAreas();
  });
  showAreas();

  const search = $('haushalt-invest-search');
  const showAll = $('haushalt-invest-all');
  $('haushalt-invest-total').textContent = num(data.investitionen.length) + ' Maßnahmen';
  const sortedByVolume = [...data.investitionen].sort((a, b) =>
    Math.abs(b.sum_2026_2029 ?? 0) - Math.abs(a.sum_2026_2029 ?? 0));

  function showProjects() {
    const query = search.value.trim().toLocaleLowerCase('de');
    const filtered = sortedByVolume.filter(r => r.name.toLocaleLowerCase('de').includes(query));
    const limited = !query && !showAll.checked ? filtered.slice(0, 15) : filtered;
    $('haushalt-investitionen').replaceChildren(...limited.map(r => {
      const tr = el('tr');
      tr.append(el('td', r.name), ...[r.y2026, r.y2027, r.y2028, r.y2029, r.sum_2026_2029].map(amount));
      return tr;
    }));
    $('haushalt-invest-count').textContent = num(limited.length) + ' von ' + num(filtered.length) +
      ' Maßnahmen angezeigt' + (!query && !showAll.checked && filtered.length > 15 ? ' (Top 15 nach Volumen)' : '');
  }
  search.oninput = showProjects;
  showAll.onchange = showProjects;
  $('haushalt-invest-form').onsubmit = event => event.preventDefault();
  showProjects();
}

async function startHaushalt() {
  const {base, data} = await load('haushalt/kpi_summary.json', parseHaushalt);
  state.haushalt = data;
  renderHaushaltCards(data.overview);
  renderHaushaltCharts(data.series);
  initHaushalt(data);
  $('haushalt-export').textContent = date(data.generated_at_local);
  setSource('haushalt', base, true);
  renderExecutiveOverview();
}
/* ==================== STADTWIRTSCHAFT & BETEILIGUNGEN ==================== */
const teurMio = value => Number.isFinite(value) ? fmtVal(value / 1000, 1) : dash;
const teurMioRound = value => Number.isFinite(value) ? fmtVal(value / 1000, 0) : dash;

function parseStadtwirtschaft(text) {
  const data = JSON.parse(text);
  if (!Array.isArray(data?.entities) || !data.entities.length || !data.consolidation?.disjoint_sums ||
      !data.comparison_kernhaushalt || !data.stadt_beziehungen) {
    throw new Error('Ungültiger Stadtwirtschaftsexport');
  }
  return data;
}

const swMetric = (entity, key) => entity.metrics?.[key];
const swValue = (entity, key) => swMetric(entity, key)?.value;
const swSeriesLast = series => series?.series?.[series.series.length - 1];

function stadtwirtschaftHeadline(data) {
  const c = data.consolidation.disjoint_sums;
  const bank = swSeriesLast(c.bankverbindlichkeiten);
  const inv = swSeriesLast(c.investitionen);
  return {bank, inv, year: data.fiscal_year_latest, n: data.entities.length,
    bondsTeur: data.stadt_beziehungen.buergschaften?.value,
    zuschuss: swSeriesLast({series: data.stadt_beziehungen.zuschuesse_verlustausgleiche?.summe}),
    reported: data.vorlage_reported?.bilanzsumme};
}

function renderStadtwirtschaftCards(data) {
  const h = stadtwirtschaftHeadline(data);
  const k = data.comparison_kernhaushalt?.investitionen;
  renderCards($('stadtwirtschaft-kpis'), [
    ['Bankverbindlichkeiten ' + h.year, teurMioRound(h.bank?.value) + ' Mio. €',
      'Summe über 6 überschneidungsfreie Einheiten (HEAG-Konzern, Teilkonzern Klinikum, 4 Eigenbetriebe) · kein Schuldenstand der Stadt',
      {text: 'ausgewählte Einheiten', state: '', cls: 'limited'}],
    ['Investitionen ' + h.year, teurMioRound(h.inv?.value) + ' Mio. €',
      'Anlagenzugänge der gleichen 6 Einheiten' + (k?.ausgewaehlte_beteiligungen_2023 ? ' · 2023: ' + teurMioRound(k.ausgewaehlte_beteiligungen_2023.value_eur / 1000) + ' Mio. €' : '')],
    ['Kernhaushalt Investitionen 2023', k?.kernhaushalt_2023 ? mio(k.kernhaushalt_2023.value_eur) : dash,
      'Auszahlungen im Finanzhaushalt (' + (k?.kernhaushalt_2023?.stage ?? '') + ') – andere Definition, daher kein Verhältnis zu den Beteiligungen'],
    ['Stadtbürgschaften ' + h.year, teurMioRound(h.bondsTeur) + ' Mio. €',
      'Eventualverbindlichkeit der Stadt für Darlehen verbundener Unternehmen (Stichtag 31.12.' + h.year + ')'],
    ['Zuschüsse & Verlustausgleiche ' + (h.zuschuss?.fiscal_year ?? ''), teurMio(h.zuschuss?.value) + ' Mio. €',
      'Zweckgebundene Zuweisungen der Stadt an verbundene Unternehmen (insb. HEAG mobilo)'],
    ['Bilanzsumme Stadtkonzern (Bericht)', Number.isFinite(h.reported?.value) ? num(h.reported.value) + ' Mio. €' : dash,
      '„teilkonsolidiert“ laut Bericht, nicht nachrechenbar – als Berichtswert übernommen, keine eigene Summe']
  ]);
}

function renderStadtwirtschaftEntities(data) {
  const kindLabel = {konzern: 'Konzern', teilkonzern: 'Teilkonzern', gesellschaft: 'Gesellschaft', eigenbetrieb: 'Eigenbetrieb'};
  const rows = data.entities.map(e => {
    const prelim = Object.values(e.metrics ?? {}).some(m => m.status === 'vorläufig');
    const share = e.stadt_anteil ?? {};
    const shareText = [Number.isFinite(share.unmittelbar_pct) ? fmtVal(share.unmittelbar_pct, 2) + ' % unmittelbar' : null,
      Number.isFinite(share.mittelbar_pct) ? fmtVal(share.mittelbar_pct, 2) + ' % mittelbar' : null].filter(Boolean).join(' · ') || 'nicht ausgewiesen';
    const tr = el('tr');
    const name = el('td'); name.append(el('strong', e.name));
    if (prelim) name.append(' ', el('span', 'vorl.', 'badge warn'));
    name.title = e.scope_note ?? '';
    tr.append(name, el('td', kindLabel[e.kind] ?? e.kind), el('td', shareText),
      el('td', teurMio(swValue(e, 'bilanzsumme'))),
      el('td', Number.isFinite(swValue(e, 'eigenkapitalquote_pct')) ? fmtVal(swValue(e, 'eigenkapitalquote_pct'), 1) + ' %' : dash),
      el('td', teurMio(swValue(e, 'bankverbindlichkeiten'))),
      el('td', teurMio(swValue(e, 'investitionen'))),
      el('td', teurMio(swValue(e, 'jahresergebnis_vor_ergebnisuebernahme'))),
      el('td', num(swValue(e, 'beschaeftigte_durchschnitt_inkl_azubis'))));
    return tr;
  });
  $('stadtwirtschaft-entities').replaceChildren(...rows);
  const check = data.consolidation.overlap_check?.find(r => r.metric === 'bilanzsumme');
  $('stadtwirtschaft-table-note').textContent = 'Geschäftsjahr ' + data.fiscal_year_latest + ', Beträge in Mio. €. Die Zeilen überschneiden sich und dürfen nicht addiert werden' +
    (check ? ' (Summe der Teilkonzerne und der Holding läge bei der Bilanzsumme um ' + teurMioRound(check.differenz) + ' Mio. € über dem HEAG-Konzern).' : '.');
}

function renderStadtwirtschaftCompare(data) {
  const k = data.comparison_kernhaushalt, inv = k.investitionen ?? {};
  const rows = [
    ['Investitionen 2023', 'Kernhaushalt (Auszahlungen, ' + (inv.kernhaushalt_2023?.stage ?? '') + ')', inv.kernhaushalt_2023 ? mio(inv.kernhaushalt_2023.value_eur) : dash],
    ['Investitionen 2023', 'Ausgewählte Beteiligungen (Anlagenzugänge)', inv.ausgewaehlte_beteiligungen_2023 ? mio(inv.ausgewaehlte_beteiligungen_2023.value_eur) : dash],
    ['Investitionen 2024', 'Kernhaushalt (Ansatz, keine Ist-Zahl)', inv.kernhaushalt_ansatz_2024 ? mio(inv.kernhaushalt_ansatz_2024.value_eur) : dash],
    ['Investitionen 2024', 'Ausgewählte Beteiligungen (Anlagenzugänge)', inv.ausgewaehlte_beteiligungen_2024 ? mio(inv.ausgewaehlte_beteiligungen_2024.value_eur) : dash],
    ['Schulden 2024', 'Bankverbindlichkeiten ausgewählter Beteiligungen', Number.isFinite(k.schulden?.beteiligungen_bankverbindlichkeiten_2024?.value_teur) ? mio(k.schulden.beteiligungen_bankverbindlichkeiten_2024.value_teur * 1000) : dash],
    ['Schulden', 'Schuldenstand Kernhaushalt', 'nicht in den Daten – keine Schätzung']
  ];
  const table = el('table'), head = el('thead'), body = el('tbody');
  const hr = el('tr'); for (const h of ['Größe', 'Bereich', 'Wert']) hr.append(el('th', h)); head.append(hr);
  for (const r of rows) { const tr = el('tr'); for (const c of r) tr.append(el('td', c)); body.append(tr); }
  table.append(head, body);
  const wrap = el('div', undefined, 'scroll'); wrap.append(table);
  $('stadtwirtschaft-compare').replaceChildren(wrap, el('p', (inv.kein_verhaeltnis ?? '') + ' ' + (k.year_alignment ?? ''), 'hint'));
}

function renderStadtwirtschaftRelations(data) {
  const r = data.stadt_beziehungen, items = [];
  if (r.buergschaften) items.push(['Bürgschaften ' + r.buergschaften.fiscal_year, mio(r.buergschaften.value * 1000), r.buergschaften.definition + ' Begünstigte: ' + (r.buergschaften.beguenstigte ?? []).join(', ') + '.', r.buergschaften.source]);
  const z = r.zuschuesse_verlustausgleiche;
  if (z) for (const row of z.summe ?? []) items.push(['Zuschüsse & Verlustausgleiche ' + row.fiscal_year, mio(row.value * 1000), z.definition, row.source]);
  const table = el('table'), head = el('thead'), body = el('tbody');
  const hr = el('tr'); for (const h of ['Beziehung', 'Betrag', 'Erläuterung', 'Quelle']) hr.append(el('th', h)); head.append(hr);
  for (const row of items) { const tr = el('tr'); for (const c of row) tr.append(el('td', c)); body.append(tr); }
  table.append(head, body);
  const wrap = el('div', undefined, 'scroll'); wrap.append(table);
  $('stadtwirtschaft-relations').replaceChildren(wrap);
}

async function startStadtwirtschaft() {
  const {base, data} = await load('stadtwirtschaft/kpi_summary.json', parseStadtwirtschaft);
  state.stadtwirtschaft = data;
  renderStadtwirtschaftCards(data);
  renderStadtwirtschaftEntities(data);
  renderStadtwirtschaftCompare(data);
  renderStadtwirtschaftRelations(data);
  $('stadtwirtschaft-notes').replaceChildren(...(data.data_quality_notes ?? []).map(n => {
    const li = el('li'); li.append(el('strong', n.topic + ': '), n.text); return li;
  }));
  $('stadtwirtschaft-year').textContent = String(data.fiscal_year_latest ?? dash);
  $('stadtwirtschaft-export').textContent = date(data.generated_at_utc);
  setSource('stadtwirtschaft', base, true);
  renderExecutiveOverview();
}
/* Verläufe 2008–2024: eigene Datei und eigener Fehlerfall, damit der übrige Tab unabhängig bleibt. */
function parseZeitreihen(text) {
  const data = JSON.parse(text);
  if (!data?.series?.klinikum_ergebnis?.length || !data.klinikum_bruecke || !data.kontext) throw new Error('Ungültige Zeitreihen');
  return data;
}

/* series: [{label, color, kind: 'bar'|'line', points: [{year, value (TEUR)}]}]; eine gemeinsame Achse in Mio. € */
function storyChart(title, series, ticks, mark) {
  const width = 620, height = 270, left = 66, right = 574, top = 24, bottom = 236;
  const {scroll, plot} = chartArea(title, width, height);
  plot.style.minWidth = '0'; // passt sich schmalen Bildschirmen an, Schriftgröße regelt styles.css
  const maps = series.map(s => new Map(s.points.map(p => [p.year, p.value / 1000])));
  const years = [...new Set(series.flatMap(s => s.points.map(p => p.year)))].sort((a, b) => a - b);
  const low = ticks[0], high = ticks.at(-1), slot = (right - left) / years.length;
  const x = year => left + slot * (years.indexOf(year) + .5);
  const y = value => bottom - (bottom - top) * (value - low) / (high - low);
  for (const tick of ticks) {
    plot.append(svg('line', {x1: left, x2: right, y1: y(tick), y2: y(tick), stroke: tick === 0 ? COLORS.axis : COLORS.grid}),
      svg('text', {x: left - 7, y: y(tick) + 4, 'text-anchor': 'end'}, num(tick)));
  }
  for (const year of years.filter(v => v % 4 === 0)) {
    plot.append(svg('text', {x: x(year), y: height - 12, 'text-anchor': 'middle'}, year));
  }
  if (mark) {
    plot.append(svg('line', {x1: x(mark.year), x2: x(mark.year), y1: top, y2: bottom, stroke: COLORS.axis, 'stroke-dasharray': '6 4', 'stroke-width': 1.5}),
      svg('text', {x: x(mark.year) - 6, y: top - 8, 'text-anchor': 'middle'}, mark.label));
  }
  const guide = svg('rect', {x: 0, y: top, width: slot, height: bottom - top, fill: COLORS.blue, opacity: 0});
  plot.append(guide);
  const bars = series.filter(s => s.kind === 'bar').length;
  let barIndex = 0;
  series.forEach((s, i) => {
    const values = maps[i];
    if (s.kind === 'bar') {
      const w = Math.min(20, (slot - 4) / bars - 1), offset = barIndex++ * (w + 2) - (bars * (w + 2) - 2) / 2;
      for (const [year, value] of values) {
        if (!value) continue;
        plot.append(svg('rect', {x: x(year) + offset, y: Math.min(y(value), y(0)), width: w, height: Math.abs(y(value) - y(0)), rx: 2, fill: s.color}));
      }
    } else {
      plot.append(svg('path', {d: [...values].map(([year, value], n) => (n ? 'L' : 'M') + x(year) + ' ' + y(value)).join(''),
        fill: 'none', stroke: s.color, 'stroke-width': 2, 'stroke-linejoin': 'round'}));
      const last = years.at(-1);
      for (const year of [years[0], last]) plot.append(svg('circle', {cx: x(year), cy: y(values.get(year)), r: 4.5, fill: s.color, stroke: '#fff', 'stroke-width': 2}));
      plot.append(svg('text', {x: right + 2, y: y(values.get(last)) - 8, 'text-anchor': 'middle'}, fmtVal(values.get(last), 1)));
    }
  });
  const readout = el('p', undefined, 'story-readout');
  let current = years.at(-1);
  const show = (year, active) => {
    current = year;
    guide.setAttribute('x', x(year) - slot / 2);
    guide.setAttribute('opacity', active ? .1 : 0);
    readout.replaceChildren(el('strong', String(year)));
    series.forEach((s, i) => {
      if (!maps[i].has(year)) return;
      const item = el('span'), key = el('i');
      key.style.backgroundColor = s.color;
      item.append(key, el('b', fmtVal(maps[i].get(year), 1) + ' Mio. €'), ' ' + s.label);
      readout.append(item);
    });
  };
  for (const year of years) {
    const hit = svg('rect', {x: x(year) - slot / 2, y: 0, width: slot, height, fill: 'transparent'});
    hit.addEventListener('pointerenter', () => show(year, true));
    hit.addEventListener('click', () => show(year, true));
    plot.append(hit);
  }
  plot.addEventListener('pointerleave', () => show(current, false));
  plot.setAttribute('tabindex', '0');
  plot.setAttribute('aria-label', title + '. Mit den Pfeiltasten Jahre wählen, alle Werte in der Wertetabelle.');
  readout.setAttribute('aria-live', 'polite');
  plot.addEventListener('keydown', event => {
    const step = {ArrowLeft: -1, ArrowRight: 1}[event.key];
    if (!step) return;
    event.preventDefault();
    show(years[Math.min(years.length - 1, Math.max(0, years.indexOf(current) + step))], true);
  });
  show(current, false);
  const box = el('div');
  if (series.length > 1) box.append(seriesLegend(series.map(s => [null, s.label, s.color])));
  box.append(el('p', 'Mio. €', 'story-unit'), scroll, readout);
  return box;
}

function storyPanel({title, lead, facts, chartNode, table}) {
  const article = el('article', undefined, 'story'), text = el('div');
  text.append(el('h3', title), el('p', lead, 'story-lead'));
  const list = el('ul');
  for (const fact of facts) {
    const li = el('li', fact.text);
    if (fact.quelle) li.append(' ', el('small', fact.quelle));
    list.append(li);
  }
  text.append(list);
  chartNode.append(table);
  article.append(text, chartNode);
  return article;
}

function renderZeitreihen(data) {
  const s = data.series, b = data.klinikum_bruecke, k = data.kontext;
  const {blue, gold, violet} = COLORS;
  const m = value => teurMio(value) + ' Mio. €';
  const first = rows => rows[0], last = rows => rows.at(-1);
  const at = (rows, year) => rows.find(p => p.year === year)?.value;
  const source = p => 'Bericht ' + p.bericht + ', PDF-S. ' + p.seite_pdf;
  const other = b.sonstige_veraenderung, quote = s.klinikum_eigenkapitalquote;
  const big = [...other].sort((p, q) => q.value - p.value).slice(0, 2).sort((p, q) => p.year - q.year);
  const grant = data.mobilo_zuschuss_stadt, loss = s.mobilo_verlustuebernahme;
  const debt = s.heag_bankverbindlichkeiten, equity = s.heag_eigenkapital;

  $('stadtwirtschaft-stories').replaceChildren(
    storyPanel({
      title: 'Klinikum Darmstadt GmbH: Verluste zehren das Eigenkapital auf',
      lead: 'Von 2009 bis ' + b.bis + ' summieren sich die Jahresergebnisse auf ' + m(b.summe_jahresergebnisse) +
        '. Das Eigenkapital fiel von ' + m(b.eigenkapital_anfang) + ' auf ' + m(b.eigenkapital_ende) + '.',
      facts: [
        {text: 'Die Eigenkapitalquote sank von ' + fmtVal(first(quote).value, 1) + ' % auf ' + fmtVal(last(quote).value, 1) + ' %.'},
        {text: 'Ohne weitere Zugänge wäre das Eigenkapital aufgebraucht: ' + m(b.summe_sonstige) + ' kamen neben den Ergebnissen hinzu, vor allem ' +
          big.map(p => p.year + ' (' + m(p.value) + ')').join(' und ') + '. Dieser Betrag ist berechnet. Woher die Zugänge stammen, erklären die Berichte nicht.'},
        ...k.klinikum,
        {text: 'Einzelabschluss der GmbH, nicht der Teilkonzern aus den Kacheln oben. 2008 war das Klinikum noch ein Eigenbetrieb.'}
      ],
      chartNode: storyChart('Klinikum Darmstadt GmbH: Jahresergebnis, sonstige Veränderung und Eigenkapital in Mio. Euro', [
        {label: 'Jahresergebnis', color: gold, kind: 'bar', points: s.klinikum_ergebnis},
        {label: 'sonstige Eigenkapitalveränderung (berechnet)', color: violet, kind: 'bar', points: other},
        {label: 'Eigenkapital am Jahresende', color: blue, kind: 'line', points: s.klinikum_eigenkapital}
      ], [-40, -20, 0, 20, 40, 60, 80]),
      table: valueTable('Klinikum Darmstadt GmbH (Mio. €)', ['Jahr', 'Jahresergebnis', 'Sonstige Veränderung (berechnet)', 'Eigenkapital', 'Eigenkapitalquote', 'Quelle'],
        s.klinikum_ergebnis.map((p, i) => [p.year, teurMio(p.value), teurMio(at(other, p.year)), teurMio(s.klinikum_eigenkapital[i].value), fmtVal(quote[i].value, 1) + ' %', source(p) + '/' + quote[i].seite_pdf]))
    }),
    storyPanel({
      title: 'HEAG mobilo: Bus und Bahn brauchen mehr als doppelt so viel Ausgleich',
      lead: 'Die Verlustübernahme stieg von ' + m(first(loss).value) + ' (' + first(loss).year + ') auf ' + m(last(loss).value) + ' (' + last(loss).year + ').',
      facts: [
        ...k.mobilo,
        {text: 'Die Stadt zahlte ' + grant.year + ' einen Zuschuss von ' + m(grant.value) + ' an HEAG mobilo. Er ist eine eigene Größe und darf nicht zur Verlustübernahme addiert werden.',
          quelle: 'Beteiligungsbericht ' + grant.bericht + ', PDF-S. ' + grant.seite_pdf}
      ],
      chartNode: storyChart('HEAG mobilo GmbH: Verlustübernahme in Mio. Euro', [
        {label: 'Verlustübernahme', color: blue, kind: 'bar', points: loss}], [0, 10, 20, 30, 40, 50]),
      table: valueTable('HEAG mobilo GmbH, Verlustübernahme (Mio. €)', ['Jahr', 'Verlustübernahme', 'Quelle'], loss.map(p => [p.year, teurMio(p.value), source(p)]))
    }),
    storyPanel({
      title: 'HEAG-Konzern: Bankschulden haben sich verdreifacht',
      lead: 'Die Bankverbindlichkeiten stiegen von ' + m(first(debt).value) + ' auf ' + m(last(debt).value) + '. Das Eigenkapital lag ' + last(equity).year +
        ' mit ' + m(last(equity).value) + ' noch unter dem Stand von ' + first(equity).year + ' (' + m(first(equity).value) + ').',
      facts: [
        ...k.heag,
        {text: 'Seit dem Tiefstand ' + equity.reduce((p, q) => q.value < p.value ? q : p).year + ' (' + m(Math.min(...equity.map(p => p.value))) + ') wächst das Eigenkapital wieder jedes Jahr.'}
      ],
      chartNode: storyChart('HEAG-Konzern: Bankverbindlichkeiten und Eigenkapital in Mio. Euro', [
        {label: 'Bankverbindlichkeiten', color: gold, kind: 'line', points: debt},
        {label: 'Eigenkapital', color: blue, kind: 'line', points: equity}
      ], [0, 300, 600, 900, 1200, 1500], {year: 2012, label: '2012: Rückkauf HSE-Anteil'}),
      table: valueTable('HEAG-Konzern (Mio. €)', ['Jahr', 'Bankverbindlichkeiten', 'Eigenkapital', 'Quelle'],
        debt.map((p, i) => [p.year, teurMio(p.value), teurMio(equity[i].value), source(p)]))
    }));
}

load('stadtwirtschaft/zeitreihen.json', parseZeitreihen).then(({data}) => renderZeitreihen(data)).catch(() => {
  $('stadtwirtschaft-stories').replaceChildren(el('p', 'Die Verläufe konnten nicht geladen werden.', 'empty'));
});

startStadtwirtschaft().catch(() => {
  sourceFailed('stadtwirtschaft');
  $('stadtwirtschaft-kpis').replaceChildren(el('p', 'Die Stadtwirtschaftskennzahlen konnten nicht geladen werden.', 'empty'));
});

startHaushalt().catch(() => {
  sourceFailed('haushalt');
  $('haushalt-kpis').replaceChildren(el('p', 'Die Haushaltskennzahlen konnten nicht geladen werden.', 'empty'));
});

/* ==================== KLIMA ==================== */
function parseKlima(text) {
  const data = JSON.parse(text);
  if (!data?.timestamp_utc || !data.temperature_kpis?.recent_10y_years?.length ||
      !['temperature_series', 'air_series', 'api_audit'].every(key => Array.isArray(data[key])) ||
      !['NO2', 'PM10', 'PM2.5', 'O3'].every(key => data.air_latest?.[key]?.stations)) {
    throw new Error('Ungültiger Klimaexport');
  }
  return data;
}

function klimaRating(label, ok) {
  return label + (ok == null ? ' ohne Bewertung' : ok ? ' eingehalten' : ' überschritten');
}

function renderKlimaCards(data) {
  const t = data.temperature_kpis, a = data.air_latest, years = t.recent_10y_years;
  const {warmest_year: warm, hottest_day: hot, coldest_day: cold} = t;
  const reading = (component, station) => num(a[component].stations[station]?.value);
  const road = a.NO2.stations['668'], ozone = a.O3.stations['629'];
  renderCards($('klima-kpis'), [
    ['Erwärmung vs. 1961–1990', (t.warming_delta_c > 0 ? '+' : '') + fmtVal(t.warming_delta_c, 2) + ' °C',
      years[0] + '–' + years.at(-1) + ' Ø ' + fmtVal(t.recent_10y_tmean, 2) + ' °C · Referenz Ø ' + fmtVal(t.ref_1961_1990_tmean, 2) + ' °C'],
    ['Wärmstes Jahr & Extreme', warm.year + ': ' + num(warm.tmean_c) + ' °C',
      'Heißester Tag ' + num(hot.tmax_c) + ' °C (' + hot.tmax_date + hot.year + ') · Kältester ' + num(cold.tmin_c) + ' °C (' + cold.year + ')'],
    ['Stickstoffdioxid NO₂ · ' + a.NO2.latest_year, reading('NO2', '668') + ' µg/m³',
      'Hügelstraße · Hintergrund ' + reading('NO2', '629') + ' µg/m³ · ' +
      klimaRating('EU (40)', road?.eu_ok) + ' · ' + klimaRating('WHO (' + a.NO2.who_threshold + ')', road?.who_ok)],
    ['Feinstaub PM2.5 / PM10', reading('PM2.5', '668') + ' / ' + reading('PM10', '668') + ' µg/m³',
      'Hügelstraße (' + a['PM2.5'].latest_year + ') · Hintergrund ' + reading('PM2.5', '629') + ' / ' + reading('PM10', '629') + ' µg/m³'],
    ['Ozon O₃ · ' + a.O3.latest_year, reading('O3', '629') + ' Tage > 120 µg/m³',
      '3-Jahresmittel: ' + fmtVal(ozone?.days_over_120_3y, 1) + ' Tage · ' + klimaRating('EU (≤ 25)', ozone?.eu_ok)]
  ]);
}

function renderKlimaCharts(data) {
  const air = [];
  for (const component of ['NO2', 'PM10', 'PM2.5']) {
    for (const [code, station] of [['DEHE001', 'Hintergrund'], ['DEHE040', 'Hügelstraße']]) {
      air.push([component + ' · ' + code + ' ' + station,
        data.air_series.filter(row => row.station_code === code && row.component === component && row.year >= 2010)]);
    }
  }
  const temperature = [['tmean_c', 'Jahresmittel'], ['tmax_c', 'Höchstwert'], ['tmin_c', 'Tiefstwert']]
    .map(([key, label]) => [label, data.temperature_series.map(row => ({year: row.year, value: row[key]}))]);
  // Luft: Farbe = Schadstoff, gestrichelt = Hintergrundstation; Temperatur: eine Farbe je Reihe.
  const {blue, gold, violet} = COLORS;
  const airStyles = [blue, blue, gold, gold, violet, violet].map((color, i) => [color, i % 2 === 0]);
  const temperatureStyles = [blue, gold, violet].map(color => [color, false]);
  $('klima-charts').replaceChildren();
  for (const [title, groups, styles] of [['Luftqualität Darmstadt (µg/m³)', air, airStyles], ['Lufttemperatur Darmstadt (°C)', temperature, temperatureStyles]]) {
    const panel = el('section', undefined, 'panel');
    $('klima-charts').append(panel);
    panel.append(el('h3', title));
    const points = groups.flatMap(([, rows]) => rows).filter(row => Number.isFinite(row.value));
    if (!points.length) {
      panel.append(el('p', 'Keine Jahreswerte verfügbar.'));
      continue;
    }
    const first = Math.min(...points.map(p => p.year)), last = Math.max(...points.map(p => p.year));
    const low = Math.min(0, ...points.map(p => p.value)), high = Math.max(0, ...points.map(p => p.value));
    const x = year => 46 + 486 * (year - first) / (last - first || 1);
    const y = value => 178 - 158 * (value - low) / (high - low || 1);
    const {scroll, plot} = chartArea(title, 560, 210);
    for (const tick of new Set([low, 0, high])) {
      plot.append(svg('line', {x1: 46, x2: 532, y1: y(tick), y2: y(tick), stroke: COLORS.grid}),
        svg('text', {x: 41, y: y(tick) + 4, 'text-anchor': 'end'}, num(tick)));
    }
    const years = Array.from({length: last - first + 1}, (_, i) => first + i);
    for (const year of years.filter(v => v === first || v === last || (v % 5 === 0 && v - first > 4 && last - v >= 4))) {
      plot.append(svg('text', {x: x(year), y: 201, 'text-anchor': 'middle'}, year));
    }
    const series = groups.map(([label, rows], i) => {
      const [color, dashed] = styles[i];
      const values = new Map(rows.map(p => [p.year, p.value]));
      let path = '';
      for (const year of years) {
        const value = values.get(year);
        if (!Number.isFinite(value)) continue;
        path += (Number.isFinite(values.get(year - 1)) ? 'L' : 'M') + x(year) + ' ' + y(value);
        plot.append(svg('circle', {cx: x(year), cy: y(value), r: 2, fill: color}));
      }
      plot.append(svg('path', {d: path, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-dasharray': dashed ? '5 4' : 'none'}));
      return [values, label, color, dashed];
    });
    const labels = series.map(([, label]) => label);
    panel.append(seriesLegend(series), scroll, valueTable(title, ['Jahr', ...labels],
      years.map(year => [year, ...series.map(([values]) => num(values.get(year)))])));
  }
}

/* Kopfgrafik: Abweichung jedes Jahres vom Mittel 1961–1990 (wärmer = Gold, kühler = Hellblau). */
function renderHeaderChart(data) {
  const rows = data.temperature_series.filter(r => Number.isFinite(r.tmean_c));
  const reference = rows.filter(r => r.year >= 1961 && r.year <= 1990);
  if (rows.length < 40 || reference.length < 30) return;
  const mean = reference.reduce((sum, r) => sum + r.tmean_c, 0) / reference.length;
  const values = rows.map(r => r.tmean_c - mean);
  const high = Math.max(...values, 0), low = Math.min(...values, 0);
  const width = 330, height = 96, slot = width / rows.length, scale = height / (high - low);
  const caption = 'Jahrestemperatur in Darmstadt ' + rows[0].year + '–' + rows.at(-1).year + ', Abweichung vom Mittel 1961–1990';
  const plot = svg('svg', {viewBox: '0 0 ' + width + ' ' + height, role: 'img',
    'aria-label': caption + ': von ' + fmtVal(low, 1) + ' bis +' + fmtVal(high, 1) + ' °C'});
  values.forEach((value, i) => plot.append(svg('rect', {x: i * slot, width: slot - 1.4, height: Math.abs(value) * scale,
    y: (high - Math.max(value, 0)) * scale, class: value > 0 ? 'warm' : 'cool'})));
  $('header-chart').replaceChildren(plot, el('figcaption', caption));
  $('header-chart').hidden = false;
}

function initKlima(data) {
  renderHeaderChart(data);
  $('klima-air-table').replaceChildren();
  for (const [component, info] of Object.entries(data.air_latest)) {
    for (const row of Object.values(info.stations)) {
      const tr = el('tr'), ozone = component === 'O3';
      for (const cell of [component, row.station_code + ' · ' + row.station_name, row.year,
        num(row.value) + ' ' + info.unit,
        num(info.eu_threshold) + ' ' + info.unit + (ozone ? ' (3-Jahresmittel: ' + fmtVal(row.days_over_120_3y, 1) + ')' : ''),
        ozone ? 'keine Bewertung (WHO: 100 µg/m³ als 8-h-Mittel, nicht prüfbar)' : num(info.who_threshold) + ' ' + info.unit]) tr.append(el('td', cell));
      const rating = el('td');
      for (const [label, ok] of [['EU', row.eu_ok], ['WHO', row.who_ok]]) {
        if (ozone && label === 'WHO') continue;
        // Farbe nur für rechtlich verbindliche EU-Werte; WHO-Richtwerte sind eine Empfehlung.
        rating.append(el('span', klimaRating(label, ok), 'badge' + (label !== 'EU' || ok == null ? ' neutral' : ok ? ' ok' : ' bad')));
      }
      tr.append(rating);
      $('klima-air-table').append(tr);
    }
  }
  $('klima-audit-table').replaceChildren();
  for (const row of data.api_audit) {
    const tr = el('tr'), coverage = el('td');
    if (row.access_status === 'open_zip_inventory') {
      for (const [year, entry] of Object.entries(row.coverage)) {
        coverage.append(el('div', year + ': ' + (entry.status === 'ok' ? num(entry.zip_count) + ' ZIPs' : 'Abruffehler')));
      }
    } else {
      coverage.textContent = Array.isArray(row.coverage) ? row.coverage.join('–') : row.coverage;
    }
    const statusBadge = el('span', row.access_status, 'badge ' + (row.access_status === 'no_open_api' ? 'bad' : 'ok'));
    const statusCell = el('td');
    statusCell.append(statusBadge);
    tr.append(el('td', row.source), statusCell, coverage, el('td', row.sdg_relevance.join(', ')), el('td', row.finding));
    $('klima-audit-table').append(tr);
  }
}

async function startKlima() {
  const {base, data} = await load('klima/kpi_summary.json', parseKlima);
  state.klima = data;
  renderKlimaCards(data);
  renderKlimaCharts(data);
  initKlima(data);
  $('klima-run').textContent = $('klima-export').textContent = date(data.timestamp_utc);
  setSource('klima', base, true);
  renderExecutiveOverview();
}
startKlima().catch(() => {
  sourceFailed('klima');
  $('klima-kpis').replaceChildren(el('p', 'Die Klimakennzahlen konnten nicht geladen werden.', 'empty'));
});
