"""
삼척시 배수로 수위·배수 이상 감지 DSS - 리눅스 CLI 모의 테스트 도구 (dss-sim)

실제 배수로 모형에 물을 넣었다 뺐다 하지 않고, 리눅스 터미널에서 단발성 명령어로
원하는 수위·이상·장애 상황을 즉시 주입하고 시스템(MQTT -> 수집기 -> AI -> DB -> 대시보드)
동작 결과를 검증하기 위한 테스트 유틸리티입니다.

사용 예:
  dss-sim normal                  # 정상 배수/저수위 데이터 주입 (기본: MQTT 발행)
  dss-sim rapid                   # 수위 급상승 (RAPID_RISE) 유발
  dss-sim delay                   # 배수 지연/막힘 (DRAINAGE_DELAY, AI 단독 탐지) 유발
  dss-sim irregular               # 불규칙 수위 변동 (IRREGULAR_PATTERN) 유발
  dss-sim warning                 # 주의 수위 (15cm 이상) 도달
  dss-sim critical                # 위험 수위 (22cm 이상) 초과
  dss-sim error                   # 초음파 센서 오류 (SENSOR_ERROR) 유발
  dss-sim offline                 # ESP32 통신 끊김 (LWT / MQTT_OFFLINE) 유발
  dss-sim online                  # ESP32 통신 복구
  dss-sim depth 18.5              # 원하는 수위(cm) 1건 직접 주입
  dss-sim depth 3 8 14 23         # 원하는 수위 시퀀스 순서대로 주입
  dss-sim ramp 2 22 --steps 6     # 2cm -> 22cm 선형 상승 (물 채우기 모의)
  dss-sim ramp 22 2 --steps 6     # 22cm -> 2cm 선형 하강 (배수 모의)
  dss-sim demo                    # 전체 시나리오 순차 자동 실행
  dss-sim status                  # 현재 장치 상태·최신 수위·최근 경고 조회
  dss-sim reset --yes             # 테스트 로그/경고 데이터 초기화

브로커가 없는 로컬 PC 테스트 시 `--mode direct` 옵션을 사용하세요:
  python -m scripts.mock_test rapid --mode direct
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import random
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from server.config import Config, is_test_mode_enabled, set_test_mode
from server.db import Database

DEFAULT_SENSOR_HEIGHT_CM = 30.0


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_base_seq(device_id: str) -> int:
    """중복 UNIQUE(device_id, seq_no, measured_at) 충돌을 피하는 시작 seq_no 계산"""
    base = int(time.time())
    try:
        db = Database()
        recent = db.get_recent_logs(device_id, limit=1)
        if recent and recent[-1].get("seq_no") is not None:
            return max(base, int(recent[-1]["seq_no"]) + 1)
    except Exception:
        pass
    return base


def _build_data_payload(
    device_id: str,
    seq_no: int,
    water_depth_cm: Optional[float],
    sensor_status: str = "ok",
    sensor_height_cm: float = DEFAULT_SENSOR_HEIGHT_CM,
) -> Dict[str, Any]:
    distance_cm: Optional[float] = None
    depth_val: Optional[float] = None
    if sensor_status == "ok" and water_depth_cm is not None:
        depth_val = round(max(0.0, float(water_depth_cm)), 2)
        distance_cm = round(max(0.0, sensor_height_cm - depth_val), 2)

    return {
        "device_id": device_id,
        "seq_no": seq_no,
        "measured_at": _now_str(),
        "distance_cm": distance_cm,
        "water_depth_cm": depth_val,
        "sensor_status": sensor_status,
        "rssi": random.randint(-64, -50),
        "source": "mock",
    }


def _get_device_thresholds(device_id: str) -> Tuple[float, float]:
    """대상 장치의 DB 설정 임계값(warning, critical) 조회 (실패 시 기본 10.0 / 15.0)"""
    try:
        db = Database()
        dev = db.get_device(device_id)
        if dev:
            return float(dev.get("warning_depth_cm") or 10.0), float(dev.get("critical_depth_cm") or 15.0)
    except Exception:
        pass
    return 10.0, 15.0


def _generate_scenario_steps(
    args: argparse.Namespace,
    warning_cm: float = 10.0,
    critical_cm: float = 15.0,
) -> List[Tuple[str, Optional[float], str]]:
    """
    명령어와 대상 장치의 주의/위험 임계값에 따른 (label, water_depth_cm, sensor_status) 리스트 생성
    """
    cmd = args.command
    if cmd == "normal":
        count = max(1, args.count)
        cur = 2.0
        out: List[Tuple[str, Optional[float], str]] = []
        for _ in range(count):
            cur = max(1.5, min(2.8, cur + random.uniform(-0.12, 0.12)))
            out.append(("normal", round(cur, 2), "ok"))
        return out

    if cmd == "warning":
        count = max(2, args.count)
        hi = min(critical_cm - 0.5, warning_cm + 2.0)
        lo = min(hi, warning_cm + 0.5)
        return [("warning", round(random.uniform(lo, hi), 2), "ok") for _ in range(count)]

    if cmd == "rapid":
        count = max(1, args.count)
        depths = [2.0]
        cur = 2.0
        step = max(2.8, (critical_cm - 2.0) / max(1, count - 1))
        for _ in range(count - 1):
            cur = min(critical_cm + 1.5, cur + random.uniform(step * 0.85, step * 1.15))
            depths.append(round(cur, 2))
        if count == 1:
            depths = [round(warning_cm + 1.5, 2)]
        return [("rapid_rise", d, "ok") for d in depths]

    if cmd == "delay":
        count = max(1, args.count)
        # 주의 임계값 바로 아래에서 배수되지 않고 정체
        base = max(6.5, warning_cm - 0.9)
        return [
            ("drainage_delay", round(base + random.uniform(-0.08, 0.08), 2), "ok")
            for _ in range(count)
        ]

    if cmd == "irregular":
        count = max(1, args.count)
        hi = max(8.0, warning_cm - 0.4)
        pattern = [3.5, round(hi, 1), 3.0, round(hi + 0.4, 1), 3.6, round(hi - 0.2, 1), 3.2, round(hi + 0.6, 1)]
        return [("irregular", pattern[i % len(pattern)], "ok") for i in range(count)]

    if cmd == "critical":
        count = max(2, args.count)
        return [("critical", round(random.uniform(critical_cm + 0.5, critical_cm + 2.0), 2), "ok") for _ in range(count)]

    if cmd == "error":
        count = max(1, args.count)
        return [(f"error:{args.type}", None, args.type) for _ in range(count)]

    if cmd == "depth":
        return [("custom_depth", round(float(v), 2), "ok") for v in args.values]

    if cmd == "ramp":
        steps = max(2, args.steps)
        start = float(args.start)
        end = float(args.end)
        step_size = (end - start) / (steps - 1)
        return [("ramp", round(start + step_size * i, 2), "ok") for i in range(steps)]

    if cmd == "demo":
        seq: List[Tuple[str, Optional[float], str]] = []
        for d in [1.8, 2.0, 2.2, 2.1]:
            seq.append(("normal", d, "ok"))
        for d in [5.4, 9.0, 12.6]:
            seq.append(("rapid_rise", d, "ok"))
        for d in [9.1, 9.08, 9.13, 9.09, 9.11, 9.10]:
            seq.append(("drainage_delay", d, "ok"))
        for d in [3.5, 9.4, 3.1, 9.7, 3.3]:
            seq.append(("irregular", d, "ok"))
        for d in [15.3, 15.8]:
            seq.append(("critical", d, "ok"))
        seq.append(("error:checksum_error", None, "checksum_error"))
        for d in [3.2, 2.6, 2.1, 1.8]:
            seq.append(("normal", d, "ok"))
        return seq

    raise ValueError(f"알 수 없는 시나리오 명령어: {cmd}")


def _format_result_line(idx: int, total: int, label: str, res: Dict[str, Any]) -> str:
    depth_str = "-" if res.get("water_depth_cm") is None else f"{res['water_depth_cm']:.2f}cm"
    score_str = "-" if res.get("ai_anomaly_score") is None else f"{res['ai_anomaly_score']:.2f}"
    status = res.get("status_label", "?")
    reason = res.get("alert_reason") or ""
    suffix = f" | {reason}" if reason else ""
    return (
        f"[{idx:02d}/{total:02d}] ({label:<16}) "
        f"seq={res.get('seq_no')} | 수위={depth_str:<8} | AI={score_str:<6} | 상태={status}{suffix}"
    )


def _run_direct_data(
    device_id: str,
    steps: List[Tuple[str, Optional[float], str]],
    interval: float,
) -> int:
    from server.ai_model import DrainageAnomalyDetector
    from server.processor import DrainageProcessor

    db = Database()
    device = db.ensure_device(device_id)
    sensor_height = float(device.get("sensor_height_cm") or DEFAULT_SENSOR_HEIGHT_CM)
    detector = DrainageAnomalyDetector()
    processor = DrainageProcessor(db, detector)

    base_seq = _next_base_seq(device_id)
    total = len(steps)
    print(f"[DIRECT] device={device_id} | {total}건 주입 시작 (backend={db.backend})")

    for idx, (label, depth, sensor_status) in enumerate(steps, start=1):
        payload = _build_data_payload(
            device_id=device_id,
            seq_no=base_seq + idx - 1,
            water_depth_cm=depth,
            sensor_status=sensor_status,
            sensor_height_cm=sensor_height,
        )
        res = processor.process_payload(payload)
        print(_format_result_line(idx, total, label, res))
        if idx < total and interval > 0:
            time.sleep(interval)

    return 0


def _connect_mqtt(client_id: str):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    if Config.MQTT_USERNAME:
        client.username_pw_set(Config.MQTT_USERNAME, Config.MQTT_PASSWORD)
    try:
        client.connect(Config.MQTT_HOST, Config.MQTT_PORT, keepalive=30)
    except Exception as exc:
        print(
            f"[오류] MQTT 브로커({Config.MQTT_HOST}:{Config.MQTT_PORT}) 연결 실패: {exc}\n"
            f"  -> 리눅스(Ubuntu)라면 `sudo systemctl status mosquitto`를 확인하세요.\n"
            f"  -> 브로커 없이 로컬 DB로 바로 테스트하려면 `--mode direct` 옵션을 붙이세요.",
            file=sys.stderr,
        )
        return None
    client.loop_start()
    return client


def _fetch_latest_log_by_seq(device_id: str, seq_no: int, wait_sec: float = 0.6) -> Optional[Dict[str, Any]]:
    """MQTT 발행 후 mqtt_collector가 DB에 반영한 결과를 잠시 대기 후 조회"""
    deadline = time.time() + wait_sec
    try:
        db = Database()
    except Exception:
        return None

    while time.time() <= deadline:
        try:
            recent = db.get_recent_logs(device_id, limit=5)
            for row in reversed(recent):
                if int(row.get("seq_no") or -1) == seq_no:
                    return row
        except Exception:
            return None
        time.sleep(0.1)
    return None


def _run_mqtt_data(
    device_id: str,
    steps: List[Tuple[str, Optional[float], str]],
    interval: float,
    verify: bool,
) -> int:
    client = _connect_mqtt(f"dss-sim-{device_id}-{int(time.time()) % 10000}")
    if client is None:
        return 1

    topic_data = f"samcheok/drainage/{device_id}/data"
    topic_status = f"samcheok/drainage/{device_id}/status"

    try:
        info = client.publish(
            topic_status,
            json.dumps({"device_id": device_id, "status": "online", "source": "mock"}),
            qos=1,
            retain=True,
        )
        info.wait_for_publish(timeout=3.0)

        base_seq = _next_base_seq(device_id)
        total = len(steps)
        print(f"[MQTT] broker={Config.MQTT_HOST}:{Config.MQTT_PORT} | topic={topic_data} | {total}건 발행")

        last_seq = base_seq
        for idx, (label, depth, sensor_status) in enumerate(steps, start=1):
            seq_no = base_seq + idx - 1
            last_seq = seq_no
            payload = _build_data_payload(
                device_id=device_id,
                seq_no=seq_no,
                water_depth_cm=depth,
                sensor_status=sensor_status,
            )
            pub = client.publish(topic_data, json.dumps(payload), qos=1)
            pub.wait_for_publish(timeout=3.0)

            depth_str = "-" if payload["water_depth_cm"] is None else f"{payload['water_depth_cm']:.2f}cm"
            print(
                f"  -> [PUB {idx:02d}/{total:02d}] ({label:<16}) "
                f"seq={seq_no} | 수위={depth_str:<8} | sensor={sensor_status}"
            )
            if idx < total and interval > 0:
                time.sleep(interval)

        if verify:
            row = _fetch_latest_log_by_seq(device_id, last_seq, wait_sec=1.5)
            if row:
                print(
                    f"[DB 반영 확인] id={row['id']} | seq={row['seq_no']} | "
                    f"수위={row['water_depth_cm']}cm | AI점수={row['ai_anomaly_score']} | "
                    f"상태={row['status_label']} | 지연={row['latency_ms']}ms"
                )
            else:
                print(
                    "[참고] MQTT 발행은 완료되었으나 DB 반영이 아직 확인되지 않았습니다.\n"
                    "       `systemctl status drainage-collector.service` 실행 여부를 확인하세요."
                )
        return 0
    finally:
        client.loop_stop()
        client.disconnect()


def _run_status_toggle(device_id: str, target_status: str, mode: str) -> int:
    if mode == "direct":
        db = Database()
        db.update_device_status(device_id, target_status)
        if target_status == "offline":
            db.insert_alert(
                device_id=device_id,
                log_id=None,
                alert_type="MQTT_OFFLINE",
                severity="WARNING",
                message=f"장치({device_id}) MQTT 통신 연결 끊김 감지 (LWT 모의 테스트)",
                ai_score=None,
                water_depth_cm=None,
            )
            print(f"[DIRECT] {device_id} -> offline (MQTT_OFFLINE 경고 생성 완료)")
        else:
            print(f"[DIRECT] {device_id} -> online (통신 복구 반영 완료)")
        return 0

    client = _connect_mqtt(f"dss-sim-status-{device_id}")
    if client is None:
        return 1

    topic_status = f"samcheok/drainage/{device_id}/status"
    payload = {"device_id": device_id, "status": target_status, "source": "mock"}
    try:
        pub = client.publish(topic_status, json.dumps(payload), qos=1, retain=True)
        pub.wait_for_publish(timeout=3.0)
        print(f"[MQTT] {topic_status} -> {json.dumps(payload)}")
        return 0
    finally:
        client.loop_stop()
        client.disconnect()


def _run_status_view(device_id: str) -> int:
    db = Database()
    device = db.ensure_device(device_id)
    recent = db.get_recent_logs(device_id, limit=5)
    alerts = db.get_alerts(device_id=device_id, limit=5)
    stats = db.get_comparison_stats(device_id)

    print("=" * 72)
    print(f" 장치 상태 조회 ({device_id}) | DB={db.backend}")
    print("=" * 72)
    tm_label = "ON (실제 ESP32 수신 무시, 모의 데이터만 처리)" if is_test_mode_enabled() else "OFF (실제 ESP32 정상 수신)"
    print(
        f"  위치      : {device.get('location_name')}\n"
        f"  MQTT 상태 : {device.get('mqtt_status')} (최근 수신: {device.get('last_seen_at') or '-'})\n"
        f"  테스트모드: {tm_label}\n"
        f"  임계값    : 주의 {device.get('warning_depth_cm')}cm / 위험 {device.get('critical_depth_cm')}cm "
        f"(센서 높이 {device.get('sensor_height_cm')}cm)"
    )
    print(
        f"  누적 통계 : 총 {stats['total_logs']}건 | AI 이상 {stats['ai_anomalies']}건 | "
        f"임계값 이상 {stats['threshold_anomalies']}건 | AI 단독 탐지 {stats['ai_only_caught']}건 | "
        f"센서 오류 {stats['sensor_errors']}건"
    )

    print("\n[최근 측정 로그 5건]")
    if not recent:
        print("  (측정 기록 없음)")
    else:
        for r in reversed(recent):
            depth_str = "-" if r["water_depth_cm"] is None else f"{r['water_depth_cm']:.2f}cm"
            score_str = "-" if r["ai_anomaly_score"] is None else f"{r['ai_anomaly_score']:.2f}"
            print(
                f"  #{r['id']:<4} {r['measured_at']} | 수위={depth_str:<8} | "
                f"AI={score_str:<6} | 상태={r['status_label']}"
            )

    print("\n[최근 경고 이력 5건]")
    if not alerts:
        print("  (경고 기록 없음)")
    else:
        for a in alerts:
            ack = "확인" if a["acknowledged"] else "미확인"
            print(
                f"  #{a['id']:<4} [{a['severity']:<8}] {a['alert_type']:<18} ({ack}) - {a['message']}"
            )
    print("=" * 72)
    return 0


def _run_testmode(action: str, mode: str) -> int:
    if action == "status":
        enabled = is_test_mode_enabled()
        state_str = "ON (실제 ESP32 수신 무시, dss-sim 모의 데이터만 처리)" if enabled else "OFF (실제 ESP32 정상 수신)"
        print(f"[테스트 모드] 현재 상태: {state_str}")
        return 0

    enabled = action == "on"
    state = set_test_mode(enabled)

    mqtt_synced = False
    if mode == "mqtt":
        try:
            import paho.mqtt.client as mqtt

            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"dss-sim-tm-{int(time.time()) % 10000}")
            if Config.MQTT_USERNAME:
                client.username_pw_set(Config.MQTT_USERNAME, Config.MQTT_PASSWORD)
            client.connect(Config.MQTT_HOST, Config.MQTT_PORT, keepalive=15)
            client.loop_start()
            try:
                pub = client.publish(
                    Config.MQTT_TOPIC_CONTROL,
                    json.dumps({"enabled": enabled, "updated_at": state["updated_at"]}),
                    qos=1,
                    retain=True,
                )
                pub.wait_for_publish(timeout=3.0)
                mqtt_synced = True
            finally:
                client.loop_stop()
                client.disconnect()
        except Exception:
            mqtt_synced = False

    sync_note = "MQTT 브로커 동기화 완료" if mqtt_synced else "로컬 상태 파일 반영 완료"
    if enabled:
        print(
            f"[테스트 모드 ON] {sync_note}\n"
            f"  -> ESP32 전원을 끄지 않아도 실제 센서 메시지가 무시되고, dss-sim 모의 데이터만 대시보드에 반영됩니다.\n"
            f"  -> 테스트 종료 후 `dss-sim testmode off`로 실제 센서 수신을 복구하세요."
        )
    else:
        print(
            f"[테스트 모드 OFF] {sync_note}\n"
            f"  -> 실제 ESP32 센서 데이터 수신이 정상 재개되었습니다."
        )
    return 0


def _run_reset(device_id: str, reset_all: bool, assume_yes: bool) -> int:
    target_desc = "전체 장치" if reset_all else f"장치({device_id})"
    if not assume_yes:
        ans = input(f"{target_desc}의 측정 로그와 경고 이력을 모두 삭제할까요? [y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("초기화를 취소했습니다.")
            return 0

    db = Database()
    res = db.clear_test_data(None if reset_all else device_id)
    print(
        f"[초기화 완료] 대상={target_desc} | "
        f"삭제된 로그={res['deleted_logs']}건, 삭제된 경고={res['deleted_alerts']}건"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    # 공통 옵션: 루트와 서브커맨드 앞/뒤 어디에 써도 동작하도록 구성
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--mode",
        choices=["mqtt", "direct"],
        default=argparse.SUPPRESS,
        help="전송 방식: mqtt(기본, Mosquitto 브로커 발행) 또는 direct(로컬 DB/AI 직접 주입)",
    )
    common.add_argument(
        "-d",
        "--device-id",
        default=argparse.SUPPRESS,
        help=f"대상 장치 ID (기본: {Config.DEFAULT_DEVICE_ID} | 단축: 1, 2, all)",
    )
    common.add_argument(
        "--interval",
        type=float,
        default=argparse.SUPPRESS,
        help="다건 전송 시 패킷 간격(초, 기본: 0.5)",
    )
    common.add_argument(
        "--no-verify",
        action="store_true",
        default=argparse.SUPPRESS,
        help="MQTT 발행 후 DB 반영 확인 생략",
    )

    parser = argparse.ArgumentParser(
        prog="dss-sim",
        description="삼척 배수로 DSS 리눅스 모의 테스트 CLI (물 없이 명령어로 수위·이상·장애 상황 재현)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--mode", choices=["mqtt", "direct"], default="mqtt", help=argparse.SUPPRESS)
    parser.add_argument("-d", "--device-id", default=Config.DEFAULT_DEVICE_ID, help=argparse.SUPPRESS)
    parser.add_argument("--interval", type=float, default=0.5, help=argparse.SUPPRESS)
    parser.add_argument("--no-verify", action="store_true", default=False, help=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command", required=True, title="시나리오 / 명령어")

    p_norm = sub.add_parser("normal", parents=[common], help="정상 저수위·정상 배수 데이터 주입 (NORMAL)")
    p_norm.add_argument("-n", "--count", type=int, default=4, help="전송 건수 (기본: 4)")

    p_warn = sub.add_parser("warning", parents=[common], help="주의 수위(10cm 이상) 도달 모의")
    p_warn.add_argument("-n", "--count", type=int, default=2, help="전송 건수 (기본: 2)")

    p_rapid = sub.add_parser("rapid", parents=[common], help="급격한 수위 상승 모의 (RAPID_RISE)")
    p_rapid.add_argument("-n", "--count", type=int, default=4, help="전송 건수 (기본: 4)")

    p_delay = sub.add_parser("delay", parents=[common], help="배수 지연/막힘 모의 (DRAINAGE_DELAY, AI 단독 탐지)")
    p_delay.add_argument("-n", "--count", type=int, default=6, help="전송 건수 (기본: 6)")

    p_irreg = sub.add_parser("irregular", parents=[common], help="불규칙한 수위 변동 모의 (IRREGULAR_PATTERN)")
    p_irreg.add_argument("-n", "--count", type=int, default=5, help="전송 건수 (기본: 5)")

    p_crit = sub.add_parser("critical", parents=[common], help="위험 수위(15cm 이상) 초과 모의 (CRITICAL)")
    p_crit.add_argument("-n", "--count", type=int, default=2, help="전송 건수 (기본: 2)")

    p_err = sub.add_parser("error", parents=[common], help="초음파 센서 오류 모의 (SENSOR_ERROR)")
    p_err.add_argument(
        "--type",
        choices=["checksum_error", "out_of_range", "timeout"],
        default="checksum_error",
        help="센서 오류 유형 (기본: checksum_error)",
    )
    p_err.add_argument("-n", "--count", type=int, default=1, help="전송 건수 (기본: 1)")

    sub.add_parser("offline", parents=[common], help="ESP32 MQTT 통신 끊김(LWT) 모의 (MQTT_OFFLINE)")
    sub.add_parser("online", parents=[common], help="ESP32 MQTT 통신 복구 모의")

    p_depth = sub.add_parser("depth", parents=[common], help="원하는 수위(cm)를 직접 1개 이상 지정해 주입")
    p_depth.add_argument("values", nargs="+", type=float, metavar="CM", help="주입할 수위 값(cm), 예: 18.5 또는 3 8 14 23")

    p_ramp = sub.add_parser("ramp", parents=[common], help="시작 수위에서 목표 수위까지 단계별 변화 (물 채우기/빼기)")
    p_ramp.add_argument("start", type=float, metavar="START_CM", help="시작 수위(cm)")
    p_ramp.add_argument("end", type=float, metavar="END_CM", help="목표 수위(cm)")
    p_ramp.add_argument("--steps", type=int, default=6, help="단계 수 (기본: 6)")

    sub.add_parser("demo", parents=[common], help="전체 시나리오(정상->급상승->지연->불규칙->위험->오류->복구) 일괄 실행")
    sub.add_parser("status", parents=[common], help="현재 장치 상태, 최근 수위 로그 및 경고 이력 조회")

    p_tm = sub.add_parser(
        "testmode",
        parents=[common],
        help="ESP32가 켜진 상태에서 실제 센서 수신을 잠시 차단하는 테스트 모드 제어 (on/off/status)",
    )
    p_tm.add_argument(
        "action",
        nargs="?",
        choices=["on", "off", "status"],
        default="status",
        help="on(활성화) / off(비활성화) / status(상태 확인, 기본)",
    )

    p_reset = sub.add_parser("reset", parents=[common], help="테스트용 로그 및 경고 이력 초기화")
    p_reset.add_argument("-y", "--yes", action="store_true", help="확인 없이 바로 초기화")
    p_reset.add_argument("--all", action="store_true", help="모든 장치의 데이터 초기화")

    return parser


def _resolve_target_devices(raw_device: str) -> List[str]:
    val = (raw_device or Config.DEFAULT_DEVICE_ID).strip()
    if val in ("1", "01", "esp1"):
        return ["esp32-drain-01"]
    if val in ("2", "02", "esp2"):
        return ["esp32-drain-02"]
    if val.lower() in ("all", "both"):
        try:
            db = Database()
            devs = [d["device_id"] for d in db.list_devices() if d.get("device_id")]
            if devs:
                return devs
        except Exception:
            pass
        return ["esp32-drain-01", "esp32-drain-02"]
    return [val]


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "testmode":
        return _run_testmode(args.action, args.mode)
    if args.command == "reset":
        reset_all = args.all or str(args.device_id).strip().lower() in ("all", "both")
        targets = _resolve_target_devices(args.device_id)
        return _run_reset(targets[0], reset_all=reset_all, assume_yes=args.yes)

    targets = _resolve_target_devices(args.device_id)

    if args.command == "status":
        rc = 0
        for did in targets:
            rc = _run_status_view(did) or rc
        return rc
    if args.command in ("offline", "online"):
        rc = 0
        for did in targets:
            rc = _run_status_toggle(did, args.command, args.mode) or rc
        return rc

    rc = 0
    for did in targets:
        warn_cm, crit_cm = _get_device_thresholds(did)
        steps = _generate_scenario_steps(args, warning_cm=warn_cm, critical_cm=crit_cm)
        if args.mode == "direct":
            rc = _run_direct_data(did, steps, args.interval) or rc
        else:
            rc = _run_mqtt_data(did, steps, args.interval, verify=not args.no_verify) or rc
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
