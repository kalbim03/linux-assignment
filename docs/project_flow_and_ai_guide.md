# 삼척 배수로 IoT·AI 관제 시스템 구성 및 동작 흐름 가이드

> **문서 목적**: 프로젝트 전체 구성, 실시간 데이터 흐름, 3중 AI 알고리즘 동작 원리, 발표 시연 시나리오를 조원 누구나 바로 이해하고 설명할 수 있도록 한눈에 정리한 요약본입니다.

---

## 1. 전체 시스템 구성 한눈에 보기

```mermaid
flowchart TB
    subgraph EDGE["1. 현장 센서 계층 (Edge · 배수로 모형 15cm + 지지대 15cm = 30cm)"]
        E1["ESP32 #1 (배수로 1)<br/>HC-SR04P 초음파 센서<br/>1초 주기 · 3샘플 중앙값 · mDNS"]
        E2["ESP32 #2 (배수로 2)<br/>HC-SR04P 초음파 센서<br/>1초 주기 · 3샘플 중앙값 · mDNS"]
    end

    subgraph VISION["2. 현장 비전 AI 계층 (Google Coral Dev Board · wishful-yarn.local:8090)"]
        CAM["USB 웹캠 (640×480 @ 15fps)<br/>GStreamer MJPEG 캡처"]
        TPU["Edge TPU (4 TOPS · ~25ms)<br/>SSD MobileNet v1 객체 탐지"]
        DEBRIS["바닥 ROI 이물질 감지기<br/>자동노출 보정 · 어두운 이물질(DEBRIS) · BFS"]
        CAM --> TPU --> DEBRIS
    end

    subgraph RPI["3. 중앙 서버 계층 (Raspberry Pi 4 · Ubuntu 26.10 · ledpi.local)"]
        MOSQ["Mosquitto MQTT Broker (:1883)<br/>QoS 1 중계 · LWT 단절 감지"]
        COL["drainage-collector.service<br/>입력 검증 · 3점 중앙값 · 5종 특징<br/>Isolation Forest + EMA + DSS 판정"]
        DB[("MariaDB 11.8 (:3307)<br/>samcheok_dss<br/>devices / water_level_logs / alert_history<br/>data_source(live/mock) 분리")]
        V4["drainage-dbai-v4.service (:8088)<br/>Model A(규칙) · B(통계) · C(ML) → Fusion"]
        WEB["drainage-web.service (Flask + Gunicorn :5000)<br/>REST API · v4/카메라 프록시 · 영점 조절<br/>경고 자동 캡처(data/captures/)"]

        MOSQ --> COL --> DB
        DB -->|"읽기 전용 폴링"| V4
        DB <--> WEB
        V4 <-->|"/api/v4/*"| WEB
    end

    subgraph UI["4. 관리자 관제 계층 (HYDRA Web Dashboard)"]
        DASH["브라우저 (http://ledpi.local:5000)<br/>- 배수로 1/2 실시간 수위·AI 이중축 그래프<br/>- 배수로별 영점 조절(0cm) & DSS 네온 경보 카드<br/>- 경고 클릭 시 Coral 실시간 카메라 팝업<br/>- 경고 발생 당시 자동 캡처 사진(📷 캡처) 열람"]
    end

    E1 -->|"Wi-Fi / MQTT"| MOSQ
    E2 -->|"Wi-Fi / MQTT"| MOSQ
    COL -.->|"배수로 1 경고 시 비동기 /snapshot 저장"| WEB
    DEBRIS -.->|"/snapshot (자동 캡처)"| COL
    DEBRIS -->|"IPv4 직결 MJPEG 스트림"| DASH
    WEB <-->|"0.5초 실시간 폴링"| DASH
```

### 하드웨어 · 서비스 구성표

| 계층 | 장비 / 호스트명 | 주요 서비스 · 포트 | 핵심 역할 |
|---|---|---|---|
| **센서 노드** | ESP32 × 2 (`esp32-drain-01`, `02`) + HC-SR04P | Wi-Fi / MQTT (`:1883`) | 1초마다 비접촉 초음파 거리 측정, 3샘플 중앙값 필터, LWT 단절 통지 |
| **비전 AI 노드** | Google Coral Dev Board (`wishful-yarn.local`) | `coral-camera.service` (`:8090`) | Edge TPU(4 TOPS) 실시간 객체 탐지(~25ms) + 바닥 ROI 이물질(`DEBRIS`) 감지 |
| **중앙 서버** | Raspberry Pi 4 · Ubuntu (`ledpi.local`) | `mosquitto` (`:1883`), `mariadb` (`:3307`), `drainage-collector`, `drainage-dbai-v4` (`:8088`), `drainage-web` (`:5000`), `avahi-daemon` (`:5353`) | MQTT 수집, DB 저장, 시계열 AI + v4 Fusion 분석, 경고 자동 캡처, HYDRA 웹 대시보드 서빙 |

---

## 2. 데이터 1건의 실시간 End-to-End 흐름

```mermaid
sequenceDiagram
    autonumber
    participant ESP as ESP32 (배수로 1·2)
    participant MQTT as Mosquitto (:1883)
    participant COL as Collector + Processor
    participant DB as MariaDB (:3307)
    participant V4 as DB·AI v4 (:8088)
    participant CORAL as Coral Edge TPU (:8090)
    participant WEB as HYDRA 대시보드 (:5000)

    ESP->>ESP: 초음파 3회 측정 → 중앙값 필터 → JSON 생성
    ESP->>MQTT: PUBLISH samcheok/drainage/{id}/data (QoS 1)
    MQTT->>COL: 메시지 전달 (예외 격리 · 화이트리스트 검증)
    COL->>DB: 장치 기준 높이(영점 조절값) 및 최근 8건 이력 조회
    COL->>COL: 3점 중앙값 스파이크 제거 → 5종 특징 → Isolation Forest + EMA
    COL->>COL: DSS 종합 판정 (주의 10cm / 위험 15cm / AI 65점)
    COL->>DB: water_level_logs 저장 (data_source=live/mock)

    alt 경고 발생 (쿨다운 15초 · WARNING→CRITICAL 즉시 상향)
        COL->>DB: alert_history 저장
        COL-->>CORAL: (배수로 1) 비동기 스냅샷 요청 (GET /snapshot)
        CORAL-->>COL: Edge TPU + DEBRIS 박스 그려진 JPEG 반환 → data/captures/ 저장
    end

    V4->>DB: 신규 측정값 읽기 전용 폴링 → Model A/B/C → Fusion 저장
    WEB->>DB: 0.5초 주기 GET /api/devices, /api/overview, /api/logs, /api/alerts, /api/v4/latest
    WEB->>CORAL: 경고 카드 또는 📹 카메라 클릭 시 팝업 모달로 MJPEG 직결 송출
```

### 물리 모형 기준 및 임계값
- **모형 구조**: 물통 높이 **15 cm** + 상단 지지대 **15 cm** = 총 센서 설치 높이 **30.0 cm**
- **수심 계산 (DB 단일 기준)**: $\text{수심(cm)} = \max(0,\, \text{sensor\_height\_cm} - \text{distance\_cm})$
- **장치별 영점 조절 (`⌖ 영점 조절`)**: 빈 물통 상태에서 최근 유효 거리 3개의 중앙값을 `devices.sensor_height_cm`에 저장 → 다음 1초 패킷부터 즉시 `0.0 cm` 기준 보정
- **경보 기준**: 정상 `0 ~ 9.9 cm` · **주의 `10.0 cm`** · **위험/만수 `15.0 cm`** · **AI 이상 `65.0점 이상`**

---

## 3. 3중 AI 알고리즘 동작 원리

### ① 메인 시계열 AI — **Isolation Forest** (`server/ai_model.py`, `server/processor.py`)
> **한 줄 요약**: *"정상 배수 데이터 무리에서 혼자 멀리 떨어진 이상치를 결정 트리(Tree)로 얼마나 빨리 고립시킬 수 있는가"*로 0~100점 위험도를 계산합니다.

1. **비지도 학습 (정상 데이터만 학습)**
   - 정상 배수 패턴(0~9.5cm 완만 상승·하강)에서 뽑은 **5가지 특징**을 `StandardScaler`로 정규화한 뒤 150개의 트리(`IsolationForest(n_estimators=150, contamination=0.03)`)에 학습시킵니다.
   - 홍수·막힘 사고 데이터 없이도 정상 상태만으로 이상 탐지기를 구축할 수 있습니다.
2. **핵심 특징 5종 (`extract_features`)**
   - `water_depth_cm`: 현재 수위(cm)
   - `rate_cm_per_min`: 분당 상승·하강 속도 → **수위 급상승** 포착 (1~2초 주기 수면 반사 데드밴드 `1.2cm` 적용)
   - `rolling_mean_cm`: 최근 6건 이동 평균(cm)
   - `rolling_std_cm`: 최근 6건 표준편차(cm) → **불규칙한 수위 출렁임** 포착
   - `drainage_deviation`: 정상 배수 기대치 대비 편차 → **배수 지연(막힘)** 포착
3. **이상 점수 산출 & 안정화**
   - 정상 패턴은 다른 정상치와 섞여 있어 고립 경로가 길어 **낮은 점수(0~30점)**, 급상승·배수지연·불규칙 패턴은 1~2번 만에 고립되어 **높은 점수(65~100점)**가 나옵니다.
   - 실측 노이즈 억제를 위해 **3점 중앙값 필터**(1초 단발 스파이크 제거) + **EMA 지수이동평균 스무딩**(`0.4 × 현재 + 0.6 × 직전`)을 적용합니다.

---

### ② 다중 모델 융합 — **DB·AI v4 Fusion** (`drainage-dbai-v4/`, `:8088`)
> **한 줄 요약**: *"서로 다른 3개의 판정 모델(A·B·C)이 각자 분석한 뒤 결과를 융합(Fusion)해 신뢰도를 높입니다."*

- MariaDB(`samcheok_dss`)를 읽기 전용으로 폴링하며 3가지 모델을 병렬 평가합니다:
  1. **Model A (규칙·임계 기반)**: 수위 한계 초과, 고수위 지속 시간, 센서 물리 범위 이탈(`INVALID`) 검사
  2. **Model B (통계·추세 기반)**: 30초·60초 이동 평균(`mean_30s/60s`), 표준편차(`std_60s`), 기울기(`trend_60s`) 검사
  3. **Model C (머신러닝 기반)**: 시계열 특징 벡터 기반 Isolation Forest 추론
- 최종 `Fusion` 결과(`NORMAL / ANOMALY / NOT_READY`)를 별도 DB(`drainage_dbai_demo_v4`)에 저장하고, Flask `/api/v4/*` 프록시를 통해 대시보드 각 노드 옆 `v4:` 배지로 표시합니다.

---

### ③ 현장 비전 AI — **Coral Edge TPU + 바닥 ROI 이물질 감지** (`coral/camera_node.py`, `:8090`)
> **한 줄 요약**: *"Edge TPU 전용 칩이 사물을 찾고, 기준 배경 차분 알고리즘이 물속의 작은 이물질까지 잡아내는 2단 하이브리드 비전 AI"*입니다.

1. **1단 · Edge TPU 객체 탐지 (`SSD MobileNet v1`)**
   - USB 웹캠(640×480 @ 15fps) 프레임을 **Google Edge TPU(4 TOPS)**에서 INT8 양자화 모델로 약 **25ms** 만에 추론해 병·컵·물체 등을 바운딩 박스로 표시합니다.
   - 흰색 모형 통 자체를 `sink`/`toilet` 등으로 오탐하는 배경 라벨 및 상단 고정 지지대 영역은 필터링합니다.
2. **2단 · 바닥 ROI 소형 이물질 감지 (`DEBRIS` Detector)**
   - COCO 모델이 학습하지 않은 **돌멩이·나뭇잎·휴지·비닐**을 잡기 위해 물통 바닥+배수구 구역(파란 ROI 사각형)만 집중 분석합니다.
   - **자동노출 보정 + 어두운 이물질 전용 차분**: 빈 배수로 기준(`bg_ref.npy`, 재부팅 후 자동 복원)과 현재 프레임의 밝기 오프셋(`median`)을 맞춘 뒤, **밝아지는 수면 반사광/거품은 무시하고 기준보다 어두워진 영역(`ref - cur > 48`)**만 추출합니다.
   - **3×3 스무딩 + BFS 연결 요소(Connected Component) + 3프레임 연속 확정**: 흩어진 그림자 노이즈를 제거하고 가장 큰 단일 이물질 덩어리에 딱 맞는 빨간 `DEBRIS X.X%` 박스를 송출합니다.
3. **경고 자동 캡처 & 팝업 열람**
   - 평소에는 메인 화면을 가리지 않고 스트림 대역폭을 아끼며, **배수로 1 경고 발생 시 자동으로 스냅샷 1장을 `data/captures/`에 저장**합니다.
   - 관리자는 경고 카드 클릭 / `📹 카메라` 버튼으로 실시간 영상을 보거나, 경보 목록의 **`📷 캡처`** 버튼으로 사고 당시 증거 사진을 즉시 확인할 수 있습니다.

---

## 4. 발표 시연 순서 & 예상 질문 답변

### 추천 시연 흐름 (3분)
1. **평상시 정상 상태 확인**: `http://ledpi.local:5000`에서 배수로 1·2 모두 `0cm대 정상 운영`, 상단 `MQTT CONNECTED (2/2)` 확인 → 필요 시 `⌖ 영점 조절` 시연
2. **실물 물 붓기 / 이물질 투입 시연**:
   - 배수로 1에 돌멩이 투입 → `📹 카메라` 클릭 → **파란 바닥 ROI 안에 빨간 `DEBRIS` 박스 + `Edge TPU ~25ms`** 실시간 확인
   - 물을 10cm(주의) → 15cm(위험)까지 채워 **DSS 네온 경보 카드 점등 + 경보 이력 자동 기록 + `📷 캡처` 자동 저장** 확인
3. **웹/CLI 이상 패턴 시연**: 상단 시연 버튼(`배수로 1 + 2 동시`)으로 **배수 지연(임계값 미만 AI 단독 탐지)**·**불규칙 변동**·**센서 오류** 시연 후 `정상` 복구 확인

### 발표 핵심 Q&A
- **Q1. 단순 수위 센서(임계값) 대신 AI를 쓴 이유는?**
  - **A.** 단순 임계값(10/15cm)은 물이 기준 아래에서 막혀 고여 있는 **배수 지연**이나 초기 **급상승·불규칙 출렁임**을 놓칩니다. Isolation Forest는 5가지 시계열 특징으로 임계값 도달 전에 이상을 조기 감지합니다.
- **Q2. 라즈베리파이에 웹캠을 바로 꽂지 않고 Coral 보드를 따로 둔 이유는?**
  - **A.** 라즈베리파이 4는 이미 MQTT·MariaDB·시계열 AI·v4 Fusion·웹 서버를 동시에 운영합니다. 영상 AI 추론을 **4 TOPS Edge TPU가 탑재된 Coral 보드로 오프로딩**해 25ms 초저지연 분산 처리를 구현했습니다.
- **Q3. 모형 테스트 데이터가 실제 센서 DB를 오염시키지 않나요?**
  - **A.** 모든 측정·경고 테이블에 `data_source` (`live` / `mock`)를 기록하여 `dss-sim reset` 시 모의 데이터만 선별 삭제하고 실측 데이터는 보호합니다. 또한 36개의 자동화 단위 테스트(핵심 20건 + DB·AI v4 17건)로 안정성을 검증했습니다.
