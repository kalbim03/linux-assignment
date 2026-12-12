# =========================================================
# 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
# MariaDB / MySQL 데이터베이스 스키마
# =========================================================

CREATE DATABASE IF NOT EXISTS samcheok_dss
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE samcheok_dss;

-- 1. 측정 장치(센서 노드) 정보 테이블
CREATE TABLE IF NOT EXISTS devices (
    device_id          VARCHAR(64) PRIMARY KEY,
    location_name      VARCHAR(128) NOT NULL COMMENT '설치 위치 (예: 실험용 개방형 배수로 모형 #1)',
    sensor_height_cm   FLOAT NOT NULL DEFAULT 30.0 COMMENT '배수로 바닥부터 초음파 센서까지 높이(cm)',
    warning_depth_cm   FLOAT NOT NULL DEFAULT 10.0 COMMENT '단순 임계값 주의 수위(cm)',
    critical_depth_cm  FLOAT NOT NULL DEFAULT 15.0 COMMENT '단순 임계값 위험 수위(cm)',
    mqtt_status        VARCHAR(16) NOT NULL DEFAULT 'offline' COMMENT 'online / offline',
    last_seen_at       DATETIME NULL,
    created_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 2. 실시간 수위 측정 및 AI 분석 결과 테이블
CREATE TABLE IF NOT EXISTS water_level_logs (
    id                    BIGINT AUTO_INCREMENT PRIMARY KEY,
    device_id             VARCHAR(64) NOT NULL,
    seq_no                BIGINT NOT NULL COMMENT 'ESP32 송신 시퀀스 번호 (누락/중복 검증용)',
    measured_at           DATETIME NOT NULL COMMENT '센서 측정 시각',
    received_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '서버 수신 시각',
    latency_ms            INT NULL COMMENT '측정~저장 지연 시간(ms)',
    distance_cm           FLOAT NULL COMMENT '초음파 센서 측정 거리(cm)',
    water_depth_cm        FLOAT NULL COMMENT '변환된 실제 수심(cm)',
    delta_depth_cm        FLOAT NULL COMMENT '직전 대비 수위 변화량(cm)',
    rate_cm_per_min       FLOAT NULL COMMENT '수위 상승/하강 속도(cm/min)',
    rolling_mean_cm       FLOAT NULL COMMENT '최근 N개 평균 수위(cm)',
    rolling_std_cm        FLOAT NULL COMMENT '최근 N개 수위 변동성(표준편차)',
    drainage_deviation    FLOAT NULL COMMENT '정상 배수 패턴 대비 편차',
    sensor_status         VARCHAR(32) NOT NULL DEFAULT 'ok' COMMENT 'ok / out_of_range / checksum_error / timeout',
    rssi                  INT NULL COMMENT 'Wi-Fi 신호 세기(dBm)',
    ai_anomaly_score      FLOAT NULL COMMENT 'Isolation Forest 이상 점수 (높을수록 이상)',
    ai_is_anomaly         TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'AI 이상 판정 (0:정상, 1:이상)',
    threshold_is_anomaly  TINYINT(1) NOT NULL DEFAULT 0 COMMENT '단순 임계값 이상 판정 (비교 검증용)',
    inspection_needed     TINYINT(1) NOT NULL DEFAULT 0 COMMENT '배수로 점검 필요 여부',
    status_label          VARCHAR(32) NOT NULL DEFAULT 'NORMAL' COMMENT 'NORMAL / WARNING / ANOMALY / SENSOR_ERROR',
    data_source           VARCHAR(16) NOT NULL DEFAULT 'live' COMMENT 'live(실측) / mock(모의 테스트)',
    CONSTRAINT fk_logs_device FOREIGN KEY (device_id) REFERENCES devices(device_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_logs_device_time (device_id, measured_at DESC),
    INDEX idx_logs_status (status_label, measured_at DESC),
    UNIQUE KEY uq_device_seq_time (device_id, seq_no, measured_at)
) ENGINE=InnoDB;

-- 3. 경고 및 점검 권고 발생 이력 테이블
CREATE TABLE IF NOT EXISTS alert_history (
    id              BIGINT AUTO_INCREMENT PRIMARY KEY,
    device_id       VARCHAR(64) NOT NULL,
    log_id          BIGINT NULL,
    alert_type      VARCHAR(32) NOT NULL COMMENT 'AI_ANOMALY / RAPID_RISE / DRAINAGE_DELAY / THRESHOLD / SENSOR_ERROR / MQTT_OFFLINE',
    severity        VARCHAR(16) NOT NULL COMMENT 'INFO / WARNING / CRITICAL',
    message         VARCHAR(255) NOT NULL,
    ai_score        FLOAT NULL,
    water_depth_cm  FLOAT NULL,
    data_source     VARCHAR(16) NOT NULL DEFAULT 'live' COMMENT 'live(실측) / mock(모의 테스트)',
    acknowledged    TINYINT(1) NOT NULL DEFAULT 0,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_alerts_device FOREIGN KEY (device_id) REFERENCES devices(device_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_alerts_log FOREIGN KEY (log_id) REFERENCES water_level_logs(id)
        ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_alerts_created (created_at DESC)
) ENGINE=InnoDB;

-- 4. Coral Edge TPU 카메라 객체 인식 이력 테이블
CREATE TABLE IF NOT EXISTS vision_events (
    id              BIGINT AUTO_INCREMENT PRIMARY KEY,
    device_id       VARCHAR(64) NOT NULL DEFAULT 'esp32-drain-01',
    detected_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    label           VARCHAR(64) NOT NULL COMMENT '인식된 물체 라벨 (예: bottle, cup, person)',
    category        VARCHAR(32) NOT NULL DEFAULT 'OBJECT' COMMENT 'DEBRIS(이물질) / PERSON(접근자) / OBJECT(일반)',
    confidence      FLOAT NOT NULL COMMENT '신뢰도 (0.0 ~ 1.0)',
    object_count    INT NOT NULL DEFAULT 1 COMMENT '동일 프레임 내 탐지 객체 수',
    bbox_json       TEXT NULL COMMENT '바운딩 박스 좌표 [xmin, ymin, xmax, ymax]',
    inference_ms    FLOAT NULL COMMENT 'Edge TPU 추론 소요 시간(ms)',
    data_source     VARCHAR(16) NOT NULL DEFAULT 'coral_tpu' COMMENT 'coral_tpu / mock',
    INDEX idx_vision_device_time (device_id, detected_at DESC),
    INDEX idx_vision_category (category, detected_at DESC)
) ENGINE=InnoDB;

-- 초기 기본 장치 등록 (#1, #2)
INSERT INTO devices (device_id, location_name, sensor_height_cm, warning_depth_cm, critical_depth_cm, mqtt_status)
VALUES
    ('esp32-drain-01', '삼척시 도로변 개방형 배수로 실험 모형 #1', 30.0, 10.0, 15.0, 'offline'),
    ('esp32-drain-02', '삼척시 도로변 개방형 배수로 실험 모형 #2', 30.0, 10.0, 15.0, 'offline')
ON DUPLICATE KEY UPDATE location_name = VALUES(location_name);
