"""
센서 데이터 수신 -> 전처리 -> Isolation Forest 추론 -> DSS 점검 판단 -> DB 저장 및 경고 생성
"""
from datetime import datetime
import math
import re
import time
from typing import Any, Dict, Optional

from server.ai_model import DrainageAnomalyDetector, extract_features
from server.camera_capture import capture_alert_snapshot_async
from server.db import Database

ALLOWED_SENSOR_STATUS = {"ok", "timeout", "out_of_range", "checksum_error"}
DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sanitize_device_id(raw: Any, default: str = "esp32-drain-01") -> str:
    """device_id 화이트리스트 정규식 검증 (Stored XSS 및 비정상 키 방지)"""
    candidate = str(raw or default).strip()
    if not DEVICE_ID_PATTERN.match(candidate):
        raise ValueError(f"유효하지 않은 device_id: {candidate[:32]!r}")
    return candidate


def _parse_optional_float(val: Any) -> Optional[float]:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _parse_optional_int(val: Any) -> Optional[int]:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _median_filter_depths(depths: list[float]) -> list[float]:
    """
    최근 시계열 수위에 3점 중앙값(Median) 필터를 적용하여
    0 -> 20 -> 0 같은 단발성 1초 초음파 스파이크가 AI 특징(rolling_std, rate 등)과
    이후 5초 윈도우를 오염시키는 현상을 원천 차단.
    """
    n = len(depths)
    if n < 3:
        return list(depths)
    filtered = [depths[0]]
    for i in range(1, n - 1):
        filtered.append(sorted((depths[i - 1], depths[i], depths[i + 1]))[1])
    # 최신 시점(n-1)도 직전 2개와 함께 3점 중앙값 적용 (1초 단발 스파이크 즉시 차단, 2초 연속 이상 시 즉시 반영)
    filtered.append(sorted((depths[n - 3], depths[n - 2], depths[n - 1]))[1])
    return filtered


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

    def _should_emit_alert(
        self,
        device_id: str,
        alert_type: str,
        now: datetime,
        severity: Optional[str] = None,
    ) -> bool:
        """DB 기준 쿨다운 판단: 동일 유형 도배 방지 (단, WARNING -> CRITICAL 상향 전환은 즉시 허용)"""
        if self.alert_cooldown_sec <= 0:
            return True
        return not self.db.has_recent_alert(
            device_id, alert_type, self.alert_cooldown_sec, now=now, severity=severity
        )

    def process_payload(self, payload: Dict[str, Any], skip_spike_filter: bool = False) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")

        device_id = sanitize_device_id(payload.get("device_id"))
        now = datetime.now()
        now_ms = int(time.time() * 1000)
        received_at_str = now.strftime("%Y-%m-%d %H:%M:%S")
        measured_at_str = str(payload.get("measured_at") or received_at_str)

        latency_ms = 0
        raw_ts_ms = _parse_optional_int(payload.get("measured_ts_ms"))
        if raw_ts_ms is not None and raw_ts_ms > 1_000_000_000_000:
            latency_ms = max(0, min(3_600_000, now_ms - raw_ts_ms))
            try:
                datetime.strptime(measured_at_str, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                measured_at_str = received_at_str
        else:
            try:
                measured_dt = datetime.strptime(measured_at_str, "%Y-%m-%d %H:%M:%S")
                latency_ms = max(0, int((now - measured_dt).total_seconds() * 1000))
            except ValueError:
                measured_at_str = received_at_str

        seq_no = _parse_optional_int(payload.get("seq_no"))
        if seq_no is None:
            seq_no = int(now.timestamp())

        raw_status = str(payload.get("sensor_status") or "ok").strip()
        sensor_status = raw_status if raw_status in ALLOWED_SENSOR_STATUS else "invalid"
        data_source = "mock" if str(payload.get("source") or "").strip().lower() == "mock" else "live"
        rssi = _parse_optional_int(payload.get("rssi"))
        raw_distance = _parse_optional_float(payload.get("distance_cm"))
        raw_depth = _parse_optional_float(payload.get("water_depth_cm"))

        with self.db.session():
            return self._process_in_session(
                device_id=device_id,
                now=now,
                received_at_str=received_at_str,
                measured_at_str=measured_at_str,
                latency_ms=latency_ms,
                seq_no=seq_no,
                sensor_status=sensor_status,
                data_source=data_source,
                rssi=rssi,
                raw_distance=raw_distance,
                raw_depth=raw_depth,
                skip_spike_filter=skip_spike_filter or (data_source == "mock"),
            )

    def _process_in_session(
        self,
        device_id: str,
        now: datetime,
        received_at_str: str,
        measured_at_str: str,
        latency_ms: int,
        seq_no: int,
        sensor_status: str,
        data_source: str,
        rssi: Optional[int],
        raw_distance: Optional[float],
        raw_depth: Optional[float],
        skip_spike_filter: bool = False,
    ) -> Dict[str, Any]:
        device = self.db.ensure_device(device_id)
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
                "data_source": data_source,
            }
            log_id = self.db.insert_log(record)
            if log_id is not None and self._should_emit_alert(device_id, "SENSOR_ERROR", now, severity="CRITICAL"):
                alert_id = self.db.insert_alert(
                    device_id=device_id,
                    log_id=log_id,
                    alert_type="SENSOR_ERROR",
                    severity="CRITICAL",
                    message=f"초음파 센서 측정 오류 발생 ({sensor_status}) - 하드웨어 연결 점검 필요",
                    ai_score=None,
                    water_depth_cm=None,
                    data_source=data_source,
                )
                capture_alert_snapshot_async(alert_id, device_id)
            record["id"] = log_id
            return record

        # 2. 정상 수치 데이터 특징 추출
        # distance_cm이 전달된 경우 DB의 sensor_height_cm을 단일 기준(Single Source of Truth)으로 수심 계산
        sensor_height_cm = float(device.get("sensor_height_cm", 30.0))
        if raw_distance is not None:
            distance_cm = raw_distance
            water_depth = round(max(0.0, sensor_height_cm - distance_cm), 2)
        else:
            water_depth = round(max(0.0, raw_depth), 2)  # type: ignore[arg-type]
            distance_cm = round(max(0.0, sensor_height_cm - water_depth), 2)

        recent_logs = self.db.get_recent_logs(device_id, limit=8)
        # 센서 오류(SENSOR_ERROR) 또는 장시간 단절(60초 초과) 이전 이력은 윈도우에서 제외
        cur_dt = datetime.strptime(measured_at_str, "%Y-%m-%d %H:%M:%S")
        recent_depths = []
        prev_valid_dt: Optional[datetime] = None
        prev_valid_ai_score: Optional[float] = None
        for r in reversed(recent_logs):
            if r.get("sensor_status") != "ok" or r.get("water_depth_cm") is None:
                break
            try:
                r_dt = datetime.strptime(r["measured_at"], "%Y-%m-%d %H:%M:%S")
                if abs((cur_dt - r_dt).total_seconds()) > 60:
                    break
                if prev_valid_dt is None:
                    prev_valid_dt = r_dt
                    if r.get("ai_anomaly_score") is not None:
                        prev_valid_ai_score = float(r["ai_anomaly_score"])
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

        # 실제 센서 수신 시: 3점 중앙값 필터 + EMA 스무딩으로 단발 1초 초음파 스파이크 억제
        # 웹 시연(/api/simulate) 또는 모의 테스트(source=mock): 의도적 시나리오가 즉시 반응하도록 원본 반영
        if skip_spike_filter:
            filtered_recent = recent_depths
            filtered_depth = water_depth
        else:
            full_series = recent_depths + [water_depth]
            smoothed_series = _median_filter_depths(full_series)
            filtered_recent = smoothed_series[:-1]
            filtered_depth = smoothed_series[-1]

        features = extract_features(filtered_depth, filtered_recent, interval_sec=interval_sec)
        raw_ai_score, _ = self.detector.predict(features)

        if prev_valid_ai_score is not None:
            alpha = 0.45 if skip_spike_filter else 0.40
            ai_score = round(alpha * raw_ai_score + (1.0 - alpha) * prev_valid_ai_score, 2)
        else:
            ai_score = raw_ai_score
        ai_is_anomaly = ai_score >= 65.0

        warning_depth = float(device.get("warning_depth_cm", 10.0))
        critical_depth = float(device.get("critical_depth_cm", 15.0))
        threshold_is_anomaly = 1 if filtered_depth >= warning_depth else 0

        # 3. DSS 의사결정 로직 (배수 이상 원인 유형 분류 및 점검 필요성 판정)
        alert_type: Optional[str] = None
        severity = "INFO"
        reason = ""

        if filtered_depth >= critical_depth:
            status_label = "ANOMALY"
            inspection_needed = 1
            alert_type = "THRESHOLD"
            severity = "CRITICAL"
            reason = f"위험 수위 초과 ({filtered_depth:.1f}cm >= {critical_depth:.1f}cm) - 즉각 현장 점검 필요"
        elif ai_is_anomaly:
            status_label = "ANOMALY"
            inspection_needed = 1
            severity = "CRITICAL" if ai_score >= 80.0 else "WARNING"
            if features["rate_cm_per_min"] >= 12.0 and features["delta_depth_cm"] >= 1.2:
                alert_type = "RAPID_RISE"
                reason = f"수위 급상승 감지 (+{features['rate_cm_per_min']:.1f} cm/min, AI 점수 {ai_score})"
            elif features["rolling_std_cm"] >= 1.6:
                alert_type = "IRREGULAR_PATTERN"
                reason = f"불규칙한 수위 변동 감지 (표준편차 {features['rolling_std_cm']:.2f}cm, AI 점수 {ai_score})"
            elif filtered_depth >= 6.0 and abs(features["rate_cm_per_min"]) < 1.5:
                alert_type = "DRAINAGE_DELAY"
                reason = f"배수 지연/고수위 정체 의심 (수위 {filtered_depth:.1f}cm 유지, AI 점수 {ai_score})"
            else:
                alert_type = "AI_ANOMALY"
                reason = f"AI 이상 패턴 탐지 (수위 {filtered_depth:.1f}cm, AI 점수 {ai_score}) - 배수로 점검 권장"
        elif threshold_is_anomaly:
            status_label = "WARNING"
            inspection_needed = 1
            alert_type = "THRESHOLD"
            severity = "WARNING"
            reason = f"주의 수위 도달 ({filtered_depth:.1f}cm >= {warning_depth:.1f}cm)"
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
            "data_source": data_source,
        }

        log_id = self.db.insert_log(record)
        if log_id is not None and alert_type and self._should_emit_alert(device_id, alert_type, now, severity=severity):
            alert_id = self.db.insert_alert(
                device_id=device_id,
                log_id=log_id,
                alert_type=alert_type,
                severity=severity,
                message=reason,
                ai_score=ai_score,
                water_depth_cm=round(water_depth, 2),
                data_source=data_source,
            )
            capture_alert_snapshot_async(alert_id, device_id)

        record["id"] = log_id
        record["alert_reason"] = reason
        return record
