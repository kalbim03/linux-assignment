# 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
**Samcheok Drainage Monitoring & Anomaly Detection Decision Support System**

> **조원용 안내**: 동작 원리·제작 과정·발표자료(PPT) 가이드는 [**PROJECT_REPORT.md**](./PROJECT_REPORT.md), 한눈에 보는 구성·흐름·3중 AI 원리 요약은 [**docs/project_flow_and_ai_guide.md**](./docs/project_flow_and_ai_guide.md)에서 바로 확인하실 수 있습니다.

P3L 기반 Linux OS(Ubuntu) IoT·AI 통합 시스템 프로젝트 소프트웨어 프로토타입입니다.

```text
[HC-SR04P 초음파 센서 x2] ─GPIO(3.3V)─▶ [ESP32 x2] ─Wi-Fi/MQTT─▶ [Raspberry Pi 4 (Ubuntu Linux)]
                                                                   ├─ Mosquitto (MQTT Broker :1883)
                                                                   ├─ mqtt_collector.py (3점 중앙값 + Isolation Forest + DSS)
                                                                   ├─ MariaDB 11.8 (:3307, 측정/AI/경고/실측-모의 분리 저장)
                                                                   ├─ DB·AI v4 Fusion (:8088, A/B/C 다중 모델 융합)
                                                                   └─ Flask + HYDRA UI (:5000, 배수로 1/2 통합 관제 + 영점 조절)
[USB 웹캠] ──▶ [Google Coral Dev Board (Edge TPU 4 TOPS :8090)] ──▶ [실시간 객체 탐지(~25ms) + 소형 이물질(DEBRIS) 감지 팝업]
```

---

## 1. 디렉터리 구조

```text
linux-assignment/
├── PROJECT_REPORT.md                    # 조원용 동작 원리·제작 과정·발표 가이드
├── coral/
│   ├── camera_node.py                   # Google Coral Edge TPU 객체 탐지 + 이물질(DEBRIS) 감지 MJPEG 서버 (:8090)
│   └── coral-camera.service             # Coral 보드 카메라·TPU 데몬 systemd 유닛
├── db/
│   └── schema.sql                       # MariaDB 테이블 및 인덱스 스키마 (10/15cm 기준, data_source 실측 보호)
├── deploy/
│   ├── dss-sim                          # 리눅스 CLI 모의 테스트 래퍼 (/usr/local/bin/dss-sim)
│   ├── setup_ubuntu.sh                  # Raspberry Pi Ubuntu 원클릭 환경 구축 스크립트
│   ├── verify_ubuntu.sh                 # Ubuntu 배포 및 재부팅 복구 자동 검증 스크립트
│   ├── mosquitto/drainage.conf          # Mosquitto 브로커 설정
│   └── systemd/
│       ├── drainage-collector.service   # MQTT 수집기 자동 실행/복구 유닛
│       ├── drainage-web.service         # Flask 웹 서버(Gunicorn) 자동 실행/복구 유닛
│       └── drainage-dbai-v4.service     # DB·AI v4 Fusion 분석 API 유닛 (127.0.0.1:8088)
├── docs/                                # 아키텍처, ERD, 평가보고서, 현장 배포 체크리스트
├── drainage-dbai-v4/                    # 조원 DB·AI v4 Fusion 분석 모듈
├── esp32/
│   └── drainage_sensor/
│       ├── drainage_sensor.ino          # HC-SR04P(3.3V) + 중앙값 필터 + mDNS + MQTT LWT 펌웨어
│       └── secrets.example.h            # Wi-Fi/브로커 설정 템플릿 (secrets.h로 복사 사용)
├── scripts/
│   ├── evaluate_ai.py                   # Isolation Forest vs 단순 임계값 정량 평가
│   ├── mock_test.py                     # 리눅스 단발성 CLI 모의 테스트 도구 (MQTT / Direct)
│   ├── simulate_esp32.py                # 가상 ESP32 시뮬레이터 (direct / mqtt 모드)
│   ├── train_from_db.py                 # 실측 DB 정상 데이터 기반 AI 재학습
│   └── verify_mqtt_stats.py             # MQTT 수신률 및 지연시간 검증
├── server/
│   ├── config.py                        # 환경변수(.env) 로드 및 테스트 모드 TTL 관리
│   ├── db.py                            # MariaDB / SQLite 공용 DB 레이어 (세션 재사용)
│   ├── ai_model.py                      # 5종 특징 추출 + Isolation Forest 모델
│   ├── processor.py                     # 입력 검증, AI 추론, DSS 점검 판정, DB 쿨다운 경고
│   ├── mqtt_collector.py                # Paho-MQTT 구독 데몬 (예외 격리, LWT 중복 방지)
│   ├── app.py                           # Flask REST API, v4 프록시 및 웹 서버
│   ├── templates/                       # index.html (HYDRA UI), classic.html (구 UI)
│   └── static/                          # hydra_live.js, dashboard.js, style.css, vendor/
├── tests/
│   └── test_core.py                     # 핵심 로직·보안·안정성 단위 테스트
├── .env.example
└── requirements.txt
```

---

## 2. PC에서 바로 로컬 실행하기 (SQLite 모드)

하드웨어/라즈베리파이 연결 전에도 전체 파이프라인과 웹 대시보드를 바로 검증할 수 있습니다.

```bash
# 1) 가상환경 생성 및 패키지 설치
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2) AI 이상 탐지 정량 평가 (Isolation Forest vs 단순 임계값)
python -m scripts.evaluate_ai

# 3) 가상 센서 데이터 시뮬레이션 주입 (선택)
python -m scripts.simulate_esp32 --mode direct --interval 0.2

# 4) Flask 웹 대시보드 실행 -> http://127.0.0.1:5000
python -m server.app
```

웹 대시보드 상단의 **실시간 시나리오 검증 버튼**으로 `정상 배수`, `급격한 수위 상승`, `배수 지연`, `불규칙한 수위 변화`, `센서 오류`를 바로 재현할 수 있습니다.

---

## 3. Raspberry Pi 4 (Ubuntu Server) 실제 배포

1. 프로젝트를 라즈베리파이로 복사한 뒤 설치 스크립트를 실행합니다.
   ```bash
   sudo bash deploy/setup_ubuntu.sh
   ```
2. `.env` 파일의 MariaDB 비밀번호와 `esp32/drainage_sensor/secrets.example.h`를 `secrets.h`로 복사해 Wi-Fi SSID/비밀번호 및 Raspberry Pi 호스트명(`ledpi`)을 환경에 맞게 입력합니다. (`secrets.h`는 `.gitignore`로 보호됩니다.)
3. 재부팅 후 자동 복구 검증:
   ```bash
   sudo reboot
   # 재부팅 후 확인
   systemctl status mosquitto mariadb drainage-collector drainage-web
   ```

---

## 3-1. 리눅스 터미널 모의 테스트 (`dss-sim`)

실제 배수로 모형에 물을 넣었다 뺐다 하지 않고, 리눅스 터미널에서 명령어 한 줄로 원하는 수위·이상·장애 상황을 즉시 재현할 수 있습니다.
기본적으로 실제 Mosquitto 브로커로 MQTT 메시지를 발행하여 `Mosquitto -> mqtt_collector -> MariaDB -> 웹 대시보드` 전체 파이프라인을 검증하며, 브로커가 없는 PC 환경에서는 `--mode direct` 옵션을 붙여 로컬 DB/AI에 바로 주입할 수 있습니다.

> `sudo bash deploy/setup_ubuntu.sh` 실행 시 `/usr/local/bin/dss-sim`이 자동 등록됩니다. (수동 실행 시: `./deploy/dss-sim <명령어>` 또는 `python -m scripts.mock_test <명령어>`)

| 명령어 | 재현되는 상황 | 기대 결과 / 경고 유형 |
|---|---|---|
| `dss-sim normal` | 정상 저수위/배수 유지 (1.5~2.8cm) | `NORMAL` |
| `dss-sim rapid` | 급격한 수위 상승 | `ANOMALY` (`RAPID_RISE`) |
| `dss-sim delay` | 주의 임계값 미만 고수위(9.1cm) 정체 | `ANOMALY` (`DRAINAGE_DELAY`, AI 단독 탐지) |
| `dss-sim irregular` | 불규칙한 수위 출렁임 | `ANOMALY` (`IRREGULAR_PATTERN`) |
| `dss-sim warning` | 주의 수위(기본 10cm 이상, 장치 DB 기준 자동 연동) | `WARNING` / `ANOMALY` |
| `dss-sim critical` | 위험 수위(기본 15cm 이상, 장치 DB 기준 자동 연동) | `ANOMALY` (`CRITICAL` / `THRESHOLD`) |
| `dss-sim error` | 초음파 센서 오류 (`--type checksum_error\|out_of_range\|timeout`) | `SENSOR_ERROR` (`CRITICAL`) |
| `dss-sim offline` / `online` | ESP32 통신 끊김(LWT) / 복구 | `MQTT_OFFLINE` 경고 / `online` 복구 |
| `dss-sim depth 12.5` | 원하는 수위(cm) 직접 주입 (`depth 2 6 11 16` 다건 가능) | 지정 수위 즉시 반영 |
| `dss-sim ramp 2 16 --steps 6` | 시작→목표 수위 단계별 변화 (물 채우기/빼기 모의) | 단계별 수위 변화 반영 |
| `dss-sim demo -d all` | 배수로 1·2 전체 시나리오 순차 자동 실행 (`-d 1`, `-d 2`, `-d all`) | 전 항목 일괄 검증 |
| `dss-sim status -d all` | 배수로 1·2 현재 상태, 최근 로그 5건, 최근 경고 5건 조회 | 터미널 상태 리포트 |
| `dss-sim testmode on` / `off` / `status` | ESP32 전원을 끄지 않고 실제 센서 수신 차단/재개 (30분 TTL) | `ON` 시 `dss-sim` 데이터만 대시보드 반영 |
| `dss-sim reset --yes` | 모의 테스트(`data_source='mock'`) 로그/경고만 초기화 | 실측(`live`) 기록 보호 |

```bash
# Ubuntu(Raspberry Pi)에서 ESP32가 켜진 상태 그대로 모의 테스트
dss-sim testmode on            # 실제 ESP32 데이터 수신 잠시 차단
dss-sim normal                 # 정상 상태 확인
dss-sim delay                  # 배수 지연(AI 단독 탐지) 대시보드 확인
dss-sim ramp 3 23 --steps 6    # 물 채우기 시뮬레이션
dss-sim status                 # 현재 상태 및 경고 요약 확인
dss-sim testmode off           # 실제 ESP32 센서 수신 복구

# 브로커 없는 로컬 PC(SQLite) 테스트
python -m scripts.mock_test rapid --mode direct
python -m scripts.mock_test depth 13.5 13.5 13.5 13.5 13.5 13.5 --mode direct
```

---

## 4. P3L 평가 루브릭 대응표

| 평가 항목 | 배점 | 구현 파일 / 검증 방법 |
|---|---|---|
| Ubuntu Linux 환경 구성 및 운영 | 15점 | `deploy/setup_ubuntu.sh`, `deploy/systemd/*.service`, UFW 방화벽, 재부팅 자동 복구 |
| 센서 및 ESP32 구현 | 10점 | `esp32/drainage_sensor/drainage_sensor.ino` (HC-SR04P 3.3V Trig/Echo, 5샘플 중앙값 필터) |
| MQTT 통신 구현 | 10점 | `deploy/mosquitto/drainage.conf`, `server/mqtt_collector.py`, LWT(`online`/`offline`), 자동 재연결 |
| 데이터베이스 구현 | 10점 | `db/schema.sql`, `server/db.py` (3개 정규화 테이블, 중복 방지 UNIQUE 제약) |
| AI 데이터 처리 | 10점 | `server/ai_model.py`, `drainage-dbai-v4/`, `coral/camera_node.py` (시계열 Isolation Forest + v4 Fusion + **Coral Edge TPU 비전 객체·이물질 감지**) |
| Flask 및 웹 구현 | 10점 | `server/app.py`, `server/templates/index.html`, `hydra_live.js` (배수로 1/2 이중축 그래프, 영점 조절, Coral 경고 팝업 카메라) |
| 시스템 통합 및 검증 | 10점 | `tests/test_core.py` (19/19 통과), `drainage-dbai-v4/tests/test_live.py` (17/17 통과), `deploy/verify_ubuntu.sh` |
