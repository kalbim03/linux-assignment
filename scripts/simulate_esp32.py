"""
가상 ESP32 수위 센서 시뮬레이터
- --mode direct : MQTT 브로커 없이 로컬 DB/AI 파이프라인에 직접 데이터 주입 (PC 테스트용)
- --mode mqtt   : 실제 Mosquitto 브로커로 JSON 메시지 발행 (라즈베리파이/브로커 연동 테스트용)

사용 예:
  python -m scripts.simulate_esp32 --mode direct --interval 1
  python -m scripts.simulate_esp32 --mode mqtt --interval 5
"""
import argparse
from datetime import datetime
import json
import random
import time

from server.ai_model import DrainageAnomalyDetector
from server.config import Config
from server.db import Database
from server.processor import DrainageProcessor


def generate_demo_sequence():
    """정상 배수 -> 급상승 -> 배수 지연 -> 불규칙 변동 -> 센서 오류 시나리오 시퀀스"""
    seq = []
    # 정상 저수위 및 완만 상승/하강
    for d in [2.3, 2.5, 2.8, 3.4, 4.0, 4.6, 5.1, 4.7, 4.2, 3.6, 3.0]:
        seq.append(("normal", d))
    # 급격한 수위 상승
    for d in [7.2, 11.8, 16.5, 20.1]:
        seq.append(("rapid_rise", d))
    # 배수 지연 (높은 수위 유지)
    for d in [13.5, 13.4, 13.6, 13.5]:
        seq.append(("drainage_delay", d))
    # 불규칙 변동
    for d in [6.0, 12.9, 5.2, 13.8]:
        seq.append(("irregular", d))
    # 센서 오류 1건
    seq.append(("sensor_error", None))
    # 정상 복구
    for d in [4.5, 3.8, 3.1, 2.6]:
        seq.append(("normal", d))
    return seq


def main():
    parser = argparse.ArgumentParser(description="가상 ESP32 센서 시뮬레이터")
    parser.add_argument("--mode", choices=["direct", "mqtt"], default="direct")
    parser.add_argument("--device-id", default=Config.DEFAULT_DEVICE_ID)
    parser.add_argument("--interval", type=float, default=1.0, help="송신 주기(초)")
    args = parser.parse_args()

    sequence = generate_demo_sequence()

    if args.mode == "direct":
        db = Database()
        detector = DrainageAnomalyDetector()
        processor = DrainageProcessor(db, detector)

        base_seq = int(time.time())
        for idx, (scenario, depth) in enumerate(sequence, start=1):
            payload = {
                "device_id": args.device_id,
                "seq_no": base_seq + idx,
                "measured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "sensor_status": "checksum_error" if scenario == "sensor_error" else "ok",
                "water_depth_cm": depth,
                "rssi": random.randint(-62, -50),
            }
            res = processor.process_payload(payload)
            print(
                f"[{idx:02d}/{len(sequence)}] ({scenario:<14}) "
                f"수위={str(res['water_depth_cm']):<5}cm | AI={res['ai_anomaly_score']:<5} | 상태={res['status_label']}"
            )
            time.sleep(args.interval)
    else:
        import paho.mqtt.client as mqtt

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sim-{args.device_id}")
        if Config.MQTT_USERNAME:
            client.username_pw_set(Config.MQTT_USERNAME, Config.MQTT_PASSWORD)
        client.connect(Config.MQTT_HOST, Config.MQTT_PORT, keepalive=60)
        client.loop_start()

        topic_data = f"samcheok/drainage/{args.device_id}/data"
        topic_status = f"samcheok/drainage/{args.device_id}/status"
        client.publish(topic_status, json.dumps({"device_id": args.device_id, "status": "online"}), retain=True)

        base_seq = int(time.time())
        for idx, (scenario, depth) in enumerate(sequence, start=1):
            payload = {
                "device_id": args.device_id,
                "seq_no": base_seq + idx,
                "measured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "sensor_status": "checksum_error" if scenario == "sensor_error" else "ok",
                "water_depth_cm": depth,
                "rssi": random.randint(-62, -50),
            }
            client.publish(topic_data, json.dumps(payload), qos=1)
            print(f"[MQTT PUB {idx:02d}/{len(sequence)}] ({scenario}) {payload}")
            time.sleep(args.interval)

        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
