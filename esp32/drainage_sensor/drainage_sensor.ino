/*
 * 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS
 * ESP32 + A02YYUW 방수형 초음파 거리센서 + MQTT 펌웨어
 *
 * [필요 라이브러리 (Arduino IDE / PlatformIO)]
 *  - PubSubClient (by Nick O'Leary)
 *  - ArduinoJson (v7 이상 권장)
 *
 * [A02YYUW 배선 (UART 9600bps)]
 *  - Red (VCC)   -> ESP32 5V 또는 3.3V (A02YYUW는 3.3V~5V 지원)
 *  - Black (GND) -> ESP32 GND
 *  - Yellow (TX) -> ESP32 GPIO 16 (RX2)
 *  - White (RX)  -> ESP32 GPIO 17 (TX2) (자동 출력 모드에서는 미연결 가능)
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <HardwareSerial.h>
#include <time.h>

// ===================== 사용자 환경 설정 =====================
const char* WIFI_SSID       = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD   = "YOUR_WIFI_PASSWORD";

const char* MQTT_BROKER     = "192.168.0.100";   // Raspberry Pi 4 IP 주소
const int   MQTT_PORT       = 1883;
const char* MQTT_USER       = "";                // 인증 미사용 시 빈 문자열
const char* MQTT_PASS       = "";

const char* DEVICE_ID       = "esp32-drain-01";
String topicData            = String("samcheok/drainage/") + DEVICE_ID + "/data";
String topicStatus          = String("samcheok/drainage/") + DEVICE_ID + "/status";

// 배수로 모형 설정 (실제 모형 높이에 맞게 보정)
const float SENSOR_HEIGHT_CM     = 30.0f;  // 바닥부터 센서까지 거리(cm)
const float MIN_VALID_DIST_CM    = 3.0f;   // A02YYUW 최소 측정 거리(3cm)
const float MAX_VALID_DIST_CM    = 450.0f; // A02YYUW 최대 측정 거리(450cm)

// 측정 및 전송 주기 (기획안 목표: 5초)
const unsigned long PUBLISH_INTERVAL_MS = 5000UL;
const int SAMPLE_COUNT = 5;                // 중앙값 필터 샘플 수

// UART2 핀 설정 (A02YYUW)
static const int SENSOR_RX_PIN = 16;
static const int SENSOR_TX_PIN = 17;

HardwareSerial SensorSerial(2);
WiFiClient espClient;
PubSubClient mqttClient(espClient);

unsigned long lastPublishMs = 0;
unsigned long seqNo = 0;

struct SensorReading {
    bool valid;
    float distanceCm;
    String status; // "ok", "timeout", "checksum_error", "out_of_range"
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
        // 한국 표준시(KST, UTC+9) NTP 동기화
        configTime(9 * 3600, 0, "pool.ntp.org", "time.nist.gov");
    } else {
        Serial.println("\n[WiFi] Connection timeout. Will retry...");
    }
}

// ===================== MQTT 연결 및 LWT =====================
bool connectMQTT() {
    if (mqttClient.connected()) return true;
    if (WiFi.status() != WL_CONNECTED) return false;

    Serial.printf("[MQTT] Connecting to %s:%d ...\n", MQTT_BROKER, MQTT_PORT);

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

// ===================== A02YYUW 단일 프레임 읽기 =====================
// 프레임 형식: [0xFF] [DATA_H] [DATA_L] [SUM]  (거리 단위: mm)
SensorReading readA02YYUWSingle(unsigned long timeoutMs = 300) {
    SensorReading res = {false, -1.0f, "timeout"};

    // 오래된 버퍼 비우기
    while (SensorSerial.available() > 16) {
        SensorSerial.read();
    }

    unsigned long start = millis();
    uint8_t frame[4];

    while (millis() - start < timeoutMs) {
        if (SensorSerial.available() >= 4) {
            if (SensorSerial.read() == 0xFF) {
                frame[0] = 0xFF;
                frame[1] = SensorSerial.read();
                frame[2] = SensorSerial.read();
                frame[3] = SensorSerial.read();

                uint8_t checksum = (frame[0] + frame[1] + frame[2]) & 0xFF;
                if (checksum != frame[3]) {
                    res.status = "checksum_error";
                    continue;
                }

                int distanceMm = (frame[1] << 8) + frame[2];
                float distanceCm = distanceMm / 10.0f;

                if (distanceCm < MIN_VALID_DIST_CM || distanceCm > MAX_VALID_DIST_CM) {
                    res.status = "out_of_range";
                    return res;
                }

                res.valid = true;
                res.distanceCm = distanceCm;
                res.status = "ok";
                return res;
            }
        }
        delay(5);
    }
    return res;
}

// ===================== 중앙값 필터링 측정 =====================
SensorReading readFilteredDistance() {
    float samples[SAMPLE_COUNT];
    int validCount = 0;
    String lastError = "timeout";

    for (int i = 0; i < SAMPLE_COUNT; i++) {
        SensorReading r = readA02YYUWSingle(300);
        if (r.valid) {
            samples[validCount++] = r.distanceCm;
        } else {
            lastError = r.status;
        }
        delay(60);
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

// ===================== 현재 시각 ISO8601 문자열 =====================
String getIsoTimestamp() {
    struct tm timeinfo;
    if (!getLocalTime(&timeinfo, 50)) {
        return "";
    }
    char buf[32];
    strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &timeinfo);
    return String(buf);
}

// ===================== Setup & Loop =====================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n=== Samcheok Drainage DSS - ESP32 Sensor Node ===");

    SensorSerial.begin(9600, SERIAL_8N1, SENSOR_RX_PIN, SENSOR_TX_PIN);
    mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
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
