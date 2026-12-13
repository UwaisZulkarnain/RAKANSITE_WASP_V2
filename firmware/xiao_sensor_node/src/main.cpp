#include <Arduino.h>
#include <DHT.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/semphr.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <ctype.h>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Missing secrets.h"
#endif

#ifndef TLS_ALLOW_INSECURE
#define TLS_ALLOW_INSECURE 1
#endif

constexpr uint8_t DHT_PIN = 2;
constexpr uint8_t MQ2_PIN = 1;
constexpr uint8_t PIR_PIN = 7;
constexpr int LED_PIN = LED_BUILTIN;
#define STATUS_LED_PIN 9
constexpr int BUZZER_PIN = -1;
constexpr unsigned long SAMPLE_INTERVAL_MS = 2000;
constexpr unsigned long ALERT_DURATION_MS = 3000;
constexpr unsigned long ADC_SAMPLE_INTERVAL_US = 2000;
constexpr int ADC_SAMPLE_COUNT = 16;
constexpr unsigned long DHT_KEEP_GOOD_MS = 10000;
constexpr unsigned long DHT_READ_INTERVAL_MS = 2000;
constexpr unsigned long DHT_BOOT_PROBE_DELAY_MS = 1100;
constexpr size_t RING_CAPACITY = 300;

enum PathMode { MODE_AUTO, MODE_LAN, MODE_CLOUD, MODE_SERIAL };
enum ModeSource { SRC_SERIAL, SRC_LAN, SRC_ROW };
volatile PathMode pathMode = MODE_AUTO;
volatile bool cloudCopy = false;
volatile uint32_t modeRev = 0;

struct Sample {
  int64_t boot_id;
  uint32_t seq;
  float temperature;
  float humidity;
  bool dht_ok;
  int gas_raw;
  int gas_mv;
  int motion;
  int alert;
  int uptime_s;
  unsigned long age_ms;
  bool cloud_sent;
  bool lan_sent;
};

DHT dht11(DHT_PIN, DHT11);
DHT dht22(DHT_PIN, DHT22);

Sample ring[RING_CAPACITY];
size_t ringHead = 0;
size_t ringCount = 0;
SemaphoreHandle_t ringMutex;
SemaphoreHandle_t modeMutex;
TaskHandle_t uploaderHandle;

const char* dhtType = "none";
bool dhtOk = false;
bool dhtProbeComplete = false;
bool alertActive = false;
bool lanDown = false;
bool wifiConnected = false;
bool wifiInitialized = false;
bool wifiScanInProgress = false;
bool tlsVerified = true;
bool sampling = false;
bool hasGoodDhtReading = false;
int dhtFailures = 0;
uint32_t samples = 0;
uint32_t seq = 0;
int64_t bootId = 0;
int dropped = 0;
int rejected = 0;
volatile uint32_t cloudOk = 0;
uint32_t modeRowFail = 0;
uint32_t cloudFail = 0;
uint32_t lanOk = 0;
uint32_t lanFail = 0;
int tier = 0;
int lanCode = 0;
int cloudCode = 0;
unsigned long lanMs = 0;
unsigned long cloudMs = 0;
uint32_t lanTry = 0;
uint32_t cloudTry = 0;
char lanErr[32] = "none";
char cloudErr[32] = "none";
char lanHost[64] = "unknown";
char keyKind[16] = "unknown";
int keyLen = 0;
volatile int wifi_reason = 0;
volatile uint32_t lastLanOkMs = 0;
volatile uint32_t lastCloudOkMs = 0;
volatile uint32_t ledTestStartMs = 0;
volatile uint32_t ledTestEndMs = 0;
unsigned long alertStartedAt = 0;
unsigned long lastSampleStartedAt = 0;
unsigned long lastGoodDhtAt = 0;
unsigned long lastDhtReadAt = 0;
unsigned long nextAdcSampleAt = 0;
volatile unsigned long lastCloudSuccessAt = 0;
unsigned long lastLanSuccessAt = 0;
unsigned long cloudBackoffUntil = 0;
unsigned long lastLanProbeAt = 0;
unsigned long lastCloudMirrorAt = 0;
unsigned long lastCloudLiveAt = 0;
unsigned long lastModeRowPollAt = 0;
uint32_t consecutiveLanFail = 0;
uint32_t consecutiveCloudFail = 0;
long gasSum = 0;
long gasMvSum = 0;
int adcSamples = 0;
int gasLevel = 0;
int gasMillivolts = 0;
float lastTemperature = 0.0f;
float lastHumidity = 0.0f;
const char* modeName(PathMode mode) {
  switch (mode) {
    case MODE_LAN: return "LAN";
    case MODE_CLOUD: return "CLOUD";
    case MODE_SERIAL: return "SERIAL";
    default: return "AUTO";
  }
}

bool parseModeName(const char* name, PathMode& mode) {
  if (strcmp(name, "AUTO") == 0) mode = MODE_AUTO;
  else if (strcmp(name, "LAN") == 0) mode = MODE_LAN;
  else if (strcmp(name, "CLOUD") == 0) mode = MODE_CLOUD;
  else if (strcmp(name, "SERIAL") == 0) mode = MODE_SERIAL;
  else return false;
  return true;
}

void initializeWifi() {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(100);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  wifiInitialized = true;
}

bool cloudUploadsActive() {
  PathMode mode = pathMode;
  if (mode == MODE_CLOUD) return true;
  if (mode == MODE_AUTO && lanDown) return true;
  return (mode == MODE_AUTO || mode == MODE_LAN) && cloudCopy && !lanDown;
}

float cloudAgeSeconds() {
  if (lastCloudSuccessAt == 0) return -1.0f;
  return (millis() - lastCloudSuccessAt) / 1000.0f;
}

String modeMetadataFields() {
  char fields[180];
  snprintf(fields, sizeof(fields),
    "\"mode\":\"%s\",\"copy\":%d,\"mrev\":%lu,\"cl_on\":%d,\"cl_ok\":%lu,\"cl_age\":%.1f",
    modeName(pathMode), cloudCopy ? 1 : 0, (unsigned long)modeRev,
    cloudUploadsActive() ? 1 : 0, (unsigned long)cloudOk, cloudAgeSeconds());
  return String(fields);
}

const char* modeSourceName(ModeSource source) {
  switch (source) {
    case SRC_LAN: return "lan";
    case SRC_ROW: return "row";
    default: return "serial";
  }
}

void printModeAck(ModeSource source) {
  char out[112];
  snprintf(out, sizeof(out),
    "{\"mode_ack\":\"%s\",\"copy\":%d,\"rev\":%lu,\"src\":\"%s\"}",
    modeName(pathMode), cloudCopy ? 1 : 0, (unsigned long)modeRev,
    modeSourceName(source));
  Serial.println(out);
}

void printModeNack(const char* reason) {
  char out[96];
  snprintf(out, sizeof(out), "{\"mode_nack\":\"%s\"}", reason);
  Serial.println(out);
}

bool applyMode(PathMode mode, bool copy, uint32_t rev, ModeSource source) {
  PathMode previous;
  bool previousCopy;
  if (modeMutex) xSemaphoreTake(modeMutex, portMAX_DELAY);
  const bool serialManual = source == SRC_SERIAL && rev == 0;
  const bool revisionAccepted = rev > 0 && rev > modeRev;
  if (!serialManual && !revisionAccepted) {
    if (modeMutex) xSemaphoreGive(modeMutex);
    return false;
  }
  previous = pathMode;
  previousCopy = cloudCopy;
  pathMode = mode;
  cloudCopy = copy;
  if (revisionAccepted) modeRev = rev;
  if (mode != previous && mode != MODE_SERIAL) {
    lanDown = false;
    consecutiveLanFail = 0;
    lastLanProbeAt = 0;
  }
  if (mode != previous || copy != previousCopy) {
    lastCloudLiveAt = 0;
    lastCloudMirrorAt = 0;
    lastModeRowPollAt = 0;
  }
  if (previous == MODE_SERIAL && mode != MODE_SERIAL) {
    wifiInitialized = false;
  }
  if (modeMutex) xSemaphoreGive(modeMutex);

  if (mode == MODE_SERIAL) {
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    wifiConnected = false;
    wifiInitialized = false;
  } else if (previous == MODE_SERIAL) {
    initializeWifi();
  }
  printModeAck(source);
  return true;
}

const char* jsonFieldValue(const char* json, const char* key) {
  char pattern[32];
  snprintf(pattern, sizeof(pattern), "\"%s\"", key);
  const char* value = strstr(json, pattern);
  if (!value) return nullptr;
  value = strchr(value, ':');
  if (!value) return nullptr;
  ++value;
  while (*value == ' ' || *value == '\t' || *value == '\r' || *value == '\n') ++value;
  return value;
}

bool parseModeResponse(const String& body, PathMode& mode, bool& copy, uint32_t& rev) {
  const char* json = body.c_str();
  const char* modeValue = jsonFieldValue(json, "mode");
  if (!modeValue) return false;
  char modeText[16];
  if (*modeValue == '"') ++modeValue;
  size_t modeLength = 0;
  while (modeValue[modeLength] && modeValue[modeLength] != '"' &&
         modeValue[modeLength] != ',' && modeLength < sizeof(modeText) - 1) {
    modeText[modeLength] = modeValue[modeLength];
    ++modeLength;
  }
  modeText[modeLength] = '\0';
  if (!parseModeName(modeText, mode)) return false;

  const char* copyValue = jsonFieldValue(json, "copy");
  if (!copyValue) return false;
  if (strncmp(copyValue, "true", 4) == 0) copy = true;
  else if (strncmp(copyValue, "false", 5) == 0) copy = false;
  else copy = strtoul(copyValue, nullptr, 10) != 0;

  const char* revValue = jsonFieldValue(json, "rev");
  if (!revValue) return false;
  rev = static_cast<uint32_t>(strtoul(revValue, nullptr, 10));
  return true;
}

void applyModeResponse(const String& body, ModeSource source) {
  PathMode mode;
  bool copy;
  uint32_t rev;
  if (parseModeResponse(body, mode, copy, rev)) {
    applyMode(mode, copy, rev, source);
  }
}

void setAlert(bool enabled) {
  alertActive = enabled;
  digitalWrite(LED_PIN, enabled ? LOW : HIGH);
}

bool validDhtValue(float temperature, float humidity) {
  return !isnan(temperature) && !isnan(humidity) &&
         temperature > -50.0f && temperature < 125.0f &&
         humidity >= 0.0f && humidity <= 100.0f;
}

void probeDhtAtBoot() {
  dht11.begin();
  delay(DHT_BOOT_PROBE_DELAY_MS);
  float temperature = dht11.readTemperature();
  float humidity = dht11.readHumidity();
  if (validDhtValue(temperature, humidity)) {
    dhtType = "DHT11";
    dhtOk = true;
    lastTemperature = temperature;
    lastHumidity = humidity;
    lastGoodDhtAt = millis();
  } else {
    dht22.begin();
    delay(DHT_BOOT_PROBE_DELAY_MS);
    temperature = dht22.readTemperature();
    humidity = dht22.readHumidity();
    if (validDhtValue(temperature, humidity)) {
      dhtType = "DHT22";
      dhtOk = true;
      lastTemperature = temperature;
      lastHumidity = humidity;
      lastGoodDhtAt = millis();
    } else {
      dhtType = "none";
    }
  }
  dhtProbeComplete = true;
}

void readDht() {
  if (!dhtProbeComplete || millis() - lastDhtReadAt < DHT_READ_INTERVAL_MS) return;
  lastDhtReadAt = millis();
  float temperature, humidity;
  if (strcmp(dhtType, "DHT11") == 0) {
    temperature = dht11.readTemperature();
    humidity = dht11.readHumidity();
  } else if (strcmp(dhtType, "DHT22") == 0) {
    temperature = dht22.readTemperature();
    humidity = dht22.readHumidity();
  } else {
    temperature = NAN;
    humidity = NAN;
  }
  dhtOk = validDhtValue(temperature, humidity);
  if (dhtOk) {
    lastTemperature = temperature;
    lastHumidity = humidity;
    lastGoodDhtAt = millis();
  } else {
    ++dhtFailures;
  }
}

size_t ringDepth() {
  return ringCount;
}

void pushSample(const Sample& sample) {
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    if (ringCount < RING_CAPACITY) {
      size_t tail = (ringHead + ringCount) % RING_CAPACITY;
      ring[tail] = sample;
      ++ringCount;
    } else {
      ring[ringHead] = sample;
      ringHead = (ringHead + 1) % RING_CAPACITY;
      ++dropped;
    }
    xSemaphoreGive(ringMutex);
  }
  if (sample.alert && uploaderHandle) {
    xTaskNotifyGive(uploaderHandle);
  }
}

int ringUnsentedCountLocked() {
  int count = 0;
  for (size_t i = 0; i < ringCount; ++i) {
    const Sample& s = ring[(ringHead + i) % RING_CAPACITY];
    if (!s.cloud_sent || (!s.lan_sent && ringCount > 150)) ++count;
  }
  return count;
}

void authHeaders(HTTPClient& http) {
  http.addHeader("apikey", SUPABASE_PUBLISHABLE_KEY);
  if (strncmp(SUPABASE_PUBLISHABLE_KEY, "eyJ", 3) == 0) {
    http.addHeader("Authorization", String("Bearer ") + SUPABASE_PUBLISHABLE_KEY);
  }
  http.addHeader("Content-Type", "application/json");
  http.addHeader("Prefer", "return=minimal");
}

void pollCloudModeRow() {
  WiFiClientSecure client;
  tlsVerified = true;
#if TLS_ALLOW_INSECURE
  client.setInsecure();
  tlsVerified = false;
#endif
  HTTPClient http;
  http.setTimeout(3000);
  String url = String(SUPABASE_URL) +
    "/rest/v1/device_config?device_id=eq." + DEVICE_ID + "&select=mode,copy,rev";
  bool applied = false;
  if (http.begin(client, url)) {
    authHeaders(http);
    int code = http.GET();
    String body = code >= 200 && code < 300 ? http.getString() : String();
    http.end();
    if (code >= 200 && code < 300) {
      PathMode mode;
      bool copy;
      uint32_t rev;
      if (parseModeResponse(body, mode, copy, rev)) {
        applyMode(mode, copy, rev, SRC_ROW);
        applied = true;
      }
    }
  }
  if (!applied) ++modeRowFail;
}

String batchJson(Sample* batch, size_t count, bool includeModeMetadata = false) {
  String out = "[";
  for (size_t i = 0; i < count; ++i) {
    if (i) out += ",";
    char row[600];
    if (batch[i].dht_ok) {
      snprintf(row, sizeof(row),
        "{\"device_id\":\"%s\",\"boot_id\":%lld,\"seq\":%lu,\"temperature\":%.1f,\"humidity\":%.1f,"
        "\"gas_raw\":%d,\"gas_mv\":%d,\"motion\":%d,\"alert\":%d,\"rssi\":%d,\"uptime_s\":%d,\"fw\":\"comm-1\"}",
        DEVICE_ID, (long long)batch[i].boot_id, batch[i].seq,
        batch[i].temperature, batch[i].humidity, batch[i].gas_raw, batch[i].gas_mv,
        batch[i].motion, batch[i].alert, WiFi.RSSI(), batch[i].uptime_s);
    } else {
      snprintf(row, sizeof(row),
        "{\"device_id\":\"%s\",\"boot_id\":%lld,\"seq\":%lu,\"temperature\":null,\"humidity\":null,"
        "\"gas_raw\":%d,\"gas_mv\":%d,\"motion\":%d,\"alert\":%d,\"rssi\":%d,\"uptime_s\":%d,\"fw\":\"comm-1\"}",
        DEVICE_ID, (long long)batch[i].boot_id, batch[i].seq,
        batch[i].gas_raw, batch[i].gas_mv, batch[i].motion, batch[i].alert,
        WiFi.RSSI(), batch[i].uptime_s);
    }
    String rowJson(row);
    if (includeModeMetadata && rowJson.length() > 0) {
      rowJson.remove(rowJson.length() - 1);
      rowJson += ",";
      rowJson += modeMetadataFields();
      rowJson += "}";
    }
    out += rowJson;
  }
  out += "]";
  return out;
}

void markCloudSent(Sample* batch, size_t count, bool successful = true) {
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    for (size_t i = 0; i < count; ++i) {
      for (size_t j = 0; j < ringCount; ++j) {
        Sample& s = ring[(ringHead + j) % RING_CAPACITY];
        if (s.boot_id == batch[i].boot_id && s.seq == batch[i].seq) s.cloud_sent = true;
      }
    }
    xSemaphoreGive(ringMutex);
  }
  if (successful) {
    cloudOk = cloudOk + 1;
    consecutiveCloudFail = 0;
    lastCloudSuccessAt = millis();
    lastCloudOkMs = lastCloudSuccessAt;
  }
}

void markLanSent(Sample* batch, size_t count) {
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    for (size_t i = 0; i < count; ++i) {
      for (size_t j = 0; j < ringCount; ++j) {
        Sample& s = ring[(ringHead + j) % RING_CAPACITY];
        if (s.boot_id == batch[i].boot_id && s.seq == batch[i].seq) s.lan_sent = true;
      }
    }
    xSemaphoreGive(ringMutex);
  }
  ++lanOk;
  lastLanSuccessAt = millis();
  lastLanOkMs = millis();
}

void pruneRing() {
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    while (ringCount > 0) {
      Sample& s = ring[ringHead];
      if (s.cloud_sent || (s.lan_sent && ringCount > 200)) {
        ringHead = (ringHead + 1) % RING_CAPACITY;
        --ringCount;
      } else break;
    }
    xSemaphoreGive(ringMutex);
  }
}

void collectBatch(Sample* batch, size_t& count) {
  count = 0;
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    for (size_t i = 0; i < ringCount && count < 10; ++i) {
      Sample& s = ring[(ringHead + i) % RING_CAPACITY];
      if (!s.cloud_sent) batch[count++] = s;
    }
    xSemaphoreGive(ringMutex);
  }
}

void collectLanBatch(Sample* batch, size_t& count) {
  count = 0;
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    unsigned long now = millis();
    for (size_t i = 0; i < ringCount && count < 10; ++i) {
      Sample& s = ring[(ringHead + i) % RING_CAPACITY];
      if (!lanDown && !s.lan_sent && now-s.age_ms <= 10000) {
        batch[count++] = s;
      } else if (!lanDown && !s.lan_sent && now-s.age_ms > 10000) {
        s.lan_sent = true;
      }
    }
    xSemaphoreGive(ringMutex);
  }
}

void collectCloudBatch(Sample* batch, size_t& count) {
  count = 0;
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    for (size_t i = 0; i < ringCount && count < 10; ++i) {
      Sample& s = ring[(ringHead + i) % RING_CAPACITY];
      if (!s.cloud_sent) batch[count++] = s;
    }
    xSemaphoreGive(ringMutex);
  }
}

void collectLanProbeBatch(Sample* batch, size_t& count) {
  count = 0;
  if (xSemaphoreTake(ringMutex, portMAX_DELAY) == pdTRUE) {
    unsigned long now = millis();
    for (size_t i = 0; i < ringCount; ++i) {
      Sample& sample = ring[(ringHead + i) % RING_CAPACITY];
      if (!sample.lan_sent && now - sample.age_ms <= 10000) {
        batch[count++] = sample;
        break;
      }
    }
    xSemaphoreGive(ringMutex);
  }
}


void scanTask(void*) { // diag
  wifiScanInProgress = true;
  WiFi.disconnect(true);
  delay(100);
  int found = WiFi.scanNetworks(false, false, false, 5000);
  if (found < 0) found = 0;
  if (found > 15) found = 15;
  Serial.print(F("{\"scan\":["));
  for (int i = 0; i < found; ++i) {
    if (i > 0) Serial.print(',');
    Serial.print(F("{\"ssid\":\""));
    String ssid = WiFi.SSID(i);
    ssid.replace("\\", "\\\\");
    ssid.replace("\"", "\\\"");
    Serial.print(ssid);
    Serial.print(F("\",\"rssi\":"));
    Serial.print(WiFi.RSSI(i));
    Serial.print(F(",\"ch\":"));
    Serial.print(WiFi.channel(i));
    Serial.print(F(",\"enc\":"));
    Serial.print(WiFi.encryptionType(i) == WIFI_AUTH_OPEN ? F("false") : F("true"));
    Serial.print('}');
  }
  Serial.println(F("]}"));
  WiFi.scanDelete();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  wifiScanInProgress = false;
  vTaskDelete(nullptr);
}

const char* ledStateName() {
  uint32_t now = millis();
  if (ledTestEndMs != 0 && now < ledTestEndMs) {
    uint32_t elapsed = now - ledTestStartMs;
    if (elapsed < 2000) return "solid";
    if (elapsed < 6000) return "slow";
    return "fast";
  }
  bool lanUp = lastLanOkMs != 0 && (now - lastLanOkMs) < 15000;
  bool cloudUp = lastCloudOkMs != 0 && (now - lastCloudOkMs) < 20000;
  if (lanUp) return "solid";
  if (cloudUp) return "slow";
  return "fast";
}

void statusLedTask(void*) {
  for (;;) {
    uint32_t now = millis();
    const char* state = ledStateName();
    bool on = false;
    if (strcmp(state, "solid") == 0) {
      on = true;
    } else if (strcmp(state, "slow") == 0) {
      on = (now / 500) % 2 == 0;
    } else {
      on = (now / 125) % 2 == 0;
    }
    digitalWrite(STATUS_LED_PIN, on ? HIGH : LOW);
    vTaskDelay(pdMS_TO_TICKS(25));
  }
}

void recordLanResult(int code, unsigned long startedAt) {
  lanTry++;
  lanCode = code;
  lanMs = millis() - startedAt;
  if (code < 0) {
    String text = HTTPClient::errorToString(code);
    snprintf(lanErr, sizeof(lanErr), "%s", text.c_str());
  } else {
    snprintf(lanErr, sizeof(lanErr), "HTTP");
  }
}

void recordCloudResult(int code, unsigned long startedAt) {
  cloudTry++;
  cloudCode = code;
  cloudMs = millis() - startedAt;
  if (code < 0) {
    String text = HTTPClient::errorToString(code);
    snprintf(cloudErr, sizeof(cloudErr), "%s", text.c_str());
  } else {
    snprintf(cloudErr, sizeof(cloudErr), "HTTP");
  }
}

void printStatus() {
  char ip[20] = "0.0.0.0";
  if (WiFi.status() == WL_CONNECTED) {
    String s = WiFi.localIP().toString();
    snprintf(ip, sizeof(ip), "%s", s.c_str());
  }
  char out[1024]; // diag
  snprintf(out, sizeof(out),
    "{\"dht_fail\":%d,\"samples\":%lu,\"free_heap_kb\":%lu,"
    "\"wifi\":%s,\"wifi_status\":%d,\"wifi_reason\":%d,\"ssid\":\"%s\",\"ip\":\"%s\",\"rssi\":%d,\"tier\":%d,"
    "\"mode\":\"%s\",\"copy\":%d,\"mrev\":%lu,"
    "\"cloud_ok\":%lu,\"cloud_fail\":%lu,\"lan_ok\":%lu,\"lan_fail\":%lu,"
    "\"buf\":%u,\"dropped\":%d,\"rejected\":%d,"
    "\"lan_down\":%s,\"mode_row_fail\":%lu,"
    "\"cloud_mirror_s\":%u,\"tls\":\"%s\",\"led\":\"%s\","
    "\"lan_code\":%d,\"lan_err\":\"%s\",\"lan_ms\":%lu,\"lan_try\":%lu,"
    "\"cloud_code\":%d,\"cloud_err\":\"%s\",\"cloud_ms\":%lu,\"cloud_try\":%lu,"
    "\"lan_host\":\"%s\",\"key_kind\":\"%s\",\"key_len\":%d}",
    dhtFailures, samples, ESP.getFreeHeap()/1024,
    wifiConnected ? "true" : "false", WiFi.status(), wifi_reason, WIFI_SSID, ip, WiFi.RSSI(), tier,
    modeName(pathMode), cloudCopy ? 1 : 0, (unsigned long)modeRev,
    cloudOk, cloudFail, lanOk, lanFail, (unsigned)ringCount,
    dropped, rejected, lanDown ? "true" : "false", (unsigned long)modeRowFail,
    6U, tlsVerified ? "verified" : "insecure", ledStateName(),
    lanCode, lanErr, lanMs, lanTry, cloudCode, cloudErr, cloudMs, cloudTry,
    lanHost, keyKind, keyLen);
  Serial.println(out);
}

void handleCommand(const char* command) {
  char normalized[128];
  size_t n = strnlen(command, sizeof(normalized) - 1);
  size_t start = 0;
  while (start < n && isspace(static_cast<unsigned char>(command[start]))) ++start;
  while (n > start && isspace(static_cast<unsigned char>(command[n - 1]))) --n;
  size_t normalizedLength = n - start;
  if (normalizedLength == 0) return;
  if (normalizedLength >= sizeof(normalized)) {
    printModeNack("bad format");
    return;
  }
  for (size_t i = 0; i < normalizedLength; ++i) {
    normalized[i] = toupper(static_cast<unsigned char>(command[start + i]));
  }
  normalized[normalizedLength] = '\0';

  if (strncmp(normalized, "MODE", 4) == 0) {
    if (normalized[4] != ' ') {
      printModeNack("bad format");
      return;
    }
    char modeText[16] = {};
    int copy = -1;
    unsigned long rev = 0;
    int consumed = 0;
    const int fields = sscanf(normalized, "MODE %15s %d %lu %n",
                              modeText, &copy, &rev, &consumed);
    if (fields != 3 || consumed == 0 || copy < 0 || copy > 1) {
      printModeNack("bad format");
      return;
    }
    while (normalized[consumed] != '\0' &&
           isspace(static_cast<unsigned char>(normalized[consumed]))) ++consumed;
    if (normalized[consumed] != '\0') {
      printModeNack("bad format");
      return;
    }
    PathMode mode;
    if (!parseModeName(modeText, mode)) {
      printModeNack("unknown mode");
      return;
    }
    if (rev > 0 && rev <= modeRev) {
      printModeNack("stale rev");
      return;
    }
    applyMode(mode, copy == 1, static_cast<uint32_t>(rev), SRC_SERIAL);
    return;
  } else if (strcmp(normalized, "ALERT") == 0) {
    alertStartedAt = millis();
    setAlert(true);
  } else if (strcmp(normalized, "STATUS") == 0) {
    printStatus();
  } else if (strcmp(normalized, "NOCLOUD") == 0) {
    applyMode(pathMode, false, 0, SRC_SERIAL);
  } else if (strcmp(normalized, "CLOUD") == 0) {
    applyMode(pathMode, true, 0, SRC_SERIAL);
  } else if (strcmp(normalized, "NOLAN") == 0) {
    applyMode(MODE_CLOUD, cloudCopy, 0, SRC_SERIAL);
  } else if (strcmp(normalized, "LAN") == 0) {
    applyMode(MODE_AUTO, cloudCopy, 0, SRC_SERIAL);
  } else if (strcmp(normalized, "SCAN") == 0) {
    if (pathMode != MODE_SERIAL && !wifiScanInProgress && WiFi.status() != WL_CONNECTED) {
      xTaskCreatePinnedToCore(scanTask, "wifi_scan", 6144, nullptr, 1, nullptr, 1);
    } else if (pathMode != MODE_SERIAL && !wifiScanInProgress) {
      xTaskCreatePinnedToCore(scanTask, "wifi_scan", 6144, nullptr, 1, nullptr, 1);
    }
  } else if (strcmp(normalized, "LEDTEST") == 0) {
    ledTestStartMs = millis();
    ledTestEndMs = ledTestStartMs + 10000;
  }
}

void readCommands() {
  static char lineBuffer[128];
  static size_t lineLength = 0;
  static bool discardingLine = false;
  while (Serial.available() > 0) {
    const char value = static_cast<char>(Serial.read());
    if (value == '\r') continue;
    if (value == '\n') {
      if (!discardingLine) {
        lineBuffer[lineLength] = '\0';
        handleCommand(lineBuffer);
      } else if (lineLength >= 4 &&
                 toupper(static_cast<unsigned char>(lineBuffer[0])) == 'M' &&
                 toupper(static_cast<unsigned char>(lineBuffer[1])) == 'O' &&
                 toupper(static_cast<unsigned char>(lineBuffer[2])) == 'D' &&
                 toupper(static_cast<unsigned char>(lineBuffer[3])) == 'E') {
        printModeNack("bad format");
      }
      lineLength = 0;
      discardingLine = false;
    } else if (!discardingLine) {
      if (lineLength < sizeof(lineBuffer) - 1) {
        lineBuffer[lineLength++] = value;
      } else {
        discardingLine = true;
      }
    }
  }
}

void uploadCloudBatch(Sample* batch, size_t count) {
  WiFiClientSecure client;
  tlsVerified = true;
#if TLS_ALLOW_INSECURE
  client.setInsecure();
  tlsVerified = false;
#endif
  HTTPClient http;
  http.setReuse(true);
  http.setTimeout(4000);
  String url = String(SUPABASE_URL) + "/rest/v1/sensor_readings";
  unsigned long startedAt = millis();
  if (!http.begin(client, url)) {
    recordCloudResult(-1, startedAt);
    snprintf(cloudErr, sizeof(cloudErr), "begin failed");
    ++cloudFail;
    ++consecutiveCloudFail;
    if (consecutiveCloudFail >= 3) cloudBackoffUntil = millis() + 15000;
    return;
  }

  authHeaders(http);
  int code = http.POST(batchJson(batch, count));
  recordCloudResult(code, startedAt);
  http.end();
  if (code == 201) {
    markCloudSent(batch, count);
    return;
  }
  if (code == 409) {
    bool anySuccess = false;
    for (size_t i = 0; i < count; ++i) {
      WiFiClientSecure rowClient;
#if TLS_ALLOW_INSECURE
      rowClient.setInsecure();
#endif
      HTTPClient rowHttp;
      rowHttp.setTimeout(4000);
      if (rowHttp.begin(rowClient, url)) {
        authHeaders(rowHttp);
        String one = batchJson(&batch[i], 1);
        int rowCode = rowHttp.POST(one);
        rowHttp.end();
        if (rowCode == 201 || rowCode == 409) {
          markCloudSent(&batch[i], 1);
          anySuccess = true;
        }
      }
    }
    if (!anySuccess) {
      ++cloudFail;
      ++consecutiveCloudFail;
    }
    return;
  }
  if (code == 401 || code == 403) {
    cloudBackoffUntil = millis() + 60000;
    ++cloudFail;
    ++consecutiveCloudFail;
    return;
  }
  if (code >= 400 && code < 500) {
    ++rejected;
    markCloudSent(batch, count, false);
    return;
  }
  ++cloudFail;
  ++consecutiveCloudFail;
  if (consecutiveCloudFail >= 3) cloudBackoffUntil = millis() + 15000;
}

void uploaderTask(void*) {
  unsigned long wifiRetryAt = 0;
  for (;;) {
    PathMode mode = pathMode;
    if (mode == MODE_SERIAL) {
      wifiConnected = false;
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }

    if (WiFi.status() != WL_CONNECTED) {
      wifiConnected = false;
      if (static_cast<long>(millis() - wifiRetryAt) >= 0) {
        wifiRetryAt = millis() + 15000;
        if (!wifiInitialized) {
          initializeWifi();
        } else if (WiFi.status() == WL_DISCONNECTED) {
          WiFi.begin(WIFI_SSID, WIFI_PASS);
        }
      }
    } else {
      wifiConnected = true;
      static bool timeConfigured = false;
      if (!timeConfigured) {
        configTime(0, 0, "pool.ntp.org", "time.google.com");
        timeConfigured = true;
      }
    }

    if (wifiConnected) {
      unsigned long now = millis();
      mode = pathMode;
      if (mode == MODE_CLOUD && static_cast<long>(now - lastModeRowPollAt) >= 2000) {
        lastModeRowPollAt = now;
        pollCloudModeRow();
        mode = pathMode;
      }

      if (mode == MODE_AUTO || mode == MODE_LAN) {
        Sample lanBatch[10];
        size_t lanCount = 0;
        collectLanBatch(lanBatch, lanCount);
        if (lanDown) {
          lanCount = 0;
          if (static_cast<long>(now-lastLanProbeAt) >= 0) {
            collectLanProbeBatch(lanBatch, lanCount);
            lastLanProbeAt = now + 10000;
          }
        }
        if (lanCount > 0) {
          WiFiClient lanClient;
          HTTPClient http;
          http.setTimeout(2000);
          unsigned long lanStartedAt = millis();
          if (http.begin(lanClient, LAN_INGEST_URL)) {
            http.addHeader("Content-Type", "application/json");
            if (strlen(LAN_INGEST_TOKEN) > 0) http.addHeader("X-WASP-Token", LAN_INGEST_TOKEN);
            int code = http.POST(batchJson(lanBatch, lanCount, true));
            String body = http.getString();
            recordLanResult(code, lanStartedAt);
            http.end();
            if (code >= 200 && code < 300) {
              markLanSent(lanBatch, lanCount);
              consecutiveLanFail = 0;
              lanDown = false;
              applyModeResponse(body, SRC_LAN);
            } else {
              recordLanResult(-1, lanStartedAt);
              snprintf(lanErr, sizeof(lanErr), "begin failed");
              ++lanFail;
              consecutiveLanFail++;
              if (consecutiveLanFail >= 3) lanDown = true;
            }
          } else {
            ++lanFail;
            consecutiveLanFail++;
            if (consecutiveLanFail >= 3) lanDown = true;
          }
        }
      }

      mode = pathMode;
      const bool mirrorRunning =
        (mode == MODE_AUTO || mode == MODE_LAN) && cloudCopy && !lanDown;
      const bool cloudPrimary = mode == MODE_CLOUD || (mode == MODE_AUTO && lanDown);
      bool cloudCycleDue = false;
      if (mirrorRunning && static_cast<long>(now - lastCloudMirrorAt) >= 6000) {
        lastCloudMirrorAt = now;
        cloudCycleDue = true;
      } else if (cloudPrimary && static_cast<long>(now - lastCloudLiveAt) >= 2000) {
        lastCloudLiveAt = now;
        cloudCycleDue = true;
      }
      if (
        cloudCycleDue
        && static_cast<long>(now - cloudBackoffUntil) >= 0
        && mode != MODE_SERIAL
      ) {
        Sample cloudBatch[10];
        size_t cloudCount = 0;
        collectCloudBatch(cloudBatch, cloudCount);
        if (cloudCount > 0) uploadCloudBatch(cloudBatch, cloudCount);
      }
    }

    unsigned long now = millis();
    if (pathMode == MODE_SERIAL) {
      tier = 0;
    } else if (lanOk > 0 && static_cast<long>(now-lastLanSuccessAt) < 10000) {
      tier = 2;
    } else if (cloudOk > 0 && static_cast<long>(now-lastCloudSuccessAt) < 10000) {
      tier = 1;
    } else {
      tier = 0;
    }
    pruneRing();
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(500));
  }
}

void printSample() {
  readDht();
  const bool keepGoodReading = dhtOk || (hasGoodDhtReading && millis()-lastGoodDhtAt < DHT_KEEP_GOOD_MS);
  if (dhtOk) hasGoodDhtReading = true;
  if (!keepGoodReading) hasGoodDhtReading = false;
  gasLevel = static_cast<int>(gasSum / ADC_SAMPLE_COUNT);
  gasMillivolts = static_cast<int>(gasMvSum / ADC_SAMPLE_COUNT);
  const int motion = digitalRead(PIR_PIN);
  const int alert = alertActive ? 1 : 0;

  ++seq;
  Sample sample;
  sample.boot_id = bootId;
  sample.seq = seq;
  sample.temperature = lastTemperature;
  sample.humidity = lastHumidity;
  sample.dht_ok = keepGoodReading;
  sample.gas_raw = gasLevel;
  sample.gas_mv = gasMillivolts;
  sample.motion = motion;
  sample.alert = alert;
  sample.uptime_s = millis()/1000;
  sample.age_ms = millis();
  sample.cloud_sent = false;
  sample.lan_sent = false;

  char out[320];
  if (keepGoodReading) {
    snprintf(out, sizeof(out),
      "{\"temperature\":%.1f,\"humidity\":%.1f,\"motion\":%d,\"gas_level\":%d,"
      "\"alert_status\":%d,\"ir\":0,\"sound\":0,\"air_quality\":%d,\"gas_mv\":%d,"
      "\"dht_ok\":%s,\"dht_type\":\"%s\",\"mq_warm\":%s,"
      "\"uptime_s\":%d,\"boot_id\":%lld,\"seq\":%lu,\"tier\":%d,\"rssi\":%d,\"buf\":%u}",
      lastTemperature, lastHumidity, motion, gasLevel, alert, gasLevel, gasMillivolts,
      dhtOk ? "true" : "false", dhtType, millis() >= 120000UL ? "true" : "false",
      sample.uptime_s, (long long)bootId, seq, tier, WiFi.RSSI(), (unsigned)ringCount);
  } else {
    snprintf(out, sizeof(out),
      "{\"temperature\":null,\"humidity\":null,\"motion\":%d,\"gas_level\":%d,"
      "\"alert_status\":%d,\"ir\":0,\"sound\":0,\"air_quality\":%d,\"gas_mv\":%d,"
      "\"dht_ok\":false,\"dht_type\":\"%s\",\"mq_warm\":%s,"
      "\"uptime_s\":%d,\"boot_id\":%lld,\"seq\":%lu,\"tier\":%d,\"rssi\":%d,\"buf\":%u}",
      motion, gasLevel, alert, gasLevel, gasMillivolts, dhtType,
      millis() >= 120000UL ? "true" : "false", sample.uptime_s,
      (long long)bootId, seq, tier, WiFi.RSSI(), (unsigned)ringCount);
  }
  String json(out);
  json.remove(json.length() - 1);
  json += ",";
  json += modeMetadataFields();
  json += "}";
  Serial.println(json);
  ++samples;
  pushSample(sample);
}

void sensorTask(void*) {
  unsigned long nextAt = millis();
  for (;;) {
    readCommands();
    if (alertActive && millis()-alertStartedAt >= ALERT_DURATION_MS) setAlert(false);
    unsigned long now = millis();
    if (!sampling && now-nextAt >= SAMPLE_INTERVAL_MS) {
      sampling = true;
      nextAt = now;
      lastSampleStartedAt = now;
      gasSum = 0;
      gasMvSum = 0;
      adcSamples = 0;
      nextAdcSampleAt = micros();
    }
    if (sampling && static_cast<long>(micros()-nextAdcSampleAt) >= 0) {
      gasSum += analogRead(MQ2_PIN);
      gasMvSum += analogReadMilliVolts(MQ2_PIN);
      ++adcSamples;
      nextAdcSampleAt = micros() + ADC_SAMPLE_INTERVAL_US;
      if (adcSamples == ADC_SAMPLE_COUNT) {
        sampling = false;
        printSample();
      }
    }
    vTaskDelay(pdMS_TO_TICKS(1));
  }
}

void setup() {
  Serial.begin(115200);
  String lanUrl = LAN_INGEST_URL;
  int scheme = lanUrl.indexOf("://");
  int path = lanUrl.indexOf('/', scheme >= 0 ? scheme + 3 : 0);
  String hostOnly = lanUrl.substring(scheme >= 0 ? scheme + 3 : 0, path >= 0 ? path : lanUrl.length());
  snprintf(lanHost, sizeof(lanHost), "%s", hostOnly.c_str());
  keyLen = strlen(SUPABASE_PUBLISHABLE_KEY);
  snprintf(keyKind, sizeof(keyKind), "%.*s", keyLen < 10 ? keyLen : 10, SUPABASE_PUBLISHABLE_KEY);
  WiFi.persistent(false);
  WiFi.onEvent([](WiFiEvent_t event, WiFiEventInfo_t info) {
    if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
      wifi_reason = info.wifi_sta_disconnected.reason;
    }
  });
  bootId = esp_random();
  bootId = (bootId & 0xFFFFFFFFULL);
  pinMode(PIR_PIN, INPUT);
  pinMode(MQ2_PIN, INPUT);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, HIGH);
  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, LOW);
  for (int i = 0; i < 3; ++i) {
    digitalWrite(STATUS_LED_PIN, HIGH);
    delay(150);
    digitalWrite(STATUS_LED_PIN, LOW);
    delay(150);
  }
  analogReadResolution(12);
  analogSetPinAttenuation(MQ2_PIN, ADC_11db);
  ringMutex = xSemaphoreCreateMutex();
  modeMutex = xSemaphoreCreateMutex();
  probeDhtAtBoot();
  char boot[180];
  snprintf(boot, sizeof(boot),
    "{\"status\":\"WASP Sensor Node Started\",\"board\":\"XIAO_ESP32S3\","
    "\"pins\":{\"dht\":2,\"mq2\":1,\"pir\":7,\"led\":21,\"buzzer\":-1},"
    "\"dht_type\":\"%s\",\"boot_id\":%lld,\"fw\":\"comm-1\"}",
    dhtType, (long long)bootId);
  Serial.println(boot);
  xTaskCreatePinnedToCore(sensorTask, "sensor", 12288, nullptr, 2, nullptr, 1);
  xTaskCreatePinnedToCore(uploaderTask, "uploader", 10240, nullptr, 1, &uploaderHandle, 0);
  xTaskCreatePinnedToCore(statusLedTask, "status_led", 2048, nullptr, 1, nullptr, 1);
}

void loop() {
  vTaskDelay(pdMS_TO_TICKS(1000));
}
