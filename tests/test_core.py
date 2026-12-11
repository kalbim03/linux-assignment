"""
핵심 비즈니스 로직 단위 테스트 (unittest / pytest 공용)
실행: python -m unittest discover -s tests -v
"""
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest

from server.ai_model import DrainageAnomalyDetector
from server.app import app
from server.config import Config, is_test_mode_enabled, set_test_mode
from server.db import Database
from server.processor import DrainageProcessor


class TestDrainageCore(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.orig_sqlite = Config.SQLITE_PATH
        self.orig_model = Config.MODEL_PATH
        self.orig_testmode = Config.TEST_MODE_FILE
        self.orig_ttl = Config.TEST_MODE_TTL_MINUTES

        Config.SQLITE_PATH = str(Path(self.tmpdir.name) / "test.db")
        Config.MODEL_PATH = str(Path(self.tmpdir.name) / "iforest.joblib")
        Config.TEST_MODE_FILE = str(Path(self.tmpdir.name) / "test_mode.json")

        self.db = Database(backend="sqlite")
        self.detector = DrainageAnomalyDetector(model_path=Config.MODEL_PATH)
        self.processor = DrainageProcessor(self.db, self.detector)

    def tearDown(self):
        Config.SQLITE_PATH = self.orig_sqlite
        Config.MODEL_PATH = self.orig_model
        Config.TEST_MODE_FILE = self.orig_testmode
        Config.TEST_MODE_TTL_MINUTES = self.orig_ttl
        self.tmpdir.cleanup()

    def test_sensor_error_not_counted_as_ai_anomaly(self):
        """#2: 센서 오류(SENSOR_ERROR)가 AI 탐지 건수(ai_only_caught)에 집계되지 않아야 함"""
        rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 1,
                "measured_at": "2026-12-02 15:00:00",
                "sensor_status": "timeout",
                "distance_cm": None,
                "water_depth_cm": None,
            }
        )
        self.assertEqual(rec["status_label"], "SENSOR_ERROR")
        self.assertEqual(rec["ai_is_anomaly"], 0)
        stats = self.db.get_comparison_stats("esp32-drain-01")
        self.assertEqual(stats["sensor_errors"], 1)
        self.assertEqual(stats["ai_anomalies"], 0)
        self.assertEqual(stats["ai_only_caught"], 0)

    def test_actual_interval_used_for_rate_calculation(self):
        """#5: 직전 측정과 60초 간격이면 5초 고정이 아닌 실제 60초 기준으로 상승 속도 계산"""
        self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 10,
                "measured_at": "2026-12-02 15:00:00",
                "sensor_status": "ok",
                "water_depth_cm": 3.0,
            }
        )
        rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 11,
                "measured_at": "2026-12-02 15:01:00",
                "sensor_status": "ok",
                "water_depth_cm": 4.5,
            }
        )
        # 60초 동안 +1.5cm -> 1.5 cm/min (5초 고정 버그였다면 18.0 cm/min으로 왜곡)
        self.assertAlmostEqual(rec["rate_cm_per_min"], 1.5, places=2)

    def test_distance_cm_uses_db_sensor_height(self):
        """#8: distance_cm 전달 시 DB의 sensor_height_cm(30cm)을 단일 기준으로 수심 계산"""
        rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 20,
                "measured_at": "2026-12-02 15:05:00",
                "sensor_status": "ok",
                "distance_cm": 18.5,
                "water_depth_cm": 99.9,  # 펌웨어 값이 어긋나도 DB 기준(30 - 18.5 = 11.5) 우선
            }
        )
        self.assertAlmostEqual(rec["water_depth_cm"], 11.5, places=2)

    def test_mode_auto_expires_after_ttl(self):
        """#4: 테스트 모드가 TTL(30분) 경과 시 자동 해제되어야 함"""
        set_test_mode(True)
        self.assertTrue(is_test_mode_enabled())

        # 31분 전 타임스탬프로 변조
        expired_time = (datetime.now() - timedelta(minutes=31)).strftime("%Y-%m-%d %H:%M:%S")
        Path(Config.TEST_MODE_FILE).write_text(
            json.dumps({"enabled": True, "updated_at": expired_time}),
            encoding="utf-8",
        )
        self.assertFalse(is_test_mode_enabled())

    def test_api_invalid_limit_does_not_500(self):
        """사소: /api/logs, /api/alerts에 비숫자 limit 전달 시 500 대신 200 반환"""
        client = app.test_client()
        r1 = client.get("/api/logs?limit=notanumber")
        r2 = client.get("/api/alerts?limit=-5")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)

    def test_alert_cooldown_prevents_spam(self):
        """동일 장치·동일 유형 경고가 쿨다운(15초) 이내 연속 발생 시 1건만 저장"""
        for seq in (101, 102, 103):
            self.processor.process_payload(
                {
                    "device_id": "esp32-drain-01",
                    "seq_no": seq,
                    "measured_at": f"2026-12-10 18:00:0{seq - 100}",
                    "sensor_status": "timeout",
                    "distance_cm": None,
                    "water_depth_cm": None,
                }
            )
        alerts = self.db.get_alerts(device_id="esp32-drain-01", limit=10)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["alert_type"], "SENSOR_ERROR")

    def test_xss_sensor_status_sanitized(self):
        """H1: 외부 입력 sensor_status에 스크립트 주입 시 화이트리스트로 차단"""
        rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 201,
                "measured_at": "2026-12-11 15:00:00",
                "sensor_status": "<img src=x onerror=alert(1)>",
                "water_depth_cm": None,
            }
        )
        self.assertEqual(rec["sensor_status"], "invalid")
        alerts = self.db.get_alerts(device_id="esp32-drain-01", limit=5)
        self.assertTrue(alerts)
        self.assertNotIn("<img", alerts[0]["message"])

    def test_malformed_payload_types_do_not_crash(self):
        """H2: 비숫자 문자열 payload에도 크래시 없이 SENSOR_ERROR로 안전 처리"""
        rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": "not-an-int",
                "measured_at": "bad-date",
                "sensor_status": "ok",
                "water_depth_cm": "abc",
                "distance_cm": "xyz",
                "rssi": "bad",
            }
        )
        self.assertEqual(rec["status_label"], "SENSOR_ERROR")
        self.assertIsInstance(rec["seq_no"], int)

    def test_alert_cooldown_shared_across_processors(self):
        """M4: 별도 프로세서(워커) 인스턴스 간에도 DB 기반 15초 경고 쿨다운 공유"""
        p2 = DrainageProcessor(self.db, self.detector, alert_cooldown_sec=15.0)
        self.processor.process_payload(
            {
                "device_id": "esp32-drain-02",
                "seq_no": 301,
                "measured_at": "2026-12-11 15:10:00",
                "sensor_status": "timeout",
                "water_depth_cm": None,
            }
        )
        p2.process_payload(
            {
                "device_id": "esp32-drain-02",
                "seq_no": 302,
                "measured_at": "2026-12-11 15:10:02",
                "sensor_status": "timeout",
                "water_depth_cm": None,
            }
        )
        alerts = self.db.get_alerts(device_id="esp32-drain-02", limit=10)
        self.assertEqual(len(alerts), 1)


if __name__ == "__main__":
    unittest.main()
