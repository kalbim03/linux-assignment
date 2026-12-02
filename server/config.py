import json
import os
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    DB_BACKEND = os.getenv("DB_BACKEND", "sqlite").lower()
    SQLITE_PATH = str(BASE_DIR / os.getenv("SQLITE_PATH", "data/samcheok_dss.db"))

    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_USER = os.getenv("DB_USER", "dss_user")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "dss_password_change_me")
    DB_NAME = os.getenv("DB_NAME", "samcheok_dss")

    MQTT_HOST = os.getenv("MQTT_HOST", "127.0.0.1")
    MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
    MQTT_USERNAME = os.getenv("MQTT_USERNAME", "")
    MQTT_PASSWORD = os.getenv("MQTT_PASSWORD", "")
    MQTT_TOPIC_DATA = os.getenv("MQTT_TOPIC_DATA", "samcheok/drainage/+/data")
    MQTT_TOPIC_STATUS = os.getenv("MQTT_TOPIC_STATUS", "samcheok/drainage/+/status")
    MQTT_TOPIC_CONTROL = os.getenv("MQTT_TOPIC_CONTROL", "samcheok/drainage/_control/testmode")

    MODEL_PATH = str(BASE_DIR / os.getenv("MODEL_PATH", "models/isolation_forest.joblib"))
    TEST_MODE_FILE = str(BASE_DIR / os.getenv("TEST_MODE_FILE", "data/test_mode.json"))
    DEFAULT_DEVICE_ID = os.getenv("DEFAULT_DEVICE_ID", "esp32-drain-01")

    FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
    FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
    FLASK_DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"


def is_test_mode_enabled() -> bool:
    """모의 테스트 모드 활성 여부 조회 (활성 시 실제 ESP32 수신 무시, dss-sim 모의 데이터만 처리)"""
    path = Path(Config.TEST_MODE_FILE)
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return bool(data.get("enabled", False))
    except Exception:
        return False


def set_test_mode(enabled: bool) -> dict:
    """모의 테스트 모드 상태 저장"""
    path = Path(Config.TEST_MODE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "enabled": bool(enabled),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state
