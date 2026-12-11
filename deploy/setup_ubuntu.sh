#!/usr/bin/env bash
# ==============================================================================
# Raspberry Pi 4 (Ubuntu Server 22.04/24.04) 재현 가능한 환경 구축 스크립트
# 설치 항목: Mosquitto, MariaDB, Python3 venv, UFW 방화벽, systemd 자동복구 서비스
#
# 실행 예시:
#   1) 기본 실행 (DB 비밀번호 자동 생성, LAN 폐쇄망 Mosquitto):
#      sudo bash deploy/setup_ubuntu.sh
#   2) DB/MQTT 인증 계정 직접 지정:
#      sudo DSS_DB_PASSWORD="MyStrongPassword!" DSS_MQTT_USER="esp32" DSS_MQTT_PASSWORD="MqttPassword!" bash deploy/setup_ubuntu.sh
# ==============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="${SUDO_USER:-ubuntu}"

DB_USER="${DSS_DB_USER:-dss_user}"
DB_PASSWORD="${DSS_DB_PASSWORD:-$(openssl rand -hex 12)}"
MQTT_USER="${DSS_MQTT_USER:-}"
MQTT_PASSWORD="${DSS_MQTT_PASSWORD:-}"

echo "[1/7] 시스템 패키지 업데이트, 시간대(KST) 및 필수 패키지 설치..."
timedatectl set-timezone Asia/Seoul || true
apt-get update -y
apt-get install -y \
    python3 python3-venv python3-pip \
    python3-numpy python3-scipy python3-sklearn python3-joblib \
    mosquitto mosquitto-clients \
    mariadb-server mariadb-client \
    avahi-daemon \
    ufw openssh-server curl openssl

echo "[2/7] UFW 방화벽 및 mDNS(ledpi.local) 설정 (SSH 22, MQTT 1883, Flask Web 5000, mDNS 5353)..."
systemctl enable --now avahi-daemon || true
ufw allow 22/tcp
ufw allow 1883/tcp
ufw allow 5000/tcp
ufw allow 5353/udp
ufw --force enable

echo "[3/7] Mosquitto 브로커 설정 적용..."
cp "${PROJECT_DIR}/deploy/mosquitto/drainage.conf" /etc/mosquitto/conf.d/drainage.conf
if [ -n "${MQTT_USER}" ] && [ -n "${MQTT_PASSWORD}" ]; then
    echo "  -> Mosquitto 사용자 인증 활성화 (${MQTT_USER})"
    mosquitto_passwd -b -c /etc/mosquitto/passwd "${MQTT_USER}" "${MQTT_PASSWORD}"
    chmod 640 /etc/mosquitto/passwd
    chown root:mosquitto /etc/mosquitto/passwd
    sed -i 's/^allow_anonymous true/allow_anonymous false\npassword_file \/etc\/mosquitto\/passwd/' /etc/mosquitto/conf.d/drainage.conf
else
    echo "  -> LAN 폐쇄망 실습 모드(익명 접속 허용). 인증 필요 시 DSS_MQTT_USER/PASSWORD 지정."
fi
systemctl enable mosquitto
systemctl restart mosquitto

echo "[4/7] MariaDB 데이터베이스 및 전용 계정 초기화..."
systemctl enable mariadb
systemctl start mariadb

mariadb < "${PROJECT_DIR}/db/schema.sql"
mariadb <<SQL
CREATE USER IF NOT EXISTS '${DB_USER}'@'localhost' IDENTIFIED VIA mysql_native_password USING PASSWORD('${DB_PASSWORD}');
CREATE USER IF NOT EXISTS '${DB_USER}'@'127.0.0.1' IDENTIFIED VIA mysql_native_password USING PASSWORD('${DB_PASSWORD}');
ALTER USER '${DB_USER}'@'localhost' IDENTIFIED VIA mysql_native_password USING PASSWORD('${DB_PASSWORD}');
ALTER USER '${DB_USER}'@'127.0.0.1' IDENTIFIED VIA mysql_native_password USING PASSWORD('${DB_PASSWORD}');
GRANT ALL PRIVILEGES ON samcheok_dss.* TO '${DB_USER}'@'localhost';
GRANT ALL PRIVILEGES ON samcheok_dss.* TO '${DB_USER}'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL

echo "[5/7] Python 가상환경 구성 및 .env 보안 설정..."
rm -rf "${PROJECT_DIR}/.venv"
sudo -u "${APP_USER}" python3 -m venv --system-site-packages "${PROJECT_DIR}/.venv"
sudo -u "${APP_USER}" "${PROJECT_DIR}/.venv/bin/pip" install --upgrade pip
sudo -u "${APP_USER}" "${PROJECT_DIR}/.venv/bin/pip" install -r "${PROJECT_DIR}/requirements.txt"

cp "${PROJECT_DIR}/.env.example" "${PROJECT_DIR}/.env"
sed -i "s|^DB_BACKEND=.*|DB_BACKEND=mariadb|" "${PROJECT_DIR}/.env"
sed -i "s|^DB_USER=.*|DB_USER=${DB_USER}|" "${PROJECT_DIR}/.env"
sed -i "s|^DB_PASSWORD=.*|DB_PASSWORD=${DB_PASSWORD}|" "${PROJECT_DIR}/.env"
sed -i "s|^MQTT_USERNAME=.*|MQTT_USERNAME=${MQTT_USER}|" "${PROJECT_DIR}/.env"
sed -i "s|^MQTT_PASSWORD=.*|MQTT_PASSWORD=${MQTT_PASSWORD}|" "${PROJECT_DIR}/.env"
chown "${APP_USER}:${APP_USER}" "${PROJECT_DIR}/.env"
chmod 600 "${PROJECT_DIR}/.env"

echo "[6/7] systemd 서비스 등록 (재부팅 시 자동 실행 및 장애 복구)..."
for svc in drainage-collector.service drainage-web.service; do
    sed \
        -e "s|__APP_USER__|${APP_USER}|g" \
        -e "s|__PROJECT_DIR__|${PROJECT_DIR}|g" \
        "${PROJECT_DIR}/deploy/systemd/${svc}" > "/etc/systemd/system/${svc}"
done

systemctl daemon-reload
systemctl enable drainage-collector.service drainage-web.service
systemctl restart drainage-collector.service drainage-web.service

chmod +x "${PROJECT_DIR}/deploy/dss-sim"
ln -sf "${PROJECT_DIR}/deploy/dss-sim" /usr/local/bin/dss-sim

echo "[7/7] 서비스 상태 확인..."
systemctl --no-pager is-active mosquitto mariadb drainage-collector.service drainage-web.service || true

IP_ADDR="$(hostname -I | awk '{print $1}')"
echo "======================================================================"
echo " 설치 완료!"
echo " - 웹 대시보드 : http://${IP_ADDR}:5000"
echo " - MQTT 브로커 : ${IP_ADDR}:1883"
echo " - DB 계정/비번: ${DB_USER} / (.env 파일에 chmod 600으로 저장됨)"
echo " - 검증 실행   : sudo bash deploy/verify_ubuntu.sh"
echo " - 모의 테스트 : dss-sim --help  (예: dss-sim rapid / dss-sim delay)"
echo "======================================================================"
