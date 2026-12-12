"""
배수로 #1 경고 발생 시 Coral Dev Board 현장 스냅샷 자동 캡처 모듈
- 비동기 백그라운드 스레드로 실행되어 MQTT 수집기 및 웹 서버 응답을 지연시키지 않음
- 최근 MAX_CAPTURE_FILES(100장)만 보관하여 SD카드 용량 보호
"""
from datetime import datetime
import logging
from pathlib import Path
import socket
import threading
import time
from typing import Dict, List, Optional, Set
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen

from server.config import BASE_DIR, Config

logger = logging.getLogger("camera_capture")

CAPTURE_DIR = BASE_DIR / "data" / "captures"
MAX_CAPTURE_FILES = 100
_RESOLVE_CACHE: Dict[str, object] = {"ts": 0.0, "base": ""}


def get_capture_dir() -> Path:
    return CAPTURE_DIR


def _resolve_camera_url() -> str:
    base = Config.CORAL_CAMERA_URL
    if not base:
        return ""
    now_t = time.monotonic()
    if float(_RESOLVE_CACHE["ts"]) > 0 and (now_t - float(_RESOLVE_CACHE["ts"])) < 15.0:
        return str(_RESOLVE_CACHE["base"])
    parsed = urlparse(base)
    host = parsed.hostname
    if not host:
        _RESOLVE_CACHE.update({"ts": now_t, "base": base})
        return base
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    resolved = ""
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        if infos:
            resolved = f"{parsed.scheme}://{infos[0][4][0]}:{port}"
    except OSError:
        resolved = ""
    _RESOLVE_CACHE.update({"ts": now_t, "base": resolved})
    return resolved


def _prune_old_captures(cap_dir: Path) -> None:
    try:
        files = sorted(cap_dir.glob("alert_*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[MAX_CAPTURE_FILES:]:
            old.unlink(missing_ok=True)
    except Exception:
        pass


def get_alert_snapshot_path(alert_id: int) -> Optional[Path]:
    p = get_capture_dir() / f"alert_{int(alert_id)}.jpg"
    return p if p.is_file() else None


def list_alert_snapshot_ids() -> Set[int]:
    cap_dir = get_capture_dir()
    if not cap_dir.is_dir():
        return set()
    ids: Set[int] = set()
    for p in cap_dir.glob("alert_*.jpg"):
        stem = p.stem
        try:
            ids.add(int(stem.split("_", 1)[1]))
        except (IndexError, ValueError):
            continue
    return ids


def list_recent_captures(limit: int = 30) -> List[Dict[str, object]]:
    cap_dir = get_capture_dir()
    if not cap_dir.is_dir():
        return []
    files = sorted(cap_dir.glob("alert_*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    out: List[Dict[str, object]] = []
    for p in files:
        try:
            aid = int(p.stem.split("_", 1)[1])
            st = p.stat()
            out.append(
                {
                    "alert_id": aid,
                    "filename": p.name,
                    "url": f"/api/alerts/{aid}/snapshot",
                    "size_bytes": st.st_size,
                    "captured_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
        except Exception:
            continue
    return out


def capture_alert_snapshot_async(alert_id: int, device_id: str) -> None:
    """배수로 #1(esp32-drain-01) 경고 발생 시 Coral 스냅샷을 백그라운드로 자동 저장"""
    if not alert_id or device_id != "esp32-drain-01":
        return
    if not Config.CORAL_CAMERA_URL:
        return

    def _worker():
        base = _resolve_camera_url()
        if not base:
            return
        try:
            with urlopen(f"{base}/snapshot", timeout=2.5) as resp:
                data = resp.read()
            if not data or len(data) < 512 or not data.startswith(b"\xff\xd8"):
                return
            cap_dir = get_capture_dir()
            cap_dir.mkdir(parents=True, exist_ok=True)
            target = cap_dir / f"alert_{int(alert_id)}.jpg"
            target.write_bytes(data)
            _prune_old_captures(cap_dir)
            logger.info("[CAPTURE] 경고 #%s 자동 스냅샷 저장 완료 (%d bytes)", alert_id, len(data))
        except (URLError, TimeoutError, OSError) as exc:
            logger.debug("[CAPTURE] 경고 #%s 스냅샷 생략 (카메라 오프라인): %s", alert_id, exc)
        except Exception as exc:
            logger.warning("[CAPTURE] 경고 #%s 스냅샷 저장 오류: %s", alert_id, exc)

    threading.Thread(target=_worker, daemon=True, name=f"alert-cap-{alert_id}").start()
