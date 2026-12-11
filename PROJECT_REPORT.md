# 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
## 조원용 완전 해설 보고서 (동작 원리 · 제작 과정 · 보안/성능 고도화 · 발표 가이드)

> **이 문서의 목적**  
> 이 문서는 보고서 작성과 발표자료(PPT) 제작을 맡은 조원들이 **전문 용어에 막히지 않고 최신 시스템의 동작 원리와 제작·개선 과정을 완벽히 이해**할 수 있도록, 쉬운 비유와 구체적인 예시를 곁들여 정리한 가이드입니다.

| 항목 | 내용 |
|---|---|
| **프로젝트명** | 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 의사결정지원시스템 (Samcheok Drainage DSS / HYDRA) |
| **한 줄 요약** | 초음파 센서 노드 2대(`배수로 1`, `배수로 2`)로 15cm 물통 수위를 1초마다 측정하고, **시계열 AI(`Isolation Forest` + `DB·AI v4 Fusion`)**와 **Google Coral Edge TPU 비전 AI(객체·이물질 감지)**를 결합해 HYDRA 실시간 관제 대시보드와 현장 카메라 팝업으로 알려주는 멀티모달 IoT·AI 시스템 |
| **로컬 경로** | `C:\Users\doogu\.gemini\antigravity\scratch\samcheok-drainage-dss` |
| **Raspberry Pi 경로** | `/home/pi/samcheok-drainage-dss` (호스트명: `ledpi.local`) |
| **Coral 보드 경로** | `/home/mendel/coral-camera` (호스트명: `wishful-yarn.local:8090`) |
| **GitHub 저장소** | https://github.com/kalbim03/linux-assignment |
| **최신 업데이트** | 2026-12-12 (물통 15cm 기준 10/15cm 재보정, 배수로별 영점 조절, Coral Edge TPU 객체·이물질 감지 팝업, `배수로 1/2` UI 통일, 19+17 단위 테스트 통과) |

---

## 1. 프로젝트 개요: 왜 만들었나요?

### 1.1 기존 방식의 문제점
삼척시 도로변의 개방형 배수로는 비가 많이 오거나 낙엽·쓰레기·토사가 쌓이면 쉽게 막혀 도로 침수로 이어집니다.  
기존의 단순 감시 시스템은 **"수위가 15cm를 넘으면 경고!"**처럼 **고정된 숫자(단순 임계값)** 하나만 봅니다. 여기에는 두 가지 치명적인 약점이 있습니다.
1. **초기 막힘을 놓침**: 물이 아직 12~13cm라 기준(15cm)은 안 넘었지만, 배수로가 막혀서 물이 전혀 빠지지 않고 계속 고여 있는 상황(**배수 지연**)을 "정상"으로 착각합니다.
2. **급변·오작동 구분 불가**: 물이 순식간에 차오르는 초기 상황(**수위 급상승**)이나 쓰레기·물결로 수면이 심하게 출렁이는 상황(**불규칙 변동**)을 위험 수위 도달 전에 미리 잡아내지 못합니다.

### 1.2 우리 시스템의 해결 방법
우리는 **IoT(듀얼 센서+통신) + Linux 서버(라즈베리파이) + AI(이상 탐지 + v4 Fusion) + HYDRA 웹 대시보드**를 하나로 통합했습니다.
- **눈 (듀얼 센서 노드)**: `HC-SR04P` 초음파 센서 + `ESP32` 보드 2대(`esp32-drain-01`, `esp32-drain-02`)가 물에 닿지 않고(비접촉) 1초마다 물 높이를 잽니다.
- **신경망 (통신)**: `MQTT(Mosquitto)`로 데이터를 라즈베리파이에 보내고, `LWT(유언장)` 기능으로 전원·통신 끊김을 즉시 감지합니다.
- **두뇌 (AI + 서버)**: 라즈베리파이(`Ubuntu Linux`) 안의 `Isolation Forest` AI가 **현재 물 높이, 상승 속도, 평균, 출렁임, 배수 편차** 5가지를 종합 분석하고, 조원 모듈인 **DB·AI v4 Fusion(`127.0.0.1:8088`)**의 A/B/C 모델 융합 결과까지 함께 연동합니다.
- **기억 (데이터베이스)**: 모든 측정 기록과 경고 이력을 `MariaDB`에 단일 세션 트랜잭션으로 안전하게 저장합니다.
- **화면 (HYDRA 관제 대시보드)**: 관리자가 웹 브라우저에서 **0.5초마다 갱신되는 듀얼 노드(#1·#2) 실시간 그래프, 삼척시 지도 마커, AI 이상 점수, 현장 점검 권고**를 바로 확인합니다.

---

## 2. 전체 시스템 한눈에 보기 (쉬운 비유)

```mermaid
flowchart LR
    A["1. 눈: ESP32 배수로 1·2<br/>+ HC-SR04P (3.3V)<br/>물통 15cm + 지지대 15cm (30cm)<br/>1초 주기 측정 · 영점 조절 지원"]
    B["2. 우체국: Mosquitto<br/>(MQTT 브로커 :1883)<br/>QoS 1 중계 · LWT 단절 감지"]
    C["3. 두뇌: Collector + AI<br/>3점 중앙값 스파이크 필터<br/>Isolation Forest + v4 Fusion (:8088)<br/>주의 10cm / 위험 15cm"]
    D["4. 기록장: MariaDB (:3307)<br/>data_source(live/mock) 분리<br/>WARNING→CRITICAL 즉시 상향 경고"]
    E["5. 상황실: HYDRA 웹 UI<br/>(Flask + Gunicorn :5000)<br/>배수로 1·2 이중축 그래프 · 영점 조절<br/>경고 클릭 시 Coral 카메라 팝업"]
    F["6. 비전 AI: Coral Dev Board<br/>(Edge TPU 4 TOPS :8090)<br/>SSD MobileNet(~25ms) 객체 탐지<br/>+ 빈 배수로 기준 이물질(DEBRIS) 감지"]

    A -->|"Wi-Fi / MQTT"| B --> C --> D --> E
    F -->|"MJPEG + Edge TPU HUD"| E
```

### 꼭 알아두면 발표가 쉬워지는 핵심 용어 사전
| 용어 | 쉬운 뜻 / 비유 | 우리 프로젝트에서의 역할 |
|---|---|---|
| **ESP32** | Wi-Fi가 내장된 초소형 컴퓨터 | 초음파 센서를 제어해 물 높이를 재고, 무선으로 라즈베리파이에 전송 (`#1`, `#2` 듀얼 운영) |
| **HC-SR04P** | 초음파 거리 측정 센서 (3.3V 호환 버전) | 초음파 왕복 시간으로 센서~수면 거리를 계산 (저항 분배 회로 불필요) |
| **MQTT / Mosquitto** | IoT용 카톡방 / 우체국(브로커) | ESP32가 주제(Topic)에 발행(Publish)하면 서버가 구독(Subscribe)해 수신 |
| **LWT (유언장)** | "갑자기 연락 끊기면 대신 알려줘" 기능 | ESP32 전원·Wi-Fi가 끊기면 우체국이 자동으로 `offline` 경고 발행 (재시작 시 중복 방지) |
| **mDNS (`ledpi.local`)** | 전화번호 대신 이름으로 전화 걸기 | 핫스팟/공유기 IP가 바뀌어도 `ledpi.local` 호스트명으로 자동 접속 |
| **Isolation Forest** | 정상 패턴을 외워두는 AI 감시관 | 정상 배수 모습에서 벗어난 패턴에 0~100점 이상 점수를 매김 (65점 이상 이상) |
| **DB·AI v4 Fusion** | 조원 통합 AI 분석 모듈 (`:8088`) | 다중 모델(A/B/C) 결과를 융합(Fusion)해 Flask 프록시(`/api/v4/*`)로 대시보드에 표시 |
| **Coral Dev Board (Edge TPU)** | AI 전용 가속 칩(4 TOPS) 탑재 비전 보드 | `wishful-yarn.local:8090`에서 SSD MobileNet 객체 탐지(~25ms) + 빈 배수로 기준 소형 이물질(`DEBRIS`) 감지 후 팝업 송출 |
| **영점 조절 (`calibrate`)** | 저울의 '용기(Tare)' 버튼 | 빈 물통 실측 거리 3회 중앙값을 DB 기준 높이로 저장해 오차를 즉시 `0.0cm`로 보정 |
| **MariaDB / SQLite** | 데이터를 표로 저장하는 창고 | 라즈베리파이에서는 `MariaDB`, PC 테스트 시에는 가벼운 `SQLite` 자동 전환 |
| **systemd / UFW** | 리눅스 자동 관리자 / 보안 문지기 | 재부팅·장애 시 5초 만에 자동 복구(`NoNewPrivileges=true`), 필요한 포트만 허용 |

---

## 3. 동작 원리 상세 해설: 데이터 1건의 1초 여정

### STEP 1. 초음파로 물 높이 재기 (`esp32/drainage_sensor/drainage_sensor.ino`)
1. **3.3V 직결 배선 & `secrets.h` 보안 분리**
   - 3.3V~5V 겸용 **HC-SR04P (RCWL-9600)**를 사용해 저항 없이 4가닥 직결 (`Vcc→3V3`, `Trig→GPIO 32`, `Echo→GPIO 33`, `Gnd→GND`).
   - Wi-Fi 비밀번호와 예비 IP는 `.gitignore`로 보호되는 `secrets.h`에 분리(`secrets.example.h` 템플릿 제공)하여 소스 코드에 자격증명이 노출되지 않도록 했습니다.
2. **거리 측정의 물리 원리**
   - `Trig` 핀에 $10\,\mu\text{s}$ 펄스를 보내고 `Echo` 핀의 `HIGH` 유지 시간($t\,\mu\text{s}$)을 측정합니다.
   - 상온 음속($343\,\text{m/s} = 0.0343\,\text{cm}/\mu\text{s}$)을 곱하고 왕복이므로 2로 나눕니다.
     $$\text{distance\_cm} = \frac{t \times 0.0343}{2}$$
3. **3샘플 중앙값 필터링 & 잔향 방지**
   - 수면 출렁임 스파이크 노이즈를 제거하기 위해 3회 연속 측정(매 측정 사이 `30ms` 잔향 대기) 후 정렬하여 **가운데 값(중앙값)**을 채택합니다.
4. **수심 변환 & 밀리초 시각(`measured_ts_ms`)**
   - 설치 높이 `30.0cm`에서 측정 거리를 빼서 수심을 계산합니다: $\text{water\_depth\_cm} = \max(0,\, 30.0 - \text{distance\_cm})$.
   - `gettimeofday()`로 밀리초 단위 Epoch 타임스탬프(`measured_ts_ms`)를 함께 전송해 서버에서 **밀리초(ms) 정밀도의 통신 지연시간**을 계산할 수 있습니다.
   - `PubSubClient` 패킷 버퍼 크기를 기본 256B에서 **512B(`setBufferSize(512)`)**로 확장해 JSON 필드가 늘어나도 발행이 조용히 실패하지 않도록 했습니다.

### STEP 2. Wi-Fi · mDNS · MQTT 전송 및 안전 수신 (`server/mqtt_collector.py`)
1. **mDNS 자동 탐색**: 부팅 시 `MDNS.queryHost("ledpi", 3000)`으로 라즈베리파이 IP를 자동 탐색하고, 실패 시 `secrets.h`의 예비 IP로 폴백합니다.
2. **예외 격리 및 악성 페이로드 방어**:
   - `handle_mqtt_message()` 전체를 `try ... except`로 감싸, 깨진 JSON·배열·비숫자 문자열(`"abc"`)이 들어와도 수집기(`loop_forever()`)가 절대 끊기지 않고 로그만 남기고 계속 동작합니다.
   - `device_id`는 정규식(`^[A-Za-z0-9_-]{1,64}$`), `sensor_status`는 화이트리스트(`ok`, `timeout`, `out_of_range`, `checksum_error`)로 검증해 **Stored XSS 및 비정상 키 주입을 원천 차단**합니다.
3. **Retained LWT 중복 경고 방지**:
   - 수집기가 재시작할 때 브로커에 남아 있던 `retained` 오프라인 메시지가 다시 들어오거나 이미 `offline`인 장치라면, 상태만 유지하고 `MQTT_OFFLINE` 경고를 중복 생성하지 않습니다.

### STEP 3. 전처리 및 5가지 핵심 특징 추출 (`server/processor.py`, `server/ai_model.py`)
- **단일 DB 세션 재사용 (`db.session()`)**: 메시지 1건 처리 시 장치 확인·상태 갱신·이력 조회·로그 저장·경고 저장을 **단일 DB 연결 1회**로 처리해 라즈베리파이 부하를 크게 줄였습니다.
- **실제 시간 간격 기반 5종 특징 벡터**:
  | 번호 | 특징 이름 | 쉬운 설명 | 현장 의미 |
  |---|---|---|---|
  | **1** | `water_depth_cm` | 현재 수위(cm) | 기본 침수 위험도 |
  | **2** | `rate_cm_per_min` | 분당 수위 변화 속도(cm/min) | **수위 급상승** 조기 포착 (1~2초 간격 `±0.75cm` 미세 떨림 완화 적용) |
  | **3** | `rolling_mean_cm` | 최근 6건 이동 평균(cm) | 전반적인 수위 수준 파악 |
  | **4** | `rolling_std_cm` | 최근 6건 표준편차(cm) | **불규칙한 수위 출렁임** 포착 |
  | **5** | `drainage_deviation` | 정상 배수 대비 편차 | **배수 지연(막힘)** 포착 (6cm 이상에서 자연 하강 기대치 96% 대비 정체 정도) |

### STEP 4. AI(Isolation Forest) 이상 탐지 & DSS 판정
- **학습**: 완전 건조(`0cm`), 평시 저수위(`1~3.2cm`), 약한 비(`~9.5cm`)·강한 비(`~14cm`) 완만 상승·자연 배수 정상 데이터 800건으로 `StandardScaler + IsolationForest(n_estimators=150, contamination=0.03)`를 학습합니다.
- **0~100점 직관 점수**: $\text{score} = \text{clip}(65.0 - 320.0 \times \text{raw\_score},\; 0,\; 100)$ (`65.0점` 이상 이상 판정, `80.0점` 이상 심각).
- **DB 기준 15초 경고 쿨다운**: 메모리 변수가 아닌 `alert_history` DB를 기준으로 15초 쿨다운을 판단하므로, 멀티 워커(Gunicorn 2워커 + 수집기)나 서비스 재시작 환경에서도 동일 경고 도배가 발생하지 않습니다.

```mermaid
flowchart TD
    IN["수신 데이터 (입력 검증 완료)"] --> ERR{"센서 오류인가?"}
    ERR -- "예" --> R0["SENSOR_ERROR (CRITICAL)<br/>AI 통계에서 분리, 배선 점검"]
    ERR -- "아니오" --> CRIT{"수위 >= 22cm?"}
    CRIT -- "예" --> R1["ANOMALY · THRESHOLD (CRITICAL)<br/>위험 수위 초과"]
    CRIT -- "아니오" --> AI{"AI 이상 점수 >= 65?"}
    AI -- "예" --> SUB{"원인 세부 분류"}
    SUB -->|"속도 >= 15cm/min & 급증"| R2["RAPID_RISE (수위 급상승)"]
    SUB -->|"표준편차 >= 2.2cm"| R3["IRREGULAR_PATTERN (불규칙 변동)"]
    SUB -->|"수위 >= 8cm & 속도 < 1.5"| R4["DRAINAGE_DELAY (배수 지연/막힘)"]
    SUB -->|"그 외 복합 이상"| R5["AI_ANOMALY (AI 이상 패턴)"]
    AI -- "아니오" --> WARN{"수위 >= 15cm?"}
    WARN -- "예" --> R6["WARNING · THRESHOLD (주의 수위)"]
    WARN -- "아니오" --> R7["NORMAL (정상 운영)"]
```

### STEP 5. HYDRA 웹 대시보드 & 보안 운영 (`server/app.py`, `server/templates/index.html`)
- **HYDRA 관제 화면 (`/`)**:
  - 좌측에 **노드 #1(`esp32-drain-01`)과 노드 #2(`esp32-drain-02`) 실시간 수위 그래프를 동시 표시**, 우측에 2×2 핵심 KPI 카드 + 선택 노드의 AI 이상 평가 및 **DB·AI v4 Fusion 배지** 표시.
  - 상단 헤더에 실시간 **통신 지연(ms) 및 누적 로그·오류 건수** 표시.
  - 우측 하단 **플로팅 팝업 내비게이션 버튼(`☰`)**으로 4개 화면(종합 감시 · 수위 트렌드 · 경보 이력 · 장치 현황)을 키보드/마우스 모두로 전환 가능.
  - 구 버전 UI가 필요할 경우 `/classic` 경로로 호환 접속 가능.
- **웹 보안**:
  - 모든 동적 경고·로그 HTML 출력에 `esc()` 이스케이프를 적용해 **Stored XSS 방어**.
  - `.env`에 `API_TOKEN` 설정 시 쓰기 API(`/api/simulate`, `/api/alerts/<id>/ack`)에 `X-API-Token` 헤더 인증 강제 (미설정 시 발표장 로컬 시연 모드 호환).

---

## 4. 단계별 제작 및 고도화 과정

1. **1단계 — 설계 및 PC 선행 프로토타입**: SQLite/MariaDB 공용 레이어(`db.py`), Isolation Forest 파이프라인, 가상 시뮬레이터 선행 구축.
2. **2단계 — ESP32 + HC-SR04P 3.3V 전환 및 실시간화**: 3.3V 직결 배선, 1초 주기·3샘플 중앙값 필터, `mDNS(ledpi.local)` 자동 탐색 도입.
3. **3단계 — Raspberry Pi 4 (Ubuntu) 원클릭 배포 자동화**: `setup_ubuntu.sh`, `verify_ubuntu.sh`, `systemd` 무중단 복구 및 `UFW` 방화벽 구축.
4. **4단계 — CLI 모의 테스트 도구(`dss-sim`) 및 듀얼 노드 시연**: `dss-sim` 명령어와 TTL 30분 자동 해제 `testmode`, `#1 + #2` 동시 시연 기능 추가.
5. **5단계 — HYDRA 관제 UI 리뉴얼 및 DB·AI v4 Fusion 연동**: 듀얼 노드 동시 그래프, 삼척시 실시간 지도 마커, 플로팅 내비게이션, `/api/v4/*` 프록시 통합.
6. **6단계 — 코드 리뷰 기반 보안·안정성·성능 전면 고도화**:
   - Stored XSS 방어(`esc()`, 화이트리스트, 정규식), MQTT 예외 격리, 쓰기 API 토큰 보호, Mosquitto ACL·UFW LAN 대역 제한 옵션
   - ESP32 `secrets.h` 분리, PubSubClient 512B 버퍼, 밀리초 지연시간(`measured_ts_ms`)
   - DB 단일 세션 연결 재사용, DB 기반 멀티 워커 15초 경고 쿨다운, Retained LWT 중복 경고 방지, 배포 스크립트 멱등성 개선(`.venv`/`.env` 보존)

---

## 5. 제작 중 부딪힌 문제와 해결 과정 (트러블슈팅 스토리)

| 문제 상황 | 원인 분석 | 해결 방안 |
|---|---|---|
| Ubuntu에서 `.sh` 실행 시 `bad interpreter` 오류 | Windows의 CRLF(`\r\n`) 개행 문자 | `.gitattributes`로 리눅스 스크립트 `LF` 강제 |
| Mosquitto 2.1+ 시작 실패 | 기본 `mosquitto.conf`와 `persistence`/`log_dest` 중복 선언 | `drainage.conf` 중복 항목 제거 |
| ARM64 + Python 3.14에서 `sklearn` pip 빌드 실패 | ARM64 최신 Python용 사전 빌드 wheel 부재 | `apt` 사전 빌드 패키지 + `venv --system-site-packages` |
| MariaDB 11.8 + `PyMySQL` 접속 인증 오류 | 기본 인증 플러그인 불일치 | 계정 생성 시 `IDENTIFIED VIA mysql_native_password` 명시 |
| `0cm` 건조 상태 & 1초 초음파 떨림 오탐 | 초기 학습셋에 `0cm` 부재 + 1초 `0.5cm` 오차가 분당 60배 증폭 | `0cm` 건조 기준선 학습 추가 + `0.75cm` 미만 데드밴드 완화 |
| 악성/비정상 MQTT 페이로드로 XSS·수집기 크래시 위험 | 외부 입력 미검증 + `innerHTML` 직삽입 + 콜백 예외 미처리 | 입력 화이트리스트/정규식 + `esc()` 이스케이프 + `handle_mqtt_message` 예외 격리 |
| 재시작·멀티워커 환경에서 경고 중복 및 DB 연결 과다 | 메모리 dict 쿨다운, Retained LWT 재수신, 메서드별 DB 연결 | DB 기반 15초 쿨다운, `retain` 체크, `db.session()` 단일 연결 재사용 |

---

## 6. 성능 검증 및 테스트 결과

### 6.1 AI(`Isolation Forest`) vs 단순 임계값 성능 비교 (`python -m scripts.evaluate_ai`)
정상 강우(최대 13.8cm)와 비정상 패턴(급상승, 12cm 배수 지연, 불규칙 변동)이 수위 대역에서 겹치도록 설계한 평가(총 89건: 정상 64 / 이상 25) 결과:

| 평가 지표 | **Isolation Forest (우리 AI)** | 고정 임계값 (15.0cm) | 데이터셋 최적 임계값 (11.0cm) |
|---|---:|---:|---:|
| **정확도 (Accuracy)** | **85.4%** | 76.4% | 82.0% |
| **재현율 (Recall)** | **100.0%** | 16.0% | 84.0% |
| **F1 점수 (F1-Score)** | **79.4%** | 27.6% | 72.4% |
| **정밀도 (Precision)** | 65.8% | 100.0% | 63.6% |
| **오탐률 (FPR)** | 20.3% | 0.0% | 18.8% |

> **발표 핵심 메시지**: 고정 임계값(15cm)은 임계값 미만에서 발생하는 배수 막힘·초기 급상승을 **84%나 놓쳤지만(재현율 16.0%)**, 우리 AI는 5종 시계열 특징을 분석해 **이상 상황을 단 한 건도 놓치지 않았습니다(재현율 100.0%, F1 79.4%)**. *(※ 현재는 합성 기준선 결과이며, 현장 수조 정상 데이터 확보 후 `scripts/train_from_db.py` 재학습으로 오탐률을 추가 개선할 수 있습니다.)*

### 6.2 자동화 단위 테스트 결과 (`python -m unittest discover -s tests -v`)
핵심 로직·보안·안정성 **13개 항목 전원 통과 (13/13 OK)**:
1. `SENSOR_ERROR`가 AI 탐지 통계에 중복 집계되지 않음 검증
2. 실제 측정 시간 간격(`interval_sec`) 기반 수위 변화 속도 계산 검증
3. DB `sensor_height_cm` 단일 기준 수심 보정 검증
4. 모의 테스트 모드 TTL(30분) 자동 해제 검증
5. API 비숫자 `limit` 입력 시 500 오류 방지 검증
6. 동일 장치·유형 경고 15초 쿨다운 스팸 방지 검증
7. 멀티 워커(별도 프로세서 인스턴스) 간 DB 기반 15초 쿨다운 공유 검증
8. 악성 XSS `sensor_status` 입력 화이트리스트 차단 검증
9. 비숫자/깨진 타입 payload 수신 시 크래시 없이 `SENSOR_ERROR` 안전 처리 검증
10. MQTT 비객체 JSON(`[1,2,3]`, `12345`), 깨진 바이트, XSS `device_id` 예외 격리 검증
11. 수집기 재시작 시 Retained `offline` 및 연속 `offline` 중복 경고 방지 검증
12. `API_TOKEN` 설정 시 무인증 POST(`/api/simulate`, `/api/alerts/<id>/ack`) 401 차단 및 토큰 인증 통과 검증
13. `measured_ts_ms` 기반 밀리초 정밀 지연시간 계산 검증

---

## 7. 조원용 발표자료(PPT) 구성 & 시연 치트시트

### 7.1 추천 PPT 슬라이드 목차 (10장 기준)
1. **표지**: 프로젝트명(HYDRA), 팀원, 한 줄 소개
2. **배경 및 문제 제기**: 삼척시 도로변 개방형 배수로 침수 문제 + 단순 임계값(15cm)의 한계
3. **전체 시스템 아키텍처**: 듀얼 ESP32(#1·#2) → MQTT → AI + v4 Fusion → MariaDB → HYDRA 웹 UI
4. **엣지 센싱 원리**: HC-SR04P(3.3V 직결), 초음파 공식, 3샘플 중앙값 필터, `secrets.h`·mDNS·ms 타임스탬프
5. **Linux 서버 & 통신 안정성**: Ubuntu + Mosquitto(QoS 1, LWT) + MariaDB(단일 세션) + `systemd`/UFW 무중단 설계
6. **AI 이상 탐지 & v4 Fusion**: 5종 특징 + Isolation Forest(65점 기준) + 4종 원인 분류 + v4 모델 융합 연동
7. **제작 과정 및 트러블슈팅·보안 고도화**: ARM64 `sklearn`, MariaDB 11.8, 0cm 오탐 보정, 코드 리뷰 기반 XSS·예외 격리·쿨다운 개선
8. **정량 평가 & 단위 테스트 결과**: AI vs 단순 임계값 비교 그래프(재현율 16% → **100%**, F1 27.6% → **79.4%**) + 13/13 단위 테스트 통과
9. **실시간 시연 (Live Demo)**: HYDRA 대시보드 듀얼 노드(#1+#2) 동시 관제 + `dss-sim` 라이브 시연
10. **결론 및 향후 확장**: 실측 데이터 재학습(`train_from_db.py`), 다중 구간 GIS 관제, 외부 메신저 알림 연동

### 7.2 발표장 시연 시나리오 (`dss-sim` 및 웹 UI 활용)
- **웹 UI 시연**: 상단 툴바에서 `시연: #1 + #2 동시` 선택 후 `▶ 실시간 시연` 또는 `배수지연` / `급상승` / `센서오류` 버튼 클릭 → 좌측 `#1·#2` 그래프와 우측 AI 점수·경보가 0.5초 만에 반영됨.
- **리눅스 터미널 시연**:
  ```bash
  dss-sim testmode on            # 테스트 모드 ON (실센서 일시 차단, 상단 배너 표시)
  dss-sim normal                 # 정상 상태(NORMAL) 확인
  dss-sim delay                  # 13.5cm 배수 지연 -> 단순 임계값(15cm)은 정상, AI만 이상 탐지!
  dss-sim rapid                  # 급격한 수위 상승 -> RAPID_RISE 경고 확인
  dss-sim error                  # 센서 오류 -> SENSOR_ERROR (CRITICAL) 분리 확인
  dss-sim testmode off           # 테스트 모드 OFF (실제 ESP32 센서 수신 복귀)
  ```

### 7.3 예상 질문(Q&A) 모범 답변
- **Q1. 왜 딥러닝 대신 Isolation Forest를 썼나요?**  
  - **A**: 실제 배수로 침수(고장) 데이터는 구하기 어렵고 라즈베리파이에서 1초마다 가볍게 추론해야 합니다. `Isolation Forest`는 정상 데이터만으로 학습 가능하고 연산량이 적어 실시간 임베디드 서버에 적합합니다. 여기에 조원의 `DB·AI v4 Fusion` 다중 모델까지 연동해 판정 신뢰도를 높였습니다.
- **Q2. 같은 Wi-Fi에서 누가 가짜 MQTT 데이터를 보내거나 공격하면 어떻게 되나요?**  
  - **A**: 서버에서 `device_id` 정규식·`sensor_status` 화이트리스트·프론트엔드 `esc()` 이스케이프로 XSS를 차단하고, 깨진 패킷도 예외 격리로 수집기가 죽지 않습니다. 또한 `setup_ubuntu.sh`에서 Mosquitto 인증/ACL, UFW LAN 대역 제한, 웹 쓰기 `API_TOKEN` 보호를 지원합니다.
- **Q3. 정전이나 와이파이 끊김에는 어떻게 대응하나요?**  
  - **A**: ESP32 단절 시 MQTT LWT로 `MQTT_OFFLINE` 경고가 기록되고(재시작 시 중복 방지), 복구 시 `mDNS(ledpi.local)`로 자동 재접속합니다. 라즈베리파이 재부팅 시에도 `systemd`가 4개 핵심 서비스를 자동 복구합니다.
