// A value is the mean per bus departing a directed section during an hour.
import {initValidation, chooseValidationStop, updateValidation} from './validation.js';
const id = 'V261208164932';
const requests = new Map();
const number = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 });
const select = document.getElementById('load-section');
const result = document.getElementById('load-estimate');
let catalog, current, hour = 0;
const byStop = new Map();

function read(name) {
  if (!requests.has(name)) {
    const request = fetch(new URL(name + '.json', import.meta.url)).then(async response => {
      if (!response.ok) throw new Error('차내 인원 자료를 열 수 없습니다.');
      const data = await response.json();
      if (data.release !== id) throw new Error('차내 인원 자료 버전이 다릅니다.');
      return data;
    }).catch(error => { requests.delete(name); throw error; });
    requests.set(name, request);
  }
  return requests.get(name);
}

export async function loadCase(key) {
  const [meta, data] = await Promise.all([read('release'), read(key)]);
  if (meta.cases[key] !== data.date || data.case !== key || data.loads.length !== meta.edges.length)
    throw new Error('요일별 차내 인원 자료를 확인해 주세요.');
  if (!catalog) {
    catalog = meta;
    const groups = new Map();
    meta.edges.forEach((edge, i) => {
      if (!byStop.has(edge.origin)) byStop.set(edge.origin, []);
      byStop.get(edge.origin).push(i);
      if (!groups.has(edge.route)) {
        const group = document.createElement('optgroup');
        group.label = meta.routes[edge.route];
        groups.set(edge.route, group);
        select.append(group);
      }
      const group = groups.get(edge.route);
      group.append(new Option(group.label + ' · ' + edge.start + ' → ' + edge.end + ' (' + edge.sequence + ')', String(i)));
    });
    select.value = String((byStop.get('120000173') || [0])[0]);
    initValidation(meta);
  }
  return data;
}

export function vehicleLoad(data, route, path, departure) {
  const idx = catalog.paths[route + '/' + path];
  return data.loads[idx]?.[Math.floor(departure / 3600)] ?? null;
}

function estimate(idx, h) {
  const v = current.loads[idx][h];
  return v == null ? '자료 부족' : number.format(v) + '명/대';
}

function renderSelection() {
  if (current) result.textContent = hour + '시대 출발 후 평균 · ' + estimate(Number(select.value), hour);
}
select.addEventListener('change', () => {
  renderSelection();
  const e = catalog.edges[Number(select.value)];
  chooseValidationStop(e.origin, e.route + '/' + e.sequence);
});

export function updateLoadPanel(data, second, stopId) {
  const h = Math.floor(second / 3600);
  const box = document.getElementById('city-history');
  updateValidation(data.case, second, stopId);
  const key = data.case + '/' + h + '/' + stopId;
  if (box.dataset.selection === key) return;
  current = data;
  hour = h;
  box.dataset.selection = key;
  const indices = byStop.get(stopId) || [];
  box.hidden = !stopId;
  box.textContent = stopId ? (describeStop(stopId) || '이 승차지에서 출발하는 구간의 차내 인원 자료가 없습니다.') : '';
  const pilot = catalog.engineering[data.case];
  const link = document.getElementById('engineering-boardings');
  link.hidden = !(pilot && pilot.stop === stopId && pilot.hour === h);
  if (!link.hidden) {
    link.href = new URL(data.case + '-engineering.csv', import.meta.url).href;
    link.textContent = '19시대 이 정류장 예상 승차 ' + number.format(pilot.boardings) + '명 · 승하차 예측표';
  }
  renderSelection();
}

export function describeStop(stopId) {
  const indices = byStop.get(stopId);
  if (!indices?.length || !current) return '';
  return hour + '시대 출발 후 평균 · ' + indices.map(i => {
    const e = catalog.edges[i];
    return catalog.routes[e.route] + ' → ' + e.end + ' ' + estimate(i, hour);
  }).join(' / ');
}
