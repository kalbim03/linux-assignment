# 삼척 배수로 DSS — DB·AI v4 Live Demo

**발표용 실시간 연결 릴리스. 운영 승인 제품 아님.** Linux 팀원에게 전달된 환경 및 exports.zip의 실제 DB 스키마를 기준으로 제작했다. 기존 센서/ESP32/MQTT 서버/Collector/웹 프로그램/DB는 수정하지 않는다. 기존 v3.1 원본과 41개 테이블/7 VIEW/운영 코드 및 146개 시험은 `reference/drainage-dbai-arm64-v3.1.zip`에 보존한다. v4는 시간을 절약하기 위한 독립 시연 경로로, 41개 테이블 운영 경로를 활성화하지 않는다. 시연 DB는 4개 테이블이다. 기존 팀원 DB의 3개 테이블도 유지한다.

## 1. 실제 연결 구조

HC-SR04P → ESP32 2대 → Mosquitto (127.0.0.1:1883, 팀원의 기존 LAN 실습 설정) → 팀원의 기존 수집 프로그램 → `samcheok_dss.water_level_logs` → v4 읽기 전용 신규 행 수집 → `drainage_dbai_demo_v4` → A/B/C/Fusion → 웹 JSON API 및 자체 대시보드(127.0.0.1:8088).

**새 MQTT Broker, 중복 MQTT Collector, 펌웨어 변경이 필요하지 않다.** 기존 팀원 Collector가 계속 실행되어 있어야 한다. v4는 MQTT 원본을 직접 구독하지 않으며, 기존 팀원 Collector가 저장한 DB 행을 읽는다. 기존 팀원의 AI 점수·라벨은 v4 입력으로 사용하지 않는다. `water_level_logs`에는 출처 필드가 없어 `TEAM_DB_UNVERIFIED`로 기록하고, 시연 시 모의 발행기/데이터 주입을 종료한 후 실제 장치의 수위 변화와 새 행 ID를 대조한다. 합성 모델은 `SIMULATED`로 표시하며 실측 학습 성능을 주장하지 않는다.

## 2. 대상 환경과 필요한 준비

- Raspberry Pi 4, Ubuntu 26.10 ARM64, Python 3.14.8 (팀원 제공 정보, 여기서 직접 실행하지 못함).
- 기존 MariaDB 11.8.9 / localhost:3307 / samcheok_dss. `devices`, `water_level_logs`는 읽기만 한다. 기존 `alert_history`, dss_user, DB 설정, Broker 및 방화벽은 변경하지 않는다.
- 장치 esp32-drain-01/02, 설치 높이 30cm, 주의 15cm, 위험 22cm (exports의 devices.csv). 실제 설치 높이가 다르면 먼저 팀과 보정 값을 확정해야 한다. 이 릴리스는 30/15/22가 다르면 실행을 중단한다.
- Python 3.12 이상의 별도 venv와 PyMySQL 1.1 이상 2 미만. scikit-learn, numpy, scipy, joblib은 **실시간 실행 시 불필요**. 기존 Python 3.14 프로젝트 `.venv`를 건드리지 않는다. Pi에서 PyMySQL 설치는 현장 확인 필요.
- `exports.zip`의 마지막 기록 일부는 거리 194~195cm, 측정 시각 12월 11일/수신 시각 10월 12일이다. 센서가 모형 바닥을 정확히 향하고 2~30cm 물리 범위 안에서 측정되도록 설치하며 실제 OS 및 ESP32 시각 동기화를 먼저 확인한다. v4는 잘못된 거리나 오래된 시각을 정상 수위로 간주하지 않는다.

## 3. 설치부터 실행 (Linux 담당자)

배포 ZIP과 외부 SHA256 파일을 받은 폴더에서:

```sh
sha256sum -c drainage-dbai-arm64-v4.zip.sha256 &&
mkdir drainage-dbai-v4 &&
unzip -q drainage-dbai-arm64-v4.zip -d drainage-dbai-v4 &&
cd drainage-dbai-v4 && sha256sum -c SHA256SUMS
```

기존 동일 이름 폴더가 있으면 덮어쓰지 말고 별도 새 경로를 선택한다. 설치 승인 후:

```sh
python3 --version
sh install.sh
.venv-v4/bin/python -B -m unittest discover -s tests -v
sh preflight.sh
```

preflight는 기존 `dss_user` 비밀번호를 숨김 입력으로 받아 읽기만 한다. 측정 시간대와 저장된 received_at 시간대를 입력한다. 기본은 Asia/Seoul이며 DB 서버가 UTC로 저장했다면 수신 시간대만 UTC로 설정한다. `date -Is`, `timedatectl status`, 실제 최신 측정 기록을 비교한다. 새 행이 계속 생기는지 확인한다. `clock/order reasonable=False`이면 기존 센서/OS 시각 설정을 담당자가 확인한다. `physical_range_ok=False`이면 센서 설치 위치/수위를 확인한다. 데이터가 갱신되지 않으면 팀원 Collector부터 실행한다.

### DB 관리자 승인 및 초기 생성 (처음 한 번만)

```sh
sh setup-db.sh
```

`CREATE DEMO V4` 입력, 관리자 계정, TCP 접속 또는 Unix socket 경로, 관리자 비밀번호를 입력한다. 로컬 root socket 인증만 허용되는 환경이면 관리자가 먼저 `sudo mariadb --protocol=SOCKET -Nse 'SELECT @@port,@@socket'`으로 **3307 서버**의 실제 소켓 경로를 확인한 뒤 `sudo sh setup-db.sh`를 사용하고 그 경로를 입력한다. (다른 MariaDB 서버의 소켓은 프로그램이 거부한다.) 관리자가 아니라면 Linux 담당자/DB 관리자에게 이 절차를 요청한다. 비밀번호는 채팅이나 로그에 보내지 않는다.

setup은 별도 `drainage_dbai_demo_v4` DB와 `drainage_demo_v4@127.0.0.1` 계정을 생성한다. 기존 DB의 devices/water_level_logs SELECT만 허용하고 신규 DB의 SELECT/INSERT/UPDATE를 부여한다. 기존 계정·테이블을 삭제/수정하지 않는다. 사용자별 랜덤 DB 비밀번호는 `config.local.json` 0600 파일에 저장하며 공유 금지. sudo로 생성 시 원래 사용자 소유로 만든다. 이미 계정/DB/설정 파일이 존재하면 중단한다. DDL은 원자적이지 않으므로 중간 실패 시 자동 재실행/삭제 금지; 관리자와 오류 및 기존 객체 상태를 확인한다. 초기 기준 ID는 setup 시 기존 MAX(id), 과거 13,703건은 자동 재생하지 않는다.

### 시연 시작

```sh
sh start.sh
```

터미널에 서비스 주소가 표시된다. 이 프로세스를 켜 두고 실제 센서 데이터를 계속 발행한다. 종료는 Ctrl+C. 별도 터미널에서 `sh status.sh`로 최신 JSON을 확인한다. Pi 브라우저에서 http://127.0.0.1:8088 을 연다. 다른 노트북에서는 팀원의 승인된 SSH 계정으로 `ssh -L 8088:127.0.0.1:8088 <SSH사용자>@ledpi.local` 후 노트북 브라우저에서 같은 주소를 연다. SSH가 사용 가능한 경우에만 해당한다. 기본 로컬 전용 리스너이며 외부 공개 또는 방화벽 변경 없음.

## 4. 시연 순서 (최소 확인)

1. 모의 발행기 중지. 기존 Mosquitto/Collector 작동 상태 확인. 두 장치 중 실제 연결된 모형의 센서 위치를 고정한다. DB 최신 source ID가 증가하고 자체 화면에서 FRESH인지 확인한다.
2. 정상 물 높이(학습 예시 2~3cm)에서 5초 간격 입력을 60초 이상 유지한다. 실제 측정 주기는 <=10초 연속성이 필요하다. Model B/C는 충분한 창이 없으면 NOT_READY로 표시한다. 기존 수집기가 더 빠르게 저장하더라도 같은 측정 시각은 중복/역순으로 제외한다.
3. 센서와 물을 안전하게 분리한 모형에서 수위를 올려 15cm 이상이 되도록 한다. 예: 거리 10cm → 수위 20cm, A ANOMALY, HIGH_LEVEL 즉시 OPEN. 22cm 이상은 CRITICAL. 실제 변화율/지속시간 조건에 따라 B/C 결과가 달라질 수 있다. 특정 이상 유형을 강제하지 않는다.
4. 정상 수위로 복구한다. 60초 특징 창의 과거 이상값이 사라지고 연속 정상 7건/30초를 만족하면 활성 경고 해제. 합성 모델이 계속 이상으로 판단하면 그 결과를 그대로 표시한다. 시연 직전에 미리 실행해 준비 시간을 확보한다.
5. 웹 담당자가 `/api/latest`, `/api/history`, `/api/alerts`를 기존 웹 백엔드에서 조회하거나 자체 대시보드를 그대로 시연한다. 기존 팀원 웹 소스에는 손대지 않았으므로 자동 연결되지는 않는다.

## 5. 시연 DB 및 웹 API

새로운 4개 테이블: `demo_meta`(기준/진행 ID), `device_state`(연속 창·경고 상태), `demo_measurements`(원본 행 ID/수위/품질/모델·Fusion 결과/근거 JSON), `demo_alerts`(OPEN/RESOLVE 이벤트). 기존 41개 운영 스키마는 참조용으로 보존. 읽기 전용 원본 조회 및 신규 DB 기록은 한 DB 연결에서 처리하고, 결과/이벤트/상태/진행 ID를 트랜잭션으로 함께 커밋한다. 원본 ID를 PK로 재처리 차단. 순서가 늦게 커밋된 원본 ID도 기준 이후 미처리 ID를 다시 검색한다. 원본 DB 초기화나 ID 재사용은 지원하지 않는다. 타임스탬프가 미래 5초 초과, 15초 초과 오래됨, 수신 시각이 측정 시각보다 5초 이상 앞선 경우는 제외한다. 센서 오류·무효값은 경고 해제로 사용하지 않는다. 자동 출동·제어 기능 없음.

- GET `http://127.0.0.1:8088/api/latest` (두 장치 최신)
- GET `/api/history?device_id=esp32-drain-01&limit=100`
- GET `/api/alerts?device_id=esp32-drain-01&limit=100`
- GET `/api/health` (시연 DB 기준 ID/진행 ID)

응답 공통 `mode`, `input_source`, `model_source`, `worker_ok`, `data`. latest에 `water_level_cm`, `quality`, `model_a`, `model_b`, `model_c`, `fusion`, `severity`, `freshness`, `result.active`/`types`/`features`/`score` 포함. 새 값이 없으면 NO_DATA, 신선도/품질 불충족 시 NOT_CURRENT. 현재 정상값으로 표시하지 않는다. API는 로컬만 접근 가능하고 자체 인증이 없으므로 외부 공개 금지. 팀원 웹 백엔드에서 프록시/조회 후 프론트에 제공한다. `samcheok_dss` 기존 웹 화면은 v4를 읽도록 바꾸기 전 기존 알고리즘 결과를 표시한다.

## 6. AI 결과와 검증 범위

v3 개선 후보와 동일한 합성 데이터 생성/분할/9개 특징/Isolation Forest 설정으로 현재 검수 환경 Python 3.13.5/scikit-learn 1.8.0에서 재현 학습한 뒤 트리를 JSON으로 변환했다. 기존 joblib 바이너리를 교차 버전 로딩하지 않았다. 388개 판정 TEST 벡터에서 scikit-learn 점수와 portable 점수 최대 차이 1.11e-16, 분류 동일. TRAIN 240개, 정상 VALIDATION 92개, TEST 660개 중 판정 388개, 준비 부족 256개, 센서 오류 16개. F1 99.22%, Precision 98.46%, Recall 100%, 정상 오탐 3.03%. 기존 후보와 같은 합성 평가 수치. 판정률 60.25%(센서 오류 제외 644개 기준). `model/report.json`은 이번 재현 결과, `reference/v3-synthetic-report.json`은 이전 결과. 실제 센서 성능/ARM64 성능 보장 아님. Model A/B의 기존 규칙 및 9개 특징 유지; 시연용 상태/경고 로직은 독립 구현. 동일 v3.1 운영 정책의 완전한 포팅이 아님.

17개 신규 자동 시험(특징 비교, 두 장치, 초기 고수위, 중복/역순, 롤백 등) 실행 통과. DB 시험은 SQLite SQL 방언 변환 모의 연결, 실제 MariaDB DDL/권한/ARM64/실제 센서 연동은 여기서 실행하지 못함. 실제 소스 repo는 이번 세션에서 접근 실패, exports의 실제 SQL/CSV와 팀원 제공 환경을 기준으로 함. 기존 v3.1 원본 보존. 새 장비나 Broker 설치 없음. 전체 현장 인수시험은 이번 시연 필수 범위에서 제외하되 최소 실제 입력→분석→웹 확인은 반드시 수행한다.
