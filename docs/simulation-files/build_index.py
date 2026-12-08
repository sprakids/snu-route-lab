"""Build the path-level reading index from a Git tree and its published recovery manifest."""
import argparse
import ast
import csv
import gzip
import hashlib
import io
import json
import re
import subprocess
import zipfile
from collections import defaultdict
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import quote
import posixpath

from file_roles import ENGINE, NAMES, V13

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
V13_ROOT = "shuttle_analysis/261208164932/"
MAP = "/map_V261125170855/public/V261208164932/"
PREFIX = "docs/simulation-files/"
LIMIT = 240
DAY = dict(zip(("mon", "tue", "wed", "thu", "fri"), "월화수목금"))
FIELD = re.compile(r"(?=.*[A-Za-z가-힣])[\w가-힣. /()%~-]{1,62}")
DATAFILE = re.compile(r"[\w가-힣.-]{1,65}\.(?:csv|json|html|gz|xlsx|br|geojson)$")
FORMAT = {
    ".log":"실행 기록", ".md":"설명 문서", ".py":"파이썬 코드", ".csv":"데이터 표", ".json":"구조화 자료",
    ".js":"화면 또는 실행 코드", ".mjs":"자바스크립트 모듈", ".cjs":"자바스크립트 모듈", ".css":"화면 서식",
    ".html":"웹 문서", ".xhtml":"웹 문서", ".png":"그림", ".jpg":"사진", ".ico":"아이콘", ".svg":"벡터 그림",
    ".woff":"웹 글꼴", ".woff2":"웹 글꼴", ".ttf":"글꼴", ".pdf":"PDF 문서", ".docx":"워드 문서",
    ".hwp":"한글 문서", ".xlsx":"엑셀 통합문서", ".zip":"압축 묶음", ".bin":"응답 바이트", ".txt":"텍스트 자료",
    ".ps1":"윈도우 실행 스크립트", ".exe":"윈도우 실행 파일", ".cs":"윈도우 프로그램 소스", ".lnk":"윈도우 바로가기",
    ".sha256":"파일 검산값", ".patch":"코드 변경 내역", ".diff":"코드 변경 내역", ".jsonl":"행 단위 기록",
    ".geojson":"지리 도형", ".ipynb":"분석 노트북", ".xml":"구조화 문서", ".response":"서버 응답 보존본",
    ".webmanifest":"웹 앱 설정", ".manifest":"응용 프로그램 설정", ".jsonc":"설정", ".lock":"의존성 버전 고정",
    ".config":"설정", ".example":"설정 예시", ".gz":"gzip 자료", ".br":"Brotli 자료", ".rst":"설명 문서",
    ".before_v7_rollback":"되돌리기 전 보존본", ".preview":"미리보기",
}
PURPOSE = {
    ".png":"분석 결과 또는 화면 상태를 눈으로 확인하는 그림", ".jpg":"촬영 자료", ".svg":"화면에 그리는 벡터 이미지",
    ".ico":"브라우저나 응용 프로그램 아이콘", ".woff":"화면 글꼴", ".woff2":"화면 글꼴", ".ttf":"화면 글꼴",
    ".pdf":"이름에 표시한 주제의 고정 판형 문서", ".docx":"회의 발언 및 논의 경과를 보존한 워드 자료",
    ".hwp":"공고, 제안 또는 회의 안건을 원문으로 확인하는 한글 자료", ".log":"실행 경과와 오류를 추적하기 위한 기록",
    ".css":"해당 화면의 배치, 글자와 표시 상태를 지정하는 스타일시트", ".bin":"화면 점검 중 저장한 응답 바이트",
    ".response":"기록 시점에 받은 서버 응답 보존본", ".txt":"수집하거나 작성한 텍스트 기록",
    ".ps1":"Windows에서 해당 작업을 실행하는 스크립트", ".exe":"로컬 시뮬레이션을 여는 Windows 실행기",
    ".cs":"실행기 동작을 정의하는 C# 소스", ".lnk":"실행 경로를 가리키는 Windows 바로가기",
    ".sha256":"원본과 복사본이 같은지 확인하는 해시", ".patch":"어떤 코드 줄이 달라졌는지 기록한 패치",
    ".diff":"두 버전의 변경 줄을 비교하는 자료", ".webmanifest":"웹 앱 설치 이름과 아이콘 등을 정하는 설정",
    ".ipynb":"분석 코드와 설명을 셀 단위로 모은 노트북", ".xml":"구조화된 설정 또는 원천 응답",
}
TOPICS = [
    ("headway", "배차간격"), ("alight", "하차"), ("boarding", "승차"), ("queue", "줄과 대기"),
    ("wait", "대기시간"), ("capacity", "차량 정원"), ("destination", "목적지"), ("walking", "도보 경로"),
    ("shuttle", "셔틀 운행"), ("load", "차내 인원"), ("speed", "이동 속도"), ("supply", "운행 공급"),
    ("route", "노선"), ("stop", "정류장"), ("dwell", "정차시간"), ("forecast", "예측"),
    ("evidence", "근거 자료"), ("replay", "재생"), ("source", "출처"), ("audit", "검산"),
    ("validation", "검증"), ("comparison", "비교"), ("field", "현장 관측"), ("travel", "이동시간"),
    ("demand","수요"), ("cohort","승객 집단"), ("scenario","시나리오"), ("profile","시간 또는 집단별 분포"),
    ("network","교통망"), ("fare","요금 또는 교통카드"), ("geometry","경로 도형"), ("calibration","보정"),
]
GROUPS = {
    "01-current": "정식 V13 계산 및 검증", "02-map": "정식 V13 지도와 다운로드",
    "03-boarding": "V13에서 호출하는 승하차 계산", "04-v12": "정식 V12 원장과 검증",
    "05-viewer": "시뮬레이션 지도와 이전 재생판", "06-route": "길찾기와 자료 수집 서비스",
    "07-runs": "날짜 식별자가 있는 연구와 과거 실행", "08-studies": "조사, 원천 자료와 그 밖의 실험",
    "09-repo": "저장소, 아카이브 및 문서", "10-recovery": "main 밖의 복원 대상",
}


def clean(value, size=125):
    return " ".join(str(value).split())[:size]


def version_group(path):
    if path.startswith(V13_ROOT): return "01-current"
    if MAP in path: return "02-map"
    if path.startswith("shuttle_analysis/261208161501/"): return "03-boarding"
    if path.startswith("shuttle_analysis/261125170855/"): return "04-v12"
    if "shuttle_analysis/simulation_viewer_2026-11-07/" in path: return "05-viewer"
    if path.startswith(("shuttle_analysis/app/", "shuttle_analysis/collector/")): return "06-route"
    if re.match(r"shuttle_analysis/\d{12}/", path): return "07-runs"
    return "08-studies" if path.startswith("shuttle_analysis/") else "09-repo"


class BlobReader:
    def __init__(self):
        self.process = subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read(self, oid):
        self.process.stdin.write(oid.encode() + b"\n")
        self.process.stdin.flush()
        header = self.process.stdout.readline().split()
        size = int(header[2])
        data = self.process.stdout.read(size)
        assert len(data) == size and self.process.stdout.read(1) == b"\n"
        return data

    def close(self):
        self.process.stdin.close()
        self.process.wait()


def evidence_keys(record):
    if not isinstance(record, dict): return ""
    keys = [k for k in record if isinstance(k, str) and FIELD.fullmatch(k)]
    return ", ".join(keys[:8])


def json_shape(data):
    if isinstance(data, list):
        first = data[0] if data else None
        return "배열 " + str(len(data)) + "개" + (" / 항목 키 " + evidence_keys(first) if evidence_keys(first) else "")
    if isinstance(data, dict):
        keys = evidence_keys(data)
        if keys: return "키 " + keys
        child = next(iter(data.values()), None)
        return f"식별자별 항목 {len(data)}개" + (" / 하위 키 " + evidence_keys(child) if evidence_keys(child) else "")
    return "단일 JSON 값"


def inspect_blob(name, raw):
    suffix = PurePosixPath(name).suffix.lower()
    if not raw: return "", "빈 파일"
    if suffix == ".gz":
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = stream.read(2_000_001)
        suffix = PurePosixPath(name[:-3]).suffix.lower()
    if suffix == ".png" and raw.startswith(b"\x89PNG"):
        return "", f"PNG {int.from_bytes(raw[16:20], 'big')} × {int.from_bytes(raw[20:24], 'big')} px"
    if suffix in (".zip", ".xlsx", ".docx") and zipfile.is_zipfile(io.BytesIO(raw)):
        with zipfile.ZipFile(io.BytesIO(raw)) as arc:
            return "", f"컨테이너 내부 항목 {len(arc.namelist())}개"
    if suffix == ".br": return "", "Brotli 보존 형식"
    if suffix not in (".json", ".geojson", ".csv", ".py", ".js", ".cjs", ".mjs", ".html", ".md", ".css", ".log", ".ps1", ".txt"):
        return "", FORMAT.get(suffix,"파일 형식") + " / Git 원본"
    if suffix in (".csv",".json",".geojson") and len(raw)>3_000_000:
        raw=raw[:2_000_000]
    try: content = raw.decode("utf-8-sig")
    except UnicodeDecodeError: content = raw[:200000].decode("cp949", errors="replace")
    if suffix == ".py":
        try: tree = ast.parse(content)
        except (SyntaxError, ValueError): return "", "파이썬 원문, 구문 분석 불가"
        funcs = [n.name for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))]
        docs = clean(ast.get_docstring(tree) or "", 190)
        files = list(dict.fromkeys(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and DATAFILE.fullmatch(n.value)))
        refs = []
        if funcs: refs.append("정의 " + ", ".join(funcs[:8]))
        if files: refs.append("코드에 명시한 파일 " + ", ".join(files[:5]))
        return docs, " / ".join(refs) or "파이썬 모듈 본문"
    if suffix in (".json",".geojson"):
        try: return "", json_shape(json.loads(content))
        except ValueError:
            keys = re.findall(r'"([a-zA-Z][a-zA-Z_0-9]{1,35})"\s*:',content[:3000])
            return "", "선두 키 " + ", ".join(list(dict.fromkeys(keys))[:8]) if keys else "선두 구조만 확인"
    if suffix == ".csv":
        fields = next(csv.reader(io.StringIO(content)), [])
        labels = [clean(k,55) for k in fields[:9] if FIELD.fullmatch(k)]
        return "", "열 " + ", ".join(labels)[:195] if labels else f"첫 행 {len(fields)}열, 열 이름 확인 필요"
    if suffix in (".html",".md"):
        pattern = r"<title[^>]*>([^<]+)" if suffix==".html" else r"^#\s+(.+?)\s*$"
        title = re.search(pattern,content[:100000], re.I|re.M)
        return "", "제목 " + clean(title[1],110) if title else "문서 본문"
    if suffix in (".js",".mjs",".cjs"):
        funcs = re.findall(r"\b(?:function|class)\s+([a-zA-Z_$][\w$]+)",content[:180000])
        refs = re.findall(r"""["']([\w.-]+\.(?:json|gz|csv|br))["']""",content[:180000])
        return "", " / ".join(s for s in ("정의 " + ", ".join(dict.fromkeys(funcs[:8])) if funcs else "", "참조 " + ", ".join(dict.fromkeys(refs[:5])) if refs else "") if s) or "자바스크립트 본문"
    if suffix==".log": return "", f"로그 {len(content.splitlines())}줄"
    if suffix==".css":
        selectors = list(dict.fromkeys(re.findall(r"\.([a-zA-Z][\w-]{2,45})\s*[{,:> ]", content[:80000])))
        return "", "선택자 " + ", ".join(selectors[:6]) if selectors else "스타일 규칙"
    return "", f"텍스트 {len(content.splitlines())}줄"


def case_day(name):
    match = re.search(r"(?:^|[-_/])(peak|regular)[-_](mon|tue|wed|thu|fri)(?:[./_-]|$)", name)
    return (("피크" if match[1] == "peak" else "기준") + " 배차 " + DAY[match[2]] + "요일") if match else ""


def data_role(name, evidence):
    """Prefer the actual fields over an ambiguous basename such as inputs or result."""
    schemas=[
        (("queue_entry_half_hour","mean_wait_min"),"줄에 합류한 30분 구간과 정류장별 모의 대기시간을 비교하는 표다."),
        (("old_start","new_access"),"승객 집단별 원래 출발과 변경된 출발 또는 접근 선택을 연결하는 실험 입력이다."),
        (("dest_before","dest_after"),"저녁 승객 집단의 목적지와 경로 선택이 조건 변경 전후에 어떻게 달라졌는지 기록한다."),
        (("from_target","to_target"),"조건을 바꿨을 때 대상 승차지로 이동한 수요와 다른 승차지로 빠져나간 수요를 비교한다."),
        (("training_dates","selection_rule"),"어느 날짜를 보정에 썼고 어떤 기준으로 후보를 골랐는지 평가한다."),
        (("사용년월","00시승차총승객수"),"월별 교통카드 통계에서 정류장, 노선과 시각별 승하차 건수를 찾는 표다."),
        (("source_rows","target_segments"),"가져온 원천 행 수와 대상 구간을 기록해 수집 범위를 검산한다."),
        (("frozen_payloads","changes"),"실험 수정 전후의 고정 입력, 새로 바꾼 조건과 기준 버전을 기록한다."),
        (("course_end_events","latest_simulation"),"강의 종료 자료와 그 시점의 시뮬레이션 결과를 연결하는 버전 기록이다."),
        (("history","model_only"),"과거 관측 추정과 차량 모형 자체의 기준값을 대조할 수 있는 결과다."),
        (("case","candidates"),"해당 조건에 적용할 후보군을 비교할 때 사용하는 자료다."),
        (("request","candidates"),"같은 경로 질의에 반환한 이동 후보를 보존해 추천 결과를 비교한다."),
        (("sha256","downstream","totals"),"해당 일자의 승하차 총량 및 하류 자료를 출처와 연결한 입력이다."),
        (("model_sha256","prepared_sha256"),"어느 코드와 준비된 입력으로 이 조건을 시작했는지 해시로 식별한다."),
        (("model_sha256","elapsed_seconds"),"어떤 코드로 조건을 실행했는지와 처리 시간 및 상태를 기록한다."),
        (("queue_weight","queued_"),"실행 도중 대기 중인 승객 가중치와 진행 상태를 기록한다."),
        (("load","runs","mean_per_pass"),"구간 재차인원 합계와 운행 횟수를 대응시켜 대당 평균을 비교한다."),
        (("stop","hour","metric","passengers"),"정류장과 시각, 지표 종류에 따라 승객 수를 비교하는 표다."),
        (("queue_step_seconds","queues"),"재생 화면의 승객 이동과 시각별 정류장 대기열을 제공한다."),
        (("start_second","interval_seconds","end_second"),"시작부터 종료까지 일정 간격으로 조회하는 시뮬레이션 시계열이다."),
        (("status","audit_sha256"),"해당 실행을 검산한 상태와 검산 자료의 식별값을 기록한다."),
        (("source_dates","applied_weekdays"),"운행 조건을 추정한 날짜와 그 조건을 적용하는 요일을 함께 제시한다."),
        (("departure_second","building","particle_id"),"건물별 승객 집단의 출발 시각을 재배정한 내역을 기록한다."),
        (("osm3s","elements"),"OpenStreetMap 원천 응답에서 도로, 시설 또는 보행망의 위치와 연결 관계를 조회한다."),
    ]
    for fields,role in schemas:
        if all(f in evidence for f in fields): return role
    patterns=[
        ("class_release_map","수업 종료와 출발 집단을 연결하는 대응 자료다."),
        ("class_endings_source","강의 종료 시각과 수요를 재구성할 때 참조하는 원천 자료다."),
        ("full_flag","만차 표시 자료의 분포와 누락 범위를 확인한다."),
        ("nearby_8_routes_daily","캠퍼스 주변 여덟 노선의 카드 기록을 일자별로 비교하는 표다."),
        ("campus_daily","교내 정류장의 카드 통계를 일자별로 비교하는 표다."),
        ("peer_calibration","다른 보정안의 입력, 후보 또는 사용 조건을 대조하는 자료다."),
        ("headway","운행 편 사이의 시간 간격을 비교할 때 사용하는 자료다."),
        ("map-stats","지도 재생 조건에서 집계한 통계를 보여준다."),
        ("field-comparison","모형의 예측과 현장 관측을 같은 조건에 맞춰 대조한 결과다."),
        ("journey-comparison","조건을 바꾸었을 때 이동 전체에 걸린 시간이나 경로가 어떻게 달라졌는지 대조한다."),
        ("independent_verification","주 계산과 별도로 수행한 검산 결과를 확인한다."),
        ("rollback-status","어떤 버전 또는 실험 조건을 되돌렸는지 확인하는 상태 기록이다."),
        ("target_routes","수집이나 분석 범위에 포함한 대상 노선을 지정한다."),
        ("future_evaluation","추후 평가에 쓸 관측과 검증 방법을 기록한 계획이다."),
        ("creation_manifest","새 실험의 부모 버전과 고정한 코드 또는 입력을 식별한다."),
        ("source_manifest","근거 자료가 나온 위치와 파일 식별 정보를 연결한다."),
        ("shuttle_network","셔틀 노선과 정류장 연결 관계를 이동 계산에 제공한다."),
        ("route_candidates","출발지에서 선택할 수 있는 노선, 접근 보행과 승차 정류장을 비교한다."),
        ("chart","시뮬레이션 결과를 그래프로 표시할 때 쓰는 집계 데이터다."),
        ("validation","모형이나 화면이 해당 조건을 만족했는지 점검한 자료다."),
        ("verification","해당 결과를 별도로 검산한 절차 또는 결과를 기록한다."),
        ("receipt","수집이나 작업을 수행한 당시의 처리 내역을 보존한다."),
        ("manifest","자료 묶음의 항목이나 버전을 식별하는 목록이다."),
        ("comparison","같은 기준에 맞춘 조건별 결과를 서로 대조하는 자료다."),
    ]
    for token,role in patterns:
        if token in name: return role
    return ""


def description(path, doc, evidence):
    file = PurePosixPath(path)
    name, ext = file.name, file.suffix.lower()
    stem = name.split(".")[0]
    case = case_day(path)
    prefix = case + ". " if case else ""
    if path.startswith(V13_ROOT) and path[len(V13_ROOT):] in V13: return V13[path[len(V13_ROOT):]]
    if MAP in path:
        if "/validation/" in path:
            if ext == ".xlsx": return "카드 기반 정류장별 오차 집계를 읽을 수 있는 엑셀 통합문서다."
            if ext == ".zip": return "정류장, 노선, 시간별 검증표를 함께 내려받는 압축 파일이다."
            return prefix + ("해당 배차의 평일 합산" if "week" in name else "해당 요일의") + " 30분 검증 화면용 정류장 오차 집계다."
        if name.endswith("-engineering.csv"): return prefix + "목요일 제2공학관의 카드 기반 승하차 추정표다."
        if name.endswith("-queues.csv"): return prefix + "목요일 제2공학관의 차량 도착 및 승차 후 잔류 대기 시나리오다."
        if case and ext == ".json": return prefix + "시내 및 마을버스 구간별 시간대 차내 인원 예측을 지도에 제공한다."
        maps = {"index.html":"정식 V13 지도 진입 페이지다.", "city-loads.js":"재생 시각과 구간에 맞는 V13 차내 인원 예측을 지도에 연결한다.",
                "viewer.js":"정식 지도에서 승객, 정류장, 차량의 재생 상태와 사용자 조작을 처리한다.", "guide.html":"정식 지도에 적용한 모형과 출처를 읽는 안내 페이지다.",
                "v12-comparison.csv":"정식 V12와 V13의 차내 오차 비교표를 지도 이용자에게 제공한다.",
                "validation.js":"검증 화면에서 날짜 및 배차별 오차 자료를 불러와 표시한다.", "validation.css":"검증 화면의 표, 색상과 배치를 지정한다."}
        if name in maps: return maps[name]
    if path.startswith("shuttle_analysis/261208164932/half_hour/결과/"):
        return f"{stem} 표. 반시간 태그 방문과 예측 또는 공식 한 시간 실적을 검산할 때 쓴다."
    if name in ENGINE and (ENGINE[name][0] in evidence or (name=="engine.py" and doc)):
        return ENGINE[name][1]
    if name=="README.md" and path=="README.md": return "정식 버전, 실행 방법, 과거 모형과 검증 결과를 연결하는 프로젝트 입구다."
    if name in NAMES: return prefix + NAMES[name]
    if name.startswith("progress-"): return prefix + "실행 도중 남긴 진행 상태다. 최종 측정값은 같은 실행의 결과표에서 찾는다."
    if path.startswith("archive/"):
        desc = {"files.csv.gz":"보관 당시 원래 경로, 크기, 해시와 ZIP 위치를 연결한다.", "regenerable_runs.csv.gz":"정리한 재생성 가능 실행 기록의 복구 단서를 제공한다.",
                "replay_copies.csv.gz":"압축본에서 복원 가능한 과거 재생 JSON과 해시를 연결한다.", "parts.json":"다운로드할 릴리스 묶음별 이름, 크기와 해시를 기록한다.",
                "restore.py":"릴리스 ZIP에서 필요한 입력을 원래 경로로 복원하고 해시를 점검한다.", "restore_replays.py":"gzip 사본을 풀어 과거 재생 JSON을 복원한다.",
                "inventory.json":"보관 작업 당시 파일 수와 보관 형식별 규모를 요약한다.", "excluded.csv":"공개 보관에서 제외한 경로와 이유를 기록한다.",
                "cleanup.json":"저장 공간 정리 작업의 결과다.", "cleanup-verification.json":"정리 뒤 보존 여부를 점검한 기록이다."}
        if name in desc: return desc[name]
    if name.startswith(("graphs-","viewer-")) and ext==".js": return "그래프의 정류장과 시간 구간 선택을 처리한다." if name.startswith("graphs-") else "해당 버전 지도에서 사람과 차량의 이동을 재생한다."
    if case and name.startswith(("peak-","regular-")) and any(x in path for x in ("/viewer-data/","/map-data/","/capacity_v","/local-map/","/public/data/")):
        return prefix + "지도 재생기가 이 조건의 승객 및 운행 상태를 읽는 데이터 조각이다."
    if case and name.startswith(("regular-","peak-")) and ext in (".br",".gz",".json"):
        return prefix + "조건에 대응하는 저장 데이터다. 같은 폴더의 공통 자료 및 설정과 짝지어 읽는다."
    if name.startswith("run-") and ext==".json": return prefix + "각 조건을 실행해 남긴 상태와 계산 결과를 담는다."
    if name.startswith("physical_paths_"): return "후보 보행 경로별 거리, 이동시간, 계단과 경사 구간을 저장해 선택 비용을 계산할 때 쓴다."
    if "field_observations_" in path and ext==".json": return f"{stem} 현장 관측 또는 그 대조 기록이다. 기록 시점, 장소와 관측 대상을 함께 읽는다."
    if "LICENSE" in name or "-OFL" in name or "NOTICES" in name: return "동봉한 구성 요소의 저작권 및 재배포 조건을 기록한다."
    if ext==".py" and doc: return doc
    if ext in (".md",".html") and evidence.startswith("제목 "):
        return "‘" + evidence[3:] + ("’에 관한 웹 페이지다." if ext==".html" else "’를 설명하는 문서다.")
    topics = [korean for token,korean in TOPICS if token in name.lower()][:3]
    topic = ", ".join(topics) or stem
    if ext==".py":
        if name.startswith(("test_", "check", "verify", "validate")): return f"{topic}의 동작이나 결과를 점검한다. 검사 대상은 정의와 코드 참조에서 확인한다."
        return f"{topic} 처리를 수행하는 스크립트다. 호출할 함수와 직접 참조는 근거 열에 적었다."
    if ext in (".json",".gz",".br",".csv",".js",".cjs",".mjs"):
        if name.startswith("audit-"): return prefix + "실행의 사건 또는 계산 과정을 검산하기 위한 자료다."
        if "prepared" in name: return "실험 전에 가공해 둔 입력으로 같은 조건의 재실행에 쓴다."
        if "common." in name: return "여러 조건에서 공통으로 읽는 자료를 묶은 파일이다."
        if name.startswith("page_"): return "원천 자료를 페이지 단위로 받아 보관한 응답이다. 페이지 번호로 다른 조각과 연결한다."
        if ext not in (".js",".mjs",".cjs"):
            role=data_role(name,evidence)
            if role: return prefix+role
            columns=evidence.split("열 ",1)[1] if "열 " in evidence else ""
            if columns:
                return prefix+f"{stem} 표. "+", ".join(columns.split(", ")[:4])+" 열로 관측 또는 계산 행을 구분해 읽는다."
            keys=evidence.partition("키 ")[2]
            if keys:
                return prefix+f"{stem} 자료에서 "+", ".join(keys.split(", ")[:4])+" 항목을 찾아 "+topic+"의 내용을 확인한다."
        return prefix + f"{topic}에 관한 " + ("처리와 표시를 구현한다." if ext in (".js",".cjs",".mjs") else "레코드를 담는다. 세부 내용은 구조와 경로에서 확인한다.")
    if name.startswith(("marker-", "layers")) and ext==".png": return "지도 마커, 그림자 또는 레이어 선택을 표시하는 Leaflet 이미지다."
    if ext in PURPOSE: return f"{stem} / {PURPOSE[ext]}."
    return f"{name} — {FORMAT.get(ext,'패키지 또는 저장소 메타데이터')}. 해당 폴더의 구성 및 보존 상태를 해석할 때 참조한다."


def recovery_evidence(manifest, paths, refresh):
    target=OUT/"recovery-evidence.tsv"
    if refresh:
        candidates=defaultdict(list)
        for row in manifest:
            if row["path"] not in paths:
                candidates[row["sha256"]].append(row)
        entries=[]
        for digest, copies in sorted(candidates.items()):
            for row in copies:
                source=ROOT/row["path"]
                if not source.is_file() or source.stat().st_size!=int(row["bytes"]): continue
                with source.open("rb") as f:
                    if hashlib.file_digest(f,"sha256").hexdigest()!=digest: continue
                    f.seek(0)
                    _, evidence=inspect_blob(source.name,f.read())
                entries.append((digest,evidence.replace(" / Git 원본","").rstrip(" ,")))
                break
        if not entries: raise ValueError("No hash-matched restored files available for inspection")
        with target.open("w",encoding="utf8",newline="") as stream:
            writer=csv.writer(stream,delimiter="\t",lineterminator="\n")
            writer.writerow(["sha256","structure"])
            writer.writerows(entries)
    with target.open(encoding="utf8",newline="") as stream:
        return {r["sha256"]:r["structure"] for r in csv.DictReader(stream,delimiter="\t")}


def catalog(revision, refresh=False):
    output = subprocess.check_output(["git","ls-tree","-rz",revision],cwd=ROOT)
    paths = {}
    for entry in output.decode().split("\0"):
        if not entry: continue
        meta,path = entry.split("\t",1)
        if not path.startswith(PREFIX): paths[path] = meta.split()[2]
    blobs = BlobReader()
    @lru_cache(maxsize=None)
    def inspect(oid, name):
        return inspect_blob(name,blobs.read(oid))
    rows = defaultdict(list)
    try:
        for path,oid in paths.items():
            name = PurePosixPath(path).name
            doc, evidence = inspect(oid,name)
            rows[version_group(path)].append((path,description(path,doc,evidence),evidence,"Git"))
        with gzip.open(io.BytesIO(blobs.read(paths["archive/files.csv.gz"])), "rt",encoding="utf-8-sig",newline="") as source:
            manifest = list(csv.DictReader(source))
        recovery=recovery_evidence(manifest,paths,refresh)
        known = {r["sha256"]:paths[r["path"]] for r in manifest if r["path"] in paths and r["storage"]=="git"}
        for r in manifest:
            path = r["path"]
            if path in paths: continue
            name = PurePosixPath(path).name
            doc, evidence = "", "보관 목록의 경로 및 크기 " + r["bytes"] + " B. 용도는 경로 기준 추정"
            if r["sha256"] in recovery:
                evidence="보관 해시와 일치한 파일 / "+recovery[r["sha256"]]
            elif r["sha256"] in known:
                oid=known[r["sha256"]]
                payload=blobs.read(oid)
                if hashlib.sha256(payload).hexdigest()==r["sha256"]:
                    doc, evidence=inspect_blob(name,payload)
                    evidence="내용이 같은 Git 파일과 대조 / "+evidence
            rows["10-recovery"].append((path,description(path,doc,evidence),evidence,r["storage"]))
    finally: blobs.close()
    return rows


def build_upload(rows):
    """Build a deterministic single attachment; keep source links usable outside the checkout."""
    table=io.StringIO(newline="")
    writer=csv.writer(table,delimiter="\t",lineterminator="\n")
    writer.writerow(["경로","기능과 의미","확인 근거","보관 위치"])
    writer.writerows(sorted(row for group in rows.values() for row in group))
    def portable_link(match):
        target=match[1]
        if target.startswith(("http://","https://","#")) or target in ("policy-experiment.md","README.md"):
            return match[0]
        path,sep,anchor=target.partition("#")
        norm=posixpath.normpath(posixpath.join(PREFIX,path))
        return "](https://github.com/sprakids/snu-route-lab/blob/main/"+quote(norm)+sep+quote(anchor)+")"
    contents={"all-files.tsv":table.getvalue()}
    for name in ("README.md","policy-experiment.md"):
        document=(OUT/name).read_text(encoding="utf8")
        contents[name]=re.sub(r"\]\(([^)]+)\)",portable_link,document)
    with zipfile.ZipFile(OUT/"simulation-reading-kit.zip","w") as bundle:
        for name,body in contents.items():
            entry=zipfile.ZipInfo(name)
            bundle.writestr(entry,body.encode("utf8"),compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    parser.add_argument("--inspect-restored",action="store_true",help="Refresh schema evidence from locally restored files whose full SHA-256 matches")
    args=parser.parse_args()
    rows=catalog(args.revision, args.inspect_restored)
    folder=OUT/"catalog"
    folder.mkdir(exist_ok=True)
    toc=["# 전체 파일 색인", "", "TSV 표는 탭으로 열을 나눈 UTF-8 텍스트다. 각 경로에 용도, 설명의 근거, 보관 위치가 한 줄씩 있다. 표를 클릭해 보거나 GitHub의 Raw 버튼으로 내려받아 생성형 AI에 필요한 표만 첨부할 수 있다.", "",
         "원본 트리의 파일을 한 번씩 싣고, 보관 목록에서만 찾을 수 있는 경로는 마지막 묶음에 실었다. 이 안내서 폴더 자체의 구성은 [읽기 안내](README.md#이-안내서의-파일)에 있다. 전체 경로는 저장소 루트를 기준으로 한다.", ""]
    seen=set()
    for key,title in GROUPS.items():
        group=sorted(rows[key])
        toc.extend([f"## {title} ({len(group):,}개)", "", "| 표 | 첫 경로 | 마지막 경로 |","|---|---|---|"])
        for start in range(0,len(group),LIMIT):
            chunk=group[start:start+LIMIT]
            name=f"{key}-{1+start//LIMIT:02d}.tsv"
            seen.add(name)
            with (folder/name).open("w",encoding="utf8",newline="") as f:
                writer=csv.writer(f,delimiter="\t",lineterminator="\n")
                writer.writerow(["경로","기능과 의미","확인 근거","보관 위치"])
                writer.writerows(chunk)
            toc.append(f"| [{name} ({len(chunk)}개)](catalog/{name}) | `{chunk[0][0]}` | `{chunk[-1][0]}` |")
        toc.append("")
    stale={f.name for f in folder.glob("*.tsv")}-seen
    if stale: raise ValueError(f"Review obsolete catalogue pages: {sorted(stale)}")
    (OUT/"catalog.md").write_bytes(("\n".join(toc).rstrip()+"\n").encode())
    build_upload(rows)
    print("Indexed",sum(map(len,rows.values())),"paths in",len(seen),"tables")


if __name__=="__main__":
    main()
