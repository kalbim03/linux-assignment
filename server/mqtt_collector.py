"""
Mosquitto MQTT 구독기 (Raspberry Pi Ubuntu systemd 데몬으로 상시 실행)
ESP32에서 발행하는 수위 데이터 및 연결 상태(LWT)를 수신하여 DB 저장 및 AI 분석 수행
"""
import json
import logging
import signal
import sys
import time
from typing import Any, Optional
import paho.mqtt.client as mqtt

from server.ai_model import DrainageAnomalyDetector
from server.config import Config, is_test_mode_enabled, set_test_mode
from server.db import Database
from server.processor import DrainageProcessor, sanitize_device_id

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("mqtt_collector")

ALLOWED_MQTT_STATUS = {"online", "offline"}


def handle_mqtt_message(
    topic: str,
    raw_payload: bytes,
    db: Database,
    processor: DrainageProcessor,
    retain: bool = False,
) -> Optional[dict]:
    """
    단일 MQTT 메시지 안전 처리 (예외가 발생해도 콜백 밖으로 전파하지 않음).
    테스트 및 운영 수집기 공용.
    """
    try:
        payload: Any = json.loads(raw_payload.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"JSON 객체(dict)가 아닌 payload 수신: {type(payload).__name__}")

        if topic == Config.MQTT_TOPIC_CONTROL:
            enabled = bool(payload.get("enabled", False))
            state = set_test_mode(enabled, updated_at=payload.get("updated_at"))
            if state["enabled"]:
                logger.info("[TESTMODE] 활성화됨 - 실제 ESP32 수신을 무시하고 모의 데이터(source=mock)만 처리합니다.")
            elif enabled and not state["enabled"]:
                logger.info("[TESTMODE] 만료된 retained 제어 메시지 무시 - 실제 ESP32 센서 수신 유지.")
            else:
                logger.info("[TESTMODE] 비활성화됨 - 실제 ESP32 센서 데이터 수신을 재개합니다.")
            return None

        if is_test_mode_enabled() and payload.get("source") != "mock":
            logger.info("[TESTMODE] 실제 센서 메시지 무시 [%s] (테스트 모드 ON)", topic)
            return None

        if topic.endswith("/vision"):
            parts = topic.split("/")
            topic_dev = parts[2] if len(parts) >= 3 else None
            device_id = sanitize_device_id(payload.get("device_id") or topic_dev)
            label = str(payload.get("label") or "").strip()
            if label:
                db.insert_vision_event(
                    device_id=device_id,
                    label=label,
                    category=str(payload.get("category") or "OBJECT").upper(),
                    confidence=float(payload.get("confidence", payload.get("score", 0.0))),
                    object_count=int(payload.get("object_count", 1)),
                    bbox_json=json.dumps(payload.get("bbox")) if payload.get("bbox") is not None else None,
                    inference_ms=payload.get("inference_ms"),
                    data_source=str(payload.get("data_source") or "coral_tpu"),
                )
                logger.info(
                    "[VISION] %s | %s (%s) %.0f%%",
                    device_id,
                    label,
                    payload.get("category", "OBJECT"),
                    float(payload.get("confidence", payload.get("score", 0.0))) * 100,
                )
            return None

        if topic.endswith("/status"):
            parts = topic.split("/")
            topic_dev = parts[2] if len(parts) >= 3 else None
            device_id = sanitize_device_id(payload.get("device_id") or topic_dev)
            raw_status = str(payload.get("status") or "offline").strip().lower()
            status = raw_status if raw_status in ALLOWED_MQTT_STATUS else "offline"

            prev_device = db.get_device(device_id)
            prev_status = prev_device.get("mqtt_status") if prev_device else None
            db.update_device_status(device_id, status)
            logger.info("[STATUS] %s -> %s (retain=%s)", device_id, status, retain)

            # 수집기 재시작 시 retained offline 재수신 또는 이미 offline 상태인 경우 경고 중복 방지
            if status == "offline" and not retain and prev_status != "offline":
                db.insert_alert(
                    device_id=device_id,
                    log_id=None,
                    alert_type="MQTT_OFFLINE",
                    severity="WARNING",
                    message=f"장치({device_id}) MQTT 통신 연결 끊김 감지 (LWT)",
                    ai_score=None,
                    water_depth_cm=None,
                )
            return None

        result = processor.process_payload(payload)
        logger.info(
            "[DATA] %s #%s | 수위=%scm | AI점수=%s | 상태=%s",
            result["device_id"],
            result["seq_no"],
            result["water_depth_cm"],
            result["ai_anomaly_score"],
            result["status_label"],
        )
        return result
    except Exception:
        preview = raw_payload[:200] if isinstance(raw_payload, (bytes, bytearray)) else str(raw_payload)[:200]
        logger.exception("MQTT 메시지 처리 실패 [%s]: %r", topic, preview)
        return None


def main() -> None:
    db = Database()
    detector = DrainageAnomalyDetector()
    processor = DrainageProcessor(db, detector)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="samcheok-dss-collector")
    if Config.MQTT_USERNAME:
        client.username_pw_set(Config.MQTT_USERNAME, Config.MQTT_PASSWORD)

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code == 0:
            logger.info("MQTT 브로커 연결 성공 (%s:%s)", Config.MQTT_HOST, Config.MQTT_PORT)
            c.subscribe(
                [
                    (Config.MQTT_TOPIC_DATA, 1),
                    (Config.MQTT_TOPIC_STATUS, 1),
                    (Config.MQTT_TOPIC_VISION, 1),
                    (Config.MQTT_TOPIC_CONTROL, 1),
                ]
            )
            logger.info(
                "토픽 구독 완료: %s, %s, %s (현재 테스트모드=%s)",
                Config.MQTT_TOPIC_DATA,
                Config.MQTT_TOPIC_STATUS,
                Config.MQTT_TOPIC_CONTROL,
                "ON" if is_test_mode_enabled() else "OFF",
            )
        else:
            logger.error("MQTT 연결 실패: reason_code=%s", reason_code)

    def on_disconnect(c, userdata, disconnect_flags, reason_code, properties):
        logger.warning("MQTT 연결 끊김 (reason_code=%s). 자동 재연결 대기...", reason_code)

    def on_message(c, userdata, msg):
        handle_mqtt_message(
            topic=msg.topic,
            raw_payload=msg.payload,
            db=db,
            processor=processor,
            retain=bool(getattr(msg, "retain", False)),
        )

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def handle_exit(signum, frame):
        logger.info("종료 시그널(%s) 수신. MQTT 수집기를 종료합니다.", signum)
        client.disconnect()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_exit)
    signal.signal(signal.SIGTERM, handle_exit)

    while True:
        try:
            client.connect(Config.MQTT_HOST, Config.MQTT_PORT, keepalive=60)
            client.loop_forever()
        except Exception as exc:
            logger.error("MQTT 브로커 접속 실패 (%s). 5초 후 재시도...", exc)
            time.sleep(5)


if __name__ == "__main__":
    main()
