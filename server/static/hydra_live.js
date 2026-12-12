let activeDeviceId = document.body.dataset.deviceId || "esp32-drain-01";
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LIVE_DEVICE_META = {
  "esp32-drain-01": { label: "배수로 1 (LIVE)", lat: 37.4548, lng: 129.1588 },
  "esp32-drain-02": { label: "배수로 2 (LIVE)", lat: 37.4522, lng: 129.1714 },
};

function switchActiveDevice(newId) {
  activeDeviceId = newId;
  const sel = document.getElementById("deviceSelect");
  if (sel && sel.value !== newId) sel.value = newId;
  selectedTrendId = LIVE_DEVICE_META[newId]?.label || newId;
  fetchDashboard();
}

// ===== 1. HYDRA 배경 모션 애니메이션 =====
(() => {
  const canvas = document.getElementById("hydra-motion");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  let w = 0, h = 0, dpr = 1, pts = [];
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 1.6);
    w = innerWidth;
    h = innerHeight;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.max(32, Math.min(85, Math.round((w * h) / 20000)));
    pts = Array.from({ length: n }, () => ({
      x: Math.random() * w,
      y: Math.random() * h,
      vx: (Math.random() - 0.5) * 0.22,
      vy: (Math.random() - 0.5) * 0.18,
      r: 0.7 + Math.random() * 1.5,
      p: Math.random() * Math.PI * 2,
    }));
  }

  function draw(t) {
    ctx.clearRect(0, 0, w, h);
    const pulse = (t % 7000) / 7000;
    for (let k = 0; k < 5; k++) {
      let y = h * (0.2 + k * 0.16) + Math.sin(t * 0.00022 + k * 1.7) * 22;
      ctx.beginPath();
      ctx.moveTo(0, y);
      for (let x = 0; x <= w; x += 24) {
        let yy = y + Math.sin(x * 0.004 + t * 0.00045 + k) * 9 + Math.sin(x * 0.0017 - t * 0.00025 + k * 2) * 13;
        ctx.lineTo(x, yy);
      }
      ctx.strokeStyle = `rgba(35,166,210,${0.045 + k * 0.008})`;
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    for (const p of pts) {
      p.x += p.vx;
      p.y += p.vy;
      p.p += 0.012;
      if (p.x < -10) p.x = w + 10;
      if (p.x > w + 10) p.x = -10;
      if (p.y < -10) p.y = h + 10;
      if (p.y > h + 10) p.y = -10;
    }
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i];
      for (let j = i + 1; j < pts.length; j++) {
        const b = pts[j];
        const dist = Math.hypot(a.x - b.x, a.y - b.y);
        if (dist < 125) {
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.strokeStyle = `rgba(45,174,218,${(1 - dist / 125) * 0.105})`;
          ctx.lineWidth = 0.7;
          ctx.stroke();
        }
      }
      ctx.beginPath();
      ctx.arc(a.x, a.y, a.r + Math.sin(a.p) * 0.35, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(91,211,239,.85)";
      ctx.fill();
    }
    const cx = w * 0.76, cy = h * 0.48, r = Math.min(w, h) * 0.72, ang = pulse * Math.PI * 2;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, r, ang - 1.05, ang);
    ctx.closePath();
    const grad = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
    grad.addColorStop(0, "rgba(30,164,207,.03)");
    grad.addColorStop(1, "rgba(30,164,207,.35)");
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.beginPath();
    ctx.arc(0, 0, r, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(58,166,204,.45)";
    ctx.lineWidth = 1.8;
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(Math.cos(ang) * r, Math.sin(ang) * r);
    ctx.strokeStyle = "rgba(65,209,239,.7)";
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();
    if (!reduce) requestAnimationFrame(draw);
  }
  resize();
  addEventListener("resize", resize, { passive: true });
  if (!reduce) requestAnimationFrame(draw);
})();

// ===== 2. 페이지 네비게이션 =====
function toggleNavPopup(forceState) {
  const popup = document.getElementById("navPopup");
  const fab = document.getElementById("navFab");
  if (!popup || !fab) return;
  const open = typeof forceState === "boolean" ? forceState : !popup.classList.contains("open");
  popup.classList.toggle("open", open);
  fab.classList.toggle("open", open);
  fab.textContent = open ? "✕" : "☰";
  fab.setAttribute("aria-expanded", String(open));
}

document.addEventListener("click", (e) => {
  const popup = document.getElementById("navPopup");
  const fab = document.getElementById("navFab");
  if (!popup || !fab || !popup.classList.contains("open")) return;
  if (!popup.contains(e.target) && !fab.contains(e.target)) {
    toggleNavPopup(false);
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    toggleNavPopup(false);
    closeCoralCameraModal();
  }
});

function showPage(id) {
  document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
  const page = document.getElementById(id);
  if (page) page.classList.add("active");
  const idxMap = { overview: 0, level: 1, alarm: 2, device: 3 };
  document.querySelectorAll(".left .navitem").forEach((el, idx) => {
    el.classList.toggle("selected", idx === idxMap[id]);
  });
  toggleNavPopup(false);
  if (id === "device" || id === "alarm") {
    setTimeout(initSamcheokMaps, 120);
  }
}

// ===== 3. 삼척 시범 구역 노드 (1·2번 노드는 실제 ESP32 #1/#2 LIVE 연동) =====
const samcheokNodes = [
  { id: LIVE_DEVICE_META["esp32-drain-01"].label, deviceId: "esp32-drain-01", live: true, lat: 37.4548, lng: 129.1588, status: "대기", cm: 0.0, ai: 0.0, warn: 15, crit: 22 },
  { id: LIVE_DEVICE_META["esp32-drain-02"].label, deviceId: "esp32-drain-02", live: true, lat: 37.4522, lng: 129.1714, status: "대기", cm: 0.0, ai: 0.0, warn: 15, crit: 22 },
  { id: "남양지구 배수로", live: false, lat: 37.4458, lng: 129.1606, status: "정상", cm: 4.8, ai: 18.5, warn: 15, crit: 22 },
  { id: "마읍천 중류", live: false, lat: 37.4398, lng: 129.1678, status: "정상", cm: 5.2, ai: 16.0, warn: 15, crit: 22 },
  { id: "가곡천 하류", live: false, lat: 37.457, lng: 129.179, status: "주의", cm: 15.8, ai: 58.2, warn: 15, crit: 22 },
  { id: "근덕·심방지구", live: false, lat: 37.4317, lng: 129.1744, status: "정상", cm: 7.1, ai: 24.4, warn: 15, crit: 22 },
  { id: "임원천 배수로", live: false, lat: 37.4681, lng: 129.1721, status: "정상", cm: 3.9, ai: 14.2, warn: 15, crit: 22 },
  { id: "호산천 배수로", live: false, lat: 37.4412, lng: 129.1485, status: "정상", cm: 4.5, ai: 19.1, warn: 15, crit: 22 },
];

const staticHistories = samcheokNodes.map((n, idx) =>
  Array.from({ length: 20 }, (_, i) => {
    const p = i / 19;
    return Math.max(0, Number((n.cm - 1.5 * (1 - p) + Math.sin(p * Math.PI * 3 + idx) * 0.7).toFixed(2)));
  })
);

let liveLogsCache = [];
let allDevicesCache = [];
let selectedTrendId = LIVE_DEVICE_META["esp32-drain-01"].label;
const samcheokMaps = {};
const liveMarkers = {}; // key: `${mapId}:${deviceId}`

function initSamcheokMaps() {
  if (!window.L) {
    ["samcheok-map", "samcheok-alarm-map"].forEach((id) => {
      const el = document.getElementById(id);
      if (el && !el.dataset.offlineMsg) {
        el.dataset.offlineMsg = "1";
        el.innerHTML =
          '<div style="display:grid;place-items:center;height:100%;color:#8aa7b8;text-align:center;padding:20px;">오프라인 환경이거나 위성 지도 서버에 연결할 수 없습니다.<br><small>(실시간 ESP32 수위 · AI 감시 기능은 정상 동작 중)</small></div>';
      }
    });
    return;
  }
  [["samcheok-map", 12], ["samcheok-alarm-map", 12]].forEach(([id, zoom]) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (!samcheokMaps[id]) {
      const map = L.map(el, { scrollWheelZoom: true }).setView([37.44989, 129.16518], zoom);
      samcheokMaps[id] = map;
      L.tileLayer(
        "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 19, attribution: "Tiles &copy; Esri" }
      ).addTo(map);
      samcheokNodes.forEach((n) => {
        const color = n.status === "위험" ? "#ff5867" : n.status === "주의" ? "#ffc34d" : "#45dfa7";
        const marker = L.circleMarker([n.lat, n.lng], {
          radius: n.live ? 11 : 7,
          color: "#f3fbff",
          weight: n.live ? 3 : 2,
          fillColor: color,
          fillOpacity: 0.95,
        })
          .addTo(map)
          .bindTooltip(n.id, { permanent: n.live, direction: "top", offset: [0, -8], className: "node-label" })
          .bindPopup(`<b>${n.id}</b><br>상태: ${n.status}<br>수위: ${n.cm.toFixed(1)} cm`);
        if (n.live && n.deviceId) {
          liveMarkers[`${id}:${n.deviceId}`] = marker;
          marker.on("click", () => switchActiveDevice(n.deviceId));
        }
      });
    }
    setTimeout(() => samcheokMaps[id].invalidateSize(), 100);
  });
}

function updateLiveMapMarkers() {
  samcheokNodes
    .filter((n) => n.live && n.deviceId)
    .forEach((liveNode) => {
      const color = liveNode.status === "위험" ? "#ff5867" : liveNode.status === "주의" ? "#ffc34d" : "#45dfa7";
      const tag = liveNode.deviceId === "esp32-drain-01" ? "배수로 1" : "배수로 2";
      const tooltipText = `[${tag}] ${liveNode.cm.toFixed(1)}cm · ${liveNode.status}`;
      ["samcheok-map", "samcheok-alarm-map"].forEach((mapId) => {
        const m = liveMarkers[`${mapId}:${liveNode.deviceId}`];
        if (!m) return;
        m.setStyle({ fillColor: color });
        m.setTooltipContent(tooltipText);
        m.setPopupContent(
          `<b>${liveNode.id}</b><br>장치: ${liveNode.deviceId}<br>상태: ${liveNode.status}<br>수위: ${liveNode.cm.toFixed(2)} cm<br>AI 점수: ${liveNode.ai.toFixed(1)} / 100`
        );
      });
    });
}

// ===== 4. SVG 차트 렌더링 (수위 + AI 이상 점수 통합 이중축 - 라이트 테마) =====
function buildDualSvgChart(logs, warnCm, critCm, W, H, depthColor = "#0284c7") {
  const valid = logs.length ? logs : [{ measured_at: "-", water_depth_cm: 0, ai_anomaly_score: 0 }];
  const L = 44, R = 46, T = 22, B = 28;
  const pw = W - L - R, ph = H - T - B;
  const maxDepth = Math.max(20, critCm + 5);
  const x = (i) => L + (valid.length <= 1 ? pw / 2 : (i / (valid.length - 1)) * pw);
  const yD = (v) => T + ph - (Math.max(0, Math.min(maxDepth, v || 0)) / maxDepth) * ph;
  const yA = (v) => T + ph - (Math.max(0, Math.min(100, v || 0)) / 100) * ph;

  const grid = [0, 5, 10, 15, 20]
    .map((v) => {
      const yy = yD(v);
      return `<line x1="${L}" y1="${yy}" x2="${W - R}" y2="${yy}" stroke="#e2e8f0"/>
              <text x="${L - 7}" y="${yy + 3}" text-anchor="end" fill="#64748b" font-size="10">${v}cm</text>`;
    })
    .join("");

  const aiAxis = [0, 65, 100]
    .map((v) => `<text x="${W - R + 6}" y="${yA(v) + 3}" text-anchor="start" fill="${v === 65 ? "#b91c1c" : "#dc2626"}" font-size="9">${v}점</text>`)
    .join("");

  const thLines = `
    <line x1="${L}" y1="${yD(warnCm)}" x2="${W - R}" y2="${yD(warnCm)}" stroke="#d97706" stroke-dasharray="5 5" stroke-width="1.2" stroke-opacity="0.75"/>
    <line x1="${L}" y1="${yD(critCm)}" x2="${W - R}" y2="${yD(critCm)}" stroke="#991b1b" stroke-dasharray="5 5" stroke-width="1.2" stroke-opacity="0.6"/>
    <line x1="${L}" y1="${yA(65)}" x2="${W - R}" y2="${yA(65)}" stroke="#dc2626" stroke-dasharray="3 4" stroke-width="1.3" stroke-opacity="0.7"/>
  `;

  const depthPts = valid.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${yD(r.water_depth_cm).toFixed(1)}`).join(" ");
  const aiPts = valid.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${yA(r.ai_anomaly_score).toFixed(1)}`).join(" ");
  const last = valid[valid.length - 1];
  const firstTime = (valid[0].measured_at || "").slice(11, 19) || "-";
  const lastTime = (last.measured_at || "").slice(11, 19) || "-";

  const legend = `
    <line x1="${L}" y1="10" x2="${L + 14}" y2="10" stroke="${depthColor}" stroke-width="2.6"/>
    <text x="${L + 18}" y="13" fill="#334155" font-size="9.5">수위(cm)</text>
    <line x1="${L + 72}" y1="10" x2="${L + 86}" y2="10" stroke="#dc2626" stroke-width="2.2"/>
    <text x="${L + 90}" y="13" fill="#b91c1c" font-size="9.5">AI 이상점수(0~100)</text>
  `;

  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    ${grid}${aiAxis}${thLines}${legend}
    <path d="${aiPts}" fill="none" stroke="#dc2626" stroke-width="2.2" stroke-opacity="0.92" stroke-linejoin="round" stroke-linecap="round"/>
    <path d="${depthPts}" fill="none" stroke="${depthColor}" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${x(valid.length - 1)}" cy="${yA(last.ai_anomaly_score)}" r="3.6" fill="#dc2626" stroke="#fff" stroke-width="1.4"/>
    <circle cx="${x(valid.length - 1)}" cy="${yD(last.water_depth_cm)}" r="4.5" fill="${depthColor}" stroke="#fff" stroke-width="2"/>
    <text x="${L}" y="${H - 8}" text-anchor="start" fill="#64748b" font-size="9">${firstTime}</text>
    <text x="${W - R}" y="${H - 8}" text-anchor="end" fill="#64748b" font-size="9">${lastTime}</text>
  </svg>`;
}

function sparklineSvg(vals, color) {
  const safe = vals.length >= 2 ? vals : [0, vals[0] || 0];
  const lo = Math.max(0, Math.min(...safe) - 2);
  const hi = Math.max(lo + 5, Math.max(...safe) + 2);
  const pts = safe.map((v, i) => `${((i / (safe.length - 1)) * 100).toFixed(1)},${(22 - ((v - lo) / (hi - lo)) * 18).toFixed(1)}`).join(" ");
  return `<svg class="sparkline" viewBox="0 0 100 24" preserveAspectRatio="none"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}

// ===== 5. 상태 변환 유틸 =====
function statusKor(label) {
  return { NORMAL: "정상", WARNING: "주의", ANOMALY: "위험", SENSOR_ERROR: "센서오류" }[label] || "대기";
}
function pillClass(status) {
  if (status === "위험" || status === "ANOMALY" || status === "SENSOR_ERROR" || status === "센서오류" || status === "CRITICAL") return "bad";
  if (status === "주의" || status === "WARNING") return "warn";
  return "ok";
}

// ===== 6. 실시간 대시보드 렌더링 (Flask API 500ms 폴링) =====
let isFetching = false;

async function fetchDashboard() {
  if (isFetching) return;
  isFetching = true;
  try {
    const [healthRes, devicesRes, ovRes, logsRes, alertsRes, logs1Res, logs2Res, v4Res] = await Promise.all([
      fetch("/api/health", { cache: "no-store" }),
      fetch("/api/devices", { cache: "no-store" }),
      fetch(`/api/overview?device_id=${encodeURIComponent(activeDeviceId)}`, { cache: "no-store" }),
      fetch(`/api/logs?device_id=${encodeURIComponent(activeDeviceId)}&limit=40`, { cache: "no-store" }),
      fetch(`/api/alerts?device_id=${encodeURIComponent(activeDeviceId)}&limit=25`, { cache: "no-store" }),
      fetch("/api/logs?device_id=esp32-drain-01&limit=30", { cache: "no-store" }),
      fetch("/api/logs?device_id=esp32-drain-02&limit=30", { cache: "no-store" }),
      fetch("/api/v4/latest", { cache: "no-store" }).catch(() => null),
    ]);

    const health = await healthRes.json();
    const devicesData = await devicesRes.json();
    const overview = await ovRes.json();
    const logsData = await logsRes.json();
    const alertsData = await alertsRes.json();
    const logs1Data = await logs1Res.json();
    const logs2Data = await logs2Res.json();
    const v4Data = v4Res && v4Res.ok ? await v4Res.json() : { available: false };

    allDevicesCache = devicesData.devices || [];
    liveLogsCache = logsData.logs || [];
    renderAll(health, overview, liveLogsCache, alertsData.alerts || [], logs1Data.logs || [], logs2Data.logs || [], v4Data);
  } catch (err) {
    console.error("대시보드 갱신 실패:", err);
  } finally {
    isFetching = false;
  }
}

function buildSingleAxisSvg(logs, field, color, maxVal, lines, unit, W, H) {
  const valid = logs.length ? logs : [{ measured_at: "-", [field]: 0 }];
  const L = 40, R = 12, T = 14, B = 24;
  const pw = W - L - R, ph = H - T - B;
  const x = (i) => L + (valid.length <= 1 ? pw / 2 : (i / (valid.length - 1)) * pw);
  const y = (v) => T + ph - (Math.max(0, Math.min(maxVal, v || 0)) / maxVal) * ph;
  const grid = [0, maxVal / 2, maxVal]
    .map((v) => `<line x1="${L}" y1="${y(v)}" x2="${W - R}" y2="${y(v)}" stroke="#1f3a4d"/>
      <text x="${L - 6}" y="${y(v) + 3}" text-anchor="end" fill="#7c9cae" font-size="9">${Math.round(v)}${unit}</text>`)
    .join("");
  const cuts = (lines || [])
    .map((ln) => `<line x1="${L}" y1="${y(ln.v)}" x2="${W - R}" y2="${y(ln.v)}" stroke="${ln.c}" stroke-dasharray="5 5" stroke-width="1.3"/>`)
    .join("");
  const pts = valid.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(r[field]).toFixed(1)}`).join(" ");
  const last = valid[valid.length - 1];
  const lastT = (last.measured_at || "").slice(11, 19) || "-";
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    ${grid}${cuts}
    <path d="${pts}" fill="none" stroke="${color}" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${x(valid.length - 1)}" cy="${y(last[field])}" r="4" fill="${color}" stroke="#fff" stroke-width="1.6"/>
    <text x="${W - R}" y="${H - 6}" text-anchor="end" fill="#7c9cae" font-size="9">${lastT}</text>
  </svg>`;
}

function renderAll(health, overview, logs, alerts, logs1, logs2, v4Data) {
  const { device, latest, stats, test_mode } = overview;

  // 시계 및 상단 배지
  document.getElementById("topClock").textContent = health.time || "-";
  document.getElementById("footerBackend").textContent = `DB: ${(health.db_backend || "mariadb").toUpperCase()} · USER: OPERATOR`;
  document.getElementById("healthDbName").textContent = (health.db_backend || "mariadb").toUpperCase();

  const banner = document.getElementById("testModeBanner");
  if (banner) banner.style.display = test_mode ? "block" : "none";

  const isOnline = device && device.mqtt_status === "online";
  const totalDevs = allDevicesCache.length || 2;
  const onlineDevs = allDevicesCache.filter((x) => x.device?.mqtt_status === "online").length;
  document.getElementById("lampMqtt").className = `lamp ${onlineDevs === totalDevs ? "" : onlineDevs > 0 ? "warn" : "off"}`;
  document.getElementById("txtMqtt").textContent =
    onlineDevs > 0 ? `MQTT CONNECTED (${onlineDevs}/${totalDevs})` : `MQTT OFFLINE (0/${totalDevs})`;

  const anyOnline = Boolean(streamTimer) || onlineDevs > 0;
  const sensorOk = anyOnline && latest && latest.sensor_status === "ok";
  document.getElementById("lampSensor").className = `lamp ${!anyOnline ? "off" : !latest ? "warn" : sensorOk ? "" : "off"}`;
  document.getElementById("txtSensor").textContent = !anyOnline
    ? "센서 오프라인"
    : !latest
      ? "센서 대기"
      : sensorOk
        ? "센서 정상"
        : `센서 오류(${latest.sensor_status})`;

  document.getElementById("lastUpdated").textContent = `최종 수신 : ${device?.last_seen_at || "-"}`;
  document.getElementById("noteHeight").textContent = device?.sensor_height_cm ?? 30;
  document.getElementById("noteWarn").textContent = device?.warning_depth_cm ?? 10;
  document.getElementById("noteCrit").textContent = device?.critical_depth_cm ?? 15;

  // KPI 4개 (#1, #2 각각 실측 수위 동시 표시)
  const dev1 = allDevicesCache.find((x) => x.device?.device_id === "esp32-drain-01") || null;
  const dev2 = allDevicesCache.find((x) => x.device?.device_id === "esp32-drain-02") || null;
  const dev1Lat = dev1?.latest || (logs1.length ? logs1[logs1.length - 1] : null);
  const dev2Lat = dev2?.latest || (logs2.length ? logs2[logs2.length - 1] : null);
  const d1Val = dev1Lat && dev1Lat.water_depth_cm !== null ? Number(dev1Lat.water_depth_cm) : null;
  const d2Val = dev2Lat && dev2Lat.water_depth_cm !== null ? Number(dev2Lat.water_depth_cm) : null;
  const fmtRate = (lat) =>
    lat && lat.rate_cm_per_min !== null
      ? `${Number(lat.rate_cm_per_min) >= 0 ? "+" : ""}${Number(lat.rate_cm_per_min).toFixed(1)}`
      : "-";

  const depthVal = latest && latest.water_depth_cm !== null ? Number(latest.water_depth_cm) : null;
  const aiVal = latest && latest.ai_anomaly_score !== null ? Number(latest.ai_anomaly_score) : null;
  const statusLabel = latest?.status_label || "NORMAL";
  const statusK = statusKor(statusLabel);

  const kpiD1 = document.getElementById("kpiDepth1");
  const kpiD2 = document.getElementById("kpiDepth2");
  if (kpiD1) kpiD1.textContent = d1Val !== null ? d1Val.toFixed(1) : "-";
  if (kpiD2) kpiD2.textContent = d2Val !== null ? d2Val.toFixed(1) : "-";
  document.getElementById("kpiRate").textContent = `속도 #1 ${fmtRate(dev1Lat)} · #2 ${fmtRate(dev2Lat)} cm/min`;

  const ai1Val = dev1Lat && dev1Lat.ai_anomaly_score !== null ? Number(dev1Lat.ai_anomaly_score) : null;
  const ai2Val = dev2Lat && dev2Lat.ai_anomaly_score !== null ? Number(dev2Lat.ai_anomaly_score) : null;
  const ai1El = document.getElementById("kpiAiScore1");
  const ai2El = document.getElementById("kpiAiScore2");
  if (ai1El) {
    ai1El.textContent = ai1Val !== null ? ai1Val.toFixed(1) : "-";
    ai1El.style.color = ai1Val !== null && ai1Val >= 65 ? "#dc2626" : "#1e293b";
  }
  if (ai2El) {
    ai2El.textContent = ai2Val !== null ? ai2Val.toFixed(1) : "-";
    ai2El.style.color = ai2Val !== null && ai2Val >= 65 ? "#dc2626" : "#1e293b";
  }
  document.getElementById("kpiAiComp").textContent = `AI 탐지 ${stats?.ai_anomalies || 0}건 / 임계값 ${stats?.threshold_anomalies || 0}건`;

  const isDeviceOffline = (devItem) => {
    if (streamTimer) return false; // 웹 실시간 시연 중에는 시연 상태 유지
    const d = devItem?.device;
    if (!d) return true;
    return d.mqtt_status !== "online";
  };

  const updateDssCard = (cardId, badgeId, subId, devItem, lat, enableCamClick = false) => {
    const card = document.getElementById(cardId);
    const badge = document.getElementById(badgeId);
    const sub = document.getElementById(subId);
    if (!card || !badge || !sub) return;
    const offline = isDeviceOffline(devItem);
    const lbl = lat?.status_label || "NORMAL";
    const isCrit = !offline && (lbl === "ANOMALY" || lbl === "SENSOR_ERROR" || (lat?.inspection_needed && lbl !== "WARNING"));
    const isWarn = !offline && !isCrit && (lbl === "WARNING" || Boolean(lat?.inspection_needed));
    card.classList.remove("dss-neon-bad", "dss-neon-warn", "dss-clickable");
    badge.className = "dss-full-badge";
    card.onclick = null;
    card.removeAttribute("title");
    if (offline) {
      card.classList.add("dss-neon-bad");
      badge.textContent = "⚠ 통신 끊김 (OFFLINE)";
      sub.textContent = enableCamClick
        ? "ESP32 전원·Wi-Fi 연결 확인 · 📹 클릭하여 카메라 확인"
        : "ESP32 전원·Wi-Fi 연결 확인";
      if (enableCamClick) {
        card.classList.add("dss-clickable");
        card.title = "클릭하여 배수로 1 실시간 현장 카메라 열기";
        card.onclick = () => openCoralCameraModal("배수로 1 통신 끊김 (OFFLINE) · 현장 확인");
      }
    } else if (isCrit) {
      card.classList.add("dss-neon-bad");
      badge.textContent = lbl === "SENSOR_ERROR" ? "⚠ 센서 점검 필요" : "⚠ 현장 점검 필요";
      const baseSub = lbl === "SENSOR_ERROR" ? "초음파 센서 연결·전원 점검" : "비정상 수위/배수 패턴 감지";
      sub.textContent = enableCamClick ? `${baseSub} · 📹 클릭하여 카메라 확인` : baseSub;
      if (enableCamClick) {
        card.classList.add("dss-clickable");
        card.title = "클릭하여 배수로 1 실시간 현장 카메라 열기";
        card.onclick = () => {
          const depthTxt = lat?.water_depth_cm != null ? `${Number(lat.water_depth_cm).toFixed(1)}cm` : "-";
          const aiTxt = lat?.ai_anomaly_score != null ? `AI ${Number(lat.ai_anomaly_score).toFixed(1)}` : "";
          openCoralCameraModal(`배수로 1 ${badge.textContent} (${depthTxt}${aiTxt ? " · " + aiTxt : ""})`);
        };
      }
    } else if (isWarn) {
      card.classList.add("dss-neon-warn");
      badge.textContent = "⚠ 주의 관찰 필요";
      sub.textContent = enableCamClick ? "주의 수위 도달 · 📹 클릭하여 카메라 확인" : "주의 수위 도달 — 지속 관찰";
      if (enableCamClick) {
        card.classList.add("dss-clickable");
        card.title = "클릭하여 배수로 1 실시간 현장 카메라 열기";
        card.onclick = () => {
          const depthTxt = lat?.water_depth_cm != null ? `${Number(lat.water_depth_cm).toFixed(1)}cm` : "-";
          openCoralCameraModal(`배수로 1 주의 수위 도달 (${depthTxt})`);
        };
      }
    } else {
      badge.textContent = "● 정상 운영";
      sub.textContent = "특이 배수 이상 징후 없음";
    }
  };
  updateDssCard("kpiDssCard1", "kpiDssBadge1", "kpiDssSub1", dev1, dev1Lat, true);
  updateDssCard("kpiDssCard2", "kpiDssBadge2", "kpiDssSub2", dev2, dev2Lat, false);

  document.getElementById("kpiLatency").textContent = stats ? stats.avg_latency_ms : "-";
  document.getElementById("kpiTotalLogs").textContent = `누적 ${stats?.total_logs || 0}건 · 오류 ${stats?.sensor_errors || 0}건`;

  // 모든 LIVE 노드(#1, #2) 최신 요약 갱신
  allDevicesCache.forEach((item) => {
    const dev = item.device;
    const lat = item.latest;
    const node = samcheokNodes.find((n) => n.live && n.deviceId === dev.device_id);
    if (!node) return;
    node.cm = lat && lat.water_depth_cm !== null ? Number(lat.water_depth_cm) : 0;
    node.ai = lat && lat.ai_anomaly_score !== null ? Number(lat.ai_anomaly_score) : 0;
    const st = lat ? statusKor(lat.status_label) : "대기";
    node.status = isDeviceOffline(item) ? "오프라인" : (st === "센서오류" ? "위험" : st);
    node.warn = dev.warning_depth_cm ?? 10;
    node.crit = dev.critical_depth_cm ?? 15;
  });

  const liveNode = samcheokNodes.find((n) => n.deviceId === activeDeviceId) || samcheokNodes[0];
  liveNode.cm = depthVal ?? 0;
  liveNode.ai = aiVal ?? 0;
  liveNode.status = !isOnline && !streamTimer ? "오프라인" : (statusK === "센서오류" ? "위험" : statusK);
  liveNode.warn = device?.warning_depth_cm ?? 10;
  liveNode.crit = device?.critical_depth_cm ?? 15;
  updateLiveMapMarkers();

  // 동시 관제 통합 카드 (노드 #1·#2 각각 수위 + AI 이상 점수 이중축 통합 표시)
  const getV4Badge = (devId) => {
    const devV4 =
      v4Data && v4Data.available
        ? (Array.isArray(v4Data.data) ? v4Data.data.find((x) => x.device_id === devId) : v4Data.data?.[devId]) || null
        : null;
    if (!devV4) return "";
    const cls = devV4.fusion === "ANOMALY" || devV4.fusion === "SENSOR_ERROR" ? "bad" : devV4.fusion === "NORMAL" ? "ok" : "warn";
    return `<span class="pill ${cls}" title="DB·AI v4 (A/B/C → Fusion)">v4: ${esc(devV4.fusion)}</span>`;
  };

  const n1 = samcheokNodes[0], n2 = samcheokNodes[1];
  const m1 = document.getElementById("cardNode1Metrics");
  if (m1) {
    const aiColor1 = "#dc2626";
    m1.innerHTML = `<strong>${n1.cm.toFixed(1)}<small> cm</small></strong><span class="pill ${pillClass(n1.status)}">${n1.status}</span><span>AI <b style="color:${aiColor1}">${n1.ai.toFixed(1)}</b>/100</span>${getV4Badge("esp32-drain-01")}<span>최근 ${logs1.length}건</span>`;
    document.getElementById("cardNode1Chart").innerHTML = buildDualSvgChart(
      logs1, n1.warn || 10, n1.crit || 15, 560, 225, "#0284c7"
    );
  }
  const m2 = document.getElementById("cardNode2Metrics");
  if (m2) {
    const aiColor2 = "#dc2626";
    m2.innerHTML = `<strong>${n2.cm.toFixed(1)}<small> cm</small></strong><span class="pill ${pillClass(n2.status)}">${n2.status}</span><span>AI <b style="color:${aiColor2}">${n2.ai.toFixed(1)}</b>/100</span>${getV4Badge("esp32-drain-02")}<span>최근 ${logs2.length}건</span>`;
    document.getElementById("cardNode2Chart").innerHTML = buildDualSvgChart(
      logs2, n2.warn || 10, n2.crit || 15, 560, 225, "#059669"
    );
  }
  updateCoralCameraPanel(n1, n2);

  // 하단 1: 배수로별 현재 상태 표 (LIVE 노드 클릭 시 해당 장치로 즉시 전환)
  document.getElementById("overviewNodesBody").innerHTML = samcheokNodes
    .slice(0, 6)
    .map((n) => {
      const activeMark = n.deviceId === activeDeviceId ? "background:#eff6ff;" : "";
      const badge = n.live ? '<span class="live-tag">LIVE</span>' : "";
      const sub = n.live ? `AI ${n.ai.toFixed(1)}` : "참고 지점";
      const clickFn = n.live && n.deviceId ? `switchActiveDevice('${n.deviceId}')` : `openTrendNode('${n.id}')`;
      return `<tr style="cursor:pointer;${activeMark}" onclick="${clickFn}">
        <td>${badge}${n.id}</td>
        <td><b>${n.cm.toFixed(1)}</b></td>
        <td>${sub}</td>
        <td><span class="pill ${pillClass(n.status)}">${n.status}</span></td>
      </tr>`;
    })
    .join("");

  // 하단 2: 최근 경보 발생 내역 (확인 버튼 포함)
  document.getElementById("alertCountBadge").textContent = `최근 ${alerts.length}건`;
  const alarmsEl = document.getElementById("overviewAlarmsBody");
  if (!alerts.length) {
    alarmsEl.innerHTML = '<div class="alarm"><small>발생한 경고가 없습니다.</small></div>';
  } else {
    alarmsEl.innerHTML = alerts
      .slice(0, 8)
      .map(
        (a) => `
        <div class="alarm">
          <i class="sev ${a.severity === "CRITICAL" ? "" : "y"}"></i>
          <div>
            <b>[${esc(a.alert_type)}] ${esc(a.message)}</b>
            <small>수위 ${esc(a.water_depth_cm ?? "-")}cm · AI ${esc(a.ai_score ?? "-")}</small>
          </div>
          <div class="alarm-right">
            <time>${(a.created_at || "").slice(11, 19)}</time>
            ${a.has_snapshot ? `<button type="button" class="zero-btn" style="padding:2px 7px;font-size:10px" onclick="openAlertSnapshotModal(${Number(a.id)}, '${esc(a.alert_type)} · ${esc((a.created_at || "").slice(11, 19))}')">📷 캡처</button>` : ""}
            ${(a.device_id || "esp32-drain-01") === "esp32-drain-01" ? `<button type="button" class="cam-mini-btn" onclick="openCoralCameraModal('${esc(a.alert_type)} · 수위 ${esc(a.water_depth_cm ?? "-")}cm')">📹 캠</button>` : ""}
            ${a.acknowledged ? '<span style="color:#6c8b9c;font-size:10px">확인됨</span>' : `<button class="ack-btn" onclick="ackAlert(${a.id})">확인</button>`}
          </div>
        </div>`
      )
      .join("");
  }

  // 하단 3: 시스템 통신 상태 (+ DB·AI v4 Fusion 연동)
  const espEl = document.getElementById("healthEsp");
  espEl.textContent = isOnline ? `ONLINE (${latest?.rssi ?? "-"}dBm)` : "OFFLINE";
  espEl.className = `pill ${isOnline ? "ok" : "bad"}`;

  const v4El = document.getElementById("healthV4");
  const v4FusEl = document.getElementById("healthV4Fusion");
  if (v4El && v4FusEl) {
    if (v4Data && v4Data.available) {
      v4El.textContent = v4Data.worker_ok ? "RUNNING" : "DEGRADED";
      v4El.className = `pill ${v4Data.worker_ok ? "ok" : "warn"}`;
      const devEntry =
        (Array.isArray(v4Data.data) ? v4Data.data.find((x) => x.device_id === activeDeviceId) : v4Data.data?.[activeDeviceId]) || null;
      if (devEntry) {
        const fus = devEntry.fusion || devEntry.freshness || "NO_DATA";
        const ma = devEntry.model_a || "-";
        const mb = devEntry.model_b || "-";
        const mc = devEntry.model_c || "-";
        v4FusEl.textContent = `${ma[0]}/${mb[0]}/${mc[0]} → ${fus}`;
        v4FusEl.className = `pill ${fus === "ANOMALY" || fus === "SENSOR_ERROR" ? "bad" : fus === "NORMAL" ? "ok" : "warn"}`;
      } else {
        v4FusEl.textContent = "수신 대기";
        v4FusEl.className = "pill warn";
      }
    } else {
      v4El.textContent = "미실행 (:8088)";
      v4El.className = "pill warn";
      v4FusEl.textContent = "-";
      v4FusEl.className = "pill warn";
    }
  }

  // 탭 2: 수위 트렌드
  renderLevelTrends(logs);

  // 탭 3: 경보 전체 테이블
  document.getElementById("alarmTableBody").innerHTML = alerts.length
    ? alerts
        .map(
          (a) => `<tr>
            <td>${esc(a.created_at || "-")}</td>
            <td><b>${esc(a.alert_type)}</b></td>
            <td><span class="pill ${pillClass(a.severity)}">${esc(a.severity)}</span></td>
            <td>${esc(a.message)}</td>
            <td>${esc(a.water_depth_cm ?? "-")} cm / ${esc(a.ai_score ?? "-")}</td>
            <td>${a.has_snapshot ? `<button type="button" class="zero-btn" style="padding:2px 7px;font-size:10px;margin-right:4px" onclick="openAlertSnapshotModal(${Number(a.id)}, '${esc(a.alert_type)} · ${esc((a.created_at || "").slice(11, 19))}')">📷 캡처</button>` : ""}${(a.device_id || "esp32-drain-01") === "esp32-drain-01" ? `<button type="button" class="cam-mini-btn" style="margin-right:4px" onclick="openCoralCameraModal('${esc(a.alert_type)} · 수위 ${esc(a.water_depth_cm ?? "-")}cm')">📹 캠</button>` : ""}${a.acknowledged ? "확인됨" : `<button class="ack-btn" onclick="ackAlert(${Number(a.id)})">확인</button>`}</td>
          </tr>`
        )
        .join("")
    : '<tr><td colspan="6">경보 이력이 없습니다.</td></tr>';

  // 탭 4: 전체 등록 장치 현황 (#1, #2 모두 표시) & 최근 로그
  const deviceRows = allDevicesCache.length
    ? allDevicesCache
    : [{ device: device || { device_id: activeDeviceId, location_name: "-", mqtt_status: "offline" }, latest }];
  document.getElementById("deviceTableBody").innerHTML = deviceRows
    .map((item) => {
      const d = item.device;
      const lat = item.latest;
      const on = d.mqtt_status === "online";
      const camCell =
        d.device_id === "esp32-drain-01"
          ? `<button type="button" class="zero-btn" onclick="event.stopPropagation();openCoralCameraModal('장치 현황 · 배수로 1 실시간 현장 카메라')">📹 캠 보기</button>`
          : `<span style="color:#94a3b8;font-size:10px">-</span>`;
      return `<tr style="cursor:pointer" onclick="switchActiveDevice('${esc(d.device_id)}')">
        <td><span class="live-tag">LIVE</span><b>${esc(d.device_id)}</b></td>
        <td>${esc(d.location_name || "-")}</td>
        <td><span class="pill ${on ? "ok" : "bad"}">${on ? "ONLINE" : "OFFLINE"}</span></td>
        <td>${esc(lat?.rssi ?? "-")} dBm</td>
        <td>${esc(lat?.latency_ms ?? "-")} ms</td>
        <td>${esc(d.last_seen_at || "-")}</td>
        <td>${camCell}</td>
      </tr>`;
    })
    .join("");

  document.getElementById("logsTableBody").innerHTML = logs.length
    ? [...logs]
        .reverse()
        .slice(0, 20)
        .map(
          (r) => `<tr>
            <td>${r.measured_at || "-"}</td>
            <td>#${r.seq_no}</td>
            <td>${r.distance_cm ?? "-"}</td>
            <td><b>${r.water_depth_cm !== null ? Number(r.water_depth_cm).toFixed(2) : "-"}</b></td>
            <td>${r.rate_cm_per_min !== null ? Number(r.rate_cm_per_min).toFixed(1) : "-"}</td>
            <td>${r.ai_anomaly_score !== null ? Number(r.ai_anomaly_score).toFixed(1) : "-"}</td>
            <td><span class="pill ${pillClass(r.status_label)}">${statusKor(r.status_label)}</span></td>
          </tr>`
        )
        .join("")
    : '<tr><td colspan="7">수신된 측정 로그가 없습니다.</td></tr>';
}

function openTrendNode(id) {
  selectedTrendId = id;
  showPage("level");
  renderLevelTrends(liveLogsCache);
}

function renderLevelTrends(logs) {
  const counts = ["정상", "주의", "위험"].map((s) => samcheokNodes.filter((n) => n.status === s).length);
  document.getElementById("levelSummary").innerHTML = `
    <span class="level-summary-pill">전체 ${samcheokNodes.length}개 지점 (LIVE 2개소 연동)</span>
    <span class="level-summary-pill">정상 ${counts[0]}</span>
    <span class="level-summary-pill">주의 ${counts[1]}</span>
    <span class="level-summary-pill">위험 ${counts[2]}</span>
  `;

  document.getElementById("levelNodeGrid").innerHTML = samcheokNodes
    .map((n, idx) => {
      const vals = n.live && n.deviceId === activeDeviceId ? logs.map((r) => r.water_depth_cm || 0) : staticHistories[idx];
      const dot = n.status === "위험" ? "node-status-danger" : n.status === "주의" ? "node-status-warn" : "node-status-normal";
      const color = n.live ? "#48c8ee" : "#5ce0b2";
      const onClick = n.live && n.deviceId ? `switchActiveDevice('${n.deviceId}')` : `selectTrendNode('${n.id}')`;
      return `<button class="level-node-card ${n.id === selectedTrendId ? "selected" : ""}" onclick="${onClick}">
        <i class="node-status-dot ${dot}"></i>
        <span class="level-node-name">${n.live ? "★ " : ""}${n.id}</span>
        <span class="level-node-reading">${n.cm.toFixed(1)} cm · ${n.status}</span>
        ${sparklineSvg(vals, color)}
      </button>`;
    })
    .join("");

  selectTrendNode(selectedTrendId);
}

function selectTrendNode(id) {
  selectedTrendId = id;
  const idx = samcheokNodes.findIndex((n) => n.id === id);
  const n = samcheokNodes[idx] || samcheokNodes[0];
  document.getElementById("detailChartTitle").textContent = `${n.id} 수위 상세 추이`;
  document.getElementById("detailSubtitle").textContent = n.live ? `${n.deviceId} 실시간 스트림` : "삼척 시범 구역 참고";
  const dot = n.status === "위험" ? "node-status-danger" : n.status === "주의" ? "node-status-warn" : "node-status-normal";
  document.getElementById("detailNodeHeadline").innerHTML = `
    <span class="node-status-dot ${dot}"></span>
    <span>${n.status} · 현재 수위</span>
    <strong>${n.cm.toFixed(2)} cm</strong>
    <span>AI 이상 점수: ${n.ai.toFixed(1)} / 100</span>
  `;

  const chartLogs = n.live && n.deviceId === activeDeviceId
    ? liveLogsCache
    : staticHistories[idx].map((v) => ({ measured_at: "00:00:00", water_depth_cm: v, ai_anomaly_score: n.ai }));
  document.getElementById("levelDetailChart").innerHTML = buildDualSvgChart(chartLogs, n.warn, n.crit, 740, 295);
}

// ===== 7. 경고 확인 및 시연 컨트롤 =====
async function calibrateZero(deviceId, btn) {
  const origText = btn ? btn.textContent : "⌖ 영점 조절";
  if (btn) {
    btn.disabled = true;
    btn.classList.remove("done", "err");
    btn.textContent = "조절 중...";
  }
  try {
    const res = await fetch(`/api/devices/${encodeURIComponent(deviceId)}/calibrate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      throw new Error(data.message || "영점 조절 실패");
    }
    if (btn) {
      btn.classList.add("done");
      btn.textContent = `✓ 영점 (${Number(data.sensor_height_cm).toFixed(1)}cm)`;
    }
    fetchDashboard();
  } catch (e) {
    if (btn) {
      btn.classList.add("err");
      btn.textContent = "측정값 없음";
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      setTimeout(() => {
        btn.classList.remove("done", "err");
        btn.textContent = origText;
      }, 2600);
    }
  }
}

async function ackAlert(alertId) {
  await fetch(`/api/alerts/${alertId}/ack`, { method: "POST" });
  fetchDashboard();
}

async function triggerScenario(scenario) {
  const targetSel = document.getElementById("simTarget");
  const targetVal = targetSel ? targetSel.value : activeDeviceId;
  const targets = targetVal === "all" ? ["esp32-drain-01", "esp32-drain-02"] : [targetVal];
  await Promise.all(
    targets.map((device_id) =>
      fetch("/api/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device_id, scenario }),
      })
    )
  );
  fetchDashboard();
}

let streamTimer = null;
let cycleStep = 0;
const AUTO_CYCLE_PLAN = [
  "normal", "normal", "normal", "normal",
  "rapid_rise", "rapid_rise", "rapid_rise",
  "drainage_delay", "drainage_delay", "drainage_delay",
  "irregular", "irregular", "irregular",
  "sensor_error",
  "normal", "normal", "normal",
];

async function setWebTestMode(enabled) {
  try {
    await fetch("/api/testmode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: Boolean(enabled) }),
    });
  } catch (e) {
    // ignore network error
  }
}

async function toggleAutoStream() {
  const btn = document.getElementById("toggleStreamBtn");
  if (streamTimer) {
    clearInterval(streamTimer);
    streamTimer = null;
    btn.textContent = "▶ 실시간 시연";
    btn.classList.remove("live-on");
    await setWebTestMode(false);
    fetchDashboard();
    return;
  }
  btn.textContent = "⏹ 시연 중지";
  btn.classList.add("live-on");
  await setWebTestMode(true);
  const tick = async () => {
    const mode = document.getElementById("streamMode").value;
    const sc = mode === "auto_cycle" ? AUTO_CYCLE_PLAN[cycleStep++ % AUTO_CYCLE_PLAN.length] : mode;
    await triggerScenario(sc);
  };
  tick();
  streamTimer = setInterval(tick, 1200);
}

// ===== 8. 삼척시 실시간 날씨 (Open-Meteo) =====
function weatherText(code) {
  if (code === 0) return ["맑음", "☀️"];
  if (code === 1) return ["대체로 맑음", "🌤️"];
  if (code === 2) return ["구름 조금", "⛅"];
  if (code === 3) return ["흐림", "☁️"];
  if (code === 45 || code === 48) return ["안개", "🌫️"];
  if ([51, 53, 55, 56, 57].includes(code)) return ["이슬비", "🌦️"];
  if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return ["비", "🌧️"];
  if ([71, 73, 75, 77, 85, 86].includes(code)) return ["눈", "🌨️"];
  if ([95, 96, 99].includes(code)) return ["뇌우", "⛈️"];
  return ["날씨 정보", "🌥️"];
}

function loadSamcheokWeather() {
  const boxes = [document.getElementById("weatherPanel"), document.getElementById("weatherPanelLevel")].filter(Boolean);
  if (!boxes.length) return;
  const url =
    "https://api.open-meteo.com/v1/forecast?latitude=37.4499&longitude=129.1652&current=temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m&hourly=temperature_2m,precipitation_probability,precipitation,weather_code&forecast_days=1&timezone=Asia%2FSeoul";
  fetch(url)
    .then((r) => {
      if (!r.ok) throw new Error("weather");
      return r.json();
    })
    .then((data) => {
      const c = data.current, h = data.hourly;
      const desc = weatherText(c.weather_code);
      const at = c.time.slice(11, 16);
      let idx = h.time.findIndex((t) => t >= c.time.slice(0, 13) + ":00");
      if (idx < 0) idx = 0;
      const hours = Array.from({ length: 6 }, (_, k) => {
        const i = Math.min(idx + k, h.time.length - 1);
        const prob = h.precipitation_probability[i] || 0;
        const mm = h.precipitation[i] || 0;
        const height = Math.max(3, Math.min(30, prob * 0.3));
        return `<div class="rain-hour">
          <time>${h.time[i].slice(11, 16)}</time>
          <span class="rain-percent">${prob}%</span>
          <div class="rain-bar-track"><i class="rain-bar" style="height:${height}px;opacity:${prob ? 0.95 : 0.3}"></i></div>
          <span class="rain-amount">${mm.toFixed(1)} mm</span>
        </div>`;
      }).join("");
      const html = `
        <div class="weather-current">
          <div>
            <span class="weather-place">삼척 현재 날씨 · ${at} 기준</span>
            <div class="weather-symbol">${desc[1]}</div>
            <div class="weather-condition">${desc[0]}</div>
          </div>
          <div>
            <div class="weather-temp">${Math.round(c.temperature_2m)}°</div>
            <div class="weather-current-meta">
              <div class="weather-metric"><small>강수량</small><strong>${Number(c.precipitation || 0).toFixed(1)} mm</strong></div>
              <div class="weather-metric"><small>습도</small><strong>${c.relative_humidity_2m}%</strong></div>
              <div class="weather-metric"><small>풍속</small><strong>${Math.round(c.wind_speed_10m)} km/h</strong></div>
            </div>
          </div>
        </div>
        <div class="rain-forecast-title"><span>시간대별 강수 전망</span><span>강수확률 · 예상량</span></div>
        <div class="rain-forecast">${hours}</div>
      `;
      boxes.forEach((b) => { b.innerHTML = html; });
    })
    .catch(() => {
      const errHtml = '<div class="weather-error">오프라인 환경이거나 날씨 서버에 연결할 수 없습니다.<br>(센서·AI 감시 기능은 정상 동작 중)</div>';
      boxes.forEach((b) => { b.innerHTML = errHtml; });
    });
}

// ===== 8-1. Coral 카메라 노드 상태 조회 및 ESP #1 경고 클릭 시 팝업 송출 =====
let cameraStreamingActive = false;
let coralCameraAvailable = false;
let coralDirectUrl = "";

async function pollCoralCameraStatus() {
  const healthEl = document.getElementById("healthCoralCam");
  const metaEl = document.getElementById("coralCamMeta");
  try {
    const res = await fetch("/api/camera/status", { cache: "no-store" });
    const data = await res.json();
    coralCameraAvailable = Boolean(data && data.available);
    coralDirectUrl = coralCameraAvailable && data.url ? String(data.url).replace(/\/$/, "") : "";
    if (healthEl) {
      const tpuTag = data.tpu_enabled && data.inference_ms != null ? `TPU ${data.inference_ms}ms` : (data.device || "/dev/video1");
      const debrisTag = data.debris_detected ? " · 이물질!" : "";
      healthEl.textContent = coralCameraAvailable ? `ONLINE (${tpuTag}${debrisTag})` : "OFFLINE";
      healthEl.className = `pill ${coralCameraAvailable ? (data.debris_detected ? "bad" : "ok") : "bad"}`;
    }
    if (metaEl && data.url) {
      const tpuInfo = data.tpu_enabled && data.inference_ms != null ? `Edge TPU ${data.inference_ms}ms` : "Coral";
      metaEl.textContent = `${tpuInfo} · ${data.bg_calibrated ? "이물질감지 ON" : "기준 미설정"}`;
    }
  } catch (e) {
    coralCameraAvailable = false;
    coralDirectUrl = "";
    if (healthEl) {
      healthEl.textContent = "OFFLINE";
      healthEl.className = "pill bad";
    }
  }
}

let cameraModalMode = "live"; // "live" | "snapshot"

function openAlertSnapshotModal(alertId, labelText) {
  const modal = document.getElementById("coralCamModal");
  const img = document.getElementById("coralCamImg");
  const reasonEl = document.getElementById("coralCamReason");
  const badge = document.getElementById("coralCamBadge");
  const snapBtn = document.getElementById("coralCamSnapBtn");
  if (!modal || !img) return;
  cameraModalMode = "snapshot";
  cameraStreamingActive = false;
  modal.classList.add("open");
  const url = `/api/alerts/${Number(alertId)}/snapshot`;
  img.src = `${url}?t=${Date.now()}`;
  if (reasonEl) reasonEl.textContent = `경고 자동 캡처 (#${alertId}) · ${labelText || ""}`;
  if (badge) {
    badge.textContent = "📷 자동 캡처 기록";
    badge.className = "pill warn";
  }
  if (snapBtn) snapBtn.href = url;
}

function openCoralCameraModal(reasonText) {
  const modal = document.getElementById("coralCamModal");
  const img = document.getElementById("coralCamImg");
  const reasonEl = document.getElementById("coralCamReason");
  const badge = document.getElementById("coralCamBadge");
  const snapBtn = document.getElementById("coralCamSnapBtn");
  if (!modal || !img) return;
  cameraModalMode = "live";
  modal.classList.add("open");
  if (snapBtn) snapBtn.href = "/api/camera/snapshot";
  if (reasonEl) {
    reasonEl.textContent = coralCameraAvailable
      ? reasonText || "배수로 1 경고 감지 · 실시간 현장 영상"
      : "Coral 카메라 노드가 현재 오프라인입니다 (전원/Wi-Fi 확인)";
  }
  if (badge) {
    badge.textContent = coralCameraAvailable ? "🚨 LIVE 송출 중" : "오프라인";
    badge.className = `pill ${coralCameraAvailable ? "bad" : "warn"}`;
  }
  if (!cameraStreamingActive && coralCameraAvailable) {
    // Gunicorn sync 워커 블로킹을 피하기 위해 Coral IPv4 직결 스트림 우선 사용
    const streamUrl = coralDirectUrl ? `${coralDirectUrl}/stream?t=${Date.now()}` : `/api/camera/stream?t=${Date.now()}`;
    img.src = streamUrl;
    cameraStreamingActive = true;
  }
}

function closeCoralCameraModal() {
  const modal = document.getElementById("coralCamModal");
  const img = document.getElementById("coralCamImg");
  if (modal) modal.classList.remove("open");
  if (img) {
    img.removeAttribute("src");
  }
  cameraStreamingActive = false;
  cameraModalMode = "live";
}

async function calibrateCoralBg(btn) {
  const orig = btn ? btn.textContent : "⌖ 빈 배수로 기준";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "설정 중...";
  }
  try {
    const res = await fetch("/api/camera/calibrate_bg", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error("fail");
    if (btn) {
      btn.classList.add("done");
      btn.textContent = "✓ 기준 저장됨";
    }
    pollCoralCameraStatus();
  } catch (e) {
    if (btn) {
      btn.classList.add("err");
      btn.textContent = "설정 실패";
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      setTimeout(() => {
        btn.classList.remove("done", "err");
        btn.textContent = orig;
      }, 2400);
    }
  }
}

function updateCoralCameraPanel(n1, n2) {
  const modal = document.getElementById("coralCamModal");
  const reasonEl = document.getElementById("coralCamReason");
  if (modal && modal.classList.contains("open") && cameraModalMode === "live" && reasonEl && n1) {
    reasonEl.textContent = `배수로 1 ${n1.status} · 수위 ${n1.cm.toFixed(1)}cm · AI ${n1.ai.toFixed(1)}`;
  }
}

function visionCatBadge(cat) {
  const c = String(cat || "OBJECT").toUpperCase();
  if (c === "DEBRIS") return '<span class="pill bad">이물질</span>';
  if (c === "PERSON") return '<span class="pill warn">접근자</span>';
  return '<span class="pill ok">사물</span>';
}

async function pollVisionEvents() {
  const bodyEl = document.getElementById("visionEventsBody");
  const badgeEl = document.getElementById("visionSummaryBadge");
  const liveEl = document.getElementById("visionLiveStrip");
  if (!bodyEl) return;
  try {
    const res = await fetch(`/api/vision/events?device_id=${encodeURIComponent(activeDeviceId)}&limit=12`);
    const data = await res.json();
    const sum = data.summary || {};
    const events = data.events || [];
    const liveObjs = data.live_objects || [];

    if (badgeEl) {
      const msTxt = data.inference_ms != null ? `${data.inference_ms}ms · ` : "";
      badgeEl.textContent = `${msTxt}DB ${sum.total_events || 0}건 (이물질 ${sum.debris_events || 0})`;
    }
    if (liveEl) {
      if (liveObjs.length) {
        const chips = liveObjs
          .slice(0, 4)
          .map((o) => {
            const cls = o.category === "DEBRIS" ? "debris" : o.category === "PERSON" ? "person" : "";
            return `<span class="vision-chip ${cls}">${esc(o.label)} ${Math.round((o.score || 0) * 100)}%</span>`;
          })
          .join("");
        liveEl.innerHTML = `<span>현재:</span>${chips}`;
      } else {
        liveEl.innerHTML = '<span>현재:</span><span style="color:#94a3b8">감지된 물체 없음</span>';
      }
    }
    if (!events.length) {
      bodyEl.innerHTML = '<tr><td colspan="4" style="color:#64748b;text-align:center;">감지된 객체 DB 기록이 없습니다.</td></tr>';
    } else {
      bodyEl.innerHTML = events
        .slice(0, 10)
        .map((ev) => {
          const pct = Math.round(Number(ev.confidence || 0) * 100);
          const tm = String(ev.detected_at || "").slice(11, 19) || "-";
          return `<tr>
            <td><b>${esc(ev.label)}</b></td>
            <td>${visionCatBadge(ev.category)}</td>
            <td>${pct}%</td>
            <td style="color:#64748b">${esc(tm)}</td>
          </tr>`;
        })
        .join("");
    }
  } catch (e) {
    // ignore transient poll error
  }
}

// 초기 실행
loadSamcheokWeather();
setInterval(loadSamcheokWeather, 30 * 60 * 1000);
pollCoralCameraStatus();
setInterval(pollCoralCameraStatus, 8000);
pollVisionEvents();
setInterval(pollVisionEvents, 2000);
fetchDashboard();
setInterval(fetchDashboard, 500);
