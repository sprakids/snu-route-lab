const el = id => document.getElementById('validation-' + id);
const browser = el('browser'), stop = el('stop'), route = el('route'), time = el('time'), period = el('period');
const cache = new Map(), stops = new Map(), directions = new Map();
const number = new Intl.NumberFormat('ko-KR', {maximumFractionDigits: 2});
const dates = {mon:'11.23 월', tue:'11.24 화', wed:'11.25 수', thu:'11.26 목', fri:'11.27 금'};
const messages = {noSection:'이 승강장은 검증 구간의 도착점입니다.', noTags:'이 시간대에는 연결된 카드 태그 표본이 없습니다.',
  noForecast:'카드 표본은 있으나 비교할 V13 예측이 없습니다.'};
let currentCase, currentSlot, mapStop, lastPanelKey;

const clock = m => String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
const interval = slot => clock(slot * 30) + '–' + clock((slot + 1) * 30);
function load(key) {
  if (!cache.has(key)) {
    const request = fetch(new URL('validation/' + key + '.json', import.meta.url)).then(async r => {
      if (!r.ok) throw Error('검증 자료 읽기 실패');
      const data = await r.json();
      if (data.release !== 'V261208164932' || data.case !== key) throw Error('검증 자료 버전 오류');
      return data;
    }).catch(error => { cache.delete(key); throw error; });
    cache.set(key, request);
  }
  return cache.get(key);
}

function syncRoutes() {
  const opts = (directions.get(stop.value) || []).map(e => new Option(e.label, e.key));
  route.replaceChildren(new Option('승강장 전체', ''), ...opts);
}

export function initValidation(catalog) {
  for (const e of catalog.edges) {
    stops.set(e.origin, e.start);
    stops.set(e.dest, e.end);
    if (!directions.has(e.origin)) directions.set(e.origin, []);
    directions.get(e.origin).push({key:e.route + '/' + e.sequence, label:catalog.routes[e.route] + ' → ' + e.end + ' (' + e.sequence + ')'});
  }
  const sorted = [...stops].sort((a,b) => a[1].localeCompare(b[1],'ko') || a[0].localeCompare(b[0]));
  for (const [id,name] of sorted) stop.add(new Option(name + ' · ' + id, id));
  for (let slot=0; slot<48; slot++) time.add(new Option(interval(slot), String(slot)));
  stop.value = '120000173';
  syncRoutes();
}

export function chooseValidationStop(id, direction = '') {
  stop.value = stops.has(id) ? id : '';
  syncRoutes();
  route.value = direction;
  render();
}

export function updateValidation(key, second, id) {
  if (key !== currentCase) period.options[1].textContent = '선택 요일 · ' + dates[key.split('-')[1]];
  currentCase = key;
  currentSlot = Math.floor(second / 1800);
  if (id && id !== mapStop) chooseValidationStop(id);
  mapStop = id;
  render();
}

function render() {
  if (!browser.open || !currentCase) return;
  const [service,day] = currentCase.split('-');
  const key = service + '-' + (period.value === 'day' ? day : 'week');
  const slot = time.value === '' ? currentSlot : Number(time.value);
  const id = stop.value, edge = route.value;
  const selection = [key, slot, id, edge].join('|');
  if (lastPanelKey === selection) return;
  lastPanelKey = selection;
  el('measurements').hidden = true;
  el('retry').hidden = true;
  const label = el('status');
  label.textContent = id ? '검증 자료를 불러오는 중…' : '검증할 시내버스 승강장을 선택하세요.';
  if (!id) return;
  load(key).then(data => {
    if (lastPanelKey !== selection) return;
    const row = edge ? data.edges[edge][slot] : data.stops[id][slot];
    const caption = (period.value === 'day' ? dates[day] : '11.23–27 평일') + ' · ' + interval(slot);
    if (typeof row === 'string') { label.textContent = caption + ' · ' + messages[row]; return; }
    const [actual, pred, mae, wape, visits, days] = row;
    label.textContent = caption + ' · ' + days + '일 · 차량 방문 ' + number.format(visits) + '회';
    el('actual').textContent = number.format(actual) + '명/대';
    el('forecast').textContent = number.format(pred) + '명/대';
    el('mae').textContent = number.format(mae) + '명/대';
    el('wape').textContent = wape == null ? '카드 확인 0명' : number.format(wape) + '%';
    el('measurements').hidden = false;
  }).catch(() => {
    if (lastPanelKey !== selection) return;
    label.textContent = '검증 자료를 불러오지 못했습니다.';
    el('retry').hidden = false;
  });
}

// A popup uses its own platform ID, even when several nearby markers share a popup.
export function popupValidation(node, key, second, id) {
  const service = key.split('-')[0], slot = Math.floor(second / 1800);
  const selection = [service,id,slot].join('|');
  if (node.dataset.validationKey === selection) return;
  node.dataset.validationKey = selection;
  node.textContent = '';
  node.hidden = true;
  if (!stops.has(id)) return;
  load(service + '-week').then(data => {
    if (node.dataset.validationKey !== selection) return;
    const row = data.stops[id][slot];
    const summary = typeof row === 'string' ? messages[row] :
      (row[3] == null ? '카드 확인 0명' : '오차율 ' + number.format(row[3]) + '%') +
      ' · 평균절대오차 ' + number.format(row[2]) + '명/대 · 차량 방문 ' + row[4] + '회';
    node.textContent = '11.23–27 카드 검증 · ' + interval(slot) + ' · ' + summary;
    node.hidden = false;
  }).catch(() => {
    if (node.dataset.validationKey !== selection) return;
    node.textContent = '30분 검증 자료를 불러오지 못했습니다.';
    node.hidden = false;
  });
}

browser.addEventListener('toggle', render);
stop.addEventListener('change', () => { syncRoutes(); render(); });
for (const input of [route,period,time]) input.addEventListener('change', render);
el('retry').addEventListener('click', () => { lastPanelKey = null; render(); });
