# 전체 시스템 설계도 (System Architecture)

- **프로젝트명**: 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS (`samcheok-drainage-dss`)
- **운영 구조**: `HC-SR04P 센서(2대) → ESP32(2대 · MQTT/mDNS) → Raspberry Pi 4(Ubuntu · Mosquitto · MariaDB 11.8 · Isolation Forest + DB·AI v4 Fusion · Flask) + Google Coral Dev Board(Edge TPU 4 TOPS 비전 AI · MJPEG :8090) → HYDRA 관제 웹 대시보드`
- **관련 문서**: [DB ERD 명세서](./erd.md) · [P3L 평가기준 보고서](./evaluation_criteria_report.md) · [현장 배포 체크리스트](./field_deployment_checklist.md)

---

## 1. 전체 시스템 구성도 (End-to-End Architecture)

```mermaid
flowchart TB
    subgraph HW["1. 현장 / 실험 모형 계층 (Edge Hardware)"]
        DRAIN["개방형 배수로 실험 모형<br/>(순환 워터펌프 · 수동 밸브 · 눈금자)"]
        SENSOR["HC-SR04P 초음파 거리센서<br/>(3.3V 호환 · 측정 범위 2~400cm)"]
        ESP32["ESP32 마이크로컨트롤러<br/>(drainage_sensor.ino)<br/>- GPIO Trig(5)/Echo(18) 펄스 측정<br/>- 5샘플 중앙값 필터<br/>- NTP 시각 동기화 / 5초 주기 JSON<br/>- Wi-Fi & MQTT 자동 재연결 / LWT"]

        DRAIN -->|"수면 거리 측정"| SENSOR
        SENSOR -->|"GPIO Trig/Echo (3.3V)"| ESP32
    end

    subgraph NET["2. 로컬 네트워크 계층 (Same LAN / Wi-Fi)"]
        MQTT_MSG["MQTT over TCP :1883<br/>- samcheok/drainage/+/data<br/>- samcheok/drainage/+/status (LWT)"]
    end

    subgraph RPI["3. Raspberry Pi 4 서버 계층 (Ubuntu Server 22.04/24.04 · UFW · systemd)"]
        MOSQ["Mosquitto MQTT Broker<br/>(mosquitto.service · :1883)"]

        subgraph COLLECTOR["drainage-collector.service (systemd 자동복구)"]
            SUB["mqtt_collector.py<br/>(Paho-MQTT QoS 1 구독)"]
            PROC["processor.py<br/>(전처리 · 5종 특징 추출 · DSS 판정)"]
            AI["ai_model.py<br/>(StandardScaler + Isolation Forest)"]
            MODEL[("isolation_forest.joblib<br/>학습된 AI 모델")]
        end

        DB[("MariaDB (mariadb.service · 127.0.0.1:3306)<br/>samcheok_dss<br/>- devices<br/>- water_level_logs<br/>- alert_history<br/>*PC 테스트 시 SQLite 자동 전환")]

        subgraph WEB["drainage-web.service (systemd 자동복구)"]
            FLASK["Gunicorn + Flask (app.py · :5000)<br/>- GET /api/health, /api/overview<br/>- GET /api/logs, /api/alerts<br/>- POST /api/alerts/:id/ack, /api/simulate"]
        end

        MOSQ -->|"Subscribe"| SUB
        SUB --> PROC
        PROC <-->|"이상 점수(0~100) 추론"| AI
        MODEL -.->|"모델 로드"| AI
        PROC -->|"로그·경고 적재 (db.py)"| DB
        SUB -->|"LWT offline 경고"| DB
        DB <-->|"조회 / 경고 확인 처리"| FLASK
    end

    subgraph CLIENT["4. 관리자 모니터링 계층 (Web Client)"]
        UI["관리자 웹 대시보드 (Browser)<br/>(index.html · dashboard.js · 오프라인 Chart.js)<br/>- 현재 수위 / 변화 속도 / AI 점수 KPI<br/>- 실시간 수위 & AI 이상 점수 차트<br/>- DSS 현장 점검 권고 / 경고 확인<br/>- LIVE 자동 시연 패널"]
    end

    subgraph OPS["5. 운영 · 학습 · 검증 도구 (DevOps & QA)"]
        SETUP["deploy/setup_ubuntu.sh<br/>deploy/verify_ubuntu.sh"]
        TOOLS["scripts/simulate_esp32.py<br/>scripts/evaluate_ai.py<br/>scripts/train_from_db.py<br/>scripts/verify_mqtt_stats.py"]
    end

    ESP32 -->|"Wi-Fi Publish"| MQTT_MSG
    MQTT_MSG --> MOSQ
    FLASK <-->|"HTTP JSON :5000 (5초 폴링)"| UI
    TOOLS -.->|"재학습 / 성능 평가 / 시뮬레이션"| DB
    TOOLS -.->|"실측 데이터 모델 갱신"| MODEL
    SETUP -.->|"환경 구축 및 재부팅 검증"| RPI
```

---

## 2. 실시간 데이터 흐름 및 예외 처리 시퀀스

```mermaid
sequenceDiagram
    autonumber
    participant S as HC-SR04P + ESP32
    participant B as Mosquitto Broker
    participant C as mqtt_collector + processor
    participant AI as Isolation Forest
    participant DB as MariaDB / SQLite
    participant W as Flask + Web Dashboard

    loop 5초 주기 정상/이상 측정
        S->>S: 5회 초음파 펄스 측정(Trig/Echo) -> 범위 검증 -> 중앙값 필터
        S->>B: PUBLISH /data (JSON: seq_no, distance_cm, water_depth_cm, rssi)
        B->>C: 메시지 전달 (QoS 1)
        C->>DB: 직전 정상 수위 이력 조회 (최근 8건)
        C->>C: 5종 특징 계산 (수위, 속도, 평균, 변동성, 배수 편차)
        C->>AI: 특징 벡터 추론 요청
        AI-->>C: ai_anomaly_score (0~100), is_anomaly
        C->>C: AI 판정 + 단순 임계값(15/22cm) 비교 및 유형 분류
        C->>DB: INSERT water_level_logs (중복 방지 UNIQUE)
        alt 이상 또는 위험 수위 감지
            C->>DB: INSERT alert_history (RAPID_RISE / DRAINAGE_DELAY / IRREGULAR_PATTERN / THRESHOLD)
        end
    end

    rect rgba(239, 68, 68, 0.12)
        Note over S,DB: 예외 1: Wi-Fi/전원 단절 (LWT 자동 감지)
        S--xB: KeepAlive 타임아웃 (비정상 단절)
        B->>C: LWT 발행 (/status: offline)
        C->>DB: devices.mqtt_status='offline' & INSERT alert_history (MQTT_OFFLINE)
    end

    rect rgba(245, 158, 11, 0.12)
        Note over S,DB: 예외 2: 센서 단선/오류 (timeout / checksum_error)
        S->>B: PUBLISH /data (sensor_status != ok, water_depth_cm: null)
        B->>C: 오류 페이로드 전달
        C->>DB: status_label='SENSOR_ERROR' & CRITICAL 경고 생성
    end

    loop 5초 주기 대시보드 갱신
        W->>DB: GET /api/overview, /api/logs, /api/alerts
        DB-->>W: 최신 KPI · 시계열 · 경고 목록 반환
        W->>W: Chart.js 그래프 및 DSS 점검 상태 렌더링
    end
```

---

## 3. AI 이상 탐지 및 DSS 의사결정 파이프라인

```mermaid
flowchart LR
    RAW["수신 수위 데이터<br/>(water_depth_cm)"] --> CHK{"sensor_status == ok?"}
    CHK -- "No" --> ERR["SENSOR_ERROR<br/>(CRITICAL 경고 + 점검 필요)"]
    CHK -- "Yes" --> FEAT["5종 특징 추출 (extract_features)<br/>1. 현재 수위 (water_depth_cm)<br/>2. 상승·하강 속도 (rate_cm_per_min)<br/>3. 최근 평균 (rolling_mean_cm)<br/>4. 변동성 (rolling_std_cm)<br/>5. 배수 편차 (drainage_deviation)"]
    FEAT --> IF["Isolation Forest 추론<br/>(StandardScaler -> IForest + EMA)<br/>점수 0~100 / 기준 >= 65"]
    FEAT --> TH["단순 임계값 비교 (15cm 물통 기준)<br/>주의 >= 10cm / 위험 >= 15cm"]
    IF --> DSS{"DSS 종합 판정<br/>(processor.py)"}
    TH --> DSS
    DSS -->|"수위 >= 15cm"| CRIT["ANOMALY · THRESHOLD (CRITICAL)"]
    DSS -->|"AI 이상 & 속도 >= 12cm/min"| RISE["ANOMALY · RAPID_RISE"]
    DSS -->|"AI 이상 & 변동성 >= 1.6cm"| IRR["ANOMALY · IRREGULAR_PATTERN"]
    DSS -->|"AI 이상 & 고수위(>=6cm) 정체"| DEL["ANOMALY · DRAINAGE_DELAY"]
    DSS -->|"주의 수위(>=10cm) 초과"| WARN["WARNING · THRESHOLD"]
    DSS -->|"정상 범위"| NORM["NORMAL (점검 불필요)"]
```

---

## 4. 네트워크 · 보안 · systemd 서비스 운영 설계

| 구성 요소 | 포트 / 프로토콜 | 접근 범위 (UFW) | 서비스 관리 (systemd) | 장애 복구 / 보안 정책 |
|---|---:|---|---|---|
| **SSH 원격 관리** | `22 / TCP` | LAN 허용 | `ssh.service` | 원격 운영·로그 점검 |
| **Mosquitto 브로커** | `1883 / TCP` | LAN 허용 | `mosquitto.service` | 영속성(`persistence true`), LWT 단절 감지 |
| **Flask 웹 대시보드** | `5000 / TCP` | LAN 허용 | `drainage-web.service` | Gunicorn 2워커, `Restart=always` (5초), `/api/v4/*` 프록시 |
| **DB·AI v4 Fusion 엔진** | `8088 / TCP` | **로컬 전용 (`127.0.0.1`)** | `drainage-dbai-v4.service` | `samcheok_dss` 읽기 전용 → Model A/B/C/Fusion → `drainage_dbai_demo_v4` |
| **MQTT 수집·AI 데몬** | 내부 클라이언트 | 아웃바운드 | `drainage-collector.service` | `After=mosquitto mariadb`, `Restart=always` (5초), 15초 경고 쿨다운 |
| **mDNS 자동 탐색** | `5353 / UDP` | LAN 허용 | `avahi-daemon.service` | 핫스팟 IP 변경 시에도 `ledpi.local`, `wishful-yarn.local` 자동 연결 |
| **Coral Edge TPU 카메라 노드** | `8090 / TCP` | LAN 허용 | `coral-camera.service` (Mendel Linux) | SSD MobileNet(~25ms) + 빈 배수로 이물질(`DEBRIS`) 감지, 팝업 클릭 시 직결 송출 |
| **MariaDB** | `3307 / TCP` | **로컬 전용 (`127.0.0.1`)** | `mariadb.service` | 외부 포트 차단, 전용 계정 `dss_user`, `.env` `chmod 600` |

---

## 5. 디렉터리 및 모듈 역할 매핑

| 계층 | 파일 경로 | 핵심 역할 |
|---|---|---|
| **임베디드** | `esp32/drainage_sensor/drainage_sensor.ino` | HC-SR04P(3.3V) Trig/Echo 측정, 중앙값 필터, 5초 주기 MQTT 발행, LWT |
| **Linux 운영** | `deploy/setup_ubuntu.sh`, `deploy/verify_ubuntu.sh` | Ubuntu 패키지·UFW·DB·systemd 원클릭 구축 및 검증 |
| **브로커/데몬** | `deploy/mosquitto/drainage.conf`, `deploy/systemd/*.service` | Mosquitto LAN 바인딩, 재부팅 자동 실행·복구 유닛 |
| **데이터베이스** | `db/schema.sql`, `server/db.py`, `docs/erd.md` | 3개 정규화 테이블, MariaDB/SQLite 공용 레이어, 중복 방지 |
| **AI·처리** | `server/ai_model.py`, `server/processor.py`, `server/mqtt_collector.py` | 5종 특징 추출, Isolation Forest 추론, DSS 경고 분류 |
| **웹 대시보드** | `server/app.py`, `server/templates/index.html`, `server/static/*` | REST API 7종, 오프라인 Chart.js 시각화, LIVE 시연 모드 |
| **검증·학습** | `scripts/evaluate_ai.py`, `train_from_db.py`, `simulate_esp32.py`, `verify_mqtt_stats.py` | AI 정량 비교, 실측 재학습, 가상 센서, MQTT 전송률 검증 |
