"""Assemble the V13 entry points using the archived V12 queue replay."""
import json
import re
import shutil
from export import HERE, OUT, PUBLIC, RELEASE, REPLAY, SITE
from export_validation import export_validation


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected V12 template: {old[:80]}")
    return text.replace(old, new)


def write(path, text):
    path.write_text(text, encoding="utf8")


def main():
    source = PUBLIC / REPLAY
    export_validation()
    shutil.copyfile(HERE.parent / "v12_direct_comparison.csv", OUT / "v12-comparison.csv")
    js = (source / "viewer.js").read_text(encoding="utf8")
    js = js.replace("from './", f"from '/{REPLAY}/")
    js = "import {loadCase, vehicleLoad, updateLoadPanel, describeStop} from './city-loads.js';\n" + js
    js = "import {chooseValidationStop, popupValidation} from './validation.js';\n" + js
    js = once(js, "const [data,chartData,halfHours]=", "const [data,chartData,halfHours,,cityLoads]=")
    js = once(js, "json('map-stats.json'),commonReady]", "json('map-stats.json'),commonReady,loadCase(state.scenario+'-'+state.day)]")
    js = once(js, "state.data=data;state.ready=true;", "state.cityLoads=cityLoads;state.data=data;state.ready=true;")
    js = once(js, "motion.kmh,v[1]]", "motion.kmh,v[1],vehicleLoad(state.cityLoads,v[1],leg[2],leg[0])]")
    js = once(js, "kmh,rid,offset=0", "kmh,rid,mean,offset=0")
    js = once(js, 'const text=`${fmt(load)}/${capacity}`',
              'const shuttle=rid.startsWith("shuttle");\n  const text=shuttle ? `${fmt(load)}/${capacity}` : mean==null ? "평균 자료 없음" : `평균 ${fmt(mean)}명`')
    js = once(js, "ctx.fillStyle=load>=capacity-.01?RED:", "ctx.fillStyle=shuttle&&load>=capacity-.01?RED:")
    start, end = js.index("function renderHistory()"), js.index("function stopOptions()")
    js = js[:start] + """function renderHistory(){
  const n=state.common.nodes[state.common.hot_nodes[state.stop]];
  updateLoadPanel(state.cityLoads,state.second,n.city ? n.stop_id : null);
}
""" + js[end:]
    js = once(js, "section.querySelector('[data-total-queue]').textContent=fmt(q);",
              """const loadInfo=section.querySelector('[data-section-load]');
    const message=group.city ? describeStop(group.key.slice(5)) : '';
    if(loadInfo.textContent!==message)loadInfo.textContent=message;
    loadInfo.hidden=!message;
    if(group.city)popupValidation(section.querySelector('[data-validation]'),state.cityLoads.case,state.second,group.key.slice(5));
    section.querySelector('[data-total-queue]').textContent=fmt(q);""")
    js = once(js, "    for(const node of item.nodes){", """    const loadInfo=document.createElement('p');loadInfo.dataset.sectionLoad='';section.append(loadInfo);
    if(item.city){const validation=document.createElement('p');validation.dataset.validation='';validation.hidden=true;section.append(validation);}
    for(const node of item.nodes){""")
    js = once(js, "  // Nearby markers", "  if(group.city)chooseValidationStop(group.key.slice(5));\n  // Nearby markers")
    js = once(js, "    // Start the ordinary current-time view", """    const validationId=params.get('validation');
    if(state.ready && validationId && [...$('validation-stop').options].some(o=>o.value===validationId)){
      const node=state.common.nodes.findIndex(n=>n.city && n.stop_id===validationId);
      if(node>=0){state.stop=nodeKey(node);$('stop-select').value=state.stop;selectStop(true);}
      chooseValidationStop(validationId);
      $('validation-browser').open=true;
      $('lab-tab-stops')?.click();
      $('validation-browser').scrollIntoView({block:'nearest'});
    }
    // Start the ordinary current-time view""")
    js = once(js, "new URL('/v11.html',location.origin)", f"new URL('/{REPLAY}/',location.origin)")
    write(OUT / "viewer.js", js)

    html = (source / "index.html").read_text(encoding="utf8")
    html = once(html, 'src="viewer.js"', f'src="/{RELEASE}/viewer.js"')
    html = html.replace("공식 지도 V12", "공식 지도 V13").replace(f"· {REPLAY}", f"· {RELEASE}").replace(f"신림선 통합 {REPLAY}", f"신림선 통합 {RELEASE}")
    html = re.sub(r'<h2 id="about-title">.*?</p>', f'<h2 id="about-title">하교길 지도 모형</h2><p>V13({RELEASE})은 서울시 운행 실적을 반영해 구간별 차내 인원을 표시합니다. 셔틀과 정류장 바깥줄은 V12의 승차 과정을 재생합니다. <a id="v11-link" href="/{REPLAY}/">같은 시각의 V12 지도 보기</a></p>', html, count=1)
    html = once(html, '버스: 차내/정원', '셔틀: 모의 차내/정원 · 시내: 구간 평균')
    html = once(html, '<p class="mobile-caveat">', '<p class="mobile-caveat" hidden>')
    html = once(html, '<p id="city-history" class="city-history"></p>', '''<p id="city-history" class="city-history" hidden></p>
<a id="engineering-boardings" hidden></a>
<details class="load-browser"><summary>노선별 차내 인원</summary>
<label class="field" for="load-section">노선과 진행 방향</label><select id="load-section"></select>
<p id="load-estimate" class="next-bus"></p></details>
<details id="validation-browser"><summary>시내버스 30분 실측 비교</summary>
<label for="validation-stop">승강장</label><select id="validation-stop"><option value="">승강장 선택</option></select>
<label for="validation-route">노선·진행 방향</label><select id="validation-route"><option value="">승강장 전체</option></select>
<div class="validation-filters"><label>검증 기간<select id="validation-period"><option value="week">11.23–27 평일 전체</option><option value="day">선택 요일</option></select></label>
<label>30분 구간<select id="validation-time"><option value="">지도 시각</option></select></label></div>
<p id="validation-status" role="status"></p><button id="validation-retry" type="button" hidden>다시 불러오기</button>
<dl id="validation-measurements" hidden><div><dt>카드 확인 평균</dt><dd id="validation-actual"></dd></div>
<div><dt>검증 당시 V13 예측</dt><dd id="validation-forecast"></dd></div><div><dt>평균절대오차</dt><dd id="validation-mae"></dd></div>
<div><dt>오차율 (WAPE)</dt><dd id="validation-wape"></dd></div></dl>
<p><a href="/model-guide.html#half-hour">비교 방법</a> · <a href="/V261208164932/validation/stop-errors.xlsx" download>전체 정류장 엑셀</a></p></details>''')
    html = once(html, '실제 투입 차종·등록정원 미확인 · 배경 승객 미포함. 차량 표시는 통계 계산을 바꾸지 않습니다.',
                '색으로 표시한 만차 잔류는 승차 시뮬레이션 결과입니다. 시내버스의 차내 평균에는 일반 승객도 포함될 수 있습니다.')
    html = once(html, '</head>', '<style>.load-browser{margin-top:.7rem}.load-browser summary{font-weight:650;cursor:pointer}.load-browser label{display:block;margin:.65rem 0 .3rem}.load-browser select{max-width:100%}#engineering-boardings:not([hidden]){display:block;margin:.5rem 0}</style></head>')
    html = once(html, '</head>', f'<link rel="stylesheet" href="/{RELEASE}/validation.css"></head>')
    for path in [OUT / "index.html", PUBLIC / "index.html", PUBLIC / "city.html"]:
        write(path, html)
    old_guide = PUBLIC / "v12-methodology.html"
    if not old_guide.exists():
        guide = (PUBLIC / "model-guide.html").read_text(encoding="utf8")
        if '<h1>행정관 셔틀 실측과 V12의 비교</h1>' not in guide:
            raise ValueError('Missing original V12 guide')
        write(old_guide, guide)
    for name in ["model-guide.html", "methodology.html"]:
        shutil.copyfile(OUT / "guide.html", PUBLIC / name)
    write(PUBLIC / "methodology.md", f"# 하교길 시뮬레이션 V13 ({RELEASE})\n\n[시내버스 차내 인원 산정과 검증](/model-guide.html) · [V12 셔틀 대기열 산정](/v12-methodology.html)\n")
    config = json.loads((SITE / "vercel.json").read_bytes())
    for alias in ["/V13", "/V13/"]:
        if not any(item["source"] == alias for item in config["redirects"]):
            config["redirects"].append(dict(source=alias, destination=f"/{RELEASE}/", permanent=False))
    write(SITE / "vercel.json", json.dumps(config, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
