"""
핵심 비즈니스 로직 단위 테스트 (unittest / pytest 공용)
실행: python -m unittest discover -s tests -v
"""
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import time
import unittest

from server.ai_model import DrainageAnomalyDetector
from server.app import app
from server.config import Config, is_test_mode_enabled, set_test_mode
from server.db import Database
from server.mqtt_collector import handle_mqtt_message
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

    def test_mqtt_handle_non_dict_and_bad_json_does_not_crash(self):
        """H2: JSON 배열/숫자/깨진 바이트 수신 시 예외 전파 없이 안전 무시"""
        for bad in (b"[1, 2, 3]", b"12345", b"{broken json", b'{"device_id":"<script>"}'):
            res = handle_mqtt_message(
                "samcheok/drainage/esp32-drain-01/data",
                bad,
                self.db,
                self.processor,
            )
            self.assertIsNone(res)

    def test_mqtt_retained_offline_does_not_duplicate_alert(self):
        """M5: 수집기 재시작 시 retained offline 재수신으로 MQTT_OFFLINE 경고 중복 금지"""
        self.db.update_device_status("esp32-drain-01", "online")
        payload = json.dumps({"device_id": "esp32-drain-01", "status": "offline"}).encode("utf-8")
        # 1) retained=True 메시지는 상태만 갱신하고 경고 미생성
        handle_mqtt_message("samcheok/drainage/esp32-drain-01/status", payload, self.db, self.processor, retain=True)
        self.assertEqual(len(self.db.get_alerts(device_id="esp32-drain-01")), 0)

        # 2) online -> offline 실제 전환 시 1건만 생성, 연속 offline에는 중복 미생성
        self.db.update_device_status("esp32-drain-01", "online")
        handle_mqtt_message("samcheok/drainage/esp32-drain-01/status", payload, self.db, self.processor, retain=False)
        handle_mqtt_message("samcheok/drainage/esp32-drain-01/status", payload, self.db, self.processor, retain=False)
        alerts = self.db.get_alerts(device_id="esp32-drain-01")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["alert_type"], "MQTT_OFFLINE")

    def test_api_token_protects_write_endpoints(self):
        """H3: API_TOKEN 설정 시 X-API-Token 없는 POST 요청은 401 차단"""
        orig_token = Config.API_TOKEN
        try:
            Config.API_TOKEN = "secret-demo-token"
            client = app.test_client()
            r_unauth = client.post("/api/simulate", json={"scenario": "normal"})
            self.assertEqual(r_unauth.status_code, 401)
            r_ack_unauth = client.post("/api/alerts/1/ack")
            self.assertEqual(r_ack_unauth.status_code, 401)
            r_auth = client.post(
                "/api/alerts/99999/ack",
                headers={"X-API-Token": "secret-demo-token"},
            )
            self.assertEqual(r_auth.status_code, 200)
        finally:
            Config.API_TOKEN = orig_token

    def test_latency_ms_uses_measured_ts_ms(self):
        """M6: measured_ts_ms 전달 시 초 단위 오차 없이 밀리초 단위 지연시간 계산"""
        ts_ms = int(time.time() * 1000) - 250
        rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 401,
                "measured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "measured_ts_ms": ts_ms,
                "sensor_status": "ok",
                "water_depth_cm": 3.0,
            }
        )
        self.assertGreaterEqual(rec["latency_ms"], 150)
        self.assertLess(rec["latency_ms"], 2000)

    def test_single_second_sensor_spike_does_not_trigger_ai_anomaly(self):
        """단발성 1초 센서 스파이크(예: 2.0 -> 5.5 -> 2.0)에는 EMA 스무딩으로 AI 오탐 억제"""
        base_dt = datetime(2026, 12, 11, 16, 0, 0)
        # 정상 3회 누적
        for idx, depth in enumerate((2.0, 2.1, 2.0)):
            self.processor.process_payload(
                {
                    "device_id": "esp32-drain-01",
                    "seq_no": 500 + idx,
                    "measured_at": (base_dt + timedelta(seconds=idx)).strftime("%Y-%m-%d %H:%M:%S"),
                    "sensor_status": "ok",
                    "water_depth_cm": depth,
                }
            )
        # 1초 단발성 스파이크 (+3.5cm 튀었다가 바로 복귀)
        spike_rec = self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 503,
                "measured_at": (base_dt + timedelta(seconds=3)).strftime("%Y-%m-%d %H:%M:%S"),
                "sensor_status": "ok",
                "water_depth_cm": 5.5,
            }
        )
        self.assertEqual(spike_rec["ai_is_anomaly"], 0)
        self.assertLess(spike_rec["ai_anomaly_score"], 65.0)

        # 반면 지속되는 실제 급상승(3초 연속 급증)은 확실히 AI 이상 탐지
        sustained = None
        for offset, depth in ((4, 9.5), (5, 13.8), (6, 17.5)):
            sustained = self.processor.process_payload(
                {
                    "device_id": "esp32-drain-01",
                    "seq_no": 500 + offset,
                    "measured_at": (base_dt + timedelta(seconds=offset)).strftime("%Y-%m-%d %H:%M:%S"),
                    "sensor_status": "ok",
                    "water_depth_cm": depth,
                }
            )
        assert sustained is not None
        self.assertEqual(sustained["ai_is_anomaly"], 1)
        self.assertGreaterEqual(sustained["ai_anomaly_score"], 65.0)

    def test_large_single_spike_0_to_20_to_0_does_not_pollute_ai_window(self):
        """0 -> 0 -> 0 -> 20.0 -> 0 -> 0 -> 0 단발 20cm 스파이크 시 AI 점수가 전 구간 65점 미만 유지"""
        base_dt = datetime(2026, 12, 11, 16, 15, 0)
        seq_depths = [0.0, 0.0, 0.0, 20.0, 0.0, 0.0, 0.0]
        scores = []
        for idx, depth in enumerate(seq_depths):
            rec = self.processor.process_payload(
                {
                    "device_id": "esp32-drain-02",
                    "seq_no": 600 + idx,
                    "measured_at": (base_dt + timedelta(seconds=idx)).strftime("%Y-%m-%d %H:%M:%S"),
                    "sensor_status": "ok",
                    "water_depth_cm": depth,
                }
            )
            scores.append((depth, rec["ai_anomaly_score"], rec["status_label"]))
            self.assertEqual(rec["ai_is_anomaly"], 0, f"spike polluted step {idx}: {scores}")
            self.assertLess(rec["ai_anomaly_score"], 50.0, f"score jumped too high at step {idx}: {scores}")

    def test_reset_preserves_live_sensor_records(self):
        """P1-1: clear_test_data()는 mock 기록만 삭제하고 실측(live) 로그와 경고는 보존"""
        self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 701,
                "measured_at": "2026-12-11 16:20:00",
                "sensor_status": "timeout",
                "water_depth_cm": None,
            }
        )
        self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 702,
                "measured_at": "2026-12-11 16:20:20",
                "sensor_status": "ok",
                "water_depth_cm": 16.0,
                "source": "mock",
            }
        )
        res = self.db.clear_test_data("esp32-drain-01")
        self.assertEqual(res["deleted_logs"], 1)
        remaining_logs = self.db.get_recent_logs("esp32-drain-01", limit=10)
        self.assertEqual(len(remaining_logs), 1)
        self.assertEqual(remaining_logs[0]["seq_no"], 701)
        remaining_alerts = self.db.get_alerts("esp32-drain-01", limit=10)
        self.assertEqual(len(remaining_alerts), 1)
        self.assertEqual(remaining_alerts[0]["alert_type"], "SENSOR_ERROR")

    def test_warning_to_critical_escalation_bypasses_cooldown(self):
        """P1-2: 15초 이내 WARNING -> CRITICAL 상향 전환은 쿨다운을 건너뛰고 CRITICAL 경고 기록"""
        now_dt = datetime.now()
        # 1) WARNING 수위 (11cm >= 10cm, < 15cm)
        self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 801,
                "measured_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "sensor_status": "ok",
                "water_depth_cm": 11.0,
            }
        )
        # 2) 직후 CRITICAL 수위 (16cm >= 15cm, 2회 연속으로 3점 중앙값 통과)
        for offset in (1, 2):
            self.processor.process_payload(
                {
                    "device_id": "esp32-drain-01",
                    "seq_no": 801 + offset,
                    "measured_at": (now_dt + timedelta(seconds=offset)).strftime("%Y-%m-%d %H:%M:%S"),
                    "sensor_status": "ok",
                    "water_depth_cm": 16.0,
                }
            )
        # 3) 같은 CRITICAL 반복은 쿨다운으로 1건만 유지
        self.processor.process_payload(
            {
                "device_id": "esp32-drain-01",
                "seq_no": 804,
                "measured_at": (now_dt + timedelta(seconds=3)).strftime("%Y-%m-%d %H:%M:%S"),
                "sensor_status": "ok",
                "water_depth_cm": 16.5,
            }
        )
        alerts = self.db.get_alerts("esp32-drain-01", limit=10)
        crit_alerts = [a for a in alerts if a["alert_type"] == "THRESHOLD" and a["severity"] == "CRITICAL"]
        self.assertEqual(len(crit_alerts), 1)

    def test_expired_retained_testmode_does_not_reenable(self):
        """P1-3: 만료된 updated_at을 가진 retained MQTT 테스트모드 ON 메시지는 재활성화되지 않음"""
        from server.mqtt_collector import handle_mqtt_message

        expired_str = (datetime.now() - timedelta(minutes=Config.TEST_MODE_TTL_MINUTES + 5)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        raw = json.dumps({"enabled": True, "updated_at": expired_str}).encode("utf-8")
        handle_mqtt_message(
            topic=Config.MQTT_TOPIC_CONTROL,
            raw_payload=raw,
            retain=True,
            db=self.db,
            processor=self.processor,
        )
        self.assertFalse(is_test_mode_enabled())

    def test_zero_point_calibration_api(self):
        """장치별 영점 조절: 빈 물통 실측 거리(27.4cm)를 기준 높이로 저장하면 이후 수심 0.0cm"""
        from server import app as app_mod

        orig_db = app_mod.db
        app_mod.db = self.db
        try:
            for i in range(3):
                self.processor.process_payload(
                    {
                        "device_id": "esp32-drain-02",
                        "seq_no": 900 + i,
                        "measured_at": f"2026-12-11 16:50:0{i}",
                        "sensor_status": "ok",
                        "distance_cm": 27.4,
                    }
                )
            client = app.test_client()
            resp = client.post("/api/devices/esp32-drain-02/calibrate", json={})
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data["ok"])
            self.assertAlmostEqual(data["sensor_height_cm"], 27.4, places=2)

            after = self.processor.process_payload(
                {
                    "device_id": "esp32-drain-02",
                    "seq_no": 910,
                    "measured_at": "2026-12-11 16:50:10",
                    "sensor_status": "ok",
                    "distance_cm": 27.4,
                }
            )
            self.assertAlmostEqual(after["water_depth_cm"], 0.0, places=2)
        finally:
            app_mod.db = orig_db

    def test_alert_snapshot_endpoint_and_flag(self):
        """경고 자동 캡처 스냅샷 저장 시 /api/alerts has_snapshot=True 및 JPEG 반환 확인"""
        from server import app as app_mod
        from server import camera_capture

        orig_db = app_mod.db
        orig_dir = camera_capture.CAPTURE_DIR
        app_mod.db = self.db
        camera_capture.CAPTURE_DIR = Path(self.tmpdir.name) / "captures"
        try:
            aid = self.db.insert_alert(
                device_id="esp32-drain-01",
                log_id=None,
                alert_type="THRESHOLD",
                severity="CRITICAL",
                message="위험 수위 테스트",
                ai_score=85.0,
                water_depth_cm=16.0,
            )
            camera_capture.CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
            (camera_capture.CAPTURE_DIR / f"alert_{aid}.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 600)

            client = app.test_client()
            r_list = client.get("/api/alerts?device_id=esp32-drain-01&limit=5")
            self.assertEqual(r_list.status_code, 200)
            alerts = r_list.get_json()["alerts"]
            self.assertTrue(alerts[0]["has_snapshot"])

            r_img = client.get(f"/api/alerts/{aid}/snapshot")
            self.assertEqual(r_img.status_code, 200)
            self.assertEqual(r_img.mimetype, "image/jpeg")
        finally:
            app_mod.db = orig_db
            camera_capture.CAPTURE_DIR = orig_dir


if __name__ == "__main__":
    unittest.main()
