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
    MQTT_TOPIC_VISION = os.getenv("MQTT_TOPIC_VISION", "samcheok/drainage/+/vision")
    MQTT_TOPIC_CONTROL = os.getenv("MQTT_TOPIC_CONTROL", "samcheok/drainage/_control/testmode")

    MODEL_PATH = str(BASE_DIR / os.getenv("MODEL_PATH", "models/isolation_forest.joblib"))
    TEST_MODE_FILE = str(BASE_DIR / os.getenv("TEST_MODE_FILE", "data/test_mode.json"))
    TEST_MODE_TTL_MINUTES = int(os.getenv("TEST_MODE_TTL_MINUTES", "30"))
    DEFAULT_DEVICE_ID = os.getenv("DEFAULT_DEVICE_ID", "esp32-drain-01")

    FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
    FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
    FLASK_DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    API_TOKEN = os.getenv("API_TOKEN", "")
    CORAL_CAMERA_URL = os.getenv("CORAL_CAMERA_URL", "http://wishful-yarn.local:8090").rstrip("/")


def is_test_mode_enabled() -> bool:
    """모의 테스트 모드 활성 여부 조회 (TTL 경과 시 자동 해제하여 실센서 누락 방지)"""
    path = Path(Config.TEST_MODE_FILE)
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not bool(data.get("enabled", False)):
            return False
        updated_str = data.get("updated_at")
        if updated_str and Config.TEST_MODE_TTL_MINUTES > 0:
            updated_dt = datetime.strptime(updated_str, "%Y-%m-%d %H:%M:%S")
            if (datetime.now() - updated_dt).total_seconds() > Config.TEST_MODE_TTL_MINUTES * 60:
                set_test_mode(False)
                return False
        return True
    except Exception:
        return False


def set_test_mode(enabled: bool, updated_at: str | None = None) -> dict:
    """모의 테스트 모드 상태 저장 (retained 제어 메시지의 원래 updated_at 보존 및 만료 시 재활성화 차단)"""
    path = Path(Config.TEST_MODE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    ts_str = updated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    final_enabled = bool(enabled)
    if final_enabled and updated_at and Config.TEST_MODE_TTL_MINUTES > 0:
        try:
            updated_dt = datetime.strptime(updated_at, "%Y-%m-%d %H:%M:%S")
            if (datetime.now() - updated_dt).total_seconds() > Config.TEST_MODE_TTL_MINUTES * 60:
                final_enabled = False
                ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    state = {
        "enabled": final_enabled,
        "updated_at": ts_str,
    }
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state
