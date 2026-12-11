const deviceId = document.body.dataset.deviceId || "esp32-drain-01";

let waterChart = null;
let aiChart = null;

function initCharts() {
  const waterCtx = document.getElementById("waterChart").getContext("2d");
  waterChart = new Chart(waterCtx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "실제 수심 (cm)",
          data: [],
          borderColor: "#38bdf8",
          backgroundColor: "rgba(56, 189, 248, 0.15)",
          fill: true,
          tension: 0.25,
          pointRadius: 3,
          pointBackgroundColor: [],
        },
        {
          label: "주의 임계값 (10cm)",
          data: [],
          borderColor: "#f59e0b",
          borderDash: [6, 4],
          borderWidth: 1.5,
          pointRadius: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      scales: {
        x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#1e293b" } },
        y: { beginAtZero: true, suggestedMax: 25, ticks: { color: "#94a3b8" }, grid: { color: "#334155" } },
      },
      plugins: { legend: { labels: { color: "#e2e8f0" } } },
    },
  });

  const aiCtx = document.getElementById("aiChart").getContext("2d");
  aiChart = new Chart(aiCtx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "AI 이상 점수 (0~100)",
          data: [],
          borderColor: "#f43f5e",
          backgroundColor: "rgba(244, 63, 94, 0.14)",
          fill: true,
          tension: 0.25,
          pointRadius: 3,
        },
        {
          label: "이상 판정 기준 (65)",
          data: [],
          borderColor: "#ef4444",
          borderDash: [5, 5],
          borderWidth: 1.5,
          pointRadius: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      scales: {
        x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#1e293b" } },
        y: { min: 0, max: 100, ticks: { color: "#94a3b8" }, grid: { color: "#334155" } },
      },
      plugins: { legend: { labels: { color: "#e2e8f0" } } },
    },
  });
}

function statusKorean(label) {
  const map = {
    NORMAL: "정상",
    WARNING: "주의",
    ANOMALY: "이상 탐지",
    SENSOR_ERROR: "센서 오류",
  };
  return map[label] || label;
}

let isFetching = false;

async function fetchDashboard() {
  if (isFetching) return;
  isFetching = true;
  try {
    const [ovRes, logsRes, alertsRes] = await Promise.all([
      fetch(`/api/overview?device_id=${encodeURIComponent(deviceId)}`, { cache: "no-store" }),
      fetch(`/api/logs?device_id=${encodeURIComponent(deviceId)}&limit=40`, { cache: "no-store" }),
      fetch(`/api/alerts?device_id=${encodeURIComponent(deviceId)}&limit=25`, { cache: "no-store" }),
    ]);

    const overview = await ovRes.json();
    const logsData = await logsRes.json();
    const alertsData = await alertsRes.json();

    renderOverview(overview);
    renderCharts(logsData.logs || [], overview.device);
    renderLogsTable(logsData.logs || []);
    renderAlertsTable(alertsData.alerts || []);
  } catch (err) {
    console.error("대시보드 갱신 실패:", err);
  } finally {
    isFetching = false;
  }
}

function renderOverview({ device, latest, stats, test_mode }) {
  const banner = document.getElementById("testModeBanner");
  if (banner) {
    banner.style.display = test_mode ? "block" : "none";
  }

  const mqttBadge = document.getElementById("mqttBadge");
  const isOnline = device && device.mqtt_status === "online";
  mqttBadge.textContent = isOnline ? "MQTT: 연결됨" : "MQTT: 오프라인";
  mqttBadge.className = `badge ${isOnline ? "badge-online" : "badge-offline"}`;

  document.getElementById("lastSeen").textContent =
    `최근 수신: ${device?.last_seen_at || "-"}`;

  const sensorBadge = document.getElementById("sensorBadge");
  if (!latest) {
    sensorBadge.textContent = "센서: 대기 중";
    sensorBadge.className = "badge badge-muted";
    return;
  }

  const sensorOk = latest.sensor_status === "ok";
  sensorBadge.textContent = sensorOk ? "센서: 정상" : `센서 오류 (${latest.sensor_status})`;
  sensorBadge.className = `badge ${sensorOk ? "badge-online" : "badge-offline"}`;

  document.getElementById("currentDepth").textContent =
    latest.water_depth_cm !== null ? latest.water_depth_cm.toFixed(1) : "ERR";
  document.getElementById("depthRate").textContent =
    latest.rate_cm_per_min !== null
      ? `변화 속도: ${latest.rate_cm_per_min >= 0 ? "+" : ""}${latest.rate_cm_per_min.toFixed(1)} cm/min`
      : "변화 속도: 측정 불가";

  const statusBadge = document.getElementById("statusBadge");
  const label = latest.status_label || "NORMAL";
  statusBadge.textContent = statusKorean(label);
  statusBadge.className = `status-pill ${label.toLowerCase()}`;

  document.getElementById("aiScore").textContent =
    latest.ai_anomaly_score !== null ? latest.ai_anomaly_score.toFixed(1) : "-";

  document.getElementById("latencyText").textContent =
    `평균 지연: ${stats?.avg_latency_ms ?? 0} ms`;
  document.getElementById("aiComparison").textContent =
    `AI 탐지: ${stats?.ai_anomalies ?? 0}건 / 임계값: ${stats?.threshold_anomalies ?? 0}건 (AI 단독 포착 ${stats?.ai_only_caught ?? 0}건)`;

  const dssCard = document.getElementById("dssCard");
  const inspText = document.getElementById("inspectionText");
  const inspSub = document.getElementById("inspectionSub");
  if (latest.inspection_needed) {
    dssCard.classList.add("dss-alert");
    inspText.textContent = "현장 점검 필요";
    inspSub.textContent =
      label === "SENSOR_ERROR"
        ? "초음파 센서 배선 및 오염 여부 확인 요망"
        : "비정상 수위 상승 또는 배수 지연 감지됨";
  } else {
    dssCard.classList.remove("dss-alert");
    inspText.textContent = "정상 운영";
    inspSub.textContent = "특이 배수 이상 징후 없음";
  }
}

function renderCharts(logs, device) {
  const labels = logs.map((l) => (l.measured_at || "").slice(11, 19));
  const depths = logs.map((l) => l.water_depth_cm);
  const pointColors = logs.map((l) =>
    l.ai_is_anomaly ? "#ef4444" : l.threshold_is_anomaly ? "#f59e0b" : "#38bdf8"
  );
  const warnVal = device?.warning_depth_cm ?? 10.0;

  waterChart.data.labels = labels;
  waterChart.data.datasets[0].data = depths;
  waterChart.data.datasets[0].pointBackgroundColor = pointColors;
  waterChart.data.datasets[1].data = labels.map(() => warnVal);
  waterChart.update("none");

  aiChart.data.labels = labels;
  aiChart.data.datasets[0].data = logs.map((l) => l.ai_anomaly_score);
  aiChart.data.datasets[1].data = labels.map(() => 65);
  aiChart.update("none");
}

function renderLogsTable(logs) {
  const tbody = document.getElementById("logsBody");
  if (!logs.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="empty">수집된 데이터가 없습니다.</td></tr>';
    return;
  }
  const rows = [...logs].reverse().slice(0, 20).map((l) => `
    <tr>
      <td>${(l.measured_at || "").slice(5)}</td>
      <td>${l.water_depth_cm !== null ? l.water_depth_cm.toFixed(2) : "ERR"}</td>
      <td>${l.rate_cm_per_min !== null ? l.rate_cm_per_min.toFixed(1) : "-"}</td>
      <td>${l.ai_anomaly_score !== null ? l.ai_anomaly_score.toFixed(1) : "-"}</td>
      <td><span class="status-pill ${(l.status_label || "normal").toLowerCase()}" style="font-size:0.74rem;padding:0.12rem 0.45rem;">${statusKorean(l.status_label)}</span></td>
    </tr>
  `);
  tbody.innerHTML = rows.join("");
}

function escHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function renderAlertsTable(alerts) {
  const tbody = document.getElementById("alertsBody");
  if (!alerts.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="empty">경고 이력이 없습니다.</td></tr>';
    return;
  }
  tbody.innerHTML = alerts.map((a) => `
    <tr>
      <td>${escHtml((a.created_at || "").slice(5))}</td>
      <td>${escHtml(a.alert_type)}</td>
      <td class="sev-${escHtml(a.severity)}">${escHtml(a.severity)}</td>
      <td>${escHtml(a.message)}</td>
      <td>
        ${
          a.acknowledged
            ? '<span class="meta-text">확인됨</span>'
            : `<button class="btn btn-ack" onclick="ackAlert(${Number(a.id)})">확인</button>`
        }
      </td>
    </tr>
  `).join("");
}

async function ackAlert(alertId) {
  await fetch(`/api/alerts/${alertId}/ack`, { method: "POST" });
  fetchDashboard();
}

async function triggerScenario(scenario) {
  await fetch("/api/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ device_id: deviceId, scenario }),
  });
  fetchDashboard();
}

// ===== 실시간 자동 스트리밍 시뮬레이션 (데모/발표용) =====
let streamTimer = null;
let cycleStep = 0;

// 정상 -> 급상승 -> 배수지연 -> 불규칙 -> 정상복구 순환 패턴
const AUTO_CYCLE_PLAN = [
  "normal", "normal", "normal", "normal", "normal",
  "rapid_rise", "rapid_rise", "rapid_rise",
  "drainage_delay", "drainage_delay", "drainage_delay", "drainage_delay",
  "irregular", "irregular", "irregular",
  "sensor_error",
  "normal", "normal", "normal", "normal",
];

async function runStreamTick() {
  const mode = document.getElementById("streamMode").value;
  let scenario = mode;
  if (mode === "auto_cycle") {
    scenario = AUTO_CYCLE_PLAN[cycleStep % AUTO_CYCLE_PLAN.length];
    cycleStep++;
  }
  const statusEl = document.getElementById("streamStatus");
  statusEl.textContent = `● LIVE 실행 중 (${scenario})`;
  statusEl.style.color = "#fb7185";
  await triggerScenario(scenario);
}

function toggleAutoStream() {
  const btn = document.getElementById("toggleStreamBtn");
  const statusEl = document.getElementById("streamStatus");

  if (streamTimer) {
    clearInterval(streamTimer);
    streamTimer = null;
    btn.textContent = "▶ 실시간 자동 시연 시작";
    btn.classList.remove("active");
    statusEl.textContent = "대기 중 (1초 주기 실시간 갱신)";
    statusEl.style.color = "";
    return;
  }

  const intervalMs = parseInt(document.getElementById("streamInterval").value, 10) || 1000;
  btn.textContent = "⏹ 실시간 시연 중지";
  btn.classList.add("active");
  runStreamTick();
  streamTimer = setInterval(runStreamTick, intervalMs);
}

// 간격 변경 시 실행 중이면 즉시 반영
document.getElementById("streamInterval")?.addEventListener("change", () => {
  if (streamTimer) {
    toggleAutoStream();
    toggleAutoStream();
  }
});

initCharts();
fetchDashboard();
setInterval(fetchDashboard, 500);
