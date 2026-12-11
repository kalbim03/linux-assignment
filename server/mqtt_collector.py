"""
Mosquitto MQTT 구독기 (Raspberry Pi Ubuntu systemd 데몬으로 상시 실행)
ESP32에서 발행하는 수위 데이터 및 연결 상태(LWT)를 수신하여 DB 저장 및 AI 분석 수행
"""
import json
import logging
import signal
import sys
import time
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
        topic = msg.topic
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("payload must be a JSON object")

            if topic == Config.MQTT_TOPIC_CONTROL:
                enabled = bool(payload.get("enabled", False))
                set_test_mode(enabled)
                if enabled:
                    logger.info("[TESTMODE] 활성화됨 - 실제 ESP32 수신을 무시하고 모의 데이터(source=mock)만 처리합니다.")
                else:
                    logger.info("[TESTMODE] 비활성화됨 - 실제 ESP32 센서 데이터 수신을 재개합니다.")
                return

            if is_test_mode_enabled() and payload.get("source") != "mock":
                logger.info("[TESTMODE] 실제 센서 메시지 무시 [%s] (테스트 모드 ON)", topic)
                return

            if topic.endswith("/status"):
                parts = topic.split("/")
                topic_dev = parts[2] if len(parts) > 2 else "esp32-drain-01"
                device_id = sanitize_device_id(payload.get("device_id") or topic_dev)
                status = "online" if str(payload.get("status") or "").lower() == "online" else "offline"
                db.update_device_status(device_id, status)
                logger.info("[STATUS] %s -> %s (retain=%s)", device_id, status, bool(msg.retain))
                if status == "offline" and not msg.retain and not db.has_recent_alert(device_id, "MQTT_OFFLINE", 15.0):
                    db.insert_alert(
                        device_id=device_id,
                        log_id=None,
                        alert_type="MQTT_OFFLINE",
                        severity="WARNING",
                        message=f"장치({device_id}) MQTT 통신 연결 끊김 감지 (LWT)",
                        ai_score=None,
                        water_depth_cm=None,
                    )
                return

            result = processor.process_payload(payload)
            logger.info(
                "[DATA] %s #%s | 수위=%scm | AI점수=%s | 상태=%s",
                result["device_id"],
                result["seq_no"],
                result["water_depth_cm"],
                result["ai_anomaly_score"],
                result["status_label"],
            )
        except Exception:
            logger.exception("MQTT 메시지 처리 실패 [%s]: %r", topic, msg.payload[:200])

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
