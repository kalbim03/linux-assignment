#!/usr/bin/env bash
# ==============================================================================
# Raspberry Pi 4 (Ubuntu Server 22.04/24.04) 재현 가능한 환경 구축 스크립트
# 설치 항목: Mosquitto, MariaDB, Python3 venv, UFW 방화벽, systemd 자동복구 서비스
# 실행 방법: sudo bash deploy/setup_ubuntu.sh
# ==============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="${SUDO_USER:-ubuntu}"

echo "[1/7] 시스템 패키지 업데이트 및 필수 패키지 설치..."
apt-get update -y
apt-get install -y \
    python3 python3-venv python3-pip \
    mosquitto mosquitto-clients \
    mariadb-server mariadb-client \
    ufw openssh-server curl

echo "[2/7] UFW 방화벽 설정 (SSH 22, MQTT 1883, Flask Web 5000)..."
ufw allow 22/tcp
ufw allow 1883/tcp
ufw allow 5000/tcp
ufw --force enable

echo "[3/7] Mosquitto 브로커 설정 적용..."
cp "${PROJECT_DIR}/deploy/mosquitto/drainage.conf" /etc/mosquitto/conf.d/drainage.conf
systemctl enable mosquitto
systemctl restart mosquitto

echo "[4/7] MariaDB 데이터베이스 및 전용 계정 초기화..."
systemctl enable mariadb
systemctl start mariadb

mariadb < "${PROJECT_DIR}/db/schema.sql"
mariadb <<'SQL'
CREATE USER IF NOT EXISTS 'dss_user'@'localhost' IDENTIFIED BY 'dss_password_change_me';
CREATE USER IF NOT EXISTS 'dss_user'@'127.0.0.1' IDENTIFIED BY 'dss_password_change_me';
GRANT ALL PRIVILEGES ON samcheok_dss.* TO 'dss_user'@'localhost';
GRANT ALL PRIVILEGES ON samcheok_dss.* TO 'dss_user'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL

echo "[5/7] Python 가상환경 구성 및 의존성 설치..."
sudo -u "${APP_USER}" python3 -m venv "${PROJECT_DIR}/.venv"
sudo -u "${APP_USER}" "${PROJECT_DIR}/.venv/bin/pip" install --upgrade pip
sudo -u "${APP_USER}" "${PROJECT_DIR}/.venv/bin/pip" install -r "${PROJECT_DIR}/requirements.txt"

if [ ! -f "${PROJECT_DIR}/.env" ]; then
    cp "${PROJECT_DIR}/.env.example" "${PROJECT_DIR}/.env"
    sed -i 's/^DB_BACKEND=.*/DB_BACKEND=mariadb/' "${PROJECT_DIR}/.env"
    chown "${APP_USER}:${APP_USER}" "${PROJECT_DIR}/.env"
    chmod 600 "${PROJECT_DIR}/.env"
fi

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

echo "[7/7] 서비스 상태 확인..."
systemctl --no-pager status mosquitto mariadb drainage-collector.service drainage-web.service || true

echo "=== 설치 완료! 웹 대시보드: http://$(hostname -I | awk '{print $1}'):5000 ==="
