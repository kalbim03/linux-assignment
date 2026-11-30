"""
MQTT 전송 성공률·누락률·중복 여부·지연 시간 정량 검증 스크립트
기획안 8절 정량 평가 항목을 DB(MariaDB/SQLite) 로그로부터 자동 산출합니다.

사용 예:
  python -m scripts.verify_mqtt_stats --device-id esp32-drain-01 --limit 200
"""
import argparse
from server.config import Config
from server.db import Database


def main() -> None:
    parser = argparse.ArgumentParser(description="MQTT 통신 및 시스템 정량 지표 산출")
    parser.add_argument("--device-id", default=Config.DEFAULT_DEVICE_ID)
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()

    db = Database()
    logs = db.get_recent_logs(args.device_id, limit=args.limit)

    if not logs:
        print(f"[WARN] 장치({args.device_id})에 저장된 로그가 없습니다.")
        return

    seq_list = [int(r["seq_no"]) for r in logs if r.get("seq_no") is not None]
    unique_seqs = sorted(set(seq_list))
    duplicate_count = len(seq_list) - len(unique_seqs)

    # 연속 증가 세션 기준 누락 추정 (ESP32 재부팅으로 seq_no가 1로 리셋되는 경우 구간 분리)
    expected_total = 0
    missing_total = 0
    prev = None
    for s in seq_list:
        if prev is None or s <= prev:
            expected_total += 1
        else:
            gap = s - prev
            expected_total += gap
            if gap > 1:
                missing_total += gap - 1
        prev = s

    delivery_rate = (len(seq_list) / max(expected_total, 1)) * 100.0
    latencies = [int(r["latency_ms"]) for r in logs if r.get("latency_ms") is not None]
    avg_lat = sum(latencies) / max(len(latencies), 1)
    max_lat = max(latencies) if latencies else 0

    sensor_err = sum(1 for r in logs if r.get("sensor_status") != "ok")
    ai_anom = sum(1 for r in logs if r.get("ai_is_anomaly") == 1)
    th_anom = sum(1 for r in logs if r.get("threshold_is_anomaly") == 1)

    print("=== 시스템 통신 및 처리 정량 검증 결과 ===")
    print(f"DB 백엔드            : {db.backend}")
    print(f"대상 장치            : {args.device_id}")
    print(f"분석 구간            : {logs[0]['measured_at']} ~ {logs[-1]['measured_at']}")
    print(f"총 수신 건수         : {len(logs)}건 (예상 {expected_total}건)")
    print(f"MQTT 전송 성공률     : {delivery_rate:.2f}%")
    print(f"패킷 누락 / 중복     : 누락 {missing_total}건 / 중복 {duplicate_count}건")
    print(f"평균 / 최대 지연시간 : {avg_lat:.1f} ms / {max_lat} ms")
    print(f"센서 오류 감지       : {sensor_err}건")
    print(f"이상 탐지 비교       : AI {ai_anom}건 vs 단순 임계값 {th_anom}건")


if __name__ == "__main__":
    main()
