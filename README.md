# 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
**Samcheok Drainage Monitoring & Anomaly Detection Decision Support System**

P3L 기반 Linux OS(Ubuntu) IoT·AI 통합 시스템 프로젝트 소프트웨어 프로토타입입니다.

```text
[HC-SR04P 초음파 센서] ─GPIO(3.3V)─▶ [ESP32] ─Wi-Fi/MQTT─▶ [Raspberry Pi 4 (Ubuntu Linux)]
                                                               ├─ Mosquitto (MQTT Broker)
                                                               ├─ mqtt_collector.py (전처리 + Isolation Forest)
                                                               ├─ MariaDB (측정/AI/경고 이력 저장)
                                                               └─ Flask + Chart.js (관리자 웹 대시보드)
```

---

## 1. 디렉터리 구조

```text
samcheok-drainage-dss/
├── db/
│   └── schema.sql                       # MariaDB 테이블 및 인덱스 스키마
├── deploy/
│   ├── setup_ubuntu.sh                  # Raspberry Pi Ubuntu 원클릭 환경 구축 스크립트
│   ├── mosquitto/drainage.conf          # Mosquitto 브로커 설정
│   └── systemd/
│       ├── drainage-collector.service   # MQTT 수집기 자동 실행/복구 유닛
│       └── drainage-web.service         # Flask 웹 서버(Gunicorn) 자동 실행/복구 유닛
├── esp32/
│   └── drainage_sensor/
│       └── drainage_sensor.ino          # HC-SR04P(3.3V Trig/Echo) + 중앙값 필터 + MQTT LWT 펌웨어
├── scripts/
│   ├── evaluate_ai.py                   # Isolation Forest vs 단순 임계값 정량 평가
│   └── simulate_esp32.py                # 가상 ESP32 시뮬레이터 (direct / mqtt 모드)
├── server/
│   ├── config.py                        # 환경변수(.env) 로드
│   ├── db.py                            # MariaDB / SQLite 공용 DB 레이어
│   ├── ai_model.py                      # 5종 특징 추출 + Isolation Forest 모델
│   ├── processor.py                     # 데이터 검증, AI 추론, DSS 점검 판정, 경고 생성
│   ├── mqtt_collector.py                # Paho-MQTT 구독 데몬
│   ├── app.py                           # Flask REST API 및 웹 서버
│   ├── templates/index.html             # 관리자 웹 대시보드 UI
│   └── static/                          # style.css, dashboard.js (Chart.js)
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
2. `.env` 파일의 MariaDB 비밀번호와 `esp32/drainage_sensor/drainage_sensor.ino`의 Wi-Fi SSID/비밀번호 및 Raspberry Pi IP(`MQTT_BROKER`)를 환경에 맞게 수정합니다.
3. 재부팅 후 자동 복구 검증:
   ```bash
   sudo reboot
   # 재부팅 후 확인
   systemctl status mosquitto mariadb drainage-collector drainage-web
   ```

---

## 4. P3L 평가 루브릭 대응표

| 평가 항목 | 배점 | 구현 파일 / 검증 방법 |
|---|---|---|
| Ubuntu Linux 환경 구성 및 운영 | 15점 | `deploy/setup_ubuntu.sh`, `deploy/systemd/*.service`, UFW 방화벽, 재부팅 자동 복구 |
| 센서 및 ESP32 구현 | 10점 | `esp32/drainage_sensor/drainage_sensor.ino` (HC-SR04P 3.3V Trig/Echo, 5샘플 중앙값 필터) |
| MQTT 통신 구현 | 10점 | `deploy/mosquitto/drainage.conf`, `server/mqtt_collector.py`, LWT(`online`/`offline`), 자동 재연결 |
| 데이터베이스 구현 | 10점 | `db/schema.sql`, `server/db.py` (3개 정규화 테이블, 중복 방지 UNIQUE 제약) |
| AI 데이터 처리 | 10점 | `server/ai_model.py`, `scripts/evaluate_ai.py` (5종 특징 + Isolation Forest vs 임계값 비교) |
| Flask 및 웹 구현 | 10점 | `server/app.py`, `server/templates/index.html`, Chart.js 실시간 그래프 & 경고 관리 |
| 시스템 통합 및 검증 | 10점 | `scripts/simulate_esp32.py`, `/api/simulate`, 지연시간 및 시퀀스 추적 |
