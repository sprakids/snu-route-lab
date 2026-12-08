# 하교 시뮬레이션을 코드와 자료로 읽는 법

이 프로젝트는 두 질문을 다룬다. **학생 한 사람이 어느 길로 가면 빨리 도착할까?**에는 길찾기 서비스가 답한다. **많은 학생이 동시에 떠날 때 누가 어디에서 기다리고, 차에 몇 명이 타고 있을까?**에는 시뮬레이션과 현장 자료가 답한다. 같은 지도에 승객 점, 정류장 줄, 버스 혼잡이 함께 보이지만 세 숫자는 서로 다른 자료에서 온다.

**[AI에 전달할 자료 한 번에 받기](https://raw.githubusercontent.com/sprakids/snu-route-lab/main/docs/simulation-files/simulation-reading-kit.zip)** / **[전체 파일 색인 열기](catalog.md)** / **[12월 9일 네 가지 배차 실험 파일 설명](policy-experiment.md)** / **[저장소 첫 화면](../../README.md)**

첫 발행 때 [공개 저장소 기준 시점](https://github.com/sprakids/snu-route-lab/tree/a3dfa9fa1e91d08759cbac22e3f86d0e8987430d)의 17,747개 경로와 본문 밖의 복원 대상 3,789개를 대조했다. 동일 내용이 여러 버전에 있으면 각 경로를 보존했다. 복원 대상은 서로 다른 1,835개 SHA-256에 대응하며, 해시마다 일치하는 복원 사본의 구조를 확인했다. 코드의 함수와 데이터 파일 참조, CSV의 열, JSON의 키는 실제 파일에서 읽었다. 그림 해상도나 바이너리 형식만 근거에 있는 항목은 그 정보와 파일 위치로 쓰임을 설명했다.

## 처음 읽는 순서

| 순서 | 먼저 열 파일 | 여기서 풀 수 있는 질문 |
|---|---|---|
| 1 | [정식 V13 설명서](../../shuttle_analysis/261208164932/README.md) | 지금 쓰는 버전과 평가 범위는 무엇인가? 새 날짜의 예측을 어떻게 실행하는가? |
| 2 | [지도가 실제 읽는 버전 정보](../../shuttle_analysis/simulation_viewer_2026-11-07/deployment/map_V261125170855/public/V261208164932/release.json) | `release`는 정식 V13, `replay`는 학생 이동과 줄을 가져오는 V12를 뜻한다. `cases`에서 요일과 배차에 대응하는 날짜를 찾는다. |
| 3 | [노선 구간 사전](../../shuttle_analysis/261208164932/registry.json)과 [원천 파일 기록](../../shuttle_analysis/261208164932/sources.json) | 어느 노선이 어떤 승강장에서 출발해 다음 승강장으로 가는가? 예측 당시 어떤 자료가 이미 공개됐는가? |
| 4 | [예측 진입점](../../shuttle_analysis/261208164932/forecast.py)과 [차내 인원 계산](../../shuttle_analysis/261208164932/model.py) | 날짜 하나를 넣었을 때 승하차 예측과 구간 차내 인원 예측이 각각 어느 코드에서 계산되는가? |
| 5 | [V12 셔틀 설명서](../../shuttle_analysis/261125170855/README.md)와 [현장 관측 예시](../../shuttle_analysis/field_observations_2026-11-24/admin_shuttle_counts_1352_1518.json) | 정류장 밖에서 기다리는 사람, 먼저 올라가 차 안에서 출발을 기다리는 사람을 어떻게 구분하는가? |
| 6 | [배차별 V12/V13 비교표](../../shuttle_analysis/261208164932/v12_direct_comparison.csv)와 [30분 검증표 읽는 법](../../shuttle_analysis/261208164932/half_hour/읽는법.md) | 무엇을 실측과 대조했는가? 오차 단위와 빈칸의 의미는 무엇인가? |

## 파일 사이에서 무엇이 이동하는가?

**① 실측에서 구간별 차내 평균으로.** 예를 들어, 버스가 A 승강장을 떠나 B 승강장으로 갈 때의 혼잡이 궁금하다고 하자. 필요한 값은 A에서 새로 탄 사람 수와 다르다. A에 도착하기 전부터 타고 있었던 사람도 B까지 함께 간다. `campus.py`는 방향을 가진 구간을 식별하고, `collect.py`가 준비한 시간 단위 자료에는 구간 재차인원 합계와 운행 횟수가 들어 있다. 이 합계를 같은 구간, 같은 시간의 운행 횟수로 나누면 **운행 한 번당 평균 인원**이 된다. 동일 승객이 A→B와 B→C에 모두 포함되므로 구간 인원을 더해서 하교생 수를 구할 수는 없다. [구간 만들기](../../shuttle_analysis/261208164932/campus.py) / [공개 자료 추출](../../shuttle_analysis/261208164932/collect.py) / [17시대 관측 집계 예시](../../shuttle_analysis/261208164932/observed_17h.csv)

**② 과거 기록에서 새 날짜의 예측으로.** `model.py`의 `predict`는 목표일, 요일, 노선, 구간, 시각을 맞춘다. 최근 70일 중 목표일 전에 게시된 같은 요일 자료를 최대 6일 사용한다. 이력이 충분하면 과거 평균과 기존 차량 모형에 줄 가중치를 과거 날짜를 하나씩 빼서 비교한다. 결과의 `estimated_per_pass`가 대당 예측 인원이고 `history_days`는 사용한 이력 일수다. `forecast.py`는 [선행 승하차 계산](../../shuttle_analysis/261208161501/forecast.py)도 호출한 뒤 별도 `.city-loads.csv`를 쓴다. 예측할 때 해당 날짜의 실제 결과를 미리 사용했는지 확인하려면 `last_input_release`를 본다. [V13 예측 코드](../../shuttle_analysis/261208164932/model.py) / [저장된 12월 8일 예시](../../shuttle_analysis/261208164932/forecast_20261208.csv)

**③ 줄과 차내 인원을 지도로.** [공개 자료 생성 코드](../../shuttle_analysis/261208164932/publication/export.py)는 월~금에 기준 배차와 피크 배차를 적용해 열 가지 지도용 조건을 만든다. 예를 들어 [목요일 피크 차내 예측](../../shuttle_analysis/simulation_viewer_2026-11-07/deployment/map_V261125170855/public/V261208164932/peak-thu.json)의 `loads`에는 구간별 예측값이 들어 있다. [지도 조립 코드](../../shuttle_analysis/261208164932/publication/build_viewer.py)는 여기에 [정식 V12 지도 재생 자료](../../shuttle_analysis/simulation_viewer_2026-11-07/deployment/map_V261125170855/public/V261125170855/viewer-data)를 연결한다. 지도 위 점은 재생 표본이다. 전체 인원은 원래 집계와 승객 가중치를 사용해 읽는다. 경로의 상위 폴더 이름에 V12 식별자가 남아 있어도 공개 버전은 `release.json`에서 확인한다.

**④ 현장 검증으로.** 11월 24일 15:18 행정관 관측에서 서울대입구역행의 **6명은 정류장 바깥줄**, 대학동행의 **17명은 출발 전 차 안에 있던 사람**이다. 반면 V12의 8.073명에서 V13의 2.620명으로 줄어든 수치는 11월 23~27일 피크 배차, 6,258개 구간/시간 칸에서 구한 **차량당 평균 차내 인원의 평균절대오차**다. 이 오차로 셔틀 대기시간의 정확도를 설명하면 단위와 평가 대상이 모두 달라진다. 30분 자료의 `태그표본없음`은 해당 칸에서 비교할 카드 방문 표본을 확보하지 못했다는 뜻이다. 승객이 0명이었다고 입력하면 안 된다. [현장 관측](../../shuttle_analysis/field_observations_2026-11-24/admin_shuttle_counts_1352_1518.json) / [시간 단위 비교표](../../shuttle_analysis/261208164932/v12_direct_comparison.csv) / [카드 검증 방법](../../shuttle_analysis/261208164932/half_hour/읽는법.md)

## 어느 질문에 어떤 파일이 필요한가?

| 질문 | 근거 파일과 읽는 방법 |
|---|---|
| 수업이 끝나면 몇 명이 출발하나? | [수업 기반 수요와 가정](../../shuttle_analysis/course_demand_2026-11-06/시뮬레이션_결과와_가정.md)에서 등록 인원과 모의 출발 수요를 구분하고, [정식 V12](../../shuttle_analysis/261125170855/README.md)에서 후속 변경을 읽는다. 예전 실험의 비율을 현행 규칙에 그대로 옮기지 않는다. |
| 승객이 줄을 떠나거나 다른 버스를 선택하는가? | [정식 V12 실행 코드](../../shuttle_analysis/261125170855/simulate.py)에서 어떤 엔진을 불러오는지 따라간다. 전체 색인의 `engine.py`, `policy.py`, `preferences.py`는 동일한 이름을 가진 여러 실험 사본이므로 같은 실행 폴더의 조건과 함께 읽는다. |
| 원래 차내 예측과 현장 기록이 얼마나 다른가? | [구간별 원표](../../shuttle_analysis/261208164932/scored.csv.gz)에서 일자, 배차, 노선, 구간, 시간을 맞추고 [평가 요약](../../shuttle_analysis/261208164932/validation.json)에서 분모를 확인한다. `model_only`와 정식 V12의 대응 관계를 추측하기보다 [직접 비교표](../../shuttle_analysis/261208164932/v12_direct_comparison.csv)를 사용한다. |
| 길찾기는 어디에 있는가? | [길찾기 서버](../../shuttle_analysis/app/server.py), [후보 경로 계산](../../shuttle_analysis/app/routing.py), [행정관 승차 대기](../../shuttle_analysis/app/terminal_wait.py) 순서로 읽는다. 길찾기 쪽에서 쓰는 대기 예측의 버전은 해당 서비스 자료에서 확인한다. |
| 한 학생이 같은 좌석을 두 번 차지하지 않는가? | 과거 실험 폴더의 `capacity.py`는 정원, `engine.py`는 줄과 승차 사건, `independent_analysis.json`은 해당 실행의 검산을 다룬다. 12월 9일 정책 실험의 정원 및 승객 수 검산은 [별도 실험 설명](policy-experiment.md)에 있다. |
| 왜 같은 이름의 자료가 두 군데 있는가? | `runs/.../source_snapshot/` 아래 코드는 개별 실행 당시의 사본이다. `publication/`은 공개 파일을 만드는 단계, 지도의 `public/`은 사용자가 실제로 내려받는 파일이다. 재현하려는 조건의 경로와 버전 식별자를 함께 인용한다. |
| 큰 입력이 GitHub 폴더에 안 보이면? | [복원 목록](../../archive/files.csv.gz)의 `storage`가 ZIP이면 [릴리스](https://github.com/sprakids/snu-route-lab/releases/tag/v13-team-261127)에서 해당 묶음을 받는다. 정식 V13 새 날짜 계산에는 `study-011.zip`의 원장 10개와 공통 자료 1개를 [복원 도구](../../archive/restore.py)의 `--v13`로 꺼낸다. `gzip-sibling`은 같은 경로의 압축본으로 복원하는 유형이다. [V13 실행 예시](../../shuttle_analysis/261208164932/README.md#사용) |

## 생성형 AI에 전달할 때

첨부 한 개로 시작하려면 위 ZIP을 사용한다. 압축을 풀면 `README.md`, `policy-experiment.md`, `all-files.tsv`가 있다. 첫 문서는 모형의 흐름, 둘째 문서는 배차 실험, 셋째 표는 전체 경로를 설명한다. AI가 ZIP을 열 수 없다면 첫 문서와 관련 표를 나누어 첨부한다.

이 문서와 질문에 해당하는 색인 한 묶음, 그 묶음이 가리키는 **실제 코드나 표**를 함께 첨부한다. 파일 색인은 근거를 찾는 도구다. 숫자까지 묻는다면 CSV나 JSON 본문이 필요하다. 예를 들어 “목요일 피크에 제2공학관에서 몇 명이 기다렸나?”를 묻는다면 날짜와 시각, 승차 방향, 바깥줄인지 차내 대기인지 먼저 정하고 대기 원장을 붙인다. 같은 요일의 `peak-thu.json`이라도 V13의 `loads`는 차내 인원을 담는다.

아래 문장을 질문 앞에 붙여 쓸 수 있다.

> 서울대학교 관악캠퍼스 하교 시뮬레이션을 처음 접하는 조원에게 설명해 줘. 먼저 질문의 대상이 승차 건수, 차량당 차내 인원, 정류장 바깥줄, 출발 전 차내 대기, 개인 대기시간 중 무엇인지 정해 줘. 정식 V13, V12 재생 원장, 별도 R 또는 정책 실험 중 어느 자료를 읽었는지 밝혀 줘. 결론마다 파일 경로와 함수명 또는 열 이름을 적고, 수치에는 날짜, 요일, 배차, 대상 구간, 단위와 분모를 붙여 줘. 직접 센 값, 교통카드 집계, 모형의 가정, 예측값을 구분해 줘. 필요한 표가 없으면 색인에서 추가로 열 파일을 지정해 줘.

## 이 안내서의 파일

| 경로 | 쓰임 |
|---|---|
| `README.md` | 지금 읽는 안내서. 현재 모델과 자료의 흐름을 이해하는 출발점이다. |
| [catalog.md](catalog.md) | 전체 경로를 주제와 파일명 범위별로 찾는 목차다. |
| [catalog/](catalog) 아래 TSV들 | 이름의 앞부분이 목차의 주제, 뒷번호가 페이지다. 각 행의 네 열은 경로, 기능과 의미, 확인 근거, 보관 위치다. `Git`은 저장소 본문, ZIP 이름은 복원 위치를 뜻한다. |
| [simulation-reading-kit.zip](simulation-reading-kit.zip) | 두 안내 문서와 전체 파일 색인 한 장을 담은 생성형 AI용 첨부 묶음이다. |
| [policy-experiment.md](policy-experiment.md) | 12월 9일 네 가지 배차 비교를 공식 엔진과 연결해 설명하고, 별도 작업 폴더의 파일을 안내한다. |
| [file_roles.py](file_roles.py) | 정식 V13과 반복 등장하는 엔진 부품에 대해 사람이 확인한 한국어 설명을 관리한다. |
| [recovery-evidence.tsv](recovery-evidence.tsv) | 보관 목록의 SHA-256과 전체 내용이 일치한 복원 파일에서 읽은 구조를 해시별로 기록한다. 생성형 AI가 원본을 받기 전에도 어떤 열이나 자료 형식이 있는지 확인할 수 있다. |
| [build_index.py](build_index.py) | Git 트리와 복원 목록을 읽어 경로를 모으고 함수, 열, JSON 구조와 함께 TSV를 생성한다. 저장소 루트에서 `python docs/simulation-files/build_index.py HEAD`로 갱신한다. 이 안내서 폴더는 위 표에서 관리한다. |

주석. 프로젝트의 정식 V13 설명서, 공개 지도 버전 정보, 실제 코드, 검증표와 사용자 제공 현장 관측을 근거로 작성했다. 원천 통계의 발행처는 서울특별시다. [구간별 총 승객 수](https://data.seoul.go.kr/dataList/OA-21218/S/1/datasetView.do) / [정류장별 시간대별 승차](https://data.seoul.go.kr/dataList/OA-21219/S/1/datasetView.do) / [정류장별 운행 횟수](https://data.seoul.go.kr/dataList/OA-21220/S/1/datasetView.do)
