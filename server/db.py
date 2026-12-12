"""
MariaDB(라즈베리파이 운영) 및 SQLite(로컬 테스트) 공용 데이터베이스 액세스 레이어
"""
from contextlib import contextmanager
from datetime import datetime, timedelta
import threading
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

from server.config import Config

try:
    import pymysql
    from pymysql.cursors import DictCursor
except ImportError:
    pymysql = None
    DictCursor = None


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id          TEXT PRIMARY KEY,
    location_name      TEXT NOT NULL,
    sensor_height_cm   REAL NOT NULL DEFAULT 30.0,
    warning_depth_cm   REAL NOT NULL DEFAULT 10.0,
    critical_depth_cm  REAL NOT NULL DEFAULT 15.0,
    mqtt_status        TEXT NOT NULL DEFAULT 'offline',
    last_seen_at       TEXT NULL,
    created_at         TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS water_level_logs (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id             TEXT NOT NULL,
    seq_no                INTEGER NOT NULL,
    measured_at           TEXT NOT NULL,
    received_at           TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    latency_ms            INTEGER NULL,
    distance_cm           REAL NULL,
    water_depth_cm        REAL NULL,
    delta_depth_cm        REAL NULL,
    rate_cm_per_min       REAL NULL,
    rolling_mean_cm       REAL NULL,
    rolling_std_cm        REAL NULL,
    drainage_deviation    REAL NULL,
    sensor_status         TEXT NOT NULL DEFAULT 'ok',
    rssi                  INTEGER NULL,
    ai_anomaly_score      REAL NULL,
    ai_is_anomaly         INTEGER NOT NULL DEFAULT 0,
    threshold_is_anomaly  INTEGER NOT NULL DEFAULT 0,
    inspection_needed     INTEGER NOT NULL DEFAULT 0,
    status_label          TEXT NOT NULL DEFAULT 'NORMAL',
    data_source           TEXT NOT NULL DEFAULT 'live',
    FOREIGN KEY (device_id) REFERENCES devices(device_id),
    UNIQUE (device_id, seq_no, measured_at)
);

CREATE INDEX IF NOT EXISTS idx_logs_device_time
    ON water_level_logs (device_id, measured_at DESC);

CREATE TABLE IF NOT EXISTS alert_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       TEXT NOT NULL,
    log_id          INTEGER NULL,
    alert_type      TEXT NOT NULL,
    severity        TEXT NOT NULL,
    message         TEXT NOT NULL,
    ai_score        REAL NULL,
    water_depth_cm  REAL NULL,
    data_source     TEXT NOT NULL DEFAULT 'live',
    acknowledged    INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (device_id) REFERENCES devices(device_id),
    FOREIGN KEY (log_id) REFERENCES water_level_logs(id)
);

CREATE TABLE IF NOT EXISTS vision_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id       TEXT NOT NULL DEFAULT 'esp32-drain-01',
    detected_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    label           TEXT NOT NULL,
    category        TEXT NOT NULL DEFAULT 'OBJECT',
    confidence      REAL NOT NULL,
    object_count    INTEGER NOT NULL DEFAULT 1,
    bbox_json       TEXT NULL,
    inference_ms    REAL NULL,
    data_source     TEXT NOT NULL DEFAULT 'coral_tpu'
);

CREATE INDEX IF NOT EXISTS idx_vision_device_time
    ON vision_events (device_id, detected_at DESC);

INSERT OR IGNORE INTO devices (
    device_id, location_name, sensor_height_cm, warning_depth_cm, critical_depth_cm, mqtt_status
) VALUES (
    'esp32-drain-01', '삼척시 도로변 개방형 배수로 실험 모형 #1', 30.0, 10.0, 15.0, 'offline'
);
"""


class Database:
    def __init__(self, backend: Optional[str] = None):
        self.backend = (backend or Config.DB_BACKEND).lower()
        self._local = threading.local()
        if self.backend == "sqlite":
            Path(Config.SQLITE_PATH).parent.mkdir(parents=True, exist_ok=True)
            self._init_sqlite()
            self._ensure_data_source_columns()
            self._ensure_vision_table()
        elif self.backend == "mariadb":
            if pymysql is None:
                raise RuntimeError("PyMySQL이 설치되어 있지 않습니다. requirements.txt를 설치하세요.")
            try:
                self._ensure_data_source_columns()
                self._ensure_vision_table()
            except Exception:
                pass
        else:
            raise ValueError(f"지원하지 않는 DB_BACKEND: {self.backend}")

    def _init_sqlite(self) -> None:
        with self._connect() as conn:
            conn.executescript(SQLITE_SCHEMA)
            conn.commit()

    def _ensure_data_source_columns(self) -> None:
        """기존 DB 테이블에 data_source 컬럼이 없으면 안전하게 추가 (실측/모의 구분용)"""
        with self._connect() as conn:
            cur = conn.cursor()
            for table in ("water_level_logs", "alert_history"):
                try:
                    if self.backend == "sqlite":
                        cur.execute(f"PRAGMA table_info({table})")
                        cols = {row["name"] for row in cur.fetchall()}
                        if "data_source" not in cols:
                            cur.execute(f"ALTER TABLE {table} ADD COLUMN data_source TEXT NOT NULL DEFAULT 'live'")
                    else:
                        cur.execute(f"SHOW COLUMNS FROM {table} LIKE 'data_source'")
                        if not cur.fetchone():
                            cur.execute(f"ALTER TABLE {table} ADD COLUMN data_source VARCHAR(16) NOT NULL DEFAULT 'live'")
                except Exception:
                    pass
            conn.commit()

    def _ensure_vision_table(self) -> None:
        """기존 운영 DB에 vision_events 테이블이 없으면 안전하게 자동 생성"""
        with self._connect() as conn:
            cur = conn.cursor()
            if self.backend == "sqlite":
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vision_events (
                        id              INTEGER PRIMARY KEY AUTOINCREMENT,
                        device_id       TEXT NOT NULL DEFAULT 'esp32-drain-01',
                        detected_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                        label           TEXT NOT NULL,
                        category        TEXT NOT NULL DEFAULT 'OBJECT',
                        confidence      REAL NOT NULL,
                        object_count    INTEGER NOT NULL DEFAULT 1,
                        bbox_json       TEXT NULL,
                        inference_ms    REAL NULL,
                        data_source     TEXT NOT NULL DEFAULT 'coral_tpu'
                    )
                    """
                )
            else:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vision_events (
                        id              BIGINT AUTO_INCREMENT PRIMARY KEY,
                        device_id       VARCHAR(64) NOT NULL DEFAULT 'esp32-drain-01',
                        detected_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        label           VARCHAR(64) NOT NULL,
                        category        VARCHAR(32) NOT NULL DEFAULT 'OBJECT',
                        confidence      FLOAT NOT NULL,
                        object_count    INT NOT NULL DEFAULT 1,
                        bbox_json       TEXT NULL,
                        inference_ms    FLOAT NULL,
                        data_source     VARCHAR(16) NOT NULL DEFAULT 'coral_tpu',
                        INDEX idx_vision_device_time (device_id, detected_at DESC)
                    ) ENGINE=InnoDB
                    """
                )
            conn.commit()

    def _open_raw_connection(self):
        if self.backend == "sqlite":
            conn = sqlite3.connect(Config.SQLITE_PATH, timeout=15)
            conn.row_factory = sqlite3.Row
            return conn
        return pymysql.connect(
            host=Config.DB_HOST,
            port=Config.DB_PORT,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            database=Config.DB_NAME,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
        )

    @contextmanager
    def session(self):
        """한 요청/메시지 처리 단위에서 단일 DB 연결을 재사용"""
        if getattr(self._local, "conn", None) is not None:
            yield self._local.conn
            return
        conn = self._open_raw_connection()
        self._local.conn = conn
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._local.conn = None
            conn.close()

    @contextmanager
    def _connect(self):
        shared = getattr(self._local, "conn", None)
        if shared is not None:
            yield shared
            return
        conn = self._open_raw_connection()
        try:
            yield conn
        finally:
            conn.close()

    def _ph(self, sql: str) -> str:
        """MariaDB(%s) / SQLite(?) 플레이스홀더 자동 변환"""
        return sql.replace("%s", "?") if self.backend == "sqlite" else sql

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        if row is None:
            return {}
        d = dict(row)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.strftime("%Y-%m-%d %H:%M:%S")
        return d

    def ensure_device(self, device_id: str) -> Dict[str, Any]:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(self._ph("SELECT * FROM devices WHERE device_id = %s"), (device_id,))
            row = cur.fetchone()
            if row:
                return self._row_to_dict(row)
            default_names = {
                "esp32-drain-01": "삼척시 도로변 개방형 배수로 실험 모형 #1",
                "esp32-drain-02": "삼척시 도로변 개방형 배수로 실험 모형 #2",
            }
            loc_name = default_names.get(device_id, f"삼척시 배수로 센서 노드 ({device_id})")
            cur.execute(
                self._ph(
                    "INSERT INTO devices (device_id, location_name, sensor_height_cm, warning_depth_cm, critical_depth_cm, mqtt_status) "
                    "VALUES (%s, %s, %s, %s, %s, %s)"
                ),
                (device_id, loc_name, 30.0, 10.0, 15.0, "online"),
            )
            conn.commit()
            cur.execute(self._ph("SELECT * FROM devices WHERE device_id = %s"), (device_id,))
            return self._row_to_dict(cur.fetchone())

    def update_sensor_height(self, device_id: str, sensor_height_cm: float) -> Dict[str, Any]:
        """장치별 영점 조절(빈 물통 실측 거리를 기준 높이로 저장)"""
        height = round(float(sensor_height_cm), 2)
        self.ensure_device(device_id)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                self._ph("UPDATE devices SET sensor_height_cm = %s WHERE device_id = %s"),
                (height, device_id),
            )
            conn.commit()
        return self.get_device(device_id) or {"device_id": device_id, "sensor_height_cm": height}

    def update_device_status(self, device_id: str, mqtt_status: str, seen_at: Optional[str] = None) -> None:
        self.ensure_device(device_id)
        now_str = seen_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                self._ph("UPDATE devices SET mqtt_status = %s, last_seen_at = %s WHERE device_id = %s"),
                (mqtt_status, now_str, device_id),
            )
            conn.commit()

    def get_device(self, device_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(self._ph("SELECT * FROM devices WHERE device_id = %s"), (device_id,))
            row = cur.fetchone()
            return self._row_to_dict(row) if row else None

    def get_all_devices_summary(self) -> List[Dict[str, Any]]:
        """등록된 모든 장치와 각 장치의 최신 측정 로그 1건을 함께 조회"""
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM devices ORDER BY device_id ASC")
            devices = [self._row_to_dict(r) for r in cur.fetchall()]
            result: List[Dict[str, Any]] = []
            for dev in devices:
                cur.execute(
                    self._ph(
                        "SELECT * FROM water_level_logs WHERE device_id = %s "
                        "ORDER BY id DESC LIMIT 1"
                    ),
                    (dev["device_id"],),
                )
                latest_row = cur.fetchone()
                result.append(
                    {
                        "device": dev,
                        "latest": self._row_to_dict(latest_row) if latest_row else None,
                    }
                )
            return result

    def get_recent_logs(self, device_id: str, limit: int = 30) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                self._ph(
                    "SELECT * FROM water_level_logs WHERE device_id = %s "
                    "ORDER BY id DESC LIMIT %s"
                ),
                (device_id, limit),
            )
            rows = cur.fetchall()
            return [self._row_to_dict(r) for r in reversed(rows)]

    def insert_log(self, record: Dict[str, Any]) -> Optional[int]:
        cols = [
            "device_id", "seq_no", "measured_at", "received_at", "latency_ms",
            "distance_cm", "water_depth_cm", "delta_depth_cm", "rate_cm_per_min",
            "rolling_mean_cm", "rolling_std_cm", "drainage_deviation",
            "sensor_status", "rssi", "ai_anomaly_score", "ai_is_anomaly",
            "threshold_is_anomaly", "inspection_needed", "status_label", "data_source",
        ]
        placeholders = ", ".join(["%s"] * len(cols))
        sql = f"INSERT INTO water_level_logs ({', '.join(cols)}) VALUES ({placeholders})"
        values = tuple(record.get(c, "live" if c == "data_source" else None) for c in cols)
        try:
            with self._connect() as conn:
                cur = conn.cursor()
                cur.execute(self._ph(sql), values)
                conn.commit()
                return int(cur.lastrowid)
        except Exception as exc:
            # 중복 (device_id, seq_no, measured_at) 방지
            if "UNIQUE" in str(exc).upper() or "DUPLICATE" in str(exc).upper():
                return None
            raise

    def insert_alert(
        self,
        device_id: str,
        log_id: Optional[int],
        alert_type: str,
        severity: str,
        message: str,
        ai_score: Optional[float],
        water_depth_cm: Optional[float],
        data_source: str = "live",
    ) -> int:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                self._ph(
                    "INSERT INTO alert_history "
                    "(device_id, log_id, alert_type, severity, message, ai_score, water_depth_cm, data_source) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                ),
                (device_id, log_id, alert_type, severity, message, ai_score, water_depth_cm, data_source),
            )
            conn.commit()
            return int(cur.lastrowid)

    def has_recent_alert(
        self,
        device_id: str,
        alert_type: str,
        cooldown_sec: float,
        now: Optional[datetime] = None,
        severity: Optional[str] = None,
    ) -> bool:
        """멀티 프로세스·재시작 환경에서도 일관된 경고 쿨다운 판단 (CRITICAL 상향 전환은 즉시 허용)"""
        if cooldown_sec <= 0:
            return False
        ref = now or datetime.now()
        cutoff_str = (ref - timedelta(seconds=cooldown_sec)).strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.cursor()
            if severity == "CRITICAL":
                cur.execute(
                    self._ph(
                        "SELECT 1 FROM alert_history "
                        "WHERE device_id = %s AND alert_type = %s AND severity = 'CRITICAL' AND created_at >= %s "
                        "LIMIT 1"
                    ),
                    (device_id, alert_type, cutoff_str),
                )
            else:
                cur.execute(
                    self._ph(
                        "SELECT 1 FROM alert_history "
                        "WHERE device_id = %s AND alert_type = %s AND created_at >= %s "
                        "LIMIT 1"
                    ),
                    (device_id, alert_type, cutoff_str),
                )
            return cur.fetchone() is not None

    def get_alerts(self, device_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            cur = conn.cursor()
            if device_id:
                cur.execute(
                    self._ph("SELECT * FROM alert_history WHERE device_id = %s ORDER BY id DESC LIMIT %s"),
                    (device_id, limit),
                )
            else:
                cur.execute(self._ph("SELECT * FROM alert_history ORDER BY id DESC LIMIT %s"), (limit,))
            return [self._row_to_dict(r) for r in cur.fetchall()]

    def acknowledge_alert(self, alert_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(self._ph("UPDATE alert_history SET acknowledged = 1 WHERE id = %s"), (alert_id,))
            conn.commit()
            return cur.rowcount > 0

    def get_comparison_stats(self, device_id: str) -> Dict[str, Any]:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                self._ph(
                    "SELECT "
                    "COUNT(*) AS total_logs, "
                    "SUM(CASE WHEN sensor_status = 'ok' AND ai_is_anomaly = 1 THEN 1 ELSE 0 END) AS ai_anomalies, "
                    "SUM(CASE WHEN sensor_status = 'ok' AND threshold_is_anomaly = 1 THEN 1 ELSE 0 END) AS threshold_anomalies, "
                    "SUM(CASE WHEN sensor_status = 'ok' AND ai_is_anomaly = 1 AND threshold_is_anomaly = 0 THEN 1 ELSE 0 END) AS ai_only_caught, "
                    "SUM(CASE WHEN sensor_status != 'ok' THEN 1 ELSE 0 END) AS sensor_errors, "
                    "AVG(latency_ms) AS avg_latency_ms "
                    "FROM water_level_logs WHERE device_id = %s"
                ),
                (device_id,),
            )
            row = self._row_to_dict(cur.fetchone())
            return {
                "total_logs": int(row.get("total_logs") or 0),
                "ai_anomalies": int(row.get("ai_anomalies") or 0),
                "threshold_anomalies": int(row.get("threshold_anomalies") or 0),
                "ai_only_caught": int(row.get("ai_only_caught") or 0),
                "sensor_errors": int(row.get("sensor_errors") or 0),
                "avg_latency_ms": round(float(row.get("avg_latency_ms") or 0.0), 1),
            }

    def clear_test_data(self, device_id: Optional[str] = None) -> Dict[str, int]:
        """모의 테스트(data_source='mock') 로그 및 경고만 선별 삭제하여 실측(live) 기록 보호"""
        with self._connect() as conn:
            cur = conn.cursor()
            if device_id:
                cur.execute(
                    self._ph("DELETE FROM alert_history WHERE device_id = %s AND data_source = 'mock'"),
                    (device_id,),
                )
                deleted_alerts = cur.rowcount
                cur.execute(
                    self._ph("DELETE FROM water_level_logs WHERE device_id = %s AND data_source = 'mock'"),
                    (device_id,),
                )
                deleted_logs = cur.rowcount
            else:
                cur.execute("DELETE FROM alert_history WHERE data_source = 'mock'")
                deleted_alerts = cur.rowcount
                cur.execute("DELETE FROM water_level_logs WHERE data_source = 'mock'")
                deleted_logs = cur.rowcount
            conn.commit()
            return {"deleted_logs": int(deleted_logs), "deleted_alerts": int(deleted_alerts)}

    def insert_vision_event(
        self,
        device_id: str,
        label: str,
        category: str,
        confidence: float,
        object_count: int = 1,
        bbox_json: Optional[str] = None,
        inference_ms: Optional[float] = None,
        data_source: str = "coral_tpu",
        detected_at: Optional[str] = None,
    ) -> int:
        ts = detected_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                self._ph(
                    "INSERT INTO vision_events "
                    "(device_id, detected_at, label, category, confidence, object_count, bbox_json, inference_ms, data_source) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                ),
                (
                    device_id,
                    ts,
                    label[:64],
                    category[:32],
                    round(float(confidence), 4),
                    max(1, int(object_count)),
                    bbox_json,
                    round(float(inference_ms), 2) if inference_ms is not None else None,
                    data_source[:16],
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_recent_vision_events(
        self, device_id: Optional[str] = None, limit: int = 20
    ) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            cur = conn.cursor()
            if device_id:
                cur.execute(
                    self._ph(
                        "SELECT * FROM vision_events WHERE device_id = %s ORDER BY id DESC LIMIT %s"
                    ),
                    (device_id, limit),
                )
            else:
                cur.execute(
                    self._ph("SELECT * FROM vision_events ORDER BY id DESC LIMIT %s"),
                    (limit,),
                )
            return [self._row_to_dict(r) for r in cur.fetchall()]

    def get_vision_summary(self, device_id: Optional[str] = None) -> Dict[str, Any]:
        with self._connect() as conn:
            cur = conn.cursor()
            where = "WHERE device_id = %s" if device_id else ""
            params = (device_id,) if device_id else ()
            cur.execute(
                self._ph(
                    f"SELECT "
                    f"COUNT(*) AS total_events, "
                    f"SUM(CASE WHEN category = 'DEBRIS' THEN 1 ELSE 0 END) AS debris_events, "
                    f"SUM(CASE WHEN category = 'PERSON' THEN 1 ELSE 0 END) AS person_events, "
                    f"AVG(inference_ms) AS avg_inference_ms "
                    f"FROM vision_events {where}"
                ),
                params,
            )
            row = self._row_to_dict(cur.fetchone())
            return {
                "total_events": int(row.get("total_events") or 0),
                "debris_events": int(row.get("debris_events") or 0),
                "person_events": int(row.get("person_events") or 0),
                "avg_inference_ms": round(float(row.get("avg_inference_ms") or 0.0), 1),
            }
