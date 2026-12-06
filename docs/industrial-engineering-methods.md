# 서울대 하교길 실험실에서 사용한 산업공학 기법

제2공학관에서 수업을 마친 학생은 건물 앞에서 시내버스를 기다릴 수도 있고, 행정관까지 걸어가 셔틀을 탈 수도 있습니다. 어느 쪽이 빠른지는 보행 거리, 정류장에 도착하는 시각, 먼저 기다리는 사람 수, 다음 차의 남은 자리에 달려 있습니다. 이 프로젝트는 **학생과 차량의 움직임을 재현하고, 대기가 쌓이는 곳을 찾아, 그 대기까지 고려한 하굣길을 추천**합니다.

아래의 **정식**은 V12 시뮬레이션 또는 길찾기에 구현된 기능입니다. **연구**는 별도로 실행한 분석·실험·검산입니다. 윗공대 승차지와 저녁 수요를 조정한 모델은 연구 후보 **R261127183058**입니다. [강의 목록](https://snu-ie-406-434-note.vercel.app/lectures.html) · [프로젝트 설명][s0] · [하교길 길찾기](https://snu-route-lab.vercel.app/) · [시뮬레이션 지도](https://snu-shuttle-simulation.vercel.app/)

## 1. 셔틀을 얼마나 기다리는지 계산하기

| 기법 | 적용 | 프로젝트에서 한 일과 그 이유 |
|---|---|---|
| **이산사건 시뮬레이션** | 정식 | 학생 도착, 차량 복귀, 승차 시작, 만차, 출발, 경로 변경을 발생 순서대로 처리합니다. 그래야 같은 15시 18분 안에서도 차가 문을 열면서 바깥줄이 줄어드는 모습을 재현할 수 있습니다. [3장 43쪽][c3.43] · [시뮬레이션 엔진][s1] |
| **대기행렬과 선착순 승차(FIFO)** | 정식 | 같은 차를 탈 수 있는 학생 중 먼저 기다린 사람부터 빈자리만큼 태웁니다. 만차로 못 탄 학생은 다음 차를 기다리거나 다른 경로로 이동합니다. [8장 24쪽][c8.24] · [승차 순서를 처리하는 코드][s1] |
| **처리용량과 산출률** | 정식·연구 | 처리용량은 일정 시간에 태울 수 있는 최대 인원이고, 산출률은 실제 태운 인원을 시간으로 나눈 값입니다. 행정관 서울대입구역행 피크에 44인승 두 대가 오면 공급은 88석입니다. 실제 승차 인원과 출발 후 남은 줄은 따로 집계합니다. [8장 9쪽][c8.9] · [차량 운영 규칙][s2] |
| **병목 분석과 수요·공급 대응** | 정식 지도·연구 | 요일·정류장·30분 구간별로 줄 길이, 대기시간, 누적 대기 인·분을 비교했습니다. 유입이 많아도 금방 태우는 곳과 여러 배차에 걸쳐 대기가 남는 곳을 구분해 기준 배차와 피크 배차를 평가했습니다. [8장 8~9쪽][c8.8] · [정류장별 병목 보고서][s3] |
| **공정 분해와 흐름시간** | 정식 | 여정을 정류장까지 걷기 → 바깥줄 대기 → 탑승 후 출발 대기 → 차내 이동 → 목적지까지 걷기로 나눴습니다. 바로 탄 학생도 차 안에서 출발을 기다릴 수 있으므로, 승객이 시간을 어디에서 쓰는지 단계별로 계산합니다. [5장 39~40쪽][c5.39] · [8장 24쪽][c8.24] · [길찾기에 제공하는 대기시간][s2] |
| **스케줄링과 공유 자원 제약** | 정식 | 행정관 부근에 복귀한 시각, 승차 위치를 쓸 수 있는 시각, 출발시각을 구분했습니다. 한 방향의 앞 배차가 승차 위치를 쓰고 있으면 다음 배차가 기다리도록 해, 같은 공간을 동시에 사용할 수 있는 범위를 모델에 반영했습니다. [3장 31쪽][c3.31] · [승차 위치 운영 가정][s2] |
| **리틀의 법칙** | 연구 검산 | 아래 식의 양쪽이 같은 대기 기록을 설명하는지 확인했습니다. 길찾기의 개인 대기시간은 학생의 줄 합류 시각과 실제 모의 승차 시각의 차이로 구합니다. [8장 28쪽][c8.28] · [대기 기록 검산 코드][s4] |
| **서비스 변동성 분석** | 연구 예제 | 무작위로 정류장에 도착하고 다음 차량에 탈 수 있다고 가정했습니다. 버스가 10분마다 오면 평균 5분을 기다리지만, 5분·15분 간격이 번갈아 오면 평균 6.25분을 기다립니다. 평균 배차간격이 같아도 긴 공백에 도착할 가능성이 더 크기 때문입니다. [8장 20~27쪽][c8.23] · [비교 계산][s5] |

**리틀의 법칙을 우리 정류장에 대입하면** `평균 줄 길이(명) = 분당 평균 줄 합류 인원(명/분) × 평균 바깥줄 대기시간(분)`입니다. 프로젝트 검산에서는 먼저 시간에 따라 변하는 줄 아래의 면적을 구하고, 별도로 같은 학생들이 줄에서 보낸 시간을 합산했습니다. 예를 들어 6명이 2분간 기다리면 양쪽 모두 12인·분입니다. 중간에 다른 경로로 빠진 사람도 줄에 있었던 동안에는 포함됩니다. 정해진 시간창만 잘라 계산할 때는 시작 전에 합류했거나 끝난 뒤 나간 학생의 대기도 같은 경계로 잘라야 비교가 맞습니다. [검산 구현][s4]

## 2. 어디로 갈지 예측하고 경로를 추천하기

| 기법 | 적용 | 프로젝트에서 한 일과 그 이유 |
|---|---|---|
| **시스템적 사고와 수리적 모델링** | 정식 | 강의실, 학생, 보행로, 정류장, 차량을 연결했습니다. 한 정류장 줄을 줄여도 다른 정류장에서 더 오래 기다릴 수 있으므로, 출발부터 목적지 도착까지를 봅니다. [1장 7~15쪽][c1.11] · [프로젝트의 문제 정의][s0] |
| **확정적 모형과 확률적 모형의 결합** | 정식·연구 | 시간표·노선·정원처럼 주어진 값과, 수업 후 언제 떠날지·어느 수단을 고를지처럼 개인차가 있는 값을 함께 사용합니다. 수업 종료시각과 정류장 도착시각을 구분할 수 있습니다. [3장 8~10쪽][c3.10] · [수요 추정의 입력과 가정][s6] |
| **수요예측과 시간대별 패턴 분석** | 정식·연구 | 강의별 수강 인원·종료시각·건물로 정류장 유입을 추정했습니다. 길찾기에서는 과거 교통자료를 요일·시간대·노선 구간별로 집계해 평소 버스 이용량을 예측합니다. 앞의 값은 수업에서 출발하는 사람, 뒤의 값은 해당 버스 구간을 이용하는 사람을 대상으로 합니다. [8장 35~39쪽][c8.37] · [수업 기반 추정][s6] · [요일별 예측 코드][s7] |
| **네트워크 모델과 최단경로** | 정식 길찾기 | 지점은 노드, 지점을 잇는 보행로는 연결선으로 표현합니다. 보행망에서는 다익스트라 알고리즘으로 비용이 최소인 경로를 찾습니다. 버스·셔틀을 포함한 여정은 가능한 승차·환승 후보를 생성한 뒤 비교합니다. [3장 30쪽][c3.30] · [8장 17쪽][c8.17] · [보행 경로 탐색][s8] |
| **다기준 의사결정과 가중합 평가** | 정식 길찾기 | 총시간·혼잡·도보·환승을 각각 평가하고 사용자가 지정한 중요도로 합산합니다. 같은 출발지라도 ‘빨리 도착하기’와 ‘덜 걷기’를 중시하는 학생에게 서로 다른 경로를 추천할 수 있습니다. [6장 7쪽][c6.7] · [가중치와 경로 순위][s8] |
| **선호·효용에 기초한 선택 모형** | 정식·연구 | 모의 학생은 걷는 거리, 눈앞의 줄, 만차 경험, 이미 기다린 시간에 따라 다른 경로를 선택할 수 있습니다. 사이트 사용자가 지정하는 경로 가중치와 시뮬레이션 속 학생에게 적용하는 확률은 구분합니다. [6장 25~26쪽][c6.26] · [행동 확률 코드][s1] |
| **인간공학적 보행 부담 평가** | 정식에서 경사 고려·연구에서 계수 비교 | 오르막과 내리막의 부담이 다르도록 보행 선택 비용을 계산했습니다. 연구 예시에서 같은 약 234m 길의 체감거리는 내리막 방향 약 176m, 반대 방향 약 467m였습니다. 이 값은 경사 가정에서 나온 선호 비용이며 물리적 거리와 실제 보행시각은 따로 계산합니다. [5장 3~4쪽][c5.4] · [양방향 경로 비교][s9] · [정식 모델의 경사 반영][s2] |

## 3. 실측과 비교해 모델을 개선하기

| 기법 | 적용 | 프로젝트에서 한 일과 그 이유 |
|---|---|---|
| **현장 측정 설계와 기술통계** | 현장 검증 | 바깥줄, 차내 대기, 시간당 승차 건수, 한 사람의 대기시간을 구분했습니다. 11월 24일 15:18 행정관에서 센 서울대입구역행 6명은 바깥줄, 대학동행 17명은 차내 대기였습니다. 관측 초를 모를 때는 해당 1분의 범위를 확인하고, 각 줄 길이가 유지된 시간으로 절대오차를 가중했습니다. [3장 4쪽][c3.4] · [현장 기록][s20] · [오차 집계 방식][s10] |
| **표본에 기초한 추정과 민감도 분석** | 신림선 수요 연구 | 관악산역 직접 환승과 오전 교내 하차 카드 기록을 이용했습니다. 오전 기록이 포착되는 비율을 바꾸어 목요일 15~19시 학생 하교 수요를 240·320·400명으로 비교했습니다. 320명은 기준 시나리오이며, 세 값은 가정에 따른 결과입니다. [3장 38쪽][c3.38] · [시나리오 산출 코드][s11] |
| **몬테카를로 시뮬레이션과 입력분포** | 초기 수요 연구 | 보행 속도와 강의실을 나서는 데 걸리는 시간을 삼각분포에서 뽑고 난수 시드를 달리해 10회 반복했습니다. 계수와 입력을 유지해도 우연한 추첨에 따라 정류장 유입이 얼마나 달라지는지 확인했습니다. [3장 42~48쪽][c3.46] · [난수 생성·반복 실험][s12] |
| **회귀분석과 제약이 있는 최적화** | 별도 예측 연구 | 시내버스 과거 평균에 현재·직전 시간의 수업 수요와 교외 배경 수요를 얼마나 반영할지 회귀계수로 추정했습니다. 계수의 허용 범위를 정하고 지나치게 큰 계수에 벌점을 줬습니다. 평가에서는 단순한 요일별 과거 평균이 결합 회귀모형보다 잘 맞았습니다. [1장 26쪽][c1.26] · [계수 추정][s13] · [결과 보고서][s14] |
| **통제된 비교실험과 대안 탐색** | 윗공대 R 연구 | 하루 총하교 인원과 차량 공급을 고정하고 302동 저녁 출발 비중과 인근 정류장 선택을 바꾼 여섯 조건을 비교했습니다. 해당 구간 오차를 줄이면서 다른 정류장의 오차도 허용 폭 안에 드는 조건을 골랐습니다. [3장 5~7쪽][c3.6] · [대조군과 실험 조건][s15] |
| **예측오차 평가와 별도 날짜 검증** | V12·R 비교 | 네 날짜로 조건을 정하고 따로 남긴 이틀로 평가했습니다. 제1·제2공학관 18~21시 두 역 방면의 시간별 승차 평균절대오차(MAE)는 V12 28.91건에서 R 26.42건으로 줄었습니다. 기존 바깥줄 관측 7건의 피크 배차 오차는 3.80명에서 3.93명으로 늘었습니다. 승차 인원과 줄 길이를 각각 검증해야 하는 이유입니다. [8장 39쪽][c8.39] · [평가 범위와 결과표][s10] |
| **재표집을 이용한 불확실성 평가** | 별도 예측 연구 | 과거 평가일 5개를 날짜 단위로 다시 뽑는 부트스트랩을 수행했습니다. 회귀모형의 WAPE(전체 실측량 대비 절대오차율) 개선량에 대한 조건부 95% 구간은 −0.111~+0.281%p였습니다. 0을 포함해 이 자료만으로 일관된 개선을 주장하기 어렵습니다. [3장 49쪽][c3.49] · [재표집 계산][s16] · [해석과 한계][s14] |

## 4. 사용자가 쓸 수 있는 서비스로 설계하기

| 기법 | 적용 | 프로젝트에서 한 일과 그 이유 |
|---|---|---|
| **비교 기준 설정과 대안 평가** | 연구 설계 | 새 후보를 정식 V12와 직전 R 양쪽에 비교했습니다. V12와 비교하면 누적 효과를, 직전 R과 비교하면 방금 바꾼 조건이 추가한 효과를 살필 수 있습니다. [2장 8쪽][c2.8] · [대조군 설정][s15] |
| **제약 아래 자원 배분** | 초기 연구 제안 | 하루 API 호출 예산 950회 안에서 유입이 많은 시간대를 더 자주 관측하도록 요일별 945회를 배정했습니다. 어디를 더 자주 관측할지 정한 오프라인 제안입니다. [3장 11쪽][c3.11] · [요일별 배분표][s6] |
| **서로 다른 비용의 공통 단위 환산** | 연구 프로토타입 | 추가요금(원)을 시간가치(원/시간)로 나눠 몇 분의 부담에 해당하는지 환산했습니다. 실제 이동시간과 선호 비용을 분리한 채, 돈이 더 드는 경로와 더 오래 걸리는 경로를 비교할 수 있습니다. [4장 5~6쪽][c4.5] · [요금·시간가치 연구][s17] |
| **인간–기계 인터페이스와 피드백** | 정식 지도 | 정류장을 누르면 선택한 시각의 대기 인원이 뜨고, 그래프의 15:30~16:00 칸을 누르면 지도가 15:30으로 이동합니다. 사용자가 고른 대상과 실제로 바뀌는 화면을 일치시켰습니다. [5장 32~35쪽][c5.35] · [시뮬레이션 지도](https://snu-shuttle-simulation.vercel.app/) |
| **요구사항의 사양화·모듈화·반복 설계** | 정식·연구 | “셔틀을 얼마나 기다리나요?”를 ‘줄 합류부터 승차까지’와 ‘승차부터 출발까지’라는 두 값으로 정의했습니다. 시뮬레이션이 정해진 형식으로 값을 제공하면 길찾기가 읽습니다. 연구 후보는 같은 실측으로 반복 평가했습니다. [6장 22쪽][c6.22] · [6장 37쪽][c6.37] · [서비스 간 자료 생성 코드][s18] |
| **입력–공정–출력과 통제** | 정식·연구 | 입력은 시간대별 하교 수요와 차량 공급, 공정은 이동·대기·승하차, 출력은 목적지 도착 인원과 소요시간입니다. 실측과 출력이 어긋나면 수요·승차지 선택·차량 공급 중 어느 단계가 차이를 만들었는지 추적했습니다. [7장 3~4쪽][c7.3] · [오차 원인과 실험 계획][s19] |

## 발표에서 소개할 대표 기법 세 가지

1. **이산사건 시뮬레이션**으로 학생과 버스가 언제 도착하고 출발하는지 재현했습니다.
2. **대기행렬·병목 분석**으로 어느 정류장에서 몇 명이 얼마나 기다리는지, 배차를 바꾸면 어디의 대기가 줄거나 늘어나는지 살펴봤습니다.
3. **최단경로 탐색과 다기준 경로 평가**로 그 대기를 포함한 하교 경로들을 비교하고, 이용자가 중시하는 시간·혼잡·도보·환승을 반영해 추천했습니다.

[c3.43]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=43
[c8.24]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=24
[c8.9]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=9
[c8.8]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=8
[c5.39]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie05&page=39
[c3.31]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=31
[c8.28]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=28
[c8.23]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=23
[c1.11]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie01&page=11
[c3.10]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=10
[c8.37]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=37
[c3.30]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=30
[c8.17]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=17
[c6.7]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie06&page=7
[c6.26]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie06&page=26
[c5.4]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie05&page=4
[c3.4]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=4
[c3.38]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=38
[c3.46]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=46
[c1.26]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie01&page=26
[c3.6]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=6
[c8.39]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie08&page=39
[c3.49]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=49
[c2.8]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie02&page=8
[c3.11]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie03&page=11
[c4.5]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie04&page=5
[c5.35]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie05&page=35
[c6.22]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie06&page=22
[c6.37]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie06&page=37
[c7.3]: https://snu-ie-406-434-note.vercel.app/lectures.html?lecture=ie07&page=3

[s0]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/README.md
[s1]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261125170855/berth_engine.py
[s2]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261125170855/README.md
[s3]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/bottleneck_study_2026-11-08/%EC%9A%94%EC%9D%BC%EB%B3%84_%EC%8A%B9%EC%B0%A8%EC%A7%80_%EB%B3%91%EB%AA%A9%EA%B3%BC_%ED%98%BC%EC%9E%A1%EB%8F%84_%EA%B7%BC%EA%B1%B0%EC%A1%B0%EC%82%AC.md
[s4]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/v12_nominal_anchor_20261116/stop_queue_exposure.py
[s5]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/research/capacity_examples.py
[s6]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/course_demand_2026-11-06/%EC%8B%9C%EB%AE%AC%EB%A0%88%EC%9D%B4%EC%85%98_%EA%B2%B0%EA%B3%BC%EC%99%80_%EA%B0%80%EC%A0%95.md
[s7]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/app/historical_forecast.py
[s8]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/app/routing.py
[s9]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261124110718/README.md
[s10]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261127183058/README.md
[s11]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/sillim_ridership_2026-11-24/scenario_320.py
[s12]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/course_demand_2026-11-06/simulate_stop_inflow.py
[s13]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/hybrid_prediction_2026-11-07/train_and_freeze.py
[s14]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/hybrid_prediction_2026-11-07/%EA%B3%BC%EA%B1%B0%ED%8F%89%EA%B7%A0_%EC%88%98%EC%97%85_%EB%B0%B0%EA%B2%BD_%EA%B2%B0%ED%95%A9%EB%AA%A8%ED%98%95_%EA%B2%80%EC%A6%9D.md
[s15]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261127183058/%EC%84%A4%EA%B3%84.md
[s16]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/hybrid_prediction_2026-11-07/evaluate.py
[s17]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/prototype_model_2026-11-10/RESULTS.md
[s18]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261125170855/publication/build_release.py
[s19]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/261125170855/comparison_20261127/accuracy/V12_%EC%98%A4%EC%B0%A8%EC%9B%90%EC%9D%B8%EA%B3%BC_R_%EC%8B%A4%ED%97%98%EA%B3%84%ED%9A%8D.md
[s20]: https://github.com/sprakids/snu-route-lab/blob/db539f0dc90f8944fc5e3ce60fe054c35c7eb0af/shuttle_analysis/field_observations_2026-11-24/admin_shuttle_counts_1352_1518.json
