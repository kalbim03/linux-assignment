/*
 * 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
 * ESP32 + HC-SR04P (3.3V~5V 초음파 거리센서, GPIO Trig/Echo 모드) + MQTT 펌웨어
 *
 * [필요 라이브러리 (Arduino IDE / PlatformIO)]
 *  - PubSubClient (by Nick O'Leary)
 *  - ArduinoJson (v7 이상 권장)
 *
 * [HC-SR04P 배선 (RCWL-9600, 3.3V 직결 가능 - 저항 분배 불필요)]
 *  - Vcc  -> ESP32 3V3
 *  - Trig -> ESP32 GPIO 32
 *  - Echo -> ESP32 GPIO 33
 *  - Gnd  -> ESP32 GND
 *  * 뒷면 R5(UART), R4(IIC) 패드가 비어있는 기본 GPIO(Trig/Echo) 모드 기준
 */

#include <WiFi.h>
#include <ESPmDNS.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <time.h>
#include <sys/time.h>

#if __has_include("secrets.h")
#include "secrets.h"
#endif

#ifndef WIFI_SSID_SECRET
#define WIFI_SSID_SECRET        "YOUR_2_4GHZ_WIFI_SSID"
#endif
#ifndef WIFI_PASSWORD_SECRET
#define WIFI_PASSWORD_SECRET    "YOUR_WIFI_PASSWORD"
#endif
#ifndef MQTT_BROKER_HOST_NAME
#define MQTT_BROKER_HOST_NAME   "ledpi"
#endif
#ifndef MQTT_BROKER_FALLBACK_IP
#define MQTT_BROKER_FALLBACK_IP "192.168.0.10"
#endif

// ===================== 사용자 환경 설정 =====================
// secrets.example.h 를 secrets.h 로 복사해 Wi-Fi / IP를 입력하세요 (gitignored)
const char* WIFI_SSID       = WIFI_SSID_SECRET;
const char* WIFI_PASSWORD   = WIFI_PASSWORD_SECRET;

// 핫스팟 IP가 바뀌어도 mDNS(ledpi.local)로 라즈베리파이 IP를 자동 탐색!
const char* MQTT_BROKER_HOST     = MQTT_BROKER_HOST_NAME;   // 라즈베리파이 호스트명 (.local 제외)
const char* MQTT_BROKER_FALLBACK = MQTT_BROKER_FALLBACK_IP; // mDNS 실패 시 사용할 예비 IP
const int   MQTT_PORT            = 1883;
const char* MQTT_USER            = "";                // 인증 미사용 시 빈 문자열
const char* MQTT_PASS            = "";

const char* DEVICE_ID       = "esp32-drain-01";
String topicData            = String("samcheok/drainage/") + DEVICE_ID + "/data";
String topicStatus          = String("samcheok/drainage/") + DEVICE_ID + "/status";

// 배수로 모형 설정 (실제 모형 높이에 맞게 보정)
const float SENSOR_HEIGHT_CM     = 30.0f;  // 바닥부터 센서까지 거리(cm)
const float MIN_VALID_DIST_CM    = 2.0f;   // HC-SR04P 최소 측정 거리(2cm)
const float MAX_VALID_DIST_CM    = 400.0f; // HC-SR04P 최대 측정 거리(400cm)

// 측정 및 전송 주기 (1초 실시간 모니터링)
const unsigned long PUBLISH_INTERVAL_MS = 1000UL;
const int SAMPLE_COUNT = 3;                // 3샘플 중앙값 필터 (빠른 응답 + 노이즈 제거)

// GPIO 핀 설정 (HC-SR04P - 3V3과 같은 쪽 줄)
static const int TRIG_PIN = 32;
static const int ECHO_PIN = 33;

WiFiClient espClient;
PubSubClient mqttClient(espClient);

unsigned long lastPublishMs = 0;
unsigned long seqNo = 0;

struct SensorReading {
    bool valid;
    float distanceCm;
    String status; // "ok", "timeout", "out_of_range"
};

// ===================== Wi-Fi & NTP =====================
void connectWiFi() {
    if (WiFi.status() == WL_CONNECTED) return;

    Serial.printf("[WiFi] Connecting to %s", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    unsigned long startMs = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - startMs < 15000UL) {
        delay(500);
        Serial.print(".");
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\n[WiFi] Connected! IP=%s, RSSI=%d dBm\n",
                      WiFi.localIP().toString().c_str(), WiFi.RSSI());
        // mDNS 시작 (ledpi.local 자동 탐색용)
        MDNS.end();
        MDNS.begin(DEVICE_ID);
        // 한국 표준시(KST, UTC+9) NTP 동기화
        configTime(9 * 3600, 0, "pool.ntp.org", "time.nist.gov");
    } else {
        Serial.println("\n[WiFi] Connection timeout. Will retry...");
    }
}

// ===================== MQTT 연결 및 LWT (mDNS 자동 탐색) =====================
bool connectMQTT() {
    if (mqttClient.connected()) return true;
    if (WiFi.status() != WL_CONNECTED) return false;

    // 1) mDNS로 라즈베리파이(ledpi.local) 현재 IP 자동 조회
    IPAddress brokerIp = MDNS.queryHost(MQTT_BROKER_HOST, 3000);
    if (brokerIp != IPAddress(0, 0, 0, 0)) {
        Serial.printf("[mDNS] Found %s.local -> %s\n",
                      MQTT_BROKER_HOST, brokerIp.toString().c_str());
        mqttClient.setServer(brokerIp, MQTT_PORT);
    } else {
        Serial.printf("[mDNS] %s.local not found, fallback -> %s\n",
                      MQTT_BROKER_HOST, MQTT_BROKER_FALLBACK);
        mqttClient.setServer(MQTT_BROKER_FALLBACK, MQTT_PORT);
    }

    Serial.printf("[MQTT] Connecting on port %d ...\n", MQTT_PORT);

    // LWT(Last Will and Testament): DEVICE_ID 기반 동적 생성
    String willPayload = String("{\"device_id\":\"") + DEVICE_ID + "\",\"status\":\"offline\"}";

    bool connected = false;
    if (strlen(MQTT_USER) > 0) {
        connected = mqttClient.connect(DEVICE_ID, MQTT_USER, MQTT_PASS,
                                       topicStatus.c_str(), 1, true, willPayload.c_str());
    } else {
        connected = mqttClient.connect(DEVICE_ID,
                                       topicStatus.c_str(), 1, true, willPayload.c_str());
    }

    if (connected) {
        Serial.println("[MQTT] Connected!");
        String onlinePayload = String("{\"device_id\":\"") + DEVICE_ID + "\",\"status\":\"online\"}";
        mqttClient.publish(topicStatus.c_str(), onlinePayload.c_str(), true);
        return true;
    }

    Serial.printf("[MQTT] Failed, rc=%d\n", mqttClient.state());
    return false;
}

// ===================== HC-SR04P 단일 거리 측정 =====================
// Trig 10us HIGH 펄스 송신 후 Echo HIGH 유지 시간(us)으로 거리(cm) 계산
SensorReading readHCSR04PSingle(unsigned long timeoutUs = 30000UL) {
    SensorReading res = {false, -1.0f, "timeout"};

    digitalWrite(TRIG_PIN, LOW);
    delayMicroseconds(2);
    digitalWrite(TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(TRIG_PIN, LOW);

    unsigned long durationUs = pulseIn(ECHO_PIN, HIGH, timeoutUs);
    if (durationUs == 0) {
        return res; // timeout (응답 없음 / 단선)
    }

    // 음속 343m/s (0.0343 cm/us), 왕복 거리이므로 2로 나눔
    float distanceCm = (durationUs * 0.0343f) / 2.0f;

    if (distanceCm < MIN_VALID_DIST_CM || distanceCm > MAX_VALID_DIST_CM) {
        res.status = "out_of_range";
        return res;
    }

    res.valid = true;
    res.distanceCm = distanceCm;
    res.status = "ok";
    return res;
}

// ===================== 중앙값 필터링 측정 =====================
SensorReading readFilteredDistance() {
    float samples[SAMPLE_COUNT];
    int validCount = 0;
    String lastError = "timeout";

    for (int i = 0; i < SAMPLE_COUNT; i++) {
        SensorReading r = readHCSR04PSingle(30000UL);
        if (r.valid) {
            samples[validCount++] = r.distanceCm;
        } else {
            lastError = r.status;
        }
        delay(30); // 초음파 잔향(에코) 간섭 방지 대기
    }

    if (validCount == 0) {
        return {false, -1.0f, lastError};
    }

    // 단순 삽입 정렬 후 중앙값 선택 (스파이크 노이즈 제거)
    for (int i = 1; i < validCount; i++) {
        float key = samples[i];
        int j = i - 1;
        while (j >= 0 && samples[j] > key) {
            samples[j + 1] = samples[j];
            j--;
        }
        samples[j + 1] = key;
    }

    float medianCm = samples[validCount / 2];
    return {true, medianCm, "ok"};
}

// ===================== 현재 시각 ISO8601 및 Epoch(ms) =====================
String getIsoTimestamp() {
    struct tm timeinfo;
    if (!getLocalTime(&timeinfo, 50)) {
        return "";
    }
    char buf[32];
    strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &timeinfo);
    return String(buf);
}

int64_t getEpochMs() {
    struct timeval tv;
    if (gettimeofday(&tv, nullptr) != 0 || tv.tv_sec < 1700000000) {
        return 0; // NTP 동기화 전
    }
    return (int64_t)tv.tv_sec * 1000LL + (int64_t)(tv.tv_usec / 1000);
}

// ===================== Setup & Loop =====================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n=== Samcheok Drainage DSS - ESP32 (HC-SR04P) Sensor Node ===");

    pinMode(TRIG_PIN, OUTPUT);
    pinMode(ECHO_PIN, INPUT);
    digitalWrite(TRIG_PIN, LOW);

    mqttClient.setServer(MQTT_BROKER_FALLBACK, MQTT_PORT);
    mqttClient.setBufferSize(512); // 기본 256B 초과 시 조용히 발행 실패하는 문제 방지
    mqttClient.setKeepAlive(15);

    connectWiFi();
    connectMQTT();
}

void loop() {
    if (WiFi.status() != WL_CONNECTED) {
        connectWiFi();
    }
    if (!mqttClient.connected()) {
        static unsigned long lastReconnectMs = 0;
        if (millis() - lastReconnectMs > 3000UL) {
            lastReconnectMs = millis();
            connectMQTT();
        }
    } else {
        mqttClient.loop();
    }

    unsigned long now = millis();
    if (now - lastPublishMs >= PUBLISH_INTERVAL_MS) {
        lastPublishMs = now;
        seqNo++;

        SensorReading reading = readFilteredDistance();
        float waterDepthCm = -1.0f;
        if (reading.valid) {
            waterDepthCm = SENSOR_HEIGHT_CM - reading.distanceCm;
            if (waterDepthCm < 0.0f) waterDepthCm = 0.0f;
        }

        JsonDocument doc;
        doc["device_id"]      = DEVICE_ID;
        doc["seq_no"]         = seqNo;
        doc["measured_at"]    = getIsoTimestamp();
        int64_t tsMs          = getEpochMs();
        if (tsMs > 0) {
            doc["measured_ts_ms"] = tsMs;
        }
        doc["sensor_status"]  = reading.status;
        doc["rssi"]           = WiFi.RSSI();

        if (reading.valid) {
            doc["distance_cm"]    = round(reading.distanceCm * 100.0f) / 100.0f;
            doc["water_depth_cm"] = round(waterDepthCm * 100.0f) / 100.0f;
        } else {
            doc["distance_cm"]    = nullptr;
            doc["water_depth_cm"] = nullptr;
        }

        char payload[320];
        serializeJson(doc, payload, sizeof(payload));

        if (mqttClient.connected()) {
            bool ok = mqttClient.publish(topicData.c_str(), payload, false);
            Serial.printf("[PUB #%lu] %s -> %s\n", seqNo, ok ? "OK" : "FAIL", payload);
        } else {
            Serial.printf("[OFFLINE #%lu] %s\n", seqNo, payload);
        }
    }
}
