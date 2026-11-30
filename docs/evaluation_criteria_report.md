# P3L 평가기준 충족도 보고서

- **대상 프로젝트**: 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS (`samcheok-drainage-dss`)
- **저장소**: https://github.com/kalbim03/samcheok-drainage-dss
- **평가 기준**: P3L 기반 Linux OS(Ubuntu) 프로젝트 평가 루브릭 (총 100점: Place 5 · Problem 20 · Project 75)
- **작성일**: 2026-11-30

---

## 1. 종합 평가 요약

> **현재 시점 엄격 채점 결과: 78.0 / 100점** (Place `5.0/5` · Problem `20.0/20` · Project `53.0/75`)  
> **현재 단계 진단**: **소프트웨어 프로토타입 구현 완료 / 실물 하드웨어·Raspberry Pi Ubuntu 실환경 검증 전**

현재 프로그램은 기획안의 모든 소프트웨어 계층(ESP32 펌웨어, Ubuntu 배포 스크립트·systemd, Mosquitto 설정, MariaDB/SQLite DB, Isolation Forest AI, Flask API·Chart.js 대시보드)을 코드 수준에서 충실히 구현했으며, Windows PC(SQLite + 가상 시뮬레이터) 환경에서 AI 정량 평가 및 웹 API 동작 검증까지 마쳤습니다.

다만, 루브릭 3절의 핵심 평가 원칙인 **“실제 시스템 구현·통합·검증 역량”** 및 **“Ubuntu 프로세스·서비스 실행, 권한·네트워크 설정 및 재현 가능한 실행 절차 확인”** 기준으로 보면, **실제 Raspberry Pi 4(Ubuntu) 배포, A02YYUW·ESP32 실측 연동, Mosquitto 브로커 경유 통신 테스트, 최종 시연·실험 보고서**가 아직 수행되지 않아 Project 영역에서 **22점의 감점 요인**이 남아 있습니다.

---

## 2. 세부 평가 루브릭 총괄 채점표

> 성취 수준 반영 비율: **우수(A) 100%** · **양호(B) 80%** · **보통(C) 60%** · **미흡(D) 30%** · **미구현 0%**

| 평가 영역 | 세부 평가 항목 | 배점 | 현재 등급 | 환산 점수 | 핵심 충족 근거 | 주요 미충족(감점) 요인 |
|---|---|---:|:---:|---:|---|---|
| **Place** | 1. 지역 연계성 | 5 | **A (100%)** | **5.0** | 삼척시 지역사업 4건·강원대 선행연구 4건 및 시스템 반영 | (없음, 출처 표기 보강 권장) |
| **Problem** | 2. 문제 정의 | 10 | **A (100%)** | **10.0** | 4대 이상 현상 구체화 및 프로젝트 범위 한계 명시 | (없음) |
| **Problem** | 3. 요구사항 분석 | 10 | **A (100%)** | **10.0** | 12개 구성요소·5대 기능·7대 실험 및 정량 지표 정의 | (없음, SRS 표 형식 정리 권장) |
| **Project** | 4. Ubuntu Linux 환경 구성 및 운영 | 15 | **C (60%)** | **9.0** | 원클릭 구축 스크립트, UFW, systemd 자동복구 코드 완성 | **실제 RPi Ubuntu 실행·SSH·재부팅 복구 증빙 미완료** |
| **Project** | 5. 센서 및 ESP32 구현 | 10 | **C (60%)** | **6.0** | A02YYUW UART 체크섬·5샘플 중앙값 필터·JSON 펌웨어 | **실물 컴파일/업로드 및 눈금자 대비 측정 오차 실측 부재** |
| **Project** | 6. MQTT 통신 구현 | 10 | **C (60%)** | **6.0** | Pub/Sub 구조, LWT(`online`/`offline`), 자동 재연결 구현 | **실제 Mosquitto 경유 송수신·장애 복구·성공률 미검증** |
| **Project** | 7. 데이터베이스 구현 | 10 | **B (80%)** | **8.0** | 3개 정규화 테이블, 중복 방지 UNIQUE, SQLite 실검증 | **실제 MariaDB 연동 미검증**, DB ERD 문서 미작성 |
| **Project** | 8. AI 데이터 처리 | 10 | **B (80%)** | **8.0** | 5종 특징 + Isolation Forest, 임계값 대비 정량 비교 완료 | **합성 데이터 기반 학습/평가**(실측 데이터 재학습 부재) |
| **Project** | 9. Flask 및 웹 구현 | 10 | **A (100%)** | **10.0** | 6종 REST API `200 OK`, 대시보드 8대 항목·LIVE 시연 | (경미: Chart.js 외부 CDN 의존) |
| **Project** | 10. 시스템 통합 및 검증 | 10 | **C (60%)** | **6.0** | 로컬 SW 파이프라인 통합 동작 및 GitHub 연동 완료 | **하드웨어 포함 전체 E2E 연동, 3회 반복 실험·시연 자료 부재** |
| **합계** | **총 10개 항목** | **100** | — | **78.0** | **SW 프로토타입 완성도 높음** | **실환경 배포·실측 검증 시 +22점 가능** |

---

## 3. 항목별 상세 진단

### ① Place — 지역 연계성 (5.0 / 5점 · A)
- **충족 근거**:
  - 기획안에 삼척시 침수 예방·배수 정비사업 4건(남양지구 112억, 스마트 하수도 우수맨홀 30개소, 빗물받이 1만 개소, 근덕·심방지구 398억)과 강원대 선행연구 4건(DREAMs, AI4 River Watch 등)을 구체적으로 제시.
  - 소프트웨어 전반([db/schema.sql](../db/schema.sql), [server/templates/index.html](../server/templates/index.html), MQTT 토픽 `samcheok/drainage/...`)에 지역 맥락이 일관되게 반영됨.
- **권장 보완**: 최종 보고서·발표자료에 각 사업/연구의 출처(연도, 기관명) 각주 추가.

### ② Problem — 문제 정의 (10.0 / 10점 · A)
- **충족 근거**:
  - 도로변 개방형 배수로의 4가지 핵심 이상 패턴(① 급격한 수위 상승, ② 유입 감소 후 고수위 유지, ③ 배수 지연, ④ 불규칙 수위 변화)을 명확히 정의.
  - 수위 데이터만으로 막힘 원인을 확정하거나 도시 전체 침수를 예측하지 않는다는 **명확한 범위 제한(Scope Boundary)** 제시.

### ③ Problem — 요구사항 분석 (10.0 / 10점 · A)
- **충족 근거**:
  - 측정 주기(5초), 전체 시스템 구성 12종, 5대 핵심 기능, 7개 실험 시나리오 및 7개 정량 평가 지표가 유기적으로 연결되어 설계 타당성이 높음.
  - 별도 유료 API·외부 클라우드 없이 Raspberry Pi 로컬 운영 원칙을 세우고 코드에 그대로 반영함.

### ④ Project — Ubuntu Linux 환경 구성 및 운영 (9.0 / 15점 · C)
- **구현된 내용**:
  - [deploy/setup_ubuntu.sh](../deploy/setup_ubuntu.sh): 패키지 설치(`mosquitto`, `mariadb-server`, `ufw`, `openssh-server`), UFW 포트 개방(`22`, `1883`, `5000`), 전용 DB 계정 생성, `.env` 권한 보호(`chmod 600`), Python venv 구축 자동화.
  - [deploy/systemd/drainage-collector.service](../deploy/systemd/drainage-collector.service), [deploy/systemd/drainage-web.service](../deploy/systemd/drainage-web.service): `After=network-online.target`, `Restart=always`, `journal` 로깅 구성.
  - [.gitattributes](../.gitattributes): Windows 작업 시 Ubuntu 스크립트 줄바꿈(`LF`) 깨짐 방지 처리.
- **감점 요인 (A등급 미달 사유)**:
  - **배점이 15점으로 가장 큰 항목**이나, 현재까지 실제 Raspberry Pi 4 Ubuntu에서 단 한 번도 실행·검증되지 않음.
  - SSH 원격 접속 설정, 네트워크 고정 IP 구성, `systemctl status` 실행 화면, `sudo reboot` 이후 자동 복구 검증 로그가 부재함.
- **A등급(15점) 달성 조건**: Raspberry Pi 4(Ubuntu)에서 `sudo bash deploy/setup_ubuntu.sh` 실행 → `ufw status`·`systemctl status`·`journalctl`·재부팅 후 자동 복구 증빙 캡처 확보.

### ⑤ Project — 센서 및 ESP32 구현 (6.0 / 10점 · C)
- **구현된 내용**:
  - [esp32/drainage_sensor/drainage_sensor.ino](../esp32/drainage_sensor/drainage_sensor.ino): A02YYUW 방수 초음파 센서 UART2(9600bps) 4바이트 프레임 파싱 및 체크섬 검증, 유효 범위 필터(3~450cm), 5샘플 삽입정렬 중앙값 필터(물튐/노이즈 제거), NTP(KST) 시각 동기화, 5초 주기 JSON 직렬화, 센서 오류 유형(`timeout`, `checksum_error`, `out_of_range`) 분리.
- **감점 요인**:
  - 실제 ESP32 보드 빌드/플래싱 및 A02YYUW 센서 실물 연동 미완료.
  - 기획안 8절의 **“실제 수위(눈금자)와 센서 측정값의 오차”** 실측 검증 데이터 부재.
- **A등급(10점) 달성 조건**: 배수로 모형에서 눈금자 실측값 대비 A02YYUW 측정 오차(예: 평균 오차 ±0.5cm 이내) 3회 반복 측정 및 시리얼 로그 확보.

### ⑥ Project — MQTT 통신 구현 (6.0 / 10점 · C)
- **구현된 내용**:
  - [deploy/mosquitto/drainage.conf](../deploy/mosquitto/drainage.conf): LAN 내 ESP32 접속용 Mosquitto 브로커 설정.
  - [server/mqtt_collector.py](../server/mqtt_collector.py): Paho-MQTT v2 구독(QoS 1), 자동 재연결 백오프(`reconnect_delay_set`), LWT `offline` 수신 시 `alert_history`에 `MQTT_OFFLINE` 경고 자동 기록.
  - [scripts/simulate_esp32.py](../scripts/simulate_esp32.py): `--mode mqtt` 발행 모드 지원.
- **감점 요인**:
  - 현재 검증은 `--mode direct`(브로커 미경유)로만 진행되어, 실제 Mosquitto 브로커를 통한 Pub/Sub 송수신, 전송 성공률, 네트워크 차단 후 복구(LWT → 재연결) 테스트 근거가 없음.
- **A등급(10점) 달성 조건**: Mosquitto 실행 상태에서 ESP32(또는 `--mode mqtt`) 연동, 전송 성공률/누락률/중복률 산출 및 Wi-Fi/브로커 강제 차단 후 자동 복구 시연 증빙.

### ⑦ Project — 데이터베이스 구현 (8.0 / 10점 · B)
- **구현된 내용**:
  - [db/schema.sql](../db/schema.sql), [server/db.py](../server/db.py): `devices`, `water_level_logs`, `alert_history` 3개 정규화 테이블, 외래키 제약, 조회 인덱스, 중복 적재 방지 `UNIQUE (device_id, seq_no, measured_at)` 구현.
  - 로컬 SQLite 환경에서 29건 적재, 조회, 경고 생성 및 확인(`acknowledge_alert`), 통계 집계 동작 검증 완료.
- **감점 요인**:
  - 최종 운영 대상인 **MariaDB에서의 실제 스키마 적용 및 `PyMySQL` 연동 테스트 미실시**.
  - 기획안 12절 최종 결과물에 명시된 **DB ERD 다이어그램** 미작성.
- **A등급(10점) 달성 조건**: Ubuntu MariaDB에서 실제 적재/조회 확인 + ERD 문서 작성.

### ⑧ Project — AI 데이터 처리 (8.0 / 10점 · B)
- **구현된 내용**:
  - [server/ai_model.py](../server/ai_model.py): 기획안 5종 특징(`water_depth_cm`, `rate_cm_per_min`, `rolling_mean_cm`, `rolling_std_cm`, `drainage_deviation`) + `StandardScaler` + `IsolationForest` 파이프라인 및 `joblib` 저장.
  - [server/processor.py](../server/processor.py): AI 이상 점수와 단순 임계값(15cm/22cm) 동시 비교, 이상 원인 유형(`RAPID_RISE`, `DRAINAGE_DELAY`, `IRREGULAR_PATTERN`, `SENSOR_ERROR`) 자동 분류 및 DSS 점검 필요성 판단.
  - [scripts/evaluate_ai.py](../scripts/evaluate_ai.py) 정량 검증 결과:
    - **Isolation Forest**: 정확도 **92.6%**, 정밀도 **82.8%**, 재현율 **96.0%**, 오탐률 **8.9%**
    - **단순 임계값(15cm)**: 정확도 74.1%, 정밀도 100.0%, 재현율 **16.0%**, 오탐률 0.0%
    - 단순 임계값이 놓치는 15cm 미만 배수 지연·불규칙 변동 패턴을 AI가 효과적으로 포착함을 정량 입증.
- **감점 요인**:
  - 현재 학습과 평가가 모두 **합성(시뮬레이션) 데이터** 기반이며, 실제 배수로 모형 수집 데이터로 모델을 재학습하는 스크립트(`train_from_db`)가 아직 미구현 상태.
- **A등급(10점) 달성 조건**: 실물 배수로 모형에서 수집한 정상/이상 실측 데이터로 재학습 및 동일 정량 비교표 산출.

### ⑨ Project — Flask 및 웹 구현 (10.0 / 10점 · A)
- **구현된 내용**:
  - [server/app.py](../server/app.py): `/`, `/api/health`, `/api/overview`, `/api/logs`, `/api/alerts`, `/api/alerts/<id>/ack`, `/api/simulate` 전 엔드포인트 구현 및 `200 OK` 검증 완료.
  - [server/templates/index.html](../server/templates/index.html), [server/static/dashboard.js](../server/static/dashboard.js), [server/static/style.css](../server/static/style.css): 기획안 6-⑤의 8대 표시 항목(현재 수위, 실시간 수위 그래프, 정상·이상 상태, AI 이상 점수, 점검 필요성, 센서·MQTT 연결 상태, 과거 측정 데이터, 경고 이력·확인 버튼) 전체 구현 + 실시간 자동 시연(LIVE) 모드 추가.

### ⑩ Project — 시스템 통합 및 검증 (6.0 / 10점 · C)
- **구현된 내용**:
  - 로컬 PC에서 `시뮬레이터 → 전처리 → AI → SQLite → Flask → 웹 대시보드` 소프트웨어 파이프라인 연동 및 GitHub 업로드 완료.
- **감점 요인**:
  - 실물 `A02YYUW → ESP32 → Mosquitto → Raspberry Pi(Ubuntu·MariaDB·AI·Flask) → Web` 전체 E2E 연동 미수행.
  - 기획안 8절의 7종 실험(정상/급상승/배수지연/불규칙/센서오류/MQTT장애/서버재시작) 각 3회 반복 검증 결과 보고서 및 시연 영상 부재.

---

## 4. 코드 감사에서 발견된 기술적 보완 포인트 (5건)

1. **ESP32 LWT/상태 페이로드 `device_id` 하드코딩** (`esp32/drainage_sensor/drainage_sensor.ino` L93~108)
   - `DEVICE_ID` 상수를 바꿔도 `willPayload`와 `onlinePayload`에는 `"esp32-drain-01"`이 고정 문자열로 들어가 있음 → `DEVICE_ID` 기반 동적 생성으로 수정 권장.
2. **센서 오류 직후 정상 복구 구간 잔여 오탐 (3건)** (`server/processor.py` L82~89)
   - `sensor_error` 직후 정상 수위(`4.5 → 3.8 → 3.1cm`)로 복구될 때, 직전 고수위(`13.8cm`)가 `recent_depths`에 남아 3회 연속 `ANOMALY` 오탐 발생 → `SENSOR_ERROR` 이후 또는 시간 간격이 큰 경우 윈도우 리셋 로직 추가 권장.
3. **실측 데이터 기반 AI 재학습 스크립트 미구현** (`server/ai_model.py` L57)
   - 주석에만 언급된 `train_from_db()` 기능 미구현 → DB의 정상(`NORMAL`) 실측 로그로 Isolation Forest를 재학습하는 `scripts/train_from_db.py` 추가 권장.
4. **보안 설정 하드코딩** (`deploy/setup_ubuntu.sh` L37~38, `deploy/mosquitto/drainage.conf` L4)
   - MariaDB 기본 비밀번호(`dss_password_change_me`) 및 Mosquitto 익명 접속 허용(`allow_anonymous true`) 상태 → LAN 폐쇄망 전제 명시 또는 `mosquitto_passwd` 계정 인증 적용 권장.
5. **Chart.js 외부 CDN 의존성** (`server/templates/index.html` L9)
   - 인터넷이 차단된 실습실 Wi-Fi 시연 시 `cdn.jsdelivr.net` 로드 실패 위험 → `chart.umd.min.js`를 `server/static/`에 로컬 포함 권장.

---

## 5. 루브릭 3절 최종 제출 산출물 충족 현황

| 루브릭 / 기획안 최종 산출물 | 현재 상태 | 비고 |
|---|:---:|---|
| 요구사항 및 문제정의 문서 | ✅ 충족 | 기획안 PDF에 포함 (표 형식 SRS 보강 선택) |
| 시스템 구성도 | ✅ 충족 | 기획안 9p 구상도 및 `README.md` 아키텍처 포함 |
| ESP32 · Raspberry Pi · Flask 소스코드 | ✅ 충족 | GitHub 저장소 업로드 완료 (24개 파일) |
| DB 스키마 (`schema.sql`) | ✅ 충족 | MariaDB / SQLite 공용 지원 |
| DB ERD 다이어그램 | ❌ 미작성 | `docs/erd.md` (Mermaid) 또는 이미지 작성 필요 |
| 실제 작동하는 배수로 실험 모형 & ESP32 연동 | ❌ 미완료 | Phase 2~3 하드웨어 제작·연동 예정 |
| Raspberry Pi Ubuntu 실제 운영 환경 증빙 | ❌ 미완료 | Phase 4 설치·실행·재부팅 복구 캡처 필요 |
| 정상·이상 실측 실험 데이터 및 성능 검증 보고서 | 🟡 부분 충족 | 합성 데이터 평가만 완료, 실측 3회 반복 실험 필요 |
| 최종 발표자료 및 시연 영상 | ❌ 미작성 | Phase 11 최종 제출 준비 단계 |

---

## 6. 100점(A) 달성을 위한 우선순위 실행 로드맵

| 우선순위 | 실행 과제 | 대응 루브릭 항목 | 예상 점수 상승 |
|:---:|---|---|---:|
| **1순위** | **Raspberry Pi 4 Ubuntu 실배포 & 재부팅 복구 검증** (`setup_ubuntu.sh` 실행, SSH/UFW/systemd/MariaDB/Mosquitto 증빙 확보) | Ubuntu 운영 (15점)<br>데이터베이스 (10점) | **+8.0점** (78 → 86점) |
| **2순위** | **A02YYUW + ESP32 실물 연동 & Mosquitto E2E 통신 테스트** (눈금자 실측 오차 측정, MQTT 전송 성공률·LWT 장애 복구 검증) | 센서·ESP32 (10점)<br>MQTT 통신 (10점) | **+8.0점** (86 → 94점) |
| **3순위** | **실측 데이터 기반 AI 재학습 + 7종 실험(3회 반복) 검증 보고서 & 시연 자료** (`train_from_db.py` 추가, DB ERD 작성, 시연 영상 녹화) | AI 데이터 처리 (10점)<br>시스템 통합·검증 (10점) | **+6.0점** (94 → **100점**) |
