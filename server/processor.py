"""
센서 데이터 수신 -> 전처리 -> Isolation Forest 추론 -> DSS 점검 판단 -> DB 저장 및 경고 생성
"""
from datetime import datetime
import re
from typing import Any, Dict, Optional

from server.ai_model import DrainageAnomalyDetector, extract_features
from server.db import Database

ALLOWED_SENSOR_STATUS = {"ok", "timeout", "out_of_range", "checksum_error"}
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sanitize_device_id(raw: Any, default: str = "esp32-drain-01") -> str:
    val = str(raw or "").strip()
    return val if DEVICE_ID_RE.match(val) else default


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return f if (f == f and abs(f) != float("inf")) else None
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


class DrainageProcessor:
    def __init__(
        self,
        db: Database,
        detector: DrainageAnomalyDetector,
        alert_cooldown_sec: float = 15.0,
    ):
        self.db = db
        self.detector = detector
        self.alert_cooldown_sec = alert_cooldown_sec
        self._last_alert_at: Dict[tuple, datetime] = {}

    def _should_emit_alert(self, device_id: str, alert_type: str, now: datetime) -> bool:
        """동일 장치·동일 유형 경고가 쿨다운(기본 15초) 이내 반복 적재되는 도배 방지 (프로세스 간 DB 공유)"""
        if self.alert_cooldown_sec <= 0:
            return True
        key = (device_id, alert_type)
        prev = self._last_alert_at.get(key)
        if prev is not None and (now - prev).total_seconds() < self.alert_cooldown_sec:
            return False
        if self.db.has_recent_alert(device_id, alert_type, self.alert_cooldown_sec):
            self._last_alert_at[key] = now
            return False
        self._last_alert_at[key] = now
        return True

    def process_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")

        device_id = sanitize_device_id(payload.get("device_id"))
        device = self.db.ensure_device(device_id)

        now = datetime.now()
        received_at_str = now.strftime("%Y-%m-%d %H:%M:%S")
        measured_at_str = str(payload.get("measured_at") or received_at_str)

        latency_ms = 0
        try:
            measured_dt = datetime.strptime(measured_at_str, "%Y-%m-%d %H:%M:%S")
            latency_ms = max(0, int((now - measured_dt).total_seconds() * 1000))
        except ValueError:
            measured_at_str = received_at_str

        seq_no = _safe_int(payload.get("seq_no"), default=int(now.timestamp()))
        raw_status = str(payload.get("sensor_status") or "ok").strip()
        sensor_status = raw_status if raw_status in ALLOWED_SENSOR_STATUS else "invalid"
        rssi = _safe_int(payload.get("rssi"), default=None)

        raw_distance = _safe_float(payload.get("distance_cm"))
        raw_depth = _safe_float(payload.get("water_depth_cm"))

        self.db.update_device_status(device_id, "online", received_at_str)

        # 1. 센서 오류 처리 (AI 탐지 성과로 부풀려지지 않도록 ai_is_anomaly=0으로 분리)
        if sensor_status != "ok" or (raw_depth is None and raw_distance is None):
            record = {
                "device_id": device_id,
                "seq_no": seq_no,
                "measured_at": measured_at_str,
                "received_at": received_at_str,
                "latency_ms": latency_ms,
                "distance_cm": raw_distance,
                "water_depth_cm": None,
                "delta_depth_cm": None,
                "rate_cm_per_min": None,
                "rolling_mean_cm": None,
                "rolling_std_cm": None,
                "drainage_deviation": None,
                "sensor_status": sensor_status,
                "rssi": rssi,
                "ai_anomaly_score": None,
                "ai_is_anomaly": 0,
                "threshold_is_anomaly": 0,
                "inspection_needed": 1,
                "status_label": "SENSOR_ERROR",
            }
            log_id = self.db.insert_log(record)
            if log_id is not None and self._should_emit_alert(device_id, "SENSOR_ERROR", now):
                self.db.insert_alert(
                    device_id=device_id,
                    log_id=log_id,
                    alert_type="SENSOR_ERROR",
                    severity="CRITICAL",
                    message=f"초음파 센서 측정 오류 발생 ({sensor_status}) - 하드웨어 연결 점검 필요",
                    ai_score=None,
                    water_depth_cm=None,
                )
            record["id"] = log_id
            return record

        # 2. 정상 수치 데이터 특징 추출
        # distance_cm이 전달된 경우 DB의 sensor_height_cm을 단일 기준(Single Source of Truth)으로 수심 계산
        sensor_height_cm = float(device.get("sensor_height_cm", 30.0))
        if raw_distance is not None:
            distance_cm = raw_distance
            water_depth = round(max(0.0, sensor_height_cm - distance_cm), 2)
        else:
            water_depth = raw_depth
            distance_cm = round(max(0.0, sensor_height_cm - water_depth), 2)

        recent_logs = self.db.get_recent_logs(device_id, limit=8)
        # 센서 오류(SENSOR_ERROR) 또는 장시간 단절(60초 초과) 이전 이력은 윈도우에서 제외
        cur_dt = datetime.strptime(measured_at_str, "%Y-%m-%d %H:%M:%S")
        recent_depths = []
        prev_valid_dt: Optional[datetime] = None
        for r in reversed(recent_logs):
            if r.get("sensor_status") != "ok" or r.get("water_depth_cm") is None:
                break
            try:
                r_dt = datetime.strptime(r["measured_at"], "%Y-%m-%d %H:%M:%S")
                if abs((cur_dt - r_dt).total_seconds()) > 60:
                    break
                if prev_valid_dt is None:
                    prev_valid_dt = r_dt
            except Exception:
                pass
            recent_depths.append(float(r["water_depth_cm"]))
        recent_depths.reverse()

        # 실제 직전 측정 시각과의 시간 차이를 사용하여 수위 상승/하강 속도 왜곡 방지
        if prev_valid_dt is not None:
            delta_sec = (cur_dt - prev_valid_dt).total_seconds()
            interval_sec = max(1.0, min(60.0, delta_sec)) if delta_sec > 0 else 5.0
        else:
            interval_sec = 5.0

        features = extract_features(water_depth, recent_depths, interval_sec=interval_sec)
        ai_score, ai_is_anomaly = self.detector.predict(features)

        warning_depth = float(device.get("warning_depth_cm", 15.0))
        critical_depth = float(device.get("critical_depth_cm", 22.0))
        threshold_is_anomaly = 1 if water_depth >= warning_depth else 0

        # 3. DSS 의사결정 로직 (배수 이상 원인 유형 분류 및 점검 필요성 판정)
        alert_type: Optional[str] = None
        severity = "INFO"
        reason = ""

        if water_depth >= critical_depth:
            status_label = "ANOMALY"
            inspection_needed = 1
            alert_type = "THRESHOLD"
            severity = "CRITICAL"
            reason = f"위험 수위 초과 ({water_depth:.1f}cm >= {critical_depth:.1f}cm) - 즉각 현장 점검 필요"
        elif ai_is_anomaly:
            status_label = "ANOMALY"
            inspection_needed = 1
            severity = "CRITICAL" if ai_score >= 80.0 else "WARNING"
            if features["rate_cm_per_min"] >= 15.0 and features["delta_depth_cm"] >= 1.5:
                alert_type = "RAPID_RISE"
                reason = f"수위 급상승 감지 (+{features['rate_cm_per_min']:.1f} cm/min, AI 점수 {ai_score})"
            elif features["rolling_std_cm"] >= 2.2:
                alert_type = "IRREGULAR_PATTERN"
                reason = f"불규칙한 수위 변동 감지 (표준편차 {features['rolling_std_cm']:.2f}cm, AI 점수 {ai_score})"
            elif water_depth >= 8.0 and abs(features["rate_cm_per_min"]) < 1.5:
                alert_type = "DRAINAGE_DELAY"
                reason = f"배수 지연/고수위 정체 의심 (수위 {water_depth:.1f}cm 유지, AI 점수 {ai_score})"
            else:
                alert_type = "AI_ANOMALY"
                reason = f"AI 이상 패턴 탐지 (수위 {water_depth:.1f}cm, AI 점수 {ai_score}) - 배수로 점검 권장"
        elif threshold_is_anomaly:
            status_label = "WARNING"
            inspection_needed = 1
            alert_type = "THRESHOLD"
            severity = "WARNING"
            reason = f"주의 수위 도달 ({water_depth:.1f}cm >= {warning_depth:.1f}cm)"
        else:
            status_label = "NORMAL"
            inspection_needed = 0

        record = {
            "device_id": device_id,
            "seq_no": seq_no,
            "measured_at": measured_at_str,
            "received_at": received_at_str,
            "latency_ms": latency_ms,
            "distance_cm": round(distance_cm, 2),
            "water_depth_cm": round(water_depth, 2),
            "delta_depth_cm": features["delta_depth_cm"],
            "rate_cm_per_min": features["rate_cm_per_min"],
            "rolling_mean_cm": features["rolling_mean_cm"],
            "rolling_std_cm": features["rolling_std_cm"],
            "drainage_deviation": features["drainage_deviation"],
            "sensor_status": sensor_status,
            "rssi": rssi,
            "ai_anomaly_score": ai_score,
            "ai_is_anomaly": 1 if ai_is_anomaly else 0,
            "threshold_is_anomaly": threshold_is_anomaly,
            "inspection_needed": inspection_needed,
            "status_label": status_label,
        }

        log_id = self.db.insert_log(record)
        if log_id is not None and alert_type and self._should_emit_alert(device_id, alert_type, now):
            self.db.insert_alert(
                device_id=device_id,
                log_id=log_id,
                alert_type=alert_type,
                severity=severity,
                message=reason,
                ai_score=ai_score,
                water_depth_cm=round(water_depth, 2),
            )

        record["id"] = log_id
        record["alert_reason"] = reason
        return record
