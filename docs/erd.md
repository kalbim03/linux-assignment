# 데이터베이스 ERD 및 스키마 명세서

- **대상 시스템**: 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS (`samcheok_dss`)
- **DBMS**: MariaDB 11.8 (Raspberry Pi 4 Ubuntu 운영, 포트 `3307`) / SQLite 3 (PC 로컬 검증)
- **스키마 원본**: [db/schema.sql](../db/schema.sql)

---

## 1. Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    DEVICES ||--o{ WATER_LEVEL_LOGS : "collects"
    DEVICES ||--o{ ALERT_HISTORY : "triggers"
    WATER_LEVEL_LOGS ||--o{ ALERT_HISTORY : "causes"

    DEVICES {
        VARCHAR(64) device_id PK "센서 노드 고유 ID (예: esp32-drain-01)"
        VARCHAR(128) location_name "설치 위치명"
        FLOAT sensor_height_cm "바닥~초음파 센서 설치 높이(cm, 기본 30.0 · 영점 조절 가능)"
        FLOAT warning_depth_cm "단순 임계값 주의 수위(cm, 기본 10.0)"
        FLOAT critical_depth_cm "단순 임계값 위험 수위(cm, 기본 15.0)"
        VARCHAR(16) mqtt_status "통신 상태 (online / offline)"
        DATETIME last_seen_at "최종 수신 시각"
        DATETIME created_at "장치 등록 시각"
    }

    WATER_LEVEL_LOGS {
        BIGINT id PK "로그 고유 번호 (AUTO_INCREMENT)"
        VARCHAR(64) device_id FK "장치 ID"
        BIGINT seq_no "ESP32 송신 시퀀스 번호"
        DATETIME measured_at "센서 측정 시각"
        DATETIME received_at "서버 수신 시각"
        INT latency_ms "측정~저장 지연 시간(ms)"
        FLOAT distance_cm "초음파 측정 거리(cm)"
        FLOAT water_depth_cm "변환된 실제 수심(cm)"
        FLOAT delta_depth_cm "직전 대비 수위 변화량(cm)"
        FLOAT rate_cm_per_min "수위 상승/하강 속도(cm/min)"
        FLOAT rolling_mean_cm "최근 평균 수위(cm)"
        FLOAT rolling_std_cm "수위 변동성(표준편차)"
        FLOAT drainage_deviation "정상 배수 패턴 대비 편차"
        VARCHAR(32) sensor_status "센서 상태 (ok / timeout / checksum_error / out_of_range)"
        INT rssi "Wi-Fi 신호 세기(dBm)"
        FLOAT ai_anomaly_score "Isolation Forest 이상 점수(0~100)"
        TINYINT(1) ai_is_anomaly "AI 이상 판정(0/1)"
        TINYINT(1) threshold_is_anomaly "단순 임계값 이상 판정(0/1)"
        TINYINT(1) inspection_needed "배수로 점검 필요 여부(0/1)"
        VARCHAR(32) status_label "NORMAL / WARNING / ANOMALY / SENSOR_ERROR"
        VARCHAR(16) data_source "데이터 출처 (live: 실측 / mock: 모의 테스트)"
    }

    ALERT_HISTORY {
        BIGINT id PK "경고 고유 번호 (AUTO_INCREMENT)"
        VARCHAR(64) device_id FK "장치 ID"
        BIGINT log_id FK "원인 측정 로그 ID (LWT 오프라인 시 NULL)"
        VARCHAR(32) alert_type "AI_ANOMALY / RAPID_RISE / DRAINAGE_DELAY / IRREGULAR_PATTERN / THRESHOLD / SENSOR_ERROR / MQTT_OFFLINE"
        VARCHAR(16) severity "INFO / WARNING / CRITICAL"
        VARCHAR(255) message "관리자 점검 권고 메시지"
        FLOAT ai_score "발생 시점 AI 이상 점수"
        FLOAT water_depth_cm "발생 시점 수심(cm)"
        VARCHAR(16) data_source "데이터 출처 (live: 실측 / mock: 모의 테스트)"
        TINYINT(1) acknowledged "관리자 확인 여부(0/1)"
        DATETIME created_at "경고 생성 시각"
    }
```

---

## 2. 데이터 무결성 및 성능 설계 근거

1. **참조 무결성 (Foreign Key)**
   - `water_level_logs.device_id` → `devices.device_id` (`ON DELETE CASCADE`)
   - `alert_history.device_id` → `devices.device_id` (`ON DELETE CASCADE`)
   - `alert_history.log_id` → `water_level_logs.id` (`ON DELETE SET NULL`: 통신 단절 LWT 경고처럼 측정 로그가 없는 이벤트도 저장 가능)
2. **중복 적재 방지 (Idempotency)**
   - `UNIQUE KEY uq_device_seq_time (device_id, seq_no, measured_at)`: MQTT QoS 1 재전송으로 동일 패킷이 중복 도달해도 DB 수준에서 중복 적재를 차단.
3. **시계열 조회 최적화 (Index)**
   - `idx_logs_device_time (device_id, measured_at DESC)`: Flask 대시보드 실시간 차트 조회(`LIMIT 40`) 및 AI 슬라이딩 윈도우 조회 성능 확보.
   - `idx_alerts_created (created_at DESC)`: 관리자 경고 이력 최신순 정렬 최적화.
