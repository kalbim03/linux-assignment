#!/usr/bin/env bash
# ==============================================================================
# Raspberry Pi 4 (Ubuntu) 운영·통합 증빙 일괄 검증 스크립트
# 루브릭 Ubuntu 운영(15점) / MQTT(10점) / DB(10점) / Flask(10점) 증빙 캡처용
# 실행 방법: sudo bash deploy/verify_ubuntu.sh
# ==============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${PROJECT_DIR}/.env"

echo "======================================================================"
echo " [1] Ubuntu 시스템 및 네트워크 정보"
echo "======================================================================"
lsb_release -ds 2>/dev/null || cat /etc/os-release | grep PRETTY_NAME
uname -a
echo "IP 주소: $(hostname -I)"
echo "부팅 시각: $(uptime -s)"

echo ""
echo "======================================================================"
echo " [2] 방화벽(UFW) 및 파일 권한(.env) 확인"
echo "======================================================================"
ufw status numbered || true
ls -l "${PROJECT_DIR}/.env"

echo ""
echo "======================================================================"
echo " [3] systemd 서비스 동작 상태 (재부팅 자동 복구 검증)"
echo "======================================================================"
for svc in ssh mosquitto mariadb drainage-collector.service drainage-web.service; do
    state="$(systemctl is-active "${svc}" 2>/dev/null || echo 'inactive')"
    enabled="$(systemctl is-enabled "${svc}" 2>/dev/null || echo 'disabled')"
    printf "  %-30s : active=%-10s enabled=%s\n" "${svc}" "${state}" "${enabled}"
done

echo ""
echo "======================================================================"
echo " [4] Mosquitto 브로커 송신 -> 수집기 -> MariaDB 적재 E2E 테스트"
echo "======================================================================"
TEST_SEQ="$(date +%s)"
TEST_TIME="$(date '+%Y-%m-%d %H:%M:%S')"
PAYLOAD="{\"device_id\":\"esp32-drain-01\",\"seq_no\":${TEST_SEQ},\"measured_at\":\"${TEST_TIME}\",\"distance_cm\":26.5,\"water_depth_cm\":3.5,\"sensor_status\":\"ok\",\"rssi\":-55}"

PUB_ARGS=(-h 127.0.0.1 -p "${MQTT_PORT:-1883}" -t "samcheok/drainage/esp32-drain-01/data" -m "${PAYLOAD}")
if [ -n "${MQTT_USERNAME:-}" ]; then
    PUB_ARGS+=(-u "${MQTT_USERNAME}" -P "${MQTT_PASSWORD}")
fi
mosquitto_pub "${PUB_ARGS[@]}"
echo "  -> 테스트 MQTT 메시지 발행 완료 (seq_no=${TEST_SEQ})"

FOUND_ROW="0"
for _ in 1 2 3 4 5; do
    sleep 1
    FOUND_ROW="$(mariadb -h "${DB_HOST:-127.0.0.1}" -P "${DB_PORT:-3306}" -u "${DB_USER}" -p"${DB_PASSWORD}" "${DB_NAME}" -Nse \
        "SELECT COUNT(*) FROM water_level_logs WHERE device_id='esp32-drain-01' AND seq_no=${TEST_SEQ};" 2>/dev/null || echo 0)"
    if [ "${FOUND_ROW}" -ge 1 ]; then
        break
    fi
done
if [ "${FOUND_ROW}" -lt 1 ]; then
    echo "[ERROR] 발행한 테스트 메시지(seq_no=${TEST_SEQ})가 5초 내 MariaDB에 적재되지 않았습니다." >&2
    exit 1
fi
echo "  -> DB 적재 검증 성공 (seq_no=${TEST_SEQ} 확인됨)"

echo ""
echo "======================================================================"
echo " [5] MariaDB 테이블 적재 현황 확인"
echo "======================================================================"
mariadb -h "${DB_HOST:-127.0.0.1}" -P "${DB_PORT:-3306}" -u "${DB_USER}" -p"${DB_PASSWORD}" "${DB_NAME}" -e "
SELECT 'devices' AS table_name, COUNT(*) AS row_count FROM devices
UNION ALL
SELECT 'water_level_logs', COUNT(*) FROM water_level_logs
UNION ALL
SELECT 'alert_history', COUNT(*) FROM alert_history;
SELECT id, device_id, seq_no, measured_at, water_depth_cm, ai_anomaly_score, status_label
FROM water_level_logs ORDER BY id DESC LIMIT 3;
"

echo ""
echo "======================================================================"
echo " [6] Flask API 헬스체크 및 정량 통신 통계"
echo "======================================================================"
curl -s http://127.0.0.1:5000/api/health
echo ""
cd "${PROJECT_DIR}"
"${PROJECT_DIR}/.venv/bin/python" -m scripts.verify_mqtt_stats

echo ""
echo "=== 모든 Ubuntu 운영·통합 점검 완료! ==="
