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
const live = 'https://raw.githubusercontent.com/FreDJ1996/darmstadt-kommunaldaten/main/data/termine/';
const local = ['./data/termine/'];
const onPages = window.location.hostname.endsWith('.github.io');
if (!onPages && window.location.pathname.includes('/site/')) local.push('../data/termine/');
const preference = new URLSearchParams(window.location.search).get('source');
const liveFirst = preference === 'live' || (preference !== 'local' && onPages);
const bases = liveFirst ? [live, ...local] : [...local, live];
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
function renderTable() {
  const query = $('search').value.trim().toLocaleLowerCase('de');
  const rows = services.filter(s =>
    (!$('office').value || $('office').value === s.office) &&
    (!$('status').value || $('status').value === s.status) &&
    [s.service_name, s.office, s.location, s.service_slug].some(v => String(v ?? '').toLocaleLowerCase('de').includes(query))
  );
  const sortValue = s => sortKey === 'status' ? statusLabels.get(s.status) : s[sortKey];
  rows.sort((a, b) => {
    const x = sortValue(a), y = sortValue(b);
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return direction * (typeof x === 'number' ? x - y : collator.compare(x, y));
  });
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
  columns.forEach(([key], index) => {
    const th = $('columns').children[index];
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
function initControls() {
  for (const [key, label] of statusLabels) option($('status'), key, label);
  for (const [key, label] of columns) {
    const th = el('th'), button = el('button', label);
    const arrow = el('span');
    arrow.setAttribute('aria-hidden', 'true');
    button.append(arrow);
    button.onclick = () => {
      direction = key === sortKey ? -direction : 1;
      sortKey = key;
      renderTable();
    };
    th.append(button);
    $('columns').append(th);
  }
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
    ['Median-Wartezeit', num(o.latest_median_days_until_next), 'Tage · historischer Median ' + num(o.all_ok_median_days_until_next)],
    ['P90-Wartezeit', num(o.latest_p90_days_until_next), 'Tage bis zum nächsten Termin'],
    ['Erreichbare Dienste', current.ok + ' / ' + services.length, current.no_slots + ' ausdrücklich ausgebucht'],
    ['0-Termine-Quote¹', percent(o.zero_slots_rate), 'Über alle Messläufe'],
    ['Ohne Vorschau', num(current.error), num(o.error_count) + ' Fehlermessungen insgesamt'],
    ['Gesperrt', num(current.blocked), num(o.blocked_count) + ' gesperrte Messungen insgesamt']
  ];
  for (const [label, value, hint] of items) {
    const card = el('article', undefined, 'card');
    card.append(el('h3', label), el('strong', value), el('small', hint));
    $('kpis').append(card);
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
  const {data: summary, base} = await load('kpi_summary.json', JSON.parse);
  const candidates = [base, ...bases.filter(b => b !== base)];
  $('stand').textContent = summary.snapshot_count > 0 ? date(summary.date_range?.max_timestamp_local) : dash;
  $('export').textContent = date(summary.generated_at_local);
  $('runs').textContent = num(summary.run_count);
  $('measurements').textContent = num(summary.snapshot_count);
  $('raw').href = base + 'kpi_summary.json';
  $('source').textContent = base === live ? 'Live (GitHub main)' : 'Lokal';
  const toggle = new URL(window.location.href);
  toggle.searchParams.set('source', base === live ? 'local' : 'live');
  $('switch').href = toggle.href;
  $('switch').textContent = base === live ? 'Lokal laden' : 'Live laden';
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
  const catalog = load('services.json', body => {
    const rows = JSON.parse(body);
    return new Map(rows.map(row => [row.service_slug, row]));
  }, candidates).then(({data}) => updateServices(data)).catch(() => {});
  try {
    const {data, base: historyBase} = await load('snapshots.jsonl',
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
  $('source').textContent = 'Daten nicht verfügbar';
  $('history').textContent = 'Die KPI-Zusammenfassung konnte nicht geladen werden. Bitte die Datenquelle prüfen oder die Seite erneut laden.';
});
