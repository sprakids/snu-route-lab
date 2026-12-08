import fs from "node:fs/promises";
import path from "node:path";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const [input, output] = process.argv.slice(2);
const data = JSON.parse(await fs.readFile(input, "utf8"));
const wb = Workbook.create();
const pct = "0.00%";
const decimal = "#,##0.00";
const integer = "#,##0";
const font = { name: "Helvetica Neue", size: 10, color: "#203443" };
const periods = Array.from({ length: 48 }, (_, i) => i / 48);
const at = (s, r, c, h = 1, w = 1) => s.getRangeByIndexes(r - 1, c - 1, h, w);
const put = (s, r, c, block) => { at(s, r, c, block.length, block[0].length).values = block; };

function sheet(name, title, note, headers, rows, widths, frozen) {
  const s = wb.worksheets.add(name);
  s.showGridLines = false;
  const body = at(s, 2, 2, rows.length + 5, headers.length);
  body.format.font = font;
  body.format.rowHeight = 16;
  widths.forEach((width, i) => { at(s, 2, i + 2).format.columnWidth = width; });
  at(s, 2, 1).format.columnWidth = 2.83203125;
  put(s, 2, 2, [[title]]);
  at(s, 2, 2).format.font = { ...font, size: 14, bold: true };
  at(s, 2, 2).format.rowHeight = 25;
  at(s, 2, 2, 1, headers.length).format.borders = { bottom: { style: "thin", color: "#7B95A1" } };
  put(s, 3, 2, [[name]]);
  put(s, 5, 2, [[note]]);
  at(s, 5, 2).format.font = { ...font, color: "#425F6E" };
  put(s, 6, 2, [headers]);
  const h = at(s, 6, 2, 1, headers.length);
  h.format.fill = "#DCE8E9";
  h.format.font = { ...font, bold: true };
  h.format.horizontalAlignment = "center";
  h.format.rowHeight = 23;
  for (let i = 0; i < rows.length; i += 512) put(s, 7 + i, 2, rows.slice(i, i + 512));
  s.freezePanes.freezeRows(6);
  if (frozen) s.freezePanes.freezeColumns(frozen + 1);
  return s;
}

const totals = [];
for (const [source, label] of [["card","카드 태그 · 30분"],["official_hour","서울시 공식 · 1시간"]]) {
  for (const window of ["전일","12–23"]) {
    for (const scenario of ["peak","regular"]) {
      const m = data.summary[source][scenario + "/" + window];
      totals.push([label, window === "전일" ? "전일" : "12:00~22:59", scenario === "peak" ? "피크 배차" : "기준 배차",
        m[0], m[2], m[4], m[5], m[6], m[7]/100]);
    }
  }
}
const overview = sheet("검증 요약", "V13 시내버스 차내 인원 오차", "2026.11.23~11.27  |  교내·정문 8개 노선 · 52개 승강장 · 143개 방향별 구간",
  ["비교 자료","평가 시간","시나리오","비교 칸 수","차량 방문 수","관측 명/대","예측 명/대","MAE 명/대","오차율 WAPE"],
  totals, [27,18,15,15,18,16,16,16,19], 0);
at(overview,7,5,8,2).setNumberFormat(integer);
at(overview,7,7,8,3).setNumberFormat(decimal);
at(overview,7,10,8).setNumberFormat(pct);
put(overview,17,2,[["결과를 읽는 방법"]]);
at(overview,17,2).format.font = { ...font, bold:true };
put(overview,18,2,[
  ["승강장별 시트에서 정류장을 찾고, 노선방향별 시트에서 다음 정류장을 확인할 수 있습니다."],
  ["30분 비교는 승하차 태그로 연결된 승객이 해당 승강장을 지난 뒤 차 안에 남아 있었는지를 기준으로 합니다."],
  ["태그 기록이 없는 운행과 하차 태그가 누락된 승객은 빠질 수 있습니다. 정류장 밖 대기 인원은 이 자료로 측정할 수 없습니다."],
  ["V13의 시간당 예측 하나를 전·후반 각 30분의 카드 자료와 따로 비교했습니다. 공식 통계는 1시간 단위로 검산했습니다."],
  ["WAPE는 각 날짜·노선·방향·시간 칸의 절대오차 합을 관측 평균들의 합으로 나눈 비율입니다. MAE의 단위는 명/대입니다."],
  ["배차별로 승강장×시간대 2,496칸 중 1,733칸에서 오차율을 산출했습니다. 빈칸의 사유는 표본 상세 시트에 있습니다."],
  ["평가일 전에 공개된 입력만으로 해당 주간을 재현했습니다. 이 주간은 V13 개발 때도 평가한 자료입니다."]
]);
const sheetsToReview = [[overview.name,"A1:K24"]];
for (const isStation of [true,false]) {
  const title = isStation ? "승강장·시간별 차내 인원 오차율" : "노선·방향·시간별 차내 인원 오차율";
  const labels = isStation ? ["배차","출발 승강장","승강장 ID"] :
    ["배차","노선","정류장 순번","출발 승강장","출발 ID","다음 승강장","도착 ID"];
  const rows = isStation ? data.stations : data.edges;
  const widths = isStation ? [16,42,17] : [16,15,15,42,17,42,17];
  const s = sheet(isStation ? "승강장별" : "노선방향별", title,
    "열의 시각부터 30분간의 WAPE입니다. 빈칸의 관측·예측 유무는 상세 표에서 확인하세요.", [...labels,...periods],rows,[...widths,...periods.map(() => 12)],labels.length);
  const start = labels.length + 2;
  at(s,6,start,1,48).setNumberFormat("hh:mm");
  at(s,7,start,rows.length,48).setNumberFormat(pct);
  sheetsToReview.push([s.name, isStation ? "A1:J12" : "A1:K12"]);
}
const detail = sheet("표본 상세","승강장별 표본 수와 오차","카드 확인 인원과 V13 예측은 비교 가능한 날짜·노선·구간별 평균의 산술평균입니다.",
  ["배차","승강장","승강장 ID","30분 구간","비교 일수","차량 방문 수","비교 칸 수","카드 확인 명/대","V13 명/대","MAE 명/대","WAPE","상태"],
  data.detail,[16,42,17,18,13,17,14,20,16,16,16,23],3);
at(detail,7,9,data.detail.length,3).setNumberFormat(decimal);
at(detail,7,12,data.detail.length).setNumberFormat(pct);
sheetsToReview.push([detail.name,"A1:M11"]);
const times = sheet("시간대별","캠퍼스 전체의 30분 오차","같은 30분에 비교 가능한 모든 날짜·노선·구간을 합산했습니다.",
  ["배차","30분 구간","비교 칸 수","차량 방문 수","카드 확인 명/대","V13 명/대","MAE 명/대","WAPE"],
  data.times,[17,20,16,18,20,16,16,16],2);
at(times,7,6,data.times.length,3).setNumberFormat(decimal);
at(times,7,9,data.times.length).setNumberFormat(pct);
sheetsToReview.push([times.name,"A1:I20"]);
await (await SpreadsheetFile.exportXlsx(wb)).save(output);
for (const [index,[sheetName,range]] of sheetsToReview.entries()) {
  const img = await wb.render({sheetName,range,scale:1.15,format:"png"});
  await fs.writeFile(path.join(path.dirname(input),"preview-"+index+".png"),new Uint8Array(await img.arrayBuffer()));
}
