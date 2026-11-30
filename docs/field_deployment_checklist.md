# Raspberry Pi 4 (Ubuntu) · ESP32 현장 적용 및 검증 체크리스트

이 문서는 소프트웨어 구현이 완료된 프로젝트를 **실물 Raspberry Pi 4(Ubuntu)와 ESP32(A02YYUW)에 바로 적용**하고, P3L 평가 루브릭 100점(A) 증빙 자료를 확보하기 위한 실행 절차서입니다.

---

## 1단계. Raspberry Pi 4 (Ubuntu Server) 원클릭 배포

1. **Ubuntu Server 22.04/24.04 LTS** 설치 시 Raspberry Pi Imager에서 SSH 활성화 및 Wi-Fi/유선 LAN 설정.
2. PC에서 SSH 접속 후 저장소 클론 및 원클릭 설치 실행:
   ```bash
   git clone https://github.com/kalbim03/samcheok-drainage-dss.git
   cd samcheok-drainage-dss
   sudo bash deploy/setup_ubuntu.sh
   ```
3. **재부팅 자동 복구 검증 (루브릭 Ubuntu 운영 15점 핵심 증빙)**:
   ```bash
   sudo reboot
   # 재부팅 완료 후 다시 SSH 접속하여 통합 검증 실행 (화면 캡처 필수!)
   cd ~/samcheok-drainage-dss
   sudo bash deploy/verify_ubuntu.sh
   ```
   - 캡처할 증빙: `ufw status`, `ls -l .env`(`-rw-------`), 5개 `systemd` 서비스 `active=active / enabled=enabled`, MariaDB 적재 건수, Flask `/api/health` 응답.

---

## 2단계. ESP32 + A02YYUW 배선 및 펌웨어 업로드

### 하드웨어 배선
| A02YYUW 초음파 센서 | ESP32 핀 | 비고 |
|---|---|---|
| Red (VCC) | `5V` 또는 `3.3V` | 3.3V~5V 지원 |
| Black (GND) | `GND` | 공통 접지 |
| Yellow (TX) | `GPIO 16` (`RX2`) | UART2 수신 |
| White (RX) | `GPIO 17` (`TX2`) | 자동 출력 모드 시 미연결 가능 |

### 펌웨어 설정 수정 후 업로드
[esp32/drainage_sensor/drainage_sensor.ino](../esp32/drainage_sensor/drainage_sensor.ino) 상단 4줄만 현장 환경에 맞게 수정:
- `WIFI_SSID` / `WIFI_PASSWORD`: Raspberry Pi와 동일한 공유기 Wi-Fi
- `MQTT_BROKER`: 1단계에서 확인한 Raspberry Pi IP 주소 (예: `192.168.0.100`)
- `SENSOR_HEIGHT_CM`: 실제 배수로 모형 바닥부터 센서면까지의 수직 거리(cm)

---

## 3단계. 실측 정상 데이터 기반 AI 재학습 (루브릭 AI 10점 핵심 증빙)

1. 배수로 모형에서 워터펌프를 가동해 **정상 배수 사이클(저수위 → 완만 유입 → 정상 배수)**을 5~10분간 수집합니다.
2. Raspberry Pi에서 실측 정상 데이터로 Isolation Forest 재학습:
   ```bash
   cd ~/samcheok-drainage-dss
   ./.venv/bin/python -m scripts.train_from_db --include-all-ok
   sudo systemctl restart drainage-collector drainage-web
   ```

---

## 4단계. 7종 실험(각 3회 반복) 정량 검증 기록표

### A. 센서 측정 정확도 검증 (눈금자 실측 vs A02YYUW)
| 측정 구간 | 실제 수위(눈금자) | 1회차 측정 | 2회차 측정 | 3회차 측정 | 평균 오차(cm) |
|---|---:|---:|---:|---:|---:|
| 저수위 (예: 3.0cm) | | | | | |
| 중수위 (예: 10.0cm) | | | | | |
| 고수위 (예: 18.0cm) | | | | | |

### B. 7대 시스템·AI·장애 복구 검증표 (3회 반복)
| 번호 | 실험 항목 | 재현 방법 | 1회차 | 2회차 | 3회차 | 증빙 자료 |
|---:|---|---|---:|---:|---:|---|
| 1 | 정상 배수 | 정상 유입·배출 | | | | 대시보드 캡처 |
| 2 | 급격한 수위 상승 | 펌프 유입량 급증 | | | | `RAPID_RISE` 경고 캡처 |
| 3 | 배수 지연 | 배출 밸브 제한 후 유입 중단 | | | | `DRAINAGE_DELAY` 경고 캡처 |
| 4 | 불규칙한 수위 변화 | 유입·배출 불규칙 조절 | | | | `IRREGULAR_PATTERN` 경고 캡처 |
| 5 | 센서 오류 | A02YYUW TX선 일시 분리 | | | | `SENSOR_ERROR` 경고 캡처 |
| 6 | MQTT 장애 및 복구 | ESP32 전원/Wi-Fi 차단 후 재연결 | | | | `MQTT_OFFLINE` LWT → `online` 복구 |
| 7 | 서버 재시작 | `sudo reboot` 실행 | | | | `verify_ubuntu.sh` 출력 캡처 |

### C. 통신 정량 지표 자동 산출 명령
```bash
cd ~/samcheok-drainage-dss
./.venv/bin/python -m scripts.verify_mqtt_stats
```
