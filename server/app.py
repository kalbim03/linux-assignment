"""
삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
Flask REST API 및 관리자 웹 대시보드 서버
"""
from datetime import datetime
import hmac
import json
import random
import socket
import threading
import time
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from server.ai_model import DrainageAnomalyDetector
from server.camera_capture import (
    get_alert_snapshot_path,
    list_alert_snapshot_ids,
    list_recent_captures,
)
from server.config import Config, is_test_mode_enabled, set_test_mode
from server.db import Database
from server.processor import DrainageProcessor, sanitize_device_id

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
db = Database()
detector = DrainageAnomalyDetector()
processor = DrainageProcessor(db, detector)


@app.route("/")
def index():
    return render_template("index.html", default_device_id=Config.DEFAULT_DEVICE_ID)


@app.route("/classic")
def classic():
    return render_template("classic.html", default_device_id=Config.DEFAULT_DEVICE_ID)


@app.route("/api/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "db_backend": db.backend,
            "test_mode": is_test_mode_enabled(),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    )


def _parse_limit(raw_val: str, default: int, max_val: int) -> int:
    try:
        val = int(raw_val)
    except (TypeError, ValueError):
        return default
    return max(1, min(val, max_val))


def _check_api_token():
    """Config.API_TOKEN이 설정된 경우 쓰기 API에 X-API-Token 헤더 검증 강제"""
    expected = Config.API_TOKEN
    if not expected:
        return None
    provided = request.headers.get("X-API-Token", "")
    if not provided or not hmac.compare_digest(provided, expected):
        return jsonify({"error": "unauthorized", "message": "유효한 X-API-Token 헤더가 필요합니다."}), 401
    return None


DEVICE_STALE_SEC = 15


def _parse_timestamp(raw_ts):
    if not raw_ts:
        return None
    if isinstance(raw_ts, datetime):
        return raw_ts.replace(tzinfo=None)
    text = str(raw_ts).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _apply_effective_online_status(device, latest):
    """최근 수신 시각(서버 시계 기준)이 15초 이상 경과했으면 응답상 mqtt_status를 offline으로 보정"""
    if not isinstance(device, dict):
        return device
    dev = dict(device)
    if dev.get("mqtt_status") != "online":
        return dev
    ts = _parse_timestamp(latest.get("received_at") if isinstance(latest, dict) else None)
    if ts is None:
        dev["mqtt_status"] = "offline"
        return dev
    age_sec = abs((datetime.now() - ts).total_seconds())
    if age_sec > DEVICE_STALE_SEC:
        dev["mqtt_status"] = "offline"
    return dev


@app.route("/api/devices")
def api_devices():
    devices = db.get_all_devices_summary()
    for item in devices:
        item["device"] = _apply_effective_online_status(item.get("device"), item.get("latest"))
    return jsonify({"count": len(devices), "devices": devices})


@app.route("/api/overview")
def api_overview():
    device_id = request.args.get("device_id", Config.DEFAULT_DEVICE_ID)
    device = db.ensure_device(device_id)
    recent = db.get_recent_logs(device_id, limit=1)
    latest = recent[-1] if recent else None
    device = _apply_effective_online_status(device, latest)
    stats = db.get_comparison_stats(device_id)

    return jsonify(
        {
            "device": device,
            "latest": latest,
            "stats": stats,
            "test_mode": is_test_mode_enabled(),
        }
    )


@app.route("/api/logs")
def api_logs():
    device_id = request.args.get("device_id", Config.DEFAULT_DEVICE_ID)
    limit = _parse_limit(request.args.get("limit", "60"), default=60, max_val=500)
    logs = db.get_recent_logs(device_id, limit=limit)
    return jsonify({"device_id": device_id, "count": len(logs), "logs": logs})


@app.route("/api/alerts")
def api_alerts():
    device_id = request.args.get("device_id", Config.DEFAULT_DEVICE_ID)
    limit = _parse_limit(request.args.get("limit", "30"), default=30, max_val=200)
    alerts = db.get_alerts(device_id=device_id, limit=limit)
    snap_ids = list_alert_snapshot_ids()
    for a in alerts:
        aid = a.get("id")
        a["has_snapshot"] = bool(aid in snap_ids)
        if a["has_snapshot"]:
            a["snapshot_url"] = f"/api/alerts/{aid}/snapshot"
    return jsonify({"count": len(alerts), "alerts": alerts})


@app.route("/api/alerts/<int:alert_id>/snapshot")
def api_alert_snapshot(alert_id: int):
    """경고 발생 시 자동 캡처된 Coral 현장 스냅샷 반환"""
    snap_path = get_alert_snapshot_path(alert_id)
    if snap_path is None:
        return jsonify({"error": "snapshot_not_found", "alert_id": alert_id}), 404
    return Response(
        snap_path.read_bytes(),
        mimetype="image/jpeg",
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.route("/api/captures")
def api_captures():
    """최근 자동 캡처된 경고 현장 스냅샷 목록"""
    limit = _parse_limit(request.args.get("limit", "30"), default=30, max_val=100)
    items = list_recent_captures(limit=limit)
    return jsonify({"count": len(items), "captures": items})


@app.route("/api/alerts/<int:alert_id>/ack", methods=["POST"])
def api_ack_alert(alert_id: int):
    auth_err = _check_api_token()
    if auth_err is not None:
        return auth_err
    updated = db.acknowledge_alert(alert_id)
    return jsonify({"acknowledged": updated, "alert_id": alert_id})


@app.route("/api/v4/<endpoint>")
def api_v4_proxy(endpoint: str):
    """조원 DB·AI v4 시연 서버(127.0.0.1:8088) 안전 프록시 (미실행 시 available=false 반환)"""
    if endpoint not in ("latest", "history", "alerts", "health"):
        return jsonify({"available": False, "error": "unsupported endpoint"}), 404
    qs = request.query_string.decode("utf-8", errors="ignore")
    url = f"http://127.0.0.1:8088/api/{endpoint}" + (f"?{qs}" if qs else "")
    try:
        with urlopen(url, timeout=1.5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict):
                payload["available"] = True
            return jsonify(payload)
    except (URLError, TimeoutError, OSError, ValueError):
        return jsonify({"available": False, "endpoint": endpoint})


_CAMERA_STATUS_CACHE: dict = {"ts": 0.0, "payload": {"available": False, "error": "initializing"}}
_CAMERA_RESOLVE_CACHE: dict = {"ts": 0.0, "base": ""}


def _resolve_camera_base_url() -> str:
    """mDNS(.local) 호스트가 오프라인일 때 매 요청마다 수 초간 블로킹되는 현상을 막기 위해 15초 TTL 캐시 적용"""
    base = Config.CORAL_CAMERA_URL
    if not base:
        return ""
    now_t = time.monotonic()
    if _CAMERA_RESOLVE_CACHE["ts"] > 0 and (now_t - _CAMERA_RESOLVE_CACHE["ts"]) < 15.0:
        return _CAMERA_RESOLVE_CACHE["base"]

    parsed = urlparse(base)
    host = parsed.hostname
    if not host:
        _CAMERA_RESOLVE_CACHE.update({"ts": now_t, "base": base})
        return base
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    resolved = ""
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        if infos:
            ipv4 = infos[0][4][0]
            resolved = f"{parsed.scheme}://{ipv4}:{port}"
    except OSError:
        resolved = ""
    _CAMERA_RESOLVE_CACHE.update({"ts": now_t, "base": resolved})
    return resolved


@app.route("/api/camera/status")
def api_camera_status():
    """Coral Dev Board 카메라 노드 연결 상태 확인 (오프라인 시 8초 캐시로 워커 블로킹 방지)"""
    if not Config.CORAL_CAMERA_URL:
        return jsonify({"available": False, "error": "CORAL_CAMERA_URL not configured"})
    now_t = time.monotonic()
    ttl = 3.0 if _CAMERA_STATUS_CACHE["payload"].get("available") else 8.0
    if _CAMERA_STATUS_CACHE["ts"] > 0 and (now_t - _CAMERA_STATUS_CACHE["ts"]) < ttl:
        return jsonify(_CAMERA_STATUS_CACHE["payload"])

    base = _resolve_camera_base_url()
    if not base:
        res = {"available": False, "url": Config.CORAL_CAMERA_URL, "error": "host_unreachable"}
        _CAMERA_STATUS_CACHE.update({"ts": now_t, "payload": res})
        return jsonify(res)
    try:
        with urlopen(f"{base}/health", timeout=1.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict):
                payload["available"] = payload.get("status") == "ok"
                payload["url"] = base
            else:
                payload = {"available": False, "url": base}
            _CAMERA_STATUS_CACHE.update({"ts": now_t, "payload": payload})
            return jsonify(payload)
    except (URLError, TimeoutError, OSError, ValueError):
        res = {"available": False, "url": base}
        _CAMERA_STATUS_CACHE.update({"ts": now_t, "payload": res})
        return jsonify(res)


@app.route("/api/camera/stream")
def api_camera_stream():
    """Coral Dev Board 실시간 MJPEG 스트림 프록시"""
    base = _resolve_camera_base_url()
    if not base:
        return jsonify({"error": "camera_not_configured"}), 503
    try:
        upstream = urlopen(f"{base}/stream", timeout=5)
    except (URLError, TimeoutError, OSError):
        return jsonify({"error": "camera_offline"}), 503

    def _generate():
        try:
            while True:
                chunk = upstream.read(4096)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    content_type = upstream.headers.get("Content-Type", "multipart/x-mixed-replace; boundary=frame")
    return Response(
        stream_with_context(_generate()),
        mimetype=content_type,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.route("/api/camera/calibrate_bg", methods=["POST"])
def api_camera_calibrate_bg():
    """Coral 카메라 이물질 감지용 빈 배수로 기준 배경 저장 프록시"""
    auth_err = _check_api_token()
    if auth_err is not None:
        return auth_err
    base = _resolve_camera_base_url()
    if not base:
        return jsonify({"ok": False, "error": "camera_offline"}), 503
    try:
        req = Request(f"{base}/calibrate_bg", data=b"{}", method="POST")
        with urlopen(req, timeout=2.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return jsonify(payload)
    except (URLError, TimeoutError, OSError, ValueError):
        return jsonify({"ok": False, "error": "camera_offline"}), 503


@app.route("/api/camera/snapshot")
def api_camera_snapshot():
    """Coral Dev Board 최신 JPEG 스냅샷 프록시"""
    base = _resolve_camera_base_url()
    if not base:
        return jsonify({"error": "camera_not_configured"}), 503
    try:
        with urlopen(f"{base}/snapshot", timeout=3) as resp:
            data = resp.read()
        return Response(
            data,
            mimetype="image/jpeg",
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
    except (URLError, TimeoutError, OSError):
        return jsonify({"error": "camera_offline"}), 503


_VISION_LOCK = threading.Lock()
_VISION_LAST_SAVED: dict[str, float] = {}
_VISION_LAST_ALERT_TS: float = 0.0
_VISION_LAST_POLL_TS: float = 0.0
_VISION_LAST_DETECTIONS: list[dict] = []
_VISION_LAST_INFER_MS: float | None = None
_VISION_COOLDOWN_SEC = 4.0


def _record_vision_detection(
    device_id: str,
    label: str,
    category: str,
    confidence: float,
    object_count: int = 1,
    bbox=None,
    inference_ms=None,
    data_source: str = "coral_tpu",
    enforce_cooldown: bool = True,
) -> int | None:
    """객체 인식 결과를 DB(vision_events)에 저장하고, 수위 이상+이물질 동시 감지 시 복합 경고 기록"""
    global _VISION_LAST_ALERT_TS
    now = time.time()
    key = f"{device_id}:{label}"
    with _VISION_LOCK:
        if enforce_cooldown and (now - _VISION_LAST_SAVED.get(key, 0.0)) < _VISION_COOLDOWN_SEC:
            return None
        _VISION_LAST_SAVED[key] = now

    bbox_json = json.dumps(bbox) if bbox is not None else None
    event_id = db.insert_vision_event(
        device_id=device_id,
        label=label,
        category=category,
        confidence=confidence,
        object_count=object_count,
        bbox_json=bbox_json,
        inference_ms=inference_ms,
        data_source=data_source,
    )

    # 멀티모달 융합 경고: 이물질(DEBRIS) 감지 + 현재 수위가 주의/이상 상태일 때 복합 경고 등록
    if category == "DEBRIS" and (now - _VISION_LAST_ALERT_TS) >= 30.0:
        recent = db.get_recent_logs(device_id, limit=1)
        latest = recent[-1] if recent else None
        if latest and latest.get("status_label") in ("WARNING", "ANOMALY"):
            _VISION_LAST_ALERT_TS = now
            db.insert_alert(
                device_id=device_id,
                log_id=latest.get("id"),
                alert_type="DEBRIS_BLOCKAGE",
                severity="CRITICAL",
                message=f"Coral AI 이물질({label}, {int(round(confidence * 100))}%) 및 수위 이상 동시 감지 — 배수로 막힘 의심",
                ai_score=latest.get("ai_anomaly_score"),
                water_depth_cm=latest.get("water_depth_cm"),
                data_source=data_source,
            )
    return event_id


_DEBRIS_LABELS = {
    "bottle", "cup", "wine glass", "bowl", "backpack", "handbag",
    "suitcase", "umbrella", "book", "plastic bag", "box", "banana", "apple",
}


def _classify_vision_label(label: str) -> str:
    low = label.strip().lower()
    if low == "person":
        return "PERSON"
    if low in _DEBRIS_LABELS or "debris" in low:
        return "DEBRIS"
    return "OBJECT"


def _sync_coral_detections(device_id: str) -> None:
    """Coral 보드(/health)에서 최신 Edge TPU 객체 탐지 + 이물질 감지 결과를 읽어 DB에 자동 기록"""
    global _VISION_LAST_POLL_TS, _VISION_LAST_DETECTIONS, _VISION_LAST_INFER_MS
    now = time.time()
    if (now - _VISION_LAST_POLL_TS) < 1.0:
        return
    _VISION_LAST_POLL_TS = now

    base = _resolve_camera_base_url()
    if not base:
        return
    try:
        with urlopen(f"{base}/health", timeout=1.2) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, ValueError):
        return

    raw_objects = payload.get("detections") or payload.get("objects") or []
    infer_ms = payload.get("inference_ms")
    normalized = []
    for obj in raw_objects[:8]:
        label = str(obj.get("label") or "").strip()
        if not label:
            continue
        score = float(obj.get("score") or 0.0)
        cat = str(obj.get("category") or _classify_vision_label(label)).upper()
        normalized.append({"label": label, "score": score, "category": cat, "bbox": obj.get("bbox")})

    if payload.get("debris_detected"):
        ratio = float(payload.get("debris_ratio_pct") or 0.0)
        normalized.append(
            {
                "label": f"배수로 이물질 ({ratio:.1f}%)",
                "score": round(min(0.99, max(0.55, ratio / 25.0)), 2),
                "category": "DEBRIS",
                "bbox": None,
            }
        )

    _VISION_LAST_DETECTIONS = normalized
    _VISION_LAST_INFER_MS = infer_ms

    for obj in normalized[:5]:
        _record_vision_detection(
            device_id=device_id,
            label=obj["label"],
            category=obj["category"],
            confidence=obj["score"],
            object_count=len(normalized),
            bbox=obj.get("bbox"),
            inference_ms=infer_ms,
            data_source="coral_tpu",
            enforce_cooldown=True,
        )


@app.route("/api/vision/events", methods=["GET", "POST"])
def api_vision_events():
    """Coral Edge TPU 객체 인식 이력 조회(GET) 및 직접 업로드(POST)"""
    if request.method == "POST":
        auth_err = _check_api_token()
        if auth_err is not None:
            return auth_err
        body = request.get_json(silent=True) or {}
        try:
            device_id = sanitize_device_id(body.get("device_id"), default=Config.DEFAULT_DEVICE_ID)
        except ValueError as exc:
            return jsonify({"ok": False, "error": "invalid_device_id", "message": str(exc)}), 400
        label = str(body.get("label") or "").strip()
        if not label:
            return jsonify({"ok": False, "error": "missing_label", "message": "label 필드가 필요합니다."}), 400
        category = str(body.get("category") or "OBJECT").upper()
        confidence = float(body.get("confidence", body.get("score", 0.0)))
        object_count = int(body.get("object_count", 1))
        event_id = _record_vision_detection(
            device_id=device_id,
            label=label,
            category=category,
            confidence=confidence,
            object_count=object_count,
            bbox=body.get("bbox"),
            inference_ms=body.get("inference_ms"),
            data_source=str(body.get("data_source") or "coral_tpu"),
            enforce_cooldown=bool(body.get("cooldown", False)),
        )
        return jsonify({"ok": True, "id": event_id})

    device_id = request.args.get("device_id", Config.DEFAULT_DEVICE_ID)
    limit = _parse_limit(request.args.get("limit", "15"), default=15, max_val=100)
    if request.args.get("sync", "1") != "0":
        _sync_coral_detections(device_id)
    events = db.get_recent_vision_events(device_id=device_id, limit=limit)
    summary = db.get_vision_summary(device_id=device_id)
    return jsonify(
        {
            "device_id": device_id,
            "live_objects": _VISION_LAST_DETECTIONS,
            "inference_ms": _VISION_LAST_INFER_MS,
            "summary": summary,
            "events": events,
        }
    )


@app.route("/api/devices/<device_id>/calibrate", methods=["POST"])
def api_calibrate_device(device_id: str):
    """장치별 영점 조절: 빈 물통 상태에서 최근 초음파 거리 중앙값을 기준 높이(0cm 기준)로 저장"""
    auth_err = _check_api_token()
    if auth_err is not None:
        return auth_err
    try:
        clean_id = sanitize_device_id(device_id)
    except ValueError as exc:
        return jsonify({"ok": False, "error": "invalid_device_id", "message": str(exc)}), 400

    body = request.get_json(silent=True) or {}
    dev = db.ensure_device(clean_id)
    old_height = float(dev.get("sensor_height_cm") or 30.0)

    if body.get("sensor_height_cm") is not None:
        try:
            new_height = round(float(body["sensor_height_cm"]), 2)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid_height", "message": "유효한 높이를 입력하세요."}), 400
        samples_used = 0
    else:
        recent = db.get_recent_logs(clean_id, limit=10)
        live_dists = [
            float(r["distance_cm"])
            for r in reversed(recent)
            if r.get("sensor_status") == "ok"
            and r.get("distance_cm") is not None
            and (r.get("data_source") or "live") == "live"
        ][:3]
        if not live_dists:
            live_dists = [
                float(r["distance_cm"])
                for r in reversed(recent)
                if r.get("sensor_status") == "ok" and r.get("distance_cm") is not None
            ][:3]
        if not live_dists:
            return jsonify(
                {
                    "ok": False,
                    "error": "no_distance_data",
                    "message": "최근 유효한 초음파 거리 측정값이 없어 영점 조절을 할 수 없습니다.",
                }
            ), 400
        live_dists.sort()
        new_height = round(live_dists[len(live_dists) // 2], 2)
        samples_used = len(live_dists)

    if not (5.0 <= new_height <= 150.0):
        return jsonify(
            {
                "ok": False,
                "error": "out_of_range",
                "message": f"측정 기준 높이({new_height}cm)가 허용 범위(5~150cm)를 벗어났습니다.",
            }
        ), 400

    db.update_sensor_height(clean_id, new_height)
    return jsonify(
        {
            "ok": True,
            "device_id": clean_id,
            "old_height_cm": old_height,
            "sensor_height_cm": new_height,
            "samples_used": samples_used,
        }
    )


@app.route("/api/testmode", methods=["POST"])
def api_testmode():
    """웹 실시간 시연 중 실제 ESP32 데이터 충돌을 막기 위한 테스트 모드 토글"""
    auth_err = _check_api_token()
    if auth_err is not None:
        return auth_err
    body = request.get_json(silent=True) or {}
    enabled = bool(body.get("enabled", False))
    state = set_test_mode(enabled)
    return jsonify(state)


@app.route("/api/simulate", methods=["POST"])
def api_simulate():
    """
    하드웨어 미연결 시 웹 대시보드에서 실험 시나리오를 즉시 검증하기 위한 엔드포인트
    scenario: normal | rapid_rise | drainage_delay | irregular | sensor_error
    """
    auth_err = _check_api_token()
    if auth_err is not None:
        return auth_err
    body = request.get_json(silent=True) or {}
    try:
        device_id = sanitize_device_id(body.get("device_id"), default=Config.DEFAULT_DEVICE_ID)
    except ValueError as exc:
        return jsonify({"error": "invalid_device_id", "message": str(exc)}), 400
    scenario = body.get("scenario", "normal")

    recent = db.get_recent_logs(device_id, limit=1)
    prev_depth = 3.0
    next_seq = 1
    if recent:
        next_seq = int(recent[-1].get("seq_no") or 0) + 1
        if recent[-1].get("water_depth_cm") is not None:
            prev_depth = float(recent[-1]["water_depth_cm"])

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload = {
        "device_id": device_id,
        "seq_no": next_seq,
        "measured_at": now_str,
        "sensor_status": "ok",
        "rssi": random.randint(-64, -52),
        "source": "mock",
    }

    if scenario == "sensor_error":
        payload["sensor_status"] = "checksum_error"
        payload["distance_cm"] = None
        payload["water_depth_cm"] = None
    elif scenario == "rapid_rise":
        new_depth = min(16.0, max(prev_depth + random.uniform(2.4, 3.8), 9.5))
        payload["water_depth_cm"] = round(new_depth, 2)
    elif scenario == "drainage_delay":
        # 높은 수위(8.5~9.7cm: 주의 임계값 10cm 미만이지만 배수되지 않고 정체)
        new_depth = round(random.uniform(8.5, 9.7), 2)
        payload["water_depth_cm"] = new_depth
    elif scenario == "irregular":
        jump = random.choice([-3.2, 3.6, -2.8, 3.9])
        new_depth = max(1.0, min(14.0, prev_depth + jump))
        payload["water_depth_cm"] = round(new_depth, 2)
    else:
        # normal
        target = max(1.5, prev_depth - 0.5) if prev_depth > 3.0 else random.uniform(1.5, 2.8)
        payload["water_depth_cm"] = round(target + random.uniform(-0.15, 0.15), 2)

    result = processor.process_payload(payload, skip_spike_filter=True)
    return jsonify({"scenario": scenario, "result": result})


if __name__ == "__main__":
    app.run(host=Config.FLASK_HOST, port=Config.FLASK_PORT, debug=Config.FLASK_DEBUG, threaded=True)
