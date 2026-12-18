'use strict';

const $ = id => document.getElementById(id);
const dash = '–';
const num = value => Number.isFinite(value) ? value.toLocaleString('de-DE') : dash;
const percent = value => Number.isFinite(value)
  ? value.toLocaleString('de-DE', {style: 'percent', maximumFractionDigits: 1}) : dash;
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
  ok: 'Verfügbar', no_slots: 'Keine Termine', error: 'Ohne Vorschau (error)',
  blocked: 'Gesperrt (blocked)', unmeasured: 'Unbemessen'
}));
const live = 'https://raw.githubusercontent.com/FreDJ1996/darmstadt-kommunaldaten/main/data/';
const local = ['./data/'];
const onPages = window.location.hostname.endsWith('.github.io');
if (!onPages && window.location.pathname.includes('/site/')) local.push('../data/');
const preference = new URLSearchParams(window.location.search).get('source');
const liveFirst = preference === 'live' || (preference !== 'local' && onPages);
const bases = liveFirst ? [live, ...local] : [...local, live];
const tabs = ['termine', 'maengelmelder', 'ris', 'presse', 'sdg', 'haushalt', 'klima', 'roadmap'];
const tabButton = id => $((id === 'termine' || id === 'maengelmelder') ? id : 'tab-' + id);
const sourcePrefix = {termine: '', maengelmelder: 'report-', ris: 'ris-', presse: 'presse-', sdg: 'sdg-', haushalt: 'haushalt-', klima: 'klima-'};
const tabDataDir = {termine: 'termine', maengelmelder: 'maengelmelder', ris: 'ris', presse: 'presse_kpi', sdg: 'sdg', haushalt: 'haushalt', klima: 'klima'};

function selectTab(selected, updateUrl) {
  for (const id of tabs) {
    const active = id === selected;
    tabButton(id).setAttribute('aria-selected', String(active));
    tabButton(id).tabIndex = active ? 0 : -1;
    $('panel-' + id).hidden = !active;
  }
  if (updateUrl) {
    const url = new URL(window.location.href);
    url.hash = selected;
    url.searchParams.set('tab', selected);
    window.history.replaceState(null, '', url);
  }
}
function tabFromUrl() {
  const url = new URL(window.location.href);
  const hash = url.hash.slice(1);
  if (hash === 'dienste') return 'termine';
  if (tabs.includes(hash)) return hash;
  return tabs.includes(url.searchParams.get('tab')) ? url.searchParams.get('tab') : 'termine';
}
function setSource(tab, base, loaded) {
  const prefix = sourcePrefix[tab];
  const toggle = new URL(window.location.href);
  toggle.hash = tab;
  toggle.searchParams.set('tab', tab);
  toggle.searchParams.set('source', base === live ? 'local' : 'live');
  $(prefix + 'switch').href = toggle.href;
  $(prefix + 'switch').textContent = base === live ? 'Lokal laden' : 'Live laden';
  if (loaded) {
    const raw = $(prefix + 'raw');
    raw.href = base + (tabDataDir[tab] ?? tab) + '/kpi_summary.json';
    raw.removeAttribute('aria-disabled');
    $(prefix + 'source').textContent = base === live ? 'Live (GitHub main)' : 'Lokal';
  }
}
function sourceFailed(tab) {
  const prefix = sourcePrefix[tab];
  $(prefix + 'source').textContent = 'Daten nicht verfügbar';
  const links = [$(prefix + 'raw')];
  if (tab === 'sdg') links.push($('sdg-catalog'));
  for (const link of links) {
    link.removeAttribute('href');
    link.setAttribute('aria-disabled', 'true');
  }
}
for (const [index, id] of tabs.entries()) {
  if (Object.hasOwn(sourcePrefix, id)) {
    setSource(id, bases[0], false);
    const sourceSwitch = $(sourcePrefix[id] + 'switch');
    sourceSwitch.onclick = event => {
      const target = new URL(sourceSwitch.href);
      const current = window.location;
      if (target.origin === current.origin && target.pathname === current.pathname && target.search === current.search) {
        event.preventDefault();
        window.history.replaceState(null, '', target);
        current.reload();
      }
    };
  }
  tabButton(id).onclick = () => selectTab(id, true);
  tabButton(id).onkeydown = event => {
    const targets = {Home: 0, End: tabs.length - 1, ArrowLeft: (index + tabs.length - 1) % tabs.length,
      ArrowRight: (index + 1) % tabs.length};
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    const next = tabs[targets[event.key]];
    selectTab(next, true);
    tabButton(next).focus();
  };
}
function showTabFromUrl() {
  selectTab(tabFromUrl(), false);
  if (window.location.hash === '#dienste') $('dienste').scrollIntoView();
}
showTabFromUrl();
window.addEventListener('hashchange', () => {
  const hash = window.location.hash.slice(1);
  if (!hash || hash === 'dienste' || tabs.includes(hash)) showTabFromUrl();
});

async function load(file, parse, candidates = bases) {
  for (const base of candidates) {
    try {
      const response = await fetch(base + file, {signal: AbortSignal.timeout(12000)});
      if (response.ok) return {base, data: parse(await response.text())};
    } catch { /* Try the next source on network or parse failure. */ }
  }
  throw new Error(file);
}

let services = [];
let sortKey = 'office';
let direction = 1;
const columns = [
  ['office', 'Amt'], ['service_name', 'Dienst'], ['status', 'Status'],
  ['next_available_date', 'Nächster Termin'], ['days_until_next', 'Wartezeit (Tage)'],
  ['median_days_until_next', 'Hist. Median'], ['p90_days_until_next', 'Hist. P90'], ['location', 'Standort']
];
function compareValues(x, y, direction) {
  if (x == null || y == null) return Number(x == null) - Number(y == null);
  return direction * (typeof x === 'number' ? x - y : collator.compare(x, y));
}
function renderTable() {
  const query = $('search').value.trim().toLocaleLowerCase('de');
  const rows = services.filter(s =>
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
  $('count').textContent = rows.length + ' von ' + services.length + ' Diensten';
  markSort($('columns'), columns, sortKey, direction);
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
  for (const [key, label] of columns) {
    const th = el('th'), button = el('button', label);
    const arrow = el('span');
    arrow.setAttribute('aria-hidden', 'true');
    button.append(arrow);
    button.onclick = () => onSort(key);
    th.append(button);
    header.append(th);
  }
}
function initControls() {
  for (const [key, label] of statusLabels) option($('status'), key, label);
  sortHeaders($('columns'), columns, key => {
    direction = key === sortKey ? -direction : 1;
    sortKey = key;
    renderTable();
  });
  $('filters').oninput = renderTable;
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
  const items = [
    ['Median-Wartezeit', num(o.latest_median_days_until_next),
      'Tage · historischer Median ' + num(o.all_ok_median_days_until_next),
      targetBadge(o.latest_median_days_until_next, 14, 'Tage')],
    ['P90-Wartezeit', num(o.latest_p90_days_until_next), 'Tage bis zum nächsten Termin'],
    ['Erreichbare Dienste', current.ok + ' / ' + services.length, current.no_slots + ' ausdrücklich ausgebucht'],
    ['0-Termine-Quote¹', percent(o.zero_slots_rate), 'Über alle Messläufe'],
    ['Ohne Vorschau', num(current.error), num(o.error_count) + ' Fehlermessungen insgesamt'],
    ['Gesperrt', num(current.blocked), num(o.blocked_count) + ' gesperrte Messungen insgesamt']
  ];
  renderCards($('kpis'), items);
}
function targetBadge(value, limit, unit, note = '') {
  const suffix = note ? ' · ' + note : '';
  if (!Number.isFinite(value)) return {text: 'Ziel ≤ ' + num(limit) + ' ' + unit + ' · offen' + suffix, state: ''};
  const ok = value <= limit;
  return {
    text: 'Ziel ≤ ' + num(limit) + ' ' + unit + ' · ' + (ok ? 'im Ziel' : 'über Ziel') + suffix,
    state: ok ? 'ok' : (value <= limit * 1.5 ? 'warn' : 'bad')
  };
}
function renderCards(container, items) {
  for (const [label, value, hint, badge] of items) {
    const card = el('article', undefined, 'card');
    card.append(el('h3', label), el('strong', value), el('small', hint));
    if (badge) card.append(el('span', badge.text, 'badge target' + (badge.state ? ' ' + badge.state : '')));
    container.append(card);
  }
}
function renderOffices(data) {
  const names = [...new Set([...Object.keys(data), ...services.map(s => s.office).filter(Boolean)])].sort(collator.compare);
  const max = names.reduce((m, k) => Math.max(m, data[k]?.latest_median_days_until_next ?? 0), 1);
  $('offices').replaceChildren();
  $('office').length = 1;
  for (const name of names) {
    option($('office'), name, name);
    const office = data[name] ?? {}, median = office.latest_median_days_until_next;
    const tr = el('tr'), th = el('th'), button = el('button', name, 'office-link');
    button.onclick = () => {
      $('office').value = name;
      renderTable();
      $('dienste').scrollIntoView();
      $('office').focus({preventScroll: true});
    };
    th.append(button);
    const cell = el('td');
    const bar = svg('svg', {class: 'meter', viewBox: '0 0 70 7', 'aria-hidden': 'true'});
    bar.append(svg('rect', {width: 70, height: 7, fill: '#e4eeea', rx: 3}));
    if (Number.isFinite(median)) bar.append(svg('rect', {width: 70 * median / max, height: 7, fill: '#298371', rx: 3}));
    cell.append(bar, num(median));
    tr.append(th, cell, el('td', num(office.latest_p90_days_until_next)), el('td', percent(office.zero_slots_rate)));
    const totals = counts(services.filter(s => s.office === name));
    for (const key of statusLabels.keys()) tr.append(el('td', num(totals[key])));
    $('offices').append(tr);
  }
}
function chart(label) {
  return svg('svg', {class: 'chart', viewBox: '0 0 540 156', role: 'img', 'aria-label': label});
}
function grid(plot, max) {
  for (const [y, value] of [[22, max], [118, 0]]) {
    plot.append(svg('line', {x1: 30, x2: 524, y1: y, y2: y, stroke: '#d8e2de'}),
      svg('text', {x: 24, y: y + 4, 'text-anchor': 'end'}, num(value)));
  }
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
function renderHours(profile) {
  const plot = chart('Median-Wartezeit je Stunde von 00 bis 23 Uhr');
  const hours = Array.from({length: 24}, (_, h) => profile[h] ?? {});
  const max = Math.max(1, ...hours.map(h => h.median_days_until_next ?? 0));
  grid(plot, max);
  hours.forEach((h, i) => {
    const val = h.median_days_until_next, x = 33 + i * 20.5;
    const label = String(i).padStart(2, '0');
    const group = svg('g', {});
    group.append(svg('title', {}, label + ' Uhr · ' + num(h.measurements) + ' Messungen · Median ' + num(val) + ' Tage · 0-Termine-Quote ' + percent(h.zero_slots_rate)),
      svg('rect', {x, y: 8, width: 18, height: 135, fill: 'transparent'}));
    if (Number.isFinite(val)) {
      const height = Math.max(2, val / max * 96);
      group.append(svg('rect', {x, y: 118 - height, width: 13, height, rx: 2, fill: '#237f72'}));
    } else group.append(svg('text', {x: x + 1, y: 114}, dash));
    group.append(svg('text', {x: x + 6, y: 140, 'text-anchor': 'middle'}, label));
    plot.append(group);
  });
  $('hourly').append(plot, el('p', '–  Kein auswertbarer Termin in dieser Stunde', 'caption'),
    valueTable('Tageszeit-Profil', ['Stunde', 'Messungen', 'Median (Tage)', '0-Termine-Quote'],
      hours.map((h, i) => [String(i).padStart(2, '0'), num(h.measurements), num(h.median_days_until_next), percent(h.zero_slots_rate)])));
}
function median(values) {
  if (!values.length) return null;
  values.sort((a, b) => a - b);
  const mid = Math.floor(values.length / 2);
  return values.length % 2 ? values[mid] : (values[mid - 1] + values[mid]) / 2;
}
function parseHistory(text, expectRecords) {
  const records = [];
  let skippedLines = 0;
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) continue;
    let row;
    try { row = JSON.parse(line); } catch { /* Count malformed rows below. */ }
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
    runs.map(r => [date(r.time), num(r.count), num(r.value)]));
  if (runs.length < 2) {
    const r = runs[0];
    const state = el('div', undefined, 'empty');
    state.append(el('strong', r ? 'Erster Messlauf erfasst' : 'Noch kein Messlauf erfasst'));
    if (r) state.append(el('div', date(r.time) + ' · ' + num(r.count) + ' Messungen · Median ' + num(r.value) + ' Tage'));
    box.append(state, el('p', schedule, 'caption'));
    if (r) box.append(table);
    return;
  }
  const plot = chart('Median je Messlauf in chronologischer Reihenfolge');
  const max = runs.reduce((m, r) => Math.max(m, r.value ?? 0), 1);
  grid(plot, max);
  let previous;
  runs.forEach((r, i) => {
    if (r.value == null) { previous = undefined; return; }
    const span = runs.at(-1).time - runs[0].time;
    const x = 33 + 485 * (span ? (r.time - runs[0].time) / span : i / (runs.length - 1));
    const y = 118 - 96 * r.value / max;
    if (previous) plot.append(svg('line', {x1: previous.x, y1: previous.y, x2: x, y2: y, stroke: '#237f72', 'stroke-width': 2}));
    const dot = svg('circle', {cx: x, cy: y, r: 3, fill: '#116a5d'});
    dot.append(svg('title', {}, date(r.time) + ' · Median ' + num(r.value) + ' Tage'));
    plot.append(dot);
    previous = {x, y};
  });
  plot.append(svg('text', {x: 30, y: 140}, date(runs[0].time)),
    svg('text', {x: 524, y: 140, 'text-anchor': 'end'}, date(runs.at(-1).time)));
  box.append(plot, el('p', num(runs.filter(r => r.value != null).length) + ' von ' + num(runs.length) + ' Läufen mit auswertbarer Wartezeit', 'caption'), table);
}
async function start() {
  const {data: summary, base} = await load('termine/kpi_summary.json', JSON.parse);
  const candidates = [base, ...bases.filter(b => b !== base)];
  $('stand').textContent = summary.snapshot_count > 0 ? date(summary.date_range?.max_timestamp_local) : dash;
  $('export').textContent = date(summary.generated_at_local);
  $('runs').textContent = num(summary.run_count);
  $('measurements').textContent = num(summary.snapshot_count);
  setSource('termine', base, true);
  const byService = Object.entries(summary.by_service ?? {});
  function updateServices(metadata) {
    services = byService.map(([slug, values]) => {
      const info = metadata.get(slug) ?? {};
      return {...values, service_slug: slug, office: values.office?.trim() || info.office?.trim() || 'Unbekannt',
        service_name: values.service_name?.trim() || info.service_name?.trim() || 'Unbekannt'};
    });
    const selected = $('office').value;
    renderOffices(summary.by_office ?? {});
    $('office').value = selected;
    renderTable();
  }
  initControls();
  updateServices(new Map());
  renderOverview(summary);
  renderHours(summary.hourly_profile ?? {});
  const catalog = load('termine/services.json', body => {
    const rows = JSON.parse(body);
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
start().catch(() => {
  sourceFailed('termine');
  $('history').textContent = 'Die KPI-Zusammenfassung konnte nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.';
});

const decimal = value => Number.isFinite(value)
  ? value.toLocaleString('de-DE', {minimumFractionDigits: 1, maximumFractionDigits: 1}) : dash;
function openCount(row) {
  return Number.isFinite(row.open_count) && Number.isFinite(row.in_progress_count)
    ? row.open_count + row.in_progress_count : null;
}
const DARMSTADT_POP = 169948;
function reportOverview(summary) {
  const o = summary.overview ?? {};
  const status = [num(o.open_count) + ' ungeprüft', num(o.in_progress_count) + ' in Bearbeitung'];
  for (const [key, label] of [['other_count', 'sonstige'], ['rejected_count', 'abgelehnt'], ['archived_count', 'archiviert']]) {
    if (o[key] > 0) status.push(num(o[key]) + ' ' + label);
  }
  if (o.archived_count > 0) status.push('inkl. Archiv');
  if (o.archived_count === 0) status.push('alle im Portal sichtbar');
  const sample = num(o.resolution_sample_count) + ' von ' + num(o.resolved_count) + ' gelösten Meldungen mit auswertbarer Dauer. '
    + num(o.details_fetched_count) + ' Meldungen mit Detaildaten, ' + num(o.resolved_undated_count) + ' gelöste Meldungen ohne Abschlussdatum im Backfill.';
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
    ['Meldungen gesamt', num(summary.report_count), num(o.resolved_count) + ' gelöst'],
    ['Lösungsquote', percent(o.resolution_rate), 'Anteil gelöster Meldungen am Gesamtbestand'],
    ['Zuletzt offen / in Bearbeitung', num(openCount(o)), status.join(' · ')],
    ['Aktiver Rückstand', num(o.open_gt_30d) + ' > 30 Tage', num(o.open_gt_90d) + ' > 90 Tage · ' + num(o.open_gt_180d) + ' > 180 Tage'],
    ['Bearbeitungsdauer', decimal(o.median_resolution_days) + ' Tage', 'Median · P90 ' + decimal(o.p90_resolution_days) + ' Tage. ' + sample,
      targetBadge(o.median_resolution_days, 5, 'Tage')],
    ['Meldungen / 1.000 EW (Monat)', decimal(per1000Latest),
      (latestMonth ? latestMonth[0] + ' (' + num(latestMonth[1].created_count) + ' Eingänge) · Ø 12M: ' + decimal(per1000Avg) + ' · Basis ' + num(DARMSTADT_POP) + ' EW' : 'Keine Monatsdaten')],
    ['Gehweg- & Radweg-Oberflächenschäden', Number.isFinite(surfaceMedian) ? decimal(surfaceMedian) + ' Tage' : dash,
      num(surfaceCount) + ' Meldungen (' + num(surfaceOpen) + ' offen) · Stichprobe ' + num(surfaceSample),
      targetBadge(surfaceMedian, 3, 'Tage', surfaceSample > 0 && surfaceSample < 10 ? 'kleine Stichprobe' : '')]
  ]);
}

const monthSeries = [
  ['created_count', 'Eingang', '#17695f'],
  ['open_still_count', 'Noch offen', '#b06318'],
  ['resolved_count', 'Datierte Erledigungen', '#5267a0']
];
function chartArea(label, width, height) {
  const scroll = el('div', undefined, 'scroll');
  const plot = svg('svg', {class: 'report-chart', viewBox: '0 0 ' + width + ' ' + height,
    role: 'img', 'aria-label': label});
  plot.style.minWidth = width + 'px';
  plot.style.maxWidth = width + 'px';
  scroll.append(plot);
  return {scroll, plot};
}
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
    plot.append(svg('line', {x1: 40, x2: width, y1: y, y2: y, stroke: '#c4d1cb'}),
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
  const legend = el('p', undefined, 'legend');
  for (const [, label, color] of monthSeries) {
    const item = el('span'), swatch = el('i');
    swatch.style.backgroundColor = color;
    item.append(swatch, label);
    legend.append(item);
  }
  $('month-chart').replaceChildren(legend, scroll, valueTable('Monatsverlauf',
    ['Monat', ...monthSeries.map(([, label]) => label)],
    rows.map(([month, row]) => [month, ...monthSeries.map(([key]) => num(row[key]))])));
}
function renderDistricts(data) {
  const rows = Object.entries(data).sort(([a, x], [b, y]) =>
    compareValues(x.report_count, y.report_count, -1) || collator.compare(a, b));
  if (!rows.length) {
    $('district-chart').replaceChildren(el('p', 'Keine Stadtteildaten vorhanden.', 'empty'));
    return;
  }
  const {scroll, plot} = chartArea('Meldungen, Lösungsquote und aktiver Rückstand je Stadtteil', 700, 40 + rows.length * 30);
  const headers = ['Stadtteil', 'Meldungen', 'Lösungsquote', '> 90 Tage'];
  [8, 205, 494, 605].forEach((x, i) => plot.append(svg('text', {x, y: 18, 'font-weight': 700}, headers[i])));
  const max = Math.max(1, ...rows.map(([, row]) => row.report_count ?? 0));
  const values = rows.map(([district, row], index) => {
    const y = 44 + index * 30;
    const cells = [district, num(row.report_count), percent(row.resolution_rate), num(row.open_gt_90d)];
    const bar = svg('rect', {x: 205, y: y - 12, height: 15, width: 200 * (row.report_count ?? 0) / max,
      fill: district === 'Unbekannt' ? '#717979' : '#237f72'});
    bar.append(svg('title', {}, district + ' · ' + cells[1] + ' Meldungen'));
    plot.append(bar);
    [8, 415, 494, 605].forEach((x, i) => plot.append(svg('text', {x, y}, cells[i])));
    return cells;
  });
  $('district-chart').replaceChildren(scroll, valueTable('Stadtteile', headers, values));
}
function initCategories(data) {
  const fields = [['name', 'Kategorie'], ['report_count', 'Meldungen'], ['active', 'Offen / In Bearb.'],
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
      for (const [field] of fields) {
        let value = num(row[field]);
        if (field === 'name') value = row.name;
        if (field === 'active') value = num(row.open_count) + ' / ' + num(row.in_progress_count);
        if (field === 'resolution_rate') value = percent(row[field]);
        if (field.endsWith('_days')) value = decimal(row[field]);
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
  const range = data.date_range ?? {};
  $('report-run').textContent = date(range.last_run_local);
  $('report-period').textContent = date(range.min_created_date, fmtDate) + ' bis ' + date(range.max_created_date, fmtDate);
  $('report-export').textContent = date(data.generated_at_local);
  setSource('maengelmelder', base, true);
  reportOverview(data);
  const updateMonths = () => renderMonths(data.by_month ?? {}, range.last_run_local);
  $('month-range').onchange = updateMonths;
  updateMonths();
  renderDistricts(data.by_district ?? {});
  initCategories(data.by_category ?? {});
}
startReports().catch(() => {
  sourceFailed('maengelmelder');
  $('report-kpis').replaceChildren(el('p', 'Die Mängelmelder-Kennzahlen konnten nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.', 'empty'));
});

const motionStatuses = new Map(Object.entries({
  open: 'Offen', referred: 'Verwiesen', decided_adopted: 'Angenommen', decided_rejected: 'Abgelehnt',
  reported_done: 'Erledigt', withdrawn: 'Zurückgezogen', unknown: 'Unklar'
}));
const motionTypes = new Map([['antrag', 'Antrag'], ['pruefauftrag', 'Prüfauftrag']]);

function renderRisCards(inquiries, motions) {
  function inquiryCard(label, row, showOpen, limitDays) {
    return [label, num(row?.median_answer_days) + ' Tage',
      'Median · P90 ' + num(row?.p90_answer_days) + ' Tage · ' + percent(row?.on_time_rate) + ' fristgerecht · ' +
      num(row?.answered_count) + ' von ' + num(row?.total) + ' beantwortet · ' +
      num(row?.overdue_open_count) + ' offen und überfällig' + (showOpen ? ' · ' + num(row?.open_count) + ' insgesamt offen' : ''),
      targetBadge(row?.median_answer_days, limitDays, 'Tage')];
  }
  renderCards($('ris-kpis'), [
    inquiryCard('Kleine Anfragen · § 23 GO Stavo · 21 Tage', inquiries.kleine_anfragen, false, 21),
    inquiryCard('Große Anfragen · § 21 GO Stavo · 28 Tage', inquiries.grosse_anfragen, true, 28),
    ['Anträge und Prüfaufträge', num(motions.total), num(motions.antraege_total) + ' Anträge · ' +
      num(motions.pruefauftraege_total) + ' Prüfaufträge · ' + num(motions.with_followup_report_count) +
      ' mit Folgebericht · ' + num(motions.by_motion_status?.withdrawn) + ' zurückgezogen'],
    ['Offener Rückstand', num(motions.open_motions_total), [90, 180, 365].map(days =>
      num(motions['open_or_referred_gt_' + days + 'd']) + ' älter als ' + days + ' Tage').join(' · ')]
  ]);
}

function renderRisYears(byYear) {
  const years = Object.entries(byYear).sort(([a], [b]) => collator.compare(a, b));
  const box = $('ris-years');
  if (!years.length) {
    box.replaceChildren(el('p', 'Keine Jahresdaten zu Antwortzeiten vorhanden.', 'empty'));
    return;
  }
  const headers = ['Jahr', 'Median (Tage)', 'P90 (Tage)', 'Anfragen', 'Datierte Antworten', 'Verspätete Antworten', 'Fristgerecht'];
  const width = Math.max(280, 50 + years.length * 62);
  const {plot, scroll} = chartArea('Median und P90 in Tagen je Eingangsjahr', width, 180);
  const max = Math.max(1, ...years.flatMap(([, r]) => [r?.median_answer_days ?? 0, r?.p90_answer_days ?? 0]));
  for (const [y, tick] of [[24, max], [144, 0]]) {
    plot.append(svg('line', {x1: 40, x2: width, y1: y, y2: y, stroke: '#c4d1cb'}),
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
        group.append(svg('rect', {x: left, y: 144 - height, width: 17, height, fill: j ? '#b06318' : '#17695f'}));
        if (value === 0) group.append(svg('text', {x: left, y: 140}, '0'));
      }
    });
    group.append(svg('text', {x: x + 17, y: 166, 'text-anchor': 'middle'}, year));
    plot.append(group);
    return values;
  });
  box.replaceChildren(el('p', 'Grün (links): Median · Ocker (rechts): P90', 'caption'), scroll,
    valueTable('Antwortzeiten nach Eingangsjahr', headers, rows));
}

function renderMotionStatuses(status) {
  const {plot, scroll} = chartArea('Anzahl der Vorlagen je Status', 355, motionStatuses.size * 28);
  const max = Math.max(1, ...[...motionStatuses.keys()].map(key => status[key] ?? 0));
  const rows = [];
  for (const [key, label] of motionStatuses) {
    const count = status[key], y = rows.length * 28 + 19;
    plot.append(svg('text', {x: 3, y}, label), svg('text', {x: 305, y}, num(count)));
    if (Number.isFinite(count)) plot.append(svg('rect', {x: 116, y: y - 12, width: 180 * count / max, height: 13, fill: '#237f72'}));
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
  let key = 'date', order = 1;
  function render() {
    const status = $('ris-status').value, category = $('ris-category').value;
    const query = $('ris-search').value.trim().toLocaleLowerCase('de');
    const rows = all.filter(row => (!status || row.motion_status === status) && (!category || row.category === category) &&
      [row.paper, row.origin].some(value => (value ?? '').toLocaleLowerCase('de').includes(query)));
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
  $('ris-filters').oninput = render;
  $('ris-filters').onreset = () => setTimeout(render, 0);
  $('ris-filters').onsubmit = event => event.preventDefault();
  render();
}

function parseRis(text) {
  const data = JSON.parse(text);
  // JSON.parse produces only plain objects, arrays and primitive values.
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
}
startRis().catch(() => {
  sourceFailed('ris');
  $('ris-kpis').replaceChildren(el('p', 'Die RIS-Kennzahlen konnten nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.', 'empty'));
});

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
  const o = summary.overview ?? {};
  const range = summary.date_range ?? {};
  const periodHint = (range.min_date && range.max_date)
    ? date(range.min_date, fmtDate) + ' – ' + date(range.max_date, fmtDate) : 'Noch kein Zeitraum';
  renderCards($('presse-kpis'), [
    ['Erfasste Artikel', num(summary.article_count), periodHint],
    ['Mit Dezernent:in / OB', num(o.articles_with_any_dezernent),
      percent(summary.article_count ? o.articles_with_any_dezernent / summary.article_count : null) + ' aller Artikel'],
    ['OB-Anteil (Dezernenten-Artikel)', percent(o.ob_share_of_dezernent_articles),
      num(o.ob_articles) + ' OB-Artikel · ' + num(o.non_ob_articles) + ' mit übrigen Dezernent:innen'],
    ['OB-Exklusiv-Artikel', num(o.ob_exclusive_articles),
      num(o.non_ob_exclusive_articles) + ' exklusiv übrige · ' + num(o.both_ob_and_non_ob_articles) + ' gemeinsam']
  ]);
}

const pressePersonSeries = [
  ['articles_mentioned', 'Nennungen', '#17695f'],
  ['articles_quoted', 'Zitate', '#b06318'],
  ['exclusive_articles', 'Exklusiv', '#5267a0']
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

function seriesLegend(series) {
  const legend = el('p', undefined, 'legend');
  for (const [, label, color] of series) {
    const item = el('span'), swatch = el('i');
    swatch.style.backgroundColor = color;
    item.append(swatch, label);
    legend.append(item);
  }
  return legend;
}

const obSeries = [
  ['ob_articles', 'OB', '#17695f'],
  ['non_ob_articles', 'Übrige Dezernent:innen', '#5267a0']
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
    plot.append(svg('line', {x1: 40, x2: width, y1: y, y2: y, stroke: '#c4d1cb'}),
      svg('text', {x: 34, y: y + 4, 'text-anchor': 'end'}, num(tick)));
  }
  rows.forEach(([month, row], index) => {
    const x = 46 + 52 * index;
    series.forEach(([key, label, color], i) => {
      const val = row?.[key] ?? 0;
      const height = 128 * val / max;
      const group = svg('g', {});
      group.append(svg('title', {}, month + ' · ' + label + ' · ' + num(val) +
        shareHint(key, row)),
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
  renderMonthlyChart(id, 'Monatlicher Vergleich OB gegen übrige Dezernent:innen', months, obSeries,
    keyAndShare, ['Monat', 'Gesamt', 'Mit Dezernent:in', 'OB', 'Übrige', 'OB-Anteil (Dezernenten)'],
    r => [num(r[totalKey]), num(r.articles_with_any_dezernent), num(r.ob_articles),
      num(r.non_ob_articles), percent(r.ob_share_of_dezernent_articles)]);
  function keyAndShare(key, row) {
    return key === 'ob_articles' ? ' (OB-Anteil: ' + percent(row.ob_share_of_dezernent_articles) + ')' : '';
  }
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
  const range = data.date_range ?? {};
  $('presse-run').textContent = date(range.last_run_local);
  $('presse-period').textContent = (range.min_date && range.max_date)
    ? date(range.min_date, fmtDate) + ' – ' + date(range.max_date, fmtDate) : dash;
  $('presse-export').textContent = date(data.generated_at_local);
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
  $('presse-kpis').replaceChildren(el('p', 'Die Presseportal-Kennzahlen konnten nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.', 'empty'));
});

const factionNames = {
  volt: 'Volt', cdu: 'CDU', spd: 'SPD', gruene: 'Grüne', uffbasse: 'UFFBASSE',
  fdp: 'FDP', afd: 'AfD', linke: 'Die Linke', uwiga_wgd: 'UWIGA/WGD'
};
const personNames = {
  hanno_benz: 'Hanno Benz', barbara_akdeniz: 'Barbara Akdeniz', andre_schellenberg: 'André Schellenberg',
  michael_kolmer: 'Michael Kolmer', holger_kloetzner: 'Holger Klötzner',
  paul_georg_wandrey: 'Paul Georg Wandrey', jochen_partsch: 'Jochen Partsch'
};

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
    [['posts', 'Beiträge', '#17695f'], ['exclusive_posts', 'Allein genannt', '#5267a0']],
    ['Name', 'Beiträge', 'Allein genannt'], r => [r.name, num(r.posts), num(r.exclusive_posts)], r => num(r.posts));
  renderMonthlyChart('ig-months-chart', 'Instagram-Beiträge mit OB und übrigen Dezernent:innen',
    Object.fromEntries(d.by_month.map(r => [r.month, r])),
    [['ob_posts', 'OB', '#17695f'], ['non_ob_posts', 'Übrige Dezernent:innen', '#5267a0']],
    () => '', ['Monat', 'Beiträge', 'OB', 'Übrige'], r => [num(r.post_count), num(r.ob_posts), num(r.non_ob_posts)]);
}

async function initInstagram() {
  const file = 'presse_kpi/instagram_summary.json';
  const {base, data} = await load(file, parseInstagram);
  const o = data.overview;
  $('ig-export').textContent = date(data.generated_at_local);
  $('ig-period').textContent = data.post_count
    ? date(data.date_range.min, fmtDate) + ' – ' + date(data.date_range.max, fmtDate) : dash;
  $('ig-posts').textContent = num(data.post_count);
  $('ig-source').textContent = base === live ? 'Live (GitHub main)' : 'Lokal';
  $('ig-raw').href = base + file;
  $('ig-raw').removeAttribute('aria-disabled');
  const cmp = data.ob_comparison;
  const cmpCards = [];
  if (cmp?.jochen_partsch?.post_count && cmp?.hanno_benz?.post_count) {
    const jp = cmp.jochen_partsch, hb = cmp.hanno_benz;
    cmpCards.push([
      'Amtszeit-Vergleich OB',
      'Benz ' + percent(hb.ob_share_of_all_posts) + ' vs. Partsch ' + percent(jp.ob_share_of_all_posts),
      'Benz (ab 24.06.2023): ' + num(hb.ob_posts) + ' / ' + num(hb.post_count) + ' (' + fmtVal(hb.ob_posts_per_month, 1) + '/Monat)' +
        ' · Partsch (bis 23.06.2023): ' + num(jp.ob_posts) + ' / ' + num(jp.post_count) + ' (' + fmtVal(jp.ob_posts_per_month, 1) + '/Monat)'
    ]);
  }
  renderCards($('ig-kpis'), [
    ['Beiträge mit Dezernent:innen', num(o.posts_with_any_dezernent),
      num(o.both_ob_and_non_ob_posts) + ' nennen sowohl OB als auch übrige Dezernent:innen'],
    ['OB-Anteil an Beiträgen mit Dezernent:innen', percent(o.ob_share_of_dezernent_posts),
      num(o.ob_posts) + ' Beiträge mit OB · ' + percent(o.ob_share_of_all_posts) + ' aller Beiträge'],
    ['Beiträge mit Volt-Nennung', num(o.volt_posts), num(o.volt_with_kloetzner_posts) +
      ' mit Klötzner · ' + num(o.volt_without_kloetzner_posts) + ' ohne Klötzner'],
    ...cmpCards
  ]);
  renderIgCharts(data);
  initPressePersons('ig', data.by_person, [
    ['name', 'Name'], ['role', 'Funktion'], ['party', 'Partei'], ['posts', 'Beiträge'],
    ['exclusive_posts', 'Allein genannt'], ['mentions', 'Nennungen'],
    ['share_of_dezernent_posts', 'Anteil an Beiträgen mit Dezernent:innen']
  ], 'posts');
  $('ig-section').hidden = false;
}
initInstagram().catch(() => { /* Optional local export. */ });

function parsePressespiegel(text) {
  const data = JSON.parse(text);
  const object = row => row !== null && typeof row === 'object' && !Array.isArray(row);
  const counts = (row, keys) => object(row) && keys.every(k => Number.isSafeInteger(row[k]) && row[k] >= 0);
  const ratio = (value, denominator) => denominator === 0 ? value === null :
    Number.isFinite(value) && value >= 0 && value <= 1;
  const totals = ['pdf_count', 'article_count', 'articles_with_any_dezernent', 'ob_articles', 'non_ob_articles',
    'ob_exclusive_articles', 'non_ob_exclusive_articles', 'both_ob_and_non_ob_articles', 'articles_with_any_faction',
    'volt_with_kloetzner_articles', 'volt_without_kloetzner_articles', 'volt_articles', 'volt_mentions', 'volt_issues'];
  const overview = row => counts(row, totals) &&
    ratio(row.volt_share_of_faction_articles, row.articles_with_any_faction) &&
    ratio(row.ob_share_of_dezernent_articles, row.articles_with_any_dezernent) &&
    ratio(row.ob_share_of_all_articles, row.article_count) && ratio(row.volt_share_of_all_articles, row.article_count);
  function entities(groups, names, kind, period) {
    return object(groups) && Object.keys(names).every(k => Object.hasOwn(groups, k)) &&
      Object.values(groups).every(row => counts(row, ['articles_mentioned', 'issues_mentioned', 'exclusive_articles', 'total_mentions']) &&
        ratio(row.share_of_all_articles, period.article_count) && ratio(row.share_of_issues, period.pdf_count) &&
        ratio(row['share_of_' + kind + '_articles'], period['articles_with_any_' + kind]));
  }
  const validGroups = (container, period) => entities(container.by_person, personNames, 'dezernent', period) &&
    entities(container.by_faction, factionNames, 'faction', period);
  const periods = (group, pattern) => object(group) && Object.entries(group).every(([key, row]) =>
    pattern.test(key) && overview(row) && validGroups(row, row));
  const day = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value));
  if (!counts(data, ['pdf_count', 'article_count']) || typeof data.generated_at_local !== 'string' ||
      !Number.isFinite(Date.parse(data.generated_at_local)) || !object(data.date_range) ||
      !['min_date', 'max_date'].every(k => data.pdf_count ? day(data.date_range[k]) : data.date_range[k] === null) ||
      !overview(data.overview) || !validGroups(data, data.overview) ||
      !periods(data.by_month, /^\d{4}-(0[1-9]|1[0-2])$/) || !periods(data.by_year, /^\d{4}$/)) {
    throw new Error('Ungültiger Pressespiegel-Export');
  }
  return data;
}

async function startPressespiegel() {
  const file = 'presse_kpi/pressespiegel_summary.json';
  const {base, data} = await load(file, parsePressespiegel);
  const o = data.overview;
  const namedRows = (group, labels) => Object.entries(group).map(([key, row]) =>
    ({...row, name: Object.hasOwn(labels, key) ? labels[key] : key})).sort((a, b) =>
    b.articles_mentioned - a.articles_mentioned || collator.compare(a.name, b.name));
  const factions = namedRows(data.by_faction, factionNames);
  const people = namedRows(data.by_person, personNames);
  const leaders = factions.filter(r => r.articles_mentioned && r.articles_mentioned === factions[0].articles_mentioned);
  $('ps-period').textContent = data.pdf_count
    ? date(data.date_range.min_date, fmtDate) + ' – ' + date(data.date_range.max_date, fmtDate) : dash;
  $('ps-issues').textContent = num(data.pdf_count);
  $('ps-export').textContent = date(data.generated_at_local);
  renderCards($('ps-kpis'), [
    ['Ausgaben & Artikel', num(data.pdf_count) + ' Ausgaben', num(data.article_count) + ' Artikel im Zeitraum'],
    ['Volt-Erwähnungen', num(o.volt_articles) + ' Artikel', num(o.volt_issues) + ' Ausgaben · ' +
      num(o.volt_without_kloetzner_articles) + ' Artikel ohne Klötzner · ' + percent(o.volt_share_of_faction_articles) + ' aller Fraktionsartikel'],
    ['OB-Anteil an Dezernenten-Artikeln', percent(o.ob_share_of_dezernent_articles),
      num(o.ob_articles) + ' mit OB · ' + num(o.non_ob_articles) + ' mit übrigen Dezernent:innen'],
    ['Stärkste Fraktion', leaders.map(r => r.name).join(' / ') || dash, num(factions[0].articles_mentioned) + ' Artikel mit Nennung'],
    ['OB-Exklusiv-Artikel', num(o.ob_exclusive_articles), 'Artikel mit OB und ohne weitere Dezernent:innen']
  ]);
  renderMonthlyChart('ps-volt-chart', 'Volt-Fraktion im Monatsverlauf', data.by_month,
    [['volt_articles', 'Volt gesamt', '#502379'], ['volt_without_kloetzner_articles', 'Ohne Klötzner', '#9c7ec7']],
    (_, r) => ' · Volt-Anteil an Fraktionsartikeln: ' + percent(r.volt_share_of_faction_articles),
    ['Monat', 'Ausgaben', 'Artikel', 'Volt gesamt', 'Ohne Klötzner', 'Anteil Fraktionsartikel', 'OB-Anteil'],
    r => [num(r.pdf_count), num(r.article_count), num(r.volt_articles), num(r.volt_without_kloetzner_articles),
      percent(r.volt_share_of_faction_articles), percent(r.ob_share_of_dezernent_articles)]);
  renderComparisonChart('ps-factions-chart', 'Fraktionen im Vergleich', factions,
    [['articles_mentioned', 'Artikel', '#502379'], ['issues_mentioned', 'Ausgaben', '#9c7ec7']],
    ['Fraktion', 'Artikel', 'Ausgaben'], r => [r.name, num(r.articles_mentioned), num(r.issues_mentioned)],
    r => num(r.articles_mentioned));
  renderComparisonChart('ps-persons-chart', 'Personen im Pressespiegel', people,
    [['articles_mentioned', 'Artikel', '#17695f'], ['exclusive_articles', 'Exklusiv', '#5267a0']],
    ['Name', 'Artikel', 'Exklusiv'], r => [r.name, num(r.articles_mentioned), num(r.exclusive_articles)],
    r => num(r.articles_mentioned));
  renderObMonths('ps-months-chart', data.by_month, 'article_count');
  initPressePersons('ps', people, [
    ['name', 'Name'], ['articles_mentioned', 'Artikel'], ['issues_mentioned', 'Ausgaben'],
    ['exclusive_articles', 'Exklusiv'], ['total_mentions', 'Nennungen gesamt'],
    ['share_of_all_articles', 'Anteil aller Artikel'], ['share_of_dezernent_articles', 'Anteil Dez.-Artikel'],
    ['share_of_issues', 'Anteil aller Ausgaben']
  ]);
  $('ps-source').textContent = base === live ? 'Live (GitHub main)' : 'Lokal';
  $('ps-raw').href = base + file;
  $('ps-raw').removeAttribute('aria-disabled');
}
startPressespiegel().catch(() => {
  $('ps-source').textContent = 'Daten nicht verfügbar';
  $('ps-kpis').replaceChildren(el('p', 'Die Pressespiegel-Kennzahlen konnten nicht geladen werden.', 'empty'));
});

function fmtVal(value, decimals = 1) {
  return Number.isFinite(value)
    ? value.toLocaleString('de-DE', {minimumFractionDigits: decimals, maximumFractionDigits: decimals}) : dash;
}
const sdgTrendLabels = new Map([
  ['improved', ['Verbessert', 'ok']], ['worsened', ['Verschlechtert', 'no_slots']],
  ['stable', ['Stabil', '']], ['neutral', ['Neutral', '']]
]);
const sdgHessenLabels = new Map([
  ['better', ['Besser', 'ok']], ['worse', ['Schlechter', 'no_slots']],
  ['equal', ['Gleichauf', '']], ['neutral', ['Neutral', '']]
]);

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

function renderSdgCards(data) {
  const o = data.overview ?? {};
  renderCards($('sdg-kpis'), [
    ['Katalogabdeckung', (o.catalog_type_i_total == null ? num(o.indicator_count) :
      num(o.catalog_type_i_live) + ' / ' + num(o.catalog_type_i_total)) + ' Typ I live', num(o.sdgs_covered_count) + ' von 17 SDGs abgedeckt · aktuell bis ' + (o.darmstadt_latest_year ?? dash)],
    ['5-Jahres-Trend', num(o.improved_5y_count) + ' verbessert', num(o.worsened_5y_count) + ' verschlechtert · ' + num(o.stable_5y_count) + ' stabil'],
    ['Vergleich mit Hessen', num(o.better_than_hessen_count) + ' besser', num(o.worse_than_hessen_count) + ' schlechter als Landesschnitt'],
    ['Hessische Großstädte (Top 2)', num(o.hessian_cities_top2_count) + ' / ' + num(o.hessian_cities_ranked_count), 'Darmstadt unter den besten 2 von 5 kreisfreien Städten'],
    ['Datenlücken', (o.catalog_type_i_missing == null ? '' : num(o.catalog_type_i_missing) + ' Typ I offen · ') +
      num(o.catalog_type_ii_total ?? o.type_ii_gap_count) + ' Typ II lokal', 'Lokale Erhebung über Open Data oder Kleine Anfrage' +
      (o.type_ii_local_filled_count == null ? '' : ' · ' + num(o.type_ii_local_filled_count) + ' Typ II lokal befüllt')],
    ...(o.bnk_core_live_count == null ? [] : [['BNK-Kern live', num(o.bnk_core_live_count),
      num(o.bnk_recommended_live_count) + ' empfohlene BNK-Indikatoren live']])
  ]);
}

const bnkLabels = new Map([['kern', 'BNK-Kern'], ['empfohlen', 'BNK']]);

function appendBnkBadge(node, status) {
  if (bnkLabels.has(status)) {
    const badge = el('span', bnkLabels.get(status), 'badge sdg-bnk');
    badge.title = status === 'empfohlen' ? 'BNK-Empfohlen' : 'BNK-Kern';
    node.append(badge);
  }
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
    ['darmstadt', 'Darmstadt', '#17695f'],
    ['hessen', 'Hessen', '#b06318'],
    ['deutschland', 'Deutschland', '#5267a0']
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
      plot.append(svg('line', {x1: 48, x2: 524, y1: y, y2: y, stroke: '#d8e2de'}),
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
    const legend = el('p', undefined, 'legend');
    for (const [, label, color] of lines) {
      const item = el('span'), swatch = el('i');
      swatch.style.backgroundColor = color;
      item.append(swatch, label);
      legend.append(item);
    }
    wrap.append(legend, plot);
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
    if (lo < 0 && hi > 0) {
      plot.append(svg('line', {x1: zeroX, x2: zeroX, y1: 6, y2: cities.length * 28, stroke: '#d8e2de'}));
    }
    cities.forEach(([city, v], i) => {
      const y = 20 + i * 28;
      const isDa = city === 'Darmstadt';
      const valX = 175 + 230 * (v - lo) / span;
      plot.append(svg('text', {x: 4, y: y + 4, 'font-weight': isDa ? 700 : 400}, city),
        svg('rect', {x: Math.min(zeroX, valX), y: y - 8, width: Math.max(2, Math.abs(valX - zeroX)), height: 14, rx: 2, fill: isDa ? '#17695f' : '#85a39c'}),
        svg('text', {x: 416, y: y + 4, 'font-weight': isDa ? 700 : 400}, fmtVal(v, dec) + (ind.unit === '%' ? ' %' : '')));
    });
    wrap.append(plot);
    panels.push(wrap);
  }
  box.replaceChildren(...panels);
}

function initSdg(data) {
  const live = data.indicators.length;
  const missing = (data.missing_type_i ?? []).length;
  const total = data.overview?.catalog_type_i_total ?? live + missing;
  $('sdg-live-heading').textContent = live + ' von ' + total + ' Typ-I-Indikatoren mit Daten (Darmstadt vs. Hessen & kreisfreie Städte)';
  $('sdg-missing-heading').textContent = missing + ' fehlende Typ-I-Indikatoren (4. Auflage, statistisch nachziehbar)';
  let activeId = (data.indicators.find(r => r.id === 96) ?? data.indicators[0])?.id;

  function renderGrid() {
    const nodes = data.by_sdg.map(s => {
      const btn = el('button', undefined, 'sdg-tile');
      btn.type = 'button';
      btn.dataset.sdg = String(s.sdg);
      btn.style.borderTop = '4px solid ' + s.color;
      btn.append(el('strong', 'SDG ' + s.sdg), el('span', s.title),
        el('small', s.type_i_count + ' Typ I' +
          (s.type_i_missing_count ? ' · ' + s.type_i_missing_count + ' Typ I offen' : '') +
          (s.type_ii_gap_count ? ' · ' + s.type_ii_gap_count + ' Typ II' : '')));
      btn.onclick = () => {
        const filter = $('sdg-filter-sdg');
        filter.value = filter.value === btn.dataset.sdg ? '' : btn.dataset.sdg;
        renderTable();
      };
      return btn;
    });
    $('sdg-grid').replaceChildren(...nodes);
  }

  for (const s of data.by_sdg) option($('sdg-filter-sdg'), String(s.sdg), 'SDG ' + s.sdg + ' · ' + s.title);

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
    function matchesCatalog(r) {
      if (fSdg && String(r.sdg) !== fSdg) return false;
      if (bnk && (bnk === 'any' ? !bnkLabels.has(r.bnk_status) : r.bnk_status !== bnk)) return false;
      return [r.name, r.sdg_title, 'SDG ' + r.sdg, '#' + (r.catalog_nr ?? r.nr ?? ''),
        r.source, r.source_institution, r.source_period, r.definition, r.note, r.v4_change_note]
        .some(value => String(value ?? '').toLocaleLowerCase('de').includes(q));
    }
    renderGaps(data.missing_type_i ?? [], matchesCatalog, true);
    renderGaps(data.type_ii_gaps, matchesCatalog, false);
    const rows = data.indicators.filter(r => matchesCatalog(r) &&
      (!fTrend || r.trend_5y === fTrend) && (!fHessen || r.vs_hessen === fHessen)
    ).sort((a, b) => compareValues(a[sortKey], b[sortKey], order) || a.sdg - b.sdg || collator.compare(a.name, b.name));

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

  renderQuestionnaires(data.index_questionnaires ?? []);
}

function renderGaps(entries, matches, missingTypeI) {
  const rows = entries.filter(matches).map(g => {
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
  $(missingTypeI ? 'sdg-missing-count' : 'sdg-gaps-count').textContent =
    num(rows.length) + ' von ' + num(entries.length) + ' Indikatoren';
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

async function startSdg() {
  const {base, data} = await load('sdg/kpi_summary.json', parseSdg);
  $('sdg-run').textContent = date(data.last_run_local);
  $('sdg-period').textContent = data.years?.length ? data.years[0] + '–' + data.years.at(-1) : dash;
  $('sdg-export').textContent = date(data.generated_at_local);
  renderSdgCards(data);
  initSdg(data);
  setSource('sdg', base, true);
  $('sdg-catalog').href = base + 'sdg/catalog_v4.json';
  $('sdg-catalog').removeAttribute('aria-disabled');
}
startSdg().catch(() => {
  sourceFailed('sdg');
  $('sdg-kpis').replaceChildren(el('p', 'Die SDG-Kennzahlen konnten nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.', 'empty'));
});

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
  const mio = value => Number.isFinite(value) ? fmtVal(value / 1e6, 2) + ' Mio. €' : dash;
  const pct = value => fmtVal(value, 2) + ' %';
  renderCards($('haushalt-kpis'), [
    ['Ordentliches Ergebnis · Ist ' + o.latest_ist_year, mio(o.latest_ist_ordentliches_ergebnis),
      'Ist ' + o.prev_ist_year + ' ' + mio(o.prev_ist_ordentliches_ergebnis) + ' · Ansatz ' + o.latest_ansatz_year + ' ' + mio(o.ansatz_ordentliches_ergebnis)],
    ['Laufender Zahlungssaldo · vorl. Ist 2023', mio(o.laufender_zahlungssaldo_2023_vorl),
      'Ansatz 2026 ' + mio(o.laufender_zahlungssaldo_2026_ansatz)],
    ['Zinsaufwendungen · vorl. Ist 2023', mio(o.zinsen_2023_vorl),
      'Ansatz 2026 ' + mio(o.zinsen_2026_ansatz) + ' · Planung 2029 ' + mio(o.zinsen_2029_plan)],
    ['Investitionsauszahlungen · vorl. Ist 2023', mio(o.investitionsauszahlungen_2023_vorl),
      'Investitionsquote ' + pct(o.investitionsquote_2023_vorl) + ' · Ansatz 2026 ' + mio(o.investitionsauszahlungen_2026_ansatz) + ' (' + pct(o.investitionsquote_2026_ansatz) + ')'],
    ['Personalaufwandsquote · Controlling 2024', pct(o.personalaufwandsquote_2024_controlling),
      'Aufwandsdeckungsgrad ' + pct(o.aufwanddeckungsgrad_2024_controlling)],
    ['SDG 16 · vorl. Ist 2023', pct(o.kreditfinanzierungsquote_2023_vorl),
      'Nr. 93 Kreditfinanzierungsquote · Nr. 94 Zins-Steuer-Quote ' + pct(o.zins_steuer_quote_2023_vorl)]
  ]);
}

function renderHaushaltCharts(series) {
  const stages = ['Ist', 'vorläufiges Ist', 'Planvorlage', 'Ansatz', 'Finanzplanung'];
  const results = [...series.ordentliches_ergebnis_ist, ...series.ordentliches_ergebnis_plan];
  const charts = [
    ['Ordentliches Ergebnis', 'Mio. €', stages.map(stage => [stage, results.filter(p => p.stage === stage)])],
    ['Zinsen & Finanzierungssaldo', 'Mio. €', [['Zinsaufwendungen', series.zinsen], ['Finanzierungssaldo', series.finanzierungssaldo]]],
    ['Finanzquoten', '%', [['SDG 16 Nr. 93 Kreditfinanzierungsquote', series.kreditfinanzierungsquote],
      ['SDG 16 Nr. 94 Zins-Steuer-Quote', series.zins_steuer_quote], ['Investitionsquote', series.investitionsquote]]]
  ];
  const colors = ['#17695f', '#a84a1a', '#536ca4', '#784784', '#735a1b'];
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
      plot.append(svg('line', {x1: 50, x2: 540, y1: y(tick), y2: y(tick), stroke: '#c4ceca'}),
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
  const fields = [['code', 'Code'], ['title', 'Bezeichnung'], ['ertraege_2023_vorl', 'Erträge 2023 vorl. Ist'],
    ['aufwendungen_2023_vorl', 'Aufwendungen 2023 vorl. Ist'], ['ergebnis_2023_vorl', 'Ergebnis 2023 vorl. Ist'],
    ['ergebnis_2026_ansatz', 'Ergebnis 2026 Ansatz'], ['ergebnis_2029_plan', 'Ergebnis 2029 Planung'],
    ['invest_2026_ansatz', 'Investitionen 2026 Ansatz']];
  const header = $('haushalt-bereiche-columns');
  let sort = 'code', order = 1;
  function showAreas() {
    const rows = [...data.produktbereiche].sort((a, b) => compareValues(a[sort], b[sort], order));
    $('haushalt-bereiche').replaceChildren(...rows.map(r => {
      const tr = el('tr');
      for (const [key] of fields) tr.append(key === 'code' || key === 'title' ? el('td', r[key]) : amount(r[key]));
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
  function showProjects() {
    const query = search.value.trim().toLocaleLowerCase('de');
    const rows = data.investitionen.filter(r => r.name.toLocaleLowerCase('de').includes(query));
    $('haushalt-investitionen').replaceChildren(...rows.map(r => {
      const tr = el('tr');
      tr.append(el('td', r.name), ...[r.y2026, r.y2027, r.y2028, r.y2029, r.sum_2026_2029].map(amount));
      return tr;
    }));
    $('haushalt-invest-count').textContent = rows.length + ' von ' + data.investitionen.length + ' Maßnahmen';
  }
  search.oninput = showProjects;
  showProjects();
}

async function startHaushalt() {
  const {base, data} = await load('haushalt/kpi_summary.json', parseHaushalt);
  renderHaushaltCards(data.overview);
  renderHaushaltCharts(data.series);
  initHaushalt(data);
  $('haushalt-export').textContent = date(data.generated_at_local);
  setSource('haushalt', base, true);
}
startHaushalt().catch(() => {
  sourceFailed('haushalt');
  $('haushalt-kpis').replaceChildren(el('p', 'Die Haushaltskennzahlen konnten nicht geladen werden.', 'empty'));
});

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
  const traffic = data.api_audit.find(row => row.access_status === 'open_zip_inventory')?.coverage;
  const year = Object.keys(traffic ?? {}).sort().at(-1);
  const road = a.NO2.stations['668'], ozone = a.O3.stations['629'];
  const platform = data.api_audit.find(row => row.url === 'https://datenplattform.darmstadt.de');
  renderCards($('klima-kpis'), [
    ['Erwärmung gegenüber 1961–1990', (t.warming_delta_c > 0 ? '+' : '') + fmtVal(t.warming_delta_c, 2) + ' °C',
      years[0] + '–' + years.at(-1) + ' Ø ' + fmtVal(t.recent_10y_tmean, 2) + ' °C · Referenz Ø ' + fmtVal(t.ref_1961_1990_tmean, 2) + ' °C'],
    ['Wärmstes Jahr', warm.year + ': ' + num(warm.tmean_c) + ' °C',
      'Heißester Tag ' + num(hot.tmax_c) + ' °C am ' + hot.tmax_date + hot.year + ' · Kältester Tag ' + num(cold.tmin_c) + ' °C'],
    ['Stickstoffdioxid NO₂ · ' + a.NO2.latest_year, reading('NO2', '668') + ' µg/m³',
      'Hügelstraße · ' + klimaRating('EU', road?.eu_ok) + ' · ' + klimaRating('WHO (' + a.NO2.who_threshold + ' µg/m³)', road?.who_ok) +
      ' · Hintergrund ' + reading('NO2', '629') + ' µg/m³'],
    ['Feinstaub · Hügelstraße / Hintergrund', 'PM2.5 · ' + reading('PM2.5', '668') + ' / ' + reading('PM2.5', '629') + ' µg/m³',
      'PM2.5 (' + a['PM2.5'].latest_year + ') · PM10 (' + a.PM10.latest_year + ') ' + reading('PM10', '668') + ' / ' + reading('PM10', '629') + ' µg/m³'],
    ['Ozon O₃ · ' + a.O3.latest_year, reading('O3', '629') + ' Tage > 120 µg/m³',
      'DEHE001 · ' + klimaRating('EU-Zielwert im Dreijahresmittel', ozone?.eu_ok)],
    ['Smart-City-Audit', num(traffic?.[year]?.zip_count) + ' Verkehrs-ZIPs ' + (year ?? dash),
      'datenplattform.darmstadt.de · ' + (platform?.access_status === 'no_open_api' ? 'Keine offene API' : platform?.access_status ?? dash)]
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
  const colors = ['#17695f', '#a04d17', '#435fa2', '#873973', '#735a1b', '#32373a'];
  for (const [title, groups] of [['Luftqualität Darmstadt (µg/m³)', air], ['Lufttemperatur Darmstadt (°C)', temperature]]) {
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
      plot.append(svg('line', {x1: 46, x2: 532, y1: y(tick), y2: y(tick), stroke: '#c4ceca'}),
        svg('text', {x: 41, y: y(tick) + 4, 'text-anchor': 'end'}, num(tick)));
    }
    const years = Array.from({length: last - first + 1}, (_, i) => first + i);
    for (const year of years.filter(v => v === first || v === last || (v % 5 === 0 && v-first >= 4 && last-v >= 4))) {
      plot.append(svg('text', {x: x(year), y: 201, 'text-anchor': 'middle'}, year));
    }
    const series = groups.map(([label, rows], i) => {
      const values = new Map(rows.map(p => [p.year, p.value]));
      let path = '';
      for (const year of years) {
        const value = values.get(year);
        if (!Number.isFinite(value)) continue;
        path += (Number.isFinite(values.get(year - 1)) ? 'L' : 'M') + x(year) + ' ' + y(value);
        plot.append(svg('circle', {cx: x(year), cy: y(value), r: 2, fill: colors[i]}));
      }
      plot.append(svg('path', {d: path, fill: 'none', stroke: colors[i], 'stroke-width': 2}));
      return [values, label, colors[i]];
    });
    const labels = series.map(([, label]) => label);
    panel.append(scroll, seriesLegend(series), valueTable(title, ['Jahr', ...labels],
      years.map(year => [year, ...series.map(([values]) => num(values.get(year)))])));
  }
}

function initKlima(data) {
  for (const [component, info] of Object.entries(data.air_latest)) {
    for (const row of Object.values(info.stations)) {
      const tr = el('tr'), ozone = component === 'O3';
      for (const cell of [component, row.station_code + ' · ' + row.station_name, row.year,
        num(row.value) + ' ' + info.unit, num(info.eu_threshold) + ' ' + info.unit + (ozone ? ' (Zielwert, 3-Jahresmittel: ' + num(row.days_over_120_3y) + ')' : ''),
        num(info.who_threshold) + ' ' + info.unit + (ozone ? ' (Näherung)' : '')]) tr.append(el('td', cell));
      const rating = el('td');
      for (const [label, ok] of [['EU', row.eu_ok], ['WHO', row.who_ok]]) {
        rating.append(el('span', klimaRating(label, ok), 'badge' + (ok == null ? '' : ok ? ' ok' : ' no_slots')));
      }
      tr.append(rating);
      $('klima-air-table').append(tr);
    }
  }
  for (const row of data.api_audit) {
    const tr = el('tr'), coverage = el('td');
    if (row.access_status === 'open_zip_inventory') {
      for (const [year, entry] of Object.entries(row.coverage)) {
        coverage.append(el('div', year + ': ' + (entry.status === 'ok' ? num(entry.zip_count) + ' ZIPs' : 'Abruffehler')));
      }
    } else {
      coverage.textContent = Array.isArray(row.coverage) ? row.coverage.join('–') : row.coverage;
    }
    tr.append(el('td', row.source), el('td', row.access_status), coverage, el('td', row.sdg_relevance.join(', ')), el('td', row.finding));
    $('klima-audit-table').append(tr);
  }
}

async function startKlima() {
  const {base, data} = await load('klima/kpi_summary.json', parseKlima);
  renderKlimaCards(data);
  renderKlimaCharts(data);
  initKlima(data);
  $('klima-run').textContent = $('klima-export').textContent = date(data.timestamp_utc);
  setSource('klima', base, true);
}
startKlima().catch(() => {
  sourceFailed('klima');
  $('klima-kpis').replaceChildren(el('p', 'Die Klimakennzahlen konnten nicht geladen werden.', 'empty'));
});
