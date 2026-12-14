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
#include <WiFiUdp.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <strings.h>

#include "portal_logo.h"
#include "wasp_ml.h"
#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Missing secrets.h"
#endif

#ifndef TLS_ALLOW_INSECURE
#define TLS_ALLOW_INSECURE 1
#endif
#ifndef WIFI_SSID_2
#define WIFI_SSID_2 ""
#endif
#ifndef WIFI_PASS_2
#define WIFI_PASS_2 ""
#endif
#ifndef WIFI_SSID_3
#define WIFI_SSID_3 ""
#endif
#ifndef WIFI_PASS_3
#define WIFI_PASS_3 ""
#endif
#ifndef SETUP_AP_PASS
#define SETUP_AP_PASS ""
#endif
#ifndef BEACON_PORT
#define BEACON_PORT 47800
#endif
#ifndef ROAM_DEFAULT
#define ROAM_DEFAULT 1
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
volatile unsigned long cloudCopySinceMs = 0;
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
  bool sim;
  bool ml_ready;
  bool ml_flag;
  float ml_score;
  float ml_hi5;
  float ml_gas5;
  int sim_t;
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
constexpr int ML_SAMPLES_PER_STEP = 5;
constexpr int SIM_STEPS_PER_SAMPLE = 6;
constexpr unsigned long ML_WARMUP_MS = 120000;
WaspMl waspMl;
WaspRng waspRng = {0x5EED1234u};
volatile bool simRequested = false;
bool simActive = false;
int simStep = 0;
float mlSumT = 0.0f;
float mlSumH = 0.0f;
float mlSumG = 0.0f;
int mlSamples = 0;
float mlLastT = NAN;
float mlLastH = NAN;
// ===================== network manager (comm-2) =====================
constexpr int NET_MAX = 8;
constexpr int NET_ADDED_MAX = 5;
constexpr unsigned long NET_CONNECT_TIMEOUT_MS = 12000;
constexpr unsigned long NET_RESCAN_MS = 10000;
constexpr int NET_FAILED_ROUNDS_FOR_PORTAL = 3;
constexpr unsigned long NET_PORTAL_MS = 180000;
constexpr unsigned long NET_ROAM_CHECK_MS = 10000;
constexpr unsigned long NET_LAPTOP_MISSING_MS = 20000;
constexpr int NET_WEAK_RSSI = -80;
constexpr unsigned long NET_WEAK_FOR_MS = 30000;
constexpr int NET_SWITCH_MARGIN_DB = 8;
constexpr int NET_MIN_CANDIDATE_RSSI = -75;
constexpr int NET_MIN_VISIBLE_RSSI = -88;
constexpr unsigned long NET_ROAM_HOLD_MS = 120000;
constexpr unsigned long NET_ROAM_BACKOFF_MIN_MS = 60000;
constexpr unsigned long NET_ROAM_BACKOFF_MAX_MS = 300000;
constexpr unsigned long NET_BEACON_WAIT_MS = 6000;
constexpr int NET_SCAN_KEEP = 15;

enum NetState { NET_OFF, NET_SCANNING, NET_CONNECTING, NET_CONNECTED, NET_ROAMING, NET_PORTAL };

struct NetCred {
  char ssid[33];
  char pass[65];
  bool added;
  int rssi;
};

struct NetSeen {
  char ssid[33];
  int rssi;
  bool enc;
};

NetCred nets[NET_MAX];
int netCount = 0;
NetSeen netSeen[NET_SCAN_KEEP];
int netSeenCount = 0;
SemaphoreHandle_t netMutex = nullptr;
Preferences netPrefs;
volatile NetState netState = NET_OFF;
int netSlot = -1;
int netCandidates[NET_MAX];
int netCandidateCount = 0;
int netCandidatePos = 0;
int netFailedRounds = 0;
unsigned long netConnectDeadline = 0;
unsigned long netNextScanAt = 0;
unsigned long netConnectedAt = 0;
unsigned long netNextRoamCheckAt = 0;
unsigned long netRoamHoldUntil = 0;
unsigned long netRoamBackoffMs = NET_ROAM_BACKOFF_MIN_MS;
unsigned long netWeakSince = 0;
unsigned long netPortalUntil = 0;
volatile unsigned long lastBeaconAt = 0;
volatile bool netRoamEnabled = ROAM_DEFAULT != 0;
volatile bool netScanRequested = false;
volatile int netPortalRequest = 0;
volatile bool netPortalActive = false;
volatile bool netPortalSaved = false;
bool netLanOkSinceConnect = false;
bool netBeaconAnnounced = false;
uint32_t netSwitches = 0;
char netLastSwitch[24] = "none";
char netCurrentSsid[33] = "";
char netLastLaptopSsid[33] = "";
char netSavedLap[72] = "";
char lapIp[64] = "";
uint16_t lapPort = 5000;
char lapSource[8] = "default";
char defaultLapIp[64] = "";
uint16_t defaultLapPort = 5000;
char ingestUrl[96] = "";
char apName[24] = "WASP-SETUP";
WiFiUDP beaconUdp;
bool beaconListening = false;
WebServer* portalServer = nullptr;
DNSServer* portalDns = nullptr;
TaskHandle_t portalTaskHandle = nullptr;

String jsonEscape(const char* s) {
  String out;
  for (const char* p = s; *p; ++p) {
    unsigned char c = static_cast<unsigned char>(*p);
    if (c == '"' || c == '\\') {
      out += '\\';
      out += static_cast<char>(c);
    } else if (c < 0x20) {
      char buf[8];
      snprintf(buf, sizeof(buf), "\\u%04x", c);
      out += buf;
    } else {
      out += static_cast<char>(c);
    }
  }
  return out;
}

String htmlEscape(const char* s) {
  String out;
  for (const char* p = s; *p; ++p) {
    switch (*p) {
      case '&': out += "&amp;"; break;
      case '<': out += "&lt;"; break;
      case '>': out += "&gt;"; break;
      case '"': out += "&quot;"; break;
      case '\'': out += "&#39;"; break;
      default: out += *p;
    }
  }
  return out;
}

uint32_t fnv1a(const char* s) {
  uint32_t h = 2166136261u;
  for (const char* p = s; *p; ++p) {
    h ^= static_cast<unsigned char>(*p);
    h *= 16777619u;
  }
  return h;
}

void netEmit(const String& json) {
  String line = json;
  line += '\n';
  Serial.print(line);
}

const char* netStateName() {
  switch (netState) {
    case NET_SCANNING: return "scanning";
    case NET_CONNECTING: return "connecting";
    case NET_CONNECTED: return "connected";
    case NET_ROAMING: return "roaming";
    case NET_PORTAL: return "portal";
    default: return "off";
  }
}

void netEvent(const char* name, const char* detail) {
  String out = "{\"wifi_event\":\"";
  out += name;
  out += "\",\"why\":\"";
  out += jsonEscape(detail ? detail : "");
  out += "\",\"ssid\":\"";
  out += jsonEscape(netCurrentSsid);
  out += "\",\"ap\":\"";
  out += apName;
  out += "\"}";
  netEmit(out);
}

void netAck(const char* action, const char* ssid, bool ok, const char* reason) {
  String out = "{\"wifi_ack\":\"";
  out += action;
  out += "\",\"ssid\":\"";
  out += jsonEscape(ssid ? ssid : "");
  out += "\",\"ok\":";
  out += ok ? "true" : "false";
  out += ",\"reason\":\"";
  out += jsonEscape(reason ? reason : "");
  out += "\"}";
  netEmit(out);
}

bool netPortalAllowed() {
  return strlen(SETUP_AP_PASS) >= 8 && pathMode != MODE_SERIAL;
}

void netRebuildUrl() {
  const char* host = lapIp[0] ? lapIp : defaultLapIp;
  snprintf(ingestUrl, sizeof(ingestUrl), "http://%s:%u/ingest", host, static_cast<unsigned>(lapPort));
  snprintf(lanHost, sizeof(lanHost), "%s:%u", host, static_cast<unsigned>(lapPort));
}

void netParseDefault() {
  String url = LAN_INGEST_URL;
  int scheme = url.indexOf("://");
  int start = scheme >= 0 ? scheme + 3 : 0;
  int slash = url.indexOf('/', start);
  String hostPort = url.substring(start, slash >= 0 ? slash : url.length());
  int colon = hostPort.indexOf(':');
  String host = colon >= 0 ? hostPort.substring(0, colon) : hostPort;
  long port = colon >= 0 ? hostPort.substring(colon + 1).toInt() : 80;
  snprintf(defaultLapIp, sizeof(defaultLapIp), "%s", host.c_str());
  defaultLapPort = (port > 0 && port < 65536) ? static_cast<uint16_t>(port) : 5000;
}

void netAddFixed(const char* ssid, const char* pass) {
  if (!ssid || !ssid[0] || netCount >= NET_MAX) return;
  for (int i = 0; i < netCount; ++i) if (strcmp(nets[i].ssid, ssid) == 0) return;
  NetCred& n = nets[netCount++];
  snprintf(n.ssid, sizeof(n.ssid), "%s", ssid);
  snprintf(n.pass, sizeof(n.pass), "%s", pass ? pass : "");
  n.added = false;
  n.rssi = -127;
}

void netLoadAll() {
  netCount = 0;
  netAddFixed(WIFI_SSID, WIFI_PASS);
  netAddFixed(WIFI_SSID_2, WIFI_PASS_2);
  netAddFixed(WIFI_SSID_3, WIFI_PASS_3);
  int added = netPrefs.getInt("n", 0);
  for (int i = 0; i < added && i < NET_ADDED_MAX && netCount < NET_MAX; ++i) {
    char ks[4];
    char kp[4];
    snprintf(ks, sizeof(ks), "s%d", i);
    snprintf(kp, sizeof(kp), "p%d", i);
    if (!netPrefs.isKey(ks)) continue;
    String s = netPrefs.getString(ks, "");
    String p = netPrefs.isKey(kp) ? netPrefs.getString(kp, "") : String();
    if (s.length() == 0 || s.length() > 32) continue;
    bool dup = false;
    for (int j = 0; j < netCount; ++j) if (strcmp(nets[j].ssid, s.c_str()) == 0) dup = true;
    if (dup) continue;
    NetCred& n = nets[netCount++];
    snprintf(n.ssid, sizeof(n.ssid), "%s", s.c_str());
    snprintf(n.pass, sizeof(n.pass), "%s", p.c_str());
    n.added = true;
    n.rssi = -127;
  }
}

void netSaveAddedLocked() {
  int k = 0;
  for (int i = 0; i < netCount && k < NET_ADDED_MAX; ++i) {
    if (!nets[i].added) continue;
    char ks[4];
    char kp[4];
    snprintf(ks, sizeof(ks), "s%d", k);
    snprintf(kp, sizeof(kp), "p%d", k);
    netPrefs.putString(ks, nets[i].ssid);
    netPrefs.putString(kp, nets[i].pass);
    ++k;
  }
  for (int i = k; i < NET_ADDED_MAX; ++i) {
    char ks[4];
    char kp[4];
    snprintf(ks, sizeof(ks), "s%d", i);
    snprintf(kp, sizeof(kp), "p%d", i);
    if (netPrefs.isKey(ks)) netPrefs.remove(ks);
    if (netPrefs.isKey(kp)) netPrefs.remove(kp);
  }
  netPrefs.putInt("n", k);
}

bool netAdd(const char* ssid, const char* pass, char* reason, size_t rsize) {
  size_t sl = strlen(ssid);
  size_t pl = strlen(pass);
  if (sl == 0 || sl > 32) { snprintf(reason, rsize, "ssid length"); return false; }
  if (pl != 0 && (pl < 8 || pl > 63)) { snprintf(reason, rsize, "password length"); return false; }
  bool ok = false;
  xSemaphoreTake(netMutex, portMAX_DELAY);
  int existing = -1;
  for (int i = 0; i < netCount; ++i) if (strcmp(nets[i].ssid, ssid) == 0) existing = i;
  if (existing >= 0 && !nets[existing].added) {
    snprintf(reason, rsize, "built-in");
  } else if (existing >= 0) {
    snprintf(nets[existing].pass, sizeof(nets[existing].pass), "%s", pass);
    netSaveAddedLocked();
    snprintf(reason, rsize, "updated");
    ok = true;
  } else {
    int addedCount = 0;
    for (int i = 0; i < netCount; ++i) if (nets[i].added) ++addedCount;
    if (addedCount >= NET_ADDED_MAX || netCount >= NET_MAX) {
      snprintf(reason, rsize, "list full");
    } else {
      NetCred& n = nets[netCount++];
      snprintf(n.ssid, sizeof(n.ssid), "%s", ssid);
      snprintf(n.pass, sizeof(n.pass), "%s", pass);
      n.added = true;
      n.rssi = -127;
      netSaveAddedLocked();
      snprintf(reason, rsize, "added");
      ok = true;
    }
  }
  xSemaphoreGive(netMutex);
  return ok;
}

bool netDelete(const char* ssid, char* reason, size_t rsize) {
  bool ok = false;
  snprintf(reason, rsize, "not found");
  xSemaphoreTake(netMutex, portMAX_DELAY);
  for (int i = 0; i < netCount; ++i) {
    if (strcmp(nets[i].ssid, ssid) != 0) continue;
    if (!nets[i].added) { snprintf(reason, rsize, "built-in"); break; }
    for (int j = i; j < netCount - 1; ++j) nets[j] = nets[j + 1];
    --netCount;
    if (netSlot == i) netSlot = -1;
    else if (netSlot > i) --netSlot;
    netCandidateCount = 0;
    netCandidatePos = 0;
    netSaveAddedLocked();
    snprintf(reason, rsize, "deleted");
    ok = true;
    break;
  }
  xSemaphoreGive(netMutex);
  return ok;
}

void netStaSetup() {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);
  WiFi.setSleep(false);
  WiFi.setTxPower(WIFI_POWER_19_5dBm);
}

int netScan() {
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.disconnect(false);
    delay(20);
  }
  int found = WiFi.scanNetworks(false, false, false, 120);
  if (found < 0) found = 0;
  int visible = 0;
  xSemaphoreTake(netMutex, portMAX_DELAY);
  for (int k = 0; k < netCount; ++k) nets[k].rssi = -127;
  netSeenCount = 0;
  for (int i = 0; i < found; ++i) {
    String ssid = WiFi.SSID(i);
    if (ssid.length() == 0 || ssid.length() > 32) continue;
    int rssi = WiFi.RSSI(i);
    for (int k = 0; k < netCount; ++k) {
      if (ssid == nets[k].ssid && rssi > nets[k].rssi) nets[k].rssi = rssi;
    }
    int at = -1;
    for (int s = 0; s < netSeenCount; ++s) if (ssid == netSeen[s].ssid) at = s;
    if (at >= 0) {
      if (rssi > netSeen[at].rssi) netSeen[at].rssi = rssi;
    } else if (netSeenCount < NET_SCAN_KEEP) {
      NetSeen& seen = netSeen[netSeenCount++];
      snprintf(seen.ssid, sizeof(seen.ssid), "%s", ssid.c_str());
      seen.rssi = rssi;
      seen.enc = WiFi.encryptionType(i) != WIFI_AUTH_OPEN;
    }
  }
  for (int k = 0; k < netCount; ++k) if (nets[k].rssi >= NET_MIN_VISIBLE_RSSI) ++visible;
  xSemaphoreGive(netMutex);
  WiFi.scanDelete();
  return visible;
}

void netPrintScan() {
  String out = "{\"scan\":[";
  xSemaphoreTake(netMutex, portMAX_DELAY);
  for (int i = 0; i < netSeenCount; ++i) {
    bool known = false;
    for (int k = 0; k < netCount; ++k) if (strcmp(nets[k].ssid, netSeen[i].ssid) == 0) known = true;
    if (i) out += ",";
    out += "{\"ssid\":\"";
    out += jsonEscape(netSeen[i].ssid);
    out += "\",\"rssi\":";
    out += String(netSeen[i].rssi);
    out += ",\"enc\":";
    out += netSeen[i].enc ? "true" : "false";
    out += ",\"known\":";
    out += known ? "true" : "false";
    out += "}";
  }
  xSemaphoreGive(netMutex);
  out += "],\"cur\":\"";
  out += jsonEscape(netCurrentSsid);
  out += "\"}";
  netEmit(out);
}

int netScore(int k) {
  return nets[k].rssi + (strcmp(nets[k].ssid, netLastLaptopSsid) == 0 ? 1000 : 0);
}

void netBuildCandidates(int exclude, int minRssi) {
  xSemaphoreTake(netMutex, portMAX_DELAY);
  netCandidateCount = 0;
  for (int k = 0; k < netCount; ++k) {
    if (k == exclude || nets[k].rssi < minRssi) continue;
    netCandidates[netCandidateCount++] = k;
  }
  for (int i = 1; i < netCandidateCount; ++i) {
    int value = netCandidates[i];
    int j = i - 1;
    while (j >= 0 && netScore(netCandidates[j]) < netScore(value)) {
      netCandidates[j + 1] = netCandidates[j];
      --j;
    }
    netCandidates[j + 1] = value;
  }
  xSemaphoreGive(netMutex);
  netCandidatePos = 0;
}

void netStartBeacon() {
  if (!beaconListening) beaconListening = beaconUdp.begin(BEACON_PORT) == 1;
}

void netStopBeacon() {
  if (beaconListening) {
    beaconUdp.stop();
    beaconListening = false;
  }
}

bool netPollBeacon() {
  if (!beaconListening) return false;
  bool got = false;
  int size = beaconUdp.parsePacket();
  while (size > 0) {
    char buf[64];
    int n = beaconUdp.read(buf, sizeof(buf) - 1);
    buf[n > 0 ? n : 0] = '\0';
    unsigned int port = 0;
    char dev[24] = "";
    int fields = sscanf(buf, "WASP1 %u %23s", &port, dev);
    if (fields >= 1 && port > 0 && port < 65536 && (fields < 2 || strcmp(dev, DEVICE_ID) == 0)) {
      got = true;
      lastBeaconAt = millis();
      String ip = beaconUdp.remoteIP().toString();
      bool lanHealthy = netLanOkSinceConnect && lastLanSuccessAt != 0 && millis() - lastLanSuccessAt < 10000;
      bool sameTarget = strcmp(lapIp, ip.c_str()) == 0 && lapPort == port;
      if (!lanHealthy && !sameTarget) {
        snprintf(lapIp, sizeof(lapIp), "%s", ip.c_str());
        lapPort = static_cast<uint16_t>(port);
        netRebuildUrl();
      }
      if (sameTarget || !lanHealthy) snprintf(lapSource, sizeof(lapSource), "beacon");
      if (!netBeaconAnnounced) {
        netBeaconAnnounced = true;
        char detail[40];
        snprintf(detail, sizeof(detail), "%s:%u", ip.c_str(), port);
        netEvent("beacon", detail);
      }
    }
    size = beaconUdp.parsePacket();
  }
  return got;
}

void netLoadLaptopFor(const char* ssid) {
  char key[12];
  snprintf(key, sizeof(key), "L%08lx", static_cast<unsigned long>(fnv1a(ssid)));
  netSavedLap[0] = '\0';
  xSemaphoreTake(netMutex, portMAX_DELAY);
  if (netPrefs.isKey(key)) snprintf(netSavedLap, sizeof(netSavedLap), "%s", netPrefs.getString(key, "").c_str());
  xSemaphoreGive(netMutex);
  lapIp[0] = '\0';
  lapPort = defaultLapPort;
  snprintf(lapSource, sizeof(lapSource), "default");
  char ip[64];
  unsigned int port = 0;
  if (netSavedLap[0] && sscanf(netSavedLap, "%63[^:]:%u", ip, &port) == 2 && port > 0 && port < 65536) {
    snprintf(lapIp, sizeof(lapIp), "%s", ip);
    lapPort = static_cast<uint16_t>(port);
    snprintf(lapSource, sizeof(lapSource), "saved");
  }
  netLanOkSinceConnect = false;
  netRebuildUrl();
}

void netOnLanSuccess() {
  netLanOkSinceConnect = true;
  if (!netCurrentSsid[0]) return;
  char value[72];
  snprintf(value, sizeof(value), "%s:%u", lapIp[0] ? lapIp : defaultLapIp, static_cast<unsigned>(lapPort));
  if (strcmp(value, netSavedLap) != 0) {
    char key[12];
    snprintf(key, sizeof(key), "L%08lx", static_cast<unsigned long>(fnv1a(netCurrentSsid)));
    xSemaphoreTake(netMutex, portMAX_DELAY);
    netPrefs.putString(key, value);
    xSemaphoreGive(netMutex);
    snprintf(netSavedLap, sizeof(netSavedLap), "%s", value);
  }
  if (strcmp(netLastLaptopSsid, netCurrentSsid) != 0) {
    xSemaphoreTake(netMutex, portMAX_DELAY);
    netPrefs.putString("last", netCurrentSsid);
    xSemaphoreGive(netMutex);
    snprintf(netLastLaptopSsid, sizeof(netLastLaptopSsid), "%s", netCurrentSsid);
  }
}

void netConnect(int slot) {
  char ssid[33] = "";
  char pass[65] = "";
  bool valid = false;
  xSemaphoreTake(netMutex, portMAX_DELAY);
  if (slot >= 0 && slot < netCount) {
    snprintf(ssid, sizeof(ssid), "%s", nets[slot].ssid);
    snprintf(pass, sizeof(pass), "%s", nets[slot].pass);
    valid = true;
  }
  xSemaphoreGive(netMutex);
  if (!valid) {
    netState = NET_SCANNING;
    return;
  }
  netStopBeacon();
  WiFi.disconnect(false);
  delay(30);
  netSlot = slot;
  snprintf(netCurrentSsid, sizeof(netCurrentSsid), "%s", ssid);
  netLoadLaptopFor(ssid);
  netBeaconAnnounced = false;
  WiFi.begin(ssid, pass[0] ? pass : nullptr);
  WiFi.setTxPower(WIFI_POWER_19_5dBm);
  memset(pass, 0, sizeof(pass));
  netConnectDeadline = millis() + NET_CONNECT_TIMEOUT_MS;
  netState = NET_CONNECTING;
}

bool netConnectBlocking(int slot) {
  netConnect(slot);
  while (netState == NET_CONNECTING && static_cast<long>(millis() - netConnectDeadline) < 0) {
    if (WiFi.status() == WL_CONNECTED) break;
    vTaskDelay(pdMS_TO_TICKS(100));
  }
  if (WiFi.status() == WL_CONNECTED) {
    netStartBeacon();
    return true;
  }
  return false;
}

bool netTryWithBeacon(int slot) {
  if (!netConnectBlocking(slot)) return false;
  unsigned long until = millis() + NET_BEACON_WAIT_MS;
  while (static_cast<long>(millis() - until) < 0) {
    if (netPollBeacon()) return true;
    vTaskDelay(pdMS_TO_TICKS(100));
  }
  return false;
}

void portalPage() {
  String html;
  html.reserve(4096);
  html += F("<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'><title>WASP setup</title><style>"
            "body{font-family:system-ui,sans-serif;background:#1d1f22;color:#e6e6e3;margin:0;padding:20px}"
            "h1{font-size:20px;margin:0 0 4px;color:#f5c400}p{color:#9a9fa5;font-size:14px}"
            "label{display:block;margin:14px 0 4px;font-size:14px}"
            "input{width:100%;box-sizing:border-box;padding:10px;font-size:16px;background:#26292d;color:#e6e6e3;border:1px solid #3d4247;border-radius:4px}"
            "button{margin-top:16px;width:100%;padding:12px;font-size:16px;background:#f5c400;color:#111;border:0;border-radius:4px}"
            "ul{padding-left:18px;color:#9a9fa5;font-size:14px}");
  html += PORTAL_LOGO_CSS;
  html += F("</style></head><body>");
  html += PORTAL_LOGO_HTML;
  html += F("<h1>WASP setup</h1><p>Add a WiFi network for this sensor node. 2.4 GHz only.</p>"
            "<form method='POST' action='/save'><label for='s'>Network</label>"
            "<input id='s' name='ssid' list='nets' maxlength='32' required><datalist id='nets'>");
  xSemaphoreTake(netMutex, portMAX_DELAY);
  for (int i = 0; i < netSeenCount; ++i) {
    html += "<option value='";
    html += htmlEscape(netSeen[i].ssid);
    html += "'>";
    html += String(netSeen[i].rssi);
    html += " dBm</option>";
  }
  html += F("</datalist><label for='p'>Password</label><input id='p' name='pass' type='password' maxlength='63'>"
            "<button type='submit'>Save and connect</button></form><p>Saved networks:</p><ul>");
  for (int i = 0; i < netCount; ++i) {
    html += "<li>";
    html += htmlEscape(nets[i].ssid);
    html += "</li>";
  }
  xSemaphoreGive(netMutex);
  html += F("</ul></body></html>");
  portalServer->send(200, "text/html", html);
}

void portalSave() {
  String ssid = portalServer->arg("ssid");
  String pass = portalServer->arg("pass");
  ssid.trim();
  char reason[24] = "";
  bool ok = ssid.length() > 0 && netAdd(ssid.c_str(), pass.c_str(), reason, sizeof(reason));
  pass = String();
  String body = ok
    ? String("<p>Saved. WASP will connect now. You can close this page.</p>")
    : String("<p>Not saved: ") + htmlEscape(reason[0] ? reason : "missing name") + ". <a href='/' style='color:#f5c400'>Back</a></p>";
  portalServer->send(ok ? 200 : 400, "text/html",
    String("<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
           "<body style='font-family:system-ui;background:#1d1f22;color:#e6e6e3;padding:20px'>") + body + "</body></html>");
  netAck("add", ssid.c_str(), ok, reason);
  if (ok) netPortalSaved = true;
}

void portalRedirect() {
  portalServer->sendHeader("Location", String("http://") + WiFi.softAPIP().toString() + "/", true);
  portalServer->send(302, "text/plain", "");
}

void portalTask(void*) {
  while (netPortalActive) {
    if (portalDns) portalDns->processNextRequest();
    if (portalServer) portalServer->handleClient();
    vTaskDelay(pdMS_TO_TICKS(5));
  }
  portalTaskHandle = nullptr;
  vTaskDelete(nullptr);
}

void netOpenPortal(const char* why) {
  if (netPortalActive || !netPortalAllowed()) return;
  netScan();
  netStopBeacon();
  WiFi.disconnect(false);
  delay(50);
  WiFi.mode(WIFI_AP);
  WiFi.softAP(apName, SETUP_AP_PASS);
  delay(100);
  portalDns = new DNSServer();
  portalDns->setErrorReplyCode(DNSReplyCode::NoError);
  portalDns->start(53, "*", WiFi.softAPIP());
  portalServer = new WebServer(80);
  portalServer->on("/", HTTP_GET, portalPage);
  portalServer->on("/save", HTTP_POST, portalSave);
  portalServer->onNotFound(portalRedirect);
  portalServer->begin();
  netPortalSaved = false;
  netPortalUntil = millis() + NET_PORTAL_MS;
  netPortalActive = true;
  netState = NET_PORTAL;
  wifiConnected = false;
  xTaskCreatePinnedToCore(portalTask, "portal", 8192, nullptr, 1, &portalTaskHandle, 0);
  netEvent("portal_open", why);
}

void netClosePortal(const char* why) {
  if (!netPortalActive) return;
  netPortalActive = false;
  for (int i = 0; i < 100 && portalTaskHandle != nullptr; ++i) vTaskDelay(pdMS_TO_TICKS(10));
  if (portalServer) {
    portalServer->stop();
    delete portalServer;
    portalServer = nullptr;
  }
  if (portalDns) {
    portalDns->stop();
    delete portalDns;
    portalDns = nullptr;
  }
  WiFi.softAPdisconnect(true);
  if (pathMode == MODE_SERIAL) {
    WiFi.mode(WIFI_OFF);
    netState = NET_OFF;
  } else {
    netStaSetup();
    netState = NET_SCANNING;
  }
  netFailedRounds = 0;
  netCandidateCount = 0;
  netCandidatePos = 0;
  netNextScanAt = 0;
  netEvent("portal_close", why);
}

void netRoam(const char* reason, int minRssi) {
  int home = netSlot;
  netState = NET_ROAMING;
  wifiConnected = false;
  netEvent("roam_start", reason);
  netScan();
  netBuildCandidates(home, minRssi);
  int tries = netCandidateCount < 2 ? netCandidateCount : 2;
  for (int i = 0; i < tries; ++i) {
    if (netTryWithBeacon(netCandidates[i])) {
      ++netSwitches;
      snprintf(netLastSwitch, sizeof(netLastSwitch), "%s", reason);
      netRoamHoldUntil = millis() + NET_ROAM_HOLD_MS;
      netRoamBackoffMs = NET_ROAM_BACKOFF_MIN_MS;
      netState = NET_CONNECTED;
      netConnectedAt = millis();
      netWeakSince = 0;
      netEvent("roam_ok", reason);
      return;
    }
  }
  netRoamHoldUntil = millis() + netRoamBackoffMs;
  netRoamBackoffMs = netRoamBackoffMs * 2 > NET_ROAM_BACKOFF_MAX_MS ? NET_ROAM_BACKOFF_MAX_MS : netRoamBackoffMs * 2;
  if (tries == 0) {
    netState = NET_CONNECTED;
  } else if (home >= 0 && netConnectBlocking(home)) {
    netState = NET_CONNECTED;
    netConnectedAt = millis();
  } else {
    netState = NET_SCANNING;
    netCandidateCount = 0;
    netCandidatePos = 0;
    netNextScanAt = 0;
  }
  netEvent("roam_none", reason);
}

void netRoamCheck(unsigned long now) {
  if (static_cast<long>(now - netNextRoamCheckAt) < 0) return;
  netNextRoamCheckAt = now + NET_ROAM_CHECK_MS;
  PathMode mode = pathMode;
  if (!netRoamEnabled || mode == MODE_CLOUD || static_cast<long>(now - netRoamHoldUntil) < 0) return;
  bool beaconRecent = lastBeaconAt != 0 && now - lastBeaconAt < NET_LAPTOP_MISSING_MS;
  bool lanRecent = lastLanSuccessAt != 0 && now - lastLanSuccessAt < NET_LAPTOP_MISSING_MS;
  bool laptopHere = beaconRecent || lanRecent;
  int rssi = WiFi.RSSI();
  if (rssi < NET_WEAK_RSSI || lanDown) {
    if (netWeakSince == 0) netWeakSince = now;
  } else {
    netWeakSince = 0;
  }
  if (!laptopHere && now - netConnectedAt >= NET_LAPTOP_MISSING_MS) {
    netRoam("no laptop", NET_MIN_VISIBLE_RSSI);
  } else if (laptopHere && netWeakSince != 0 && now - netWeakSince >= NET_WEAK_FOR_MS) {
    int minRssi = rssi + NET_SWITCH_MARGIN_DB;
    if (minRssi < NET_MIN_CANDIDATE_RSSI) minRssi = NET_MIN_CANDIDATE_RSSI;
    netRoam("weak signal", minRssi);
  }
}

bool netLoop() {
  if (pathMode == MODE_SERIAL) {
    if (netPortalActive) netClosePortal("serial mode");
    netStopBeacon();
    if (WiFi.getMode() != WIFI_OFF) {
      WiFi.disconnect(true);
      WiFi.mode(WIFI_OFF);
    }
    netState = NET_OFF;
    wifiConnected = false;
    return false;
  }
  if (netPortalRequest != 0) {
    int request = netPortalRequest;
    netPortalRequest = 0;
    if (request > 0) netOpenPortal("requested");
    else netClosePortal("requested");
  }
  if (netPortalActive) {
    if (netPortalSaved) netClosePortal("network saved");
    else if (static_cast<long>(millis() - netPortalUntil) >= 0) netClosePortal("timeout");
    wifiConnected = false;
    return false;
  }
  if (netState == NET_OFF) {
    netStaSetup();
    netCandidateCount = 0;
    netCandidatePos = 0;
    netNextScanAt = 0;
    netState = NET_SCANNING;
    if (netSlot >= 0 && netSlot < netCount) {
      netConnect(netSlot);
      return false;
    }
  }

  if (WiFi.status() == WL_CONNECTED) {
    if (netState != NET_CONNECTED) {
      netState = NET_CONNECTED;
      netConnectedAt = millis();
      netFailedRounds = 0;
      netNextRoamCheckAt = millis() + NET_ROAM_CHECK_MS;
      netWeakSince = 0;
      netStartBeacon();
      netEvent("connected", "");
    }
    wifiConnected = true;
    netPollBeacon();
    if (netScanRequested) {
      netScanRequested = false;
      netScan();
      netPrintScan();
    }
    netRoamCheck(millis());
    wifiConnected = WiFi.status() == WL_CONNECTED;
    return wifiConnected;
  }

  wifiConnected = false;
  if (netState == NET_CONNECTED || netState == NET_ROAMING) {
    netEvent("disconnected", "");
    netStopBeacon();
    netState = NET_SCANNING;
    netCandidateCount = 0;
    netCandidatePos = 0;
    netNextScanAt = 0;
    if (netSlot >= 0 && netSlot < netCount) {
      netConnect(netSlot);
      return false;
    }
  }
  if (netState == NET_CONNECTING) {
    if (static_cast<long>(millis() - netConnectDeadline) < 0) return false;
    netState = NET_SCANNING;
  }
  if (netCandidatePos >= netCandidateCount) {
    if (netCandidateCount > 0) {
      ++netFailedRounds;
      netCandidateCount = 0;
      netCandidatePos = 0;
      netNextScanAt = millis() + NET_RESCAN_MS;
      if (netFailedRounds >= NET_FAILED_ROUNDS_FOR_PORTAL && netPortalAllowed()) {
        netOpenPortal("cannot join a saved network");
        return false;
      }
    }
    if (static_cast<long>(millis() - netNextScanAt) < 0) return false;
    netState = NET_SCANNING;
    netScan();
    if (netScanRequested) {
      netScanRequested = false;
      netPrintScan();
    }
    netBuildCandidates(-1, NET_MIN_VISIBLE_RSSI);
    if (netCandidateCount == 0) {
      ++netFailedRounds;
      netNextScanAt = millis() + NET_RESCAN_MS;
      if (netFailedRounds >= NET_FAILED_ROUNDS_FOR_PORTAL && netPortalAllowed()) netOpenPortal("no saved network in range");
      return false;
    }
  }
  netConnect(netCandidates[netCandidatePos++]);
  return false;
}

void netPrintStatus() {
  String out;
  out.reserve(900);
  out += "{\"wifi_status\":{\"state\":\"";
  out += netStateName();
  out += "\",\"ssid\":\"";
  out += jsonEscape(netCurrentSsid);
  out += "\",\"rssi\":";
  out += String(wifiConnected ? WiFi.RSSI() : 0);
  out += ",\"ip\":\"";
  out += wifiConnected ? WiFi.localIP().toString() : String("0.0.0.0");
  out += "\",\"lap\":\"";
  out += lapIp[0] ? lapIp : defaultLapIp;
  out += "\",\"lap_port\":";
  out += String(lapPort);
  out += ",\"lap_src\":\"";
  out += lapSource;
  out += "\",\"beacon_age_s\":";
  out += lastBeaconAt ? String((millis() - lastBeaconAt) / 1000.0f, 1) : String("null");
  out += ",\"roam\":";
  out += netRoamEnabled ? "true" : "false";
  out += ",\"switches\":";
  out += String(netSwitches);
  out += ",\"last_switch\":\"";
  out += jsonEscape(netLastSwitch);
  out += "\",\"fails\":";
  out += String(netFailedRounds);
  out += ",\"reason\":";
  out += String(wifi_reason);
  out += ",\"portal\":";
  out += netPortalActive ? "true" : "false";
  out += ",\"portal_ok\":";
  out += strlen(SETUP_AP_PASS) >= 8 ? "true" : "false";
  out += ",\"ap\":\"";
  out += apName;
  out += "\",\"up_stack\":";
  out += String(uploaderHandle ? static_cast<unsigned>(uxTaskGetStackHighWaterMark(uploaderHandle)) : 0U);
  out += ",\"saved\":[";
  xSemaphoreTake(netMutex, portMAX_DELAY);
  for (int i = 0; i < netCount; ++i) {
    if (i) out += ",";
    out += "{\"ssid\":\"";
    out += jsonEscape(nets[i].ssid);
    out += "\",\"src\":\"";
    out += nets[i].added ? "added" : "fw";
    out += "\",\"rssi\":";
    out += String(nets[i].rssi);
    out += "}";
  }
  xSemaphoreGive(netMutex);
  out += "]}}";
  netEmit(out);
}

void netBegin() {
  netMutex = xSemaphoreCreateMutex();
  netPrefs.begin("wasp-net", false);
  netRoamEnabled = netPrefs.isKey("roam") ? netPrefs.getBool("roam", ROAM_DEFAULT != 0) : (ROAM_DEFAULT != 0);
  if (netPrefs.isKey("last")) snprintf(netLastLaptopSsid, sizeof(netLastLaptopSsid), "%s", netPrefs.getString("last", "").c_str());
  netParseDefault();
  lapPort = defaultLapPort;
  netRebuildUrl();
  uint64_t mac = ESP.getEfuseMac();
  snprintf(apName, sizeof(apName), "WASP-SETUP-%04X", static_cast<unsigned>((mac >> 32) & 0xFFFF));
  netLoadAll();
  netState = NET_OFF;
}
// =================== end network manager ===================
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
  netState = NET_OFF;
  wifiInitialized = true;
}

bool cloudUploadsActive() {
  PathMode mode = pathMode;
  if (mode == MODE_CLOUD) return true;
  return (mode == MODE_AUTO || mode == MODE_LAN) && cloudCopy;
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
  String out(fields);
  out += ",\"ssid\":\"";
  out += jsonEscape(netCurrentSsid);
  out += "\",\"wst\":\"";
  out += netStateName();
  out += "\",\"lap\":\"";
  out += jsonEscape(lapIp[0] ? lapIp : defaultLapIp);
  out += "\",\"lapsrc\":\"";
  out += lapSource;
  out += "\",\"roam\":";
  out += netRoamEnabled ? "1" : "0";
  out += ",\"wsw\":";
  out += String(netSwitches);
  out += ",\"portal\":";
  out += netPortalActive ? "1" : "0";
  return out;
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
    if (copy && !previousCopy) cloudCopySinceMs = millis();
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

// Edge ML fields, LAN and serial only (the Supabase table is unchanged and never gets replay data).
String mlFields(const Sample& s) {
  char out[120];
  if (s.ml_ready) {
    snprintf(out, sizeof(out), ",\"ml\":1,\"anom\":%.1f,\"anf\":%d,\"hi5\":%.1f,\"g5\":%ld,\"sim\":%d",
             fminf(s.ml_score, 99999.0f), s.ml_flag ? 1 : 0, s.ml_hi5, lroundf(s.ml_gas5), s.sim ? 1 : 0);
  } else {
    snprintf(out, sizeof(out), ",\"ml\":0,\"sim\":%d", s.sim ? 1 : 0);
  }
  String json(out);
  if (s.sim) {
    json += ",\"simt\":";
    json += String(s.sim_t);
  }
  return json;
}

String batchJson(Sample* batch, size_t count, bool includeModeMetadata = false) {
  String out = "[";
  for (size_t i = 0; i < count; ++i) {
    if (i) out += ",";
    char row[600];
    if (batch[i].dht_ok) {
      snprintf(row, sizeof(row),
        "{\"device_id\":\"%s\",\"boot_id\":%lld,\"seq\":%lu,\"temperature\":%.1f,\"humidity\":%.1f,"
        "\"gas_raw\":%d,\"gas_mv\":%d,\"motion\":%d,\"alert\":%d,\"rssi\":%d,\"uptime_s\":%d,\"fw\":\"comm-2\"}",
        DEVICE_ID, (long long)batch[i].boot_id, batch[i].seq,
        batch[i].temperature, batch[i].humidity, batch[i].gas_raw, batch[i].gas_mv,
        batch[i].motion, batch[i].alert, WiFi.RSSI(), batch[i].uptime_s);
    } else {
      snprintf(row, sizeof(row),
        "{\"device_id\":\"%s\",\"boot_id\":%lld,\"seq\":%lu,\"temperature\":null,\"humidity\":null,"
        "\"gas_raw\":%d,\"gas_mv\":%d,\"motion\":%d,\"alert\":%d,\"rssi\":%d,\"uptime_s\":%d,\"fw\":\"comm-2\"}",
        DEVICE_ID, (long long)batch[i].boot_id, batch[i].seq,
        batch[i].gas_raw, batch[i].gas_mv, batch[i].motion, batch[i].alert,
        WiFi.RSSI(), batch[i].uptime_s);
    }
    String rowJson(row);
    if (includeModeMetadata && rowJson.length() > 0) {
      rowJson.remove(rowJson.length() - 1);
      rowJson += ",";
      rowJson += modeMetadataFields();
      rowJson += mlFields(batch[i]);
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
      if (!s.cloud_sent && !s.sim && (pathMode == MODE_CLOUD || static_cast<long>(s.age_ms - cloudCopySinceMs) >= 0)) batch[count++] = s;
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
      if (!s.cloud_sent && !s.sim) batch[count++] = s;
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


const char* ledStateName() {
  uint32_t now = millis();
  if (ledTestEndMs != 0 && now < ledTestEndMs) {
    uint32_t elapsed = now - ledTestStartMs;
    if (elapsed < 2000) return "solid";
    if (elapsed < 6000) return "slow";
    return "fast";
  }
  if (netPortalActive) return "portal";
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
    } else if (strcmp(state, "portal") == 0) {
      uint32_t phase = now % 1000;
      on = phase < 100 || (phase >= 200 && phase < 300);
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
  String ssidJson = jsonEscape(netCurrentSsid);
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
    wifiConnected ? "true" : "false", WiFi.status(), wifi_reason, ssidJson.c_str(), ip, WiFi.RSSI(), tier,
    modeName(pathMode), cloudCopy ? 1 : 0, (unsigned long)modeRev,
    cloudOk, cloudFail, lanOk, lanFail, (unsigned)ringCount,
    dropped, rejected, lanDown ? "true" : "false", (unsigned long)modeRowFail,
    6U, tlsVerified ? "verified" : "insecure", ledStateName(),
    lanCode, lanErr, lanMs, lanTry, cloudCode, cloudErr, cloudMs, cloudTry,
    lanHost, keyKind, keyLen);
  Serial.println(out);
}

void handleWifiEdit(const char* command) {
  bool add = toupper(static_cast<unsigned char>(command[4])) == 'A';
  const char* rest = command + 8;
  char ssid[33] = "";
  char pass[65] = "";
  char reason[24] = "";
  bool ok = false;
  if (add) {
    const char* bar = strchr(rest, '|');
    size_t sl = bar ? static_cast<size_t>(bar - rest) : 0;
    if (bar && sl > 0 && sl <= 32 && strlen(bar + 1) <= 63) {
      memcpy(ssid, rest, sl);
      ssid[sl] = '\0';
      snprintf(pass, sizeof(pass), "%s", bar + 1);
      ok = netAdd(ssid, pass, reason, sizeof(reason));
    } else {
      snprintf(reason, sizeof(reason), "bad format");
    }
    memset(pass, 0, sizeof(pass));
  } else {
    snprintf(ssid, sizeof(ssid), "%s", rest);
    ok = netDelete(ssid, reason, sizeof(reason));
  }
  netAck(add ? "add" : "delete", ssid, ok, reason);
}

void handleCommand(const char* command) {
  while (*command == ' ' || *command == '\t') ++command;
  if (strncasecmp(command, "WIFIADD ", 8) == 0 || strncasecmp(command, "WIFIDEL ", 8) == 0) {
    handleWifiEdit(command);
    return;
  }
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
    if (pathMode == MODE_SERIAL) netAck("scan", "", false, "serial mode");
    else { netScanRequested = true; netAck("scan", "", true, "scanning"); }
  } else if (strcmp(normalized, "WIFI") == 0) {
    netPrintStatus();
  } else if (strcmp(normalized, "ROAM ON") == 0 || strcmp(normalized, "ROAM OFF") == 0) {
    bool on = strcmp(normalized, "ROAM ON") == 0;
    netRoamEnabled = on;
    xSemaphoreTake(netMutex, portMAX_DELAY);
    netPrefs.putBool("roam", on);
    xSemaphoreGive(netMutex);
    netAck("roam", "", true, on ? "on" : "off");
  } else if (strcmp(normalized, "SETUP") == 0 || strcmp(normalized, "SETUP OFF") == 0) {
    bool open = strcmp(normalized, "SETUP") == 0;
    if (open && !netPortalAllowed()) {
      netAck("setup", "", false, strlen(SETUP_AP_PASS) < 8 ? "SETUP_AP_PASS not set" : "serial mode");
    } else {
      netPortalRequest = open ? 1 : -1;
      netAck("setup", "", true, open ? "opening" : "closing");
    }
  } else if (strcmp(normalized, "SIM ON") == 0 || strcmp(normalized, "SIM OFF") == 0) {
    simRequested = strcmp(normalized, "SIM ON") == 0;
    Serial.println(simRequested ? "{\"sim\":\"on\"}" : "{\"sim\":\"off\"}");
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
        memset(lineBuffer, 0, sizeof(lineBuffer));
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
  for (;;) {
    netLoop();
    PathMode mode = pathMode;
    if (mode == MODE_SERIAL) {
      wifiConnected = false;
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    if (wifiConnected) {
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
          char url[96];
          snprintf(url, sizeof(url), "%s", ingestUrl);
          if (http.begin(lanClient, url)) {
            http.addHeader("Content-Type", "application/json");
            if (strlen(LAN_INGEST_TOKEN) > 0) http.addHeader("X-WASP-Token", LAN_INGEST_TOKEN);
            int code = http.POST(batchJson(lanBatch, lanCount, true));
            String body = http.getString();
            recordLanResult(code, lanStartedAt);
            http.end();
            if (code >= 200 && code < 300) {
              markLanSent(lanBatch, lanCount);
              netOnLanSuccess();
              consecutiveLanFail = 0;
              lanDown = false;
              applyModeResponse(body, SRC_LAN);
              const char* simValue = jsonFieldValue(body.c_str(), "sim");
              if (simValue) simRequested = *simValue == '1' || *simValue == 't';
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
      const bool mirrorRunning = (mode == MODE_AUTO || mode == MODE_LAN) && cloudCopy;
      const bool cloudPrimary = mode == MODE_CLOUD;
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

void mlStartSim(bool on) {
  simActive = on;
  simStep = 0;
  waspRng.s = 0x5EED1234u;
  waspMlReset(waspMl);
  mlSumT = mlSumH = mlSumG = 0.0f;
  mlSamples = 0;
}

// Feeds the edge models every 10 s. In site replay the sensor values are swapped for the simulated site (30x speed).
void mlStep(float& temp, float& hum, bool& dhtValid, int& gas, int& gasMv) {
  if (simRequested != simActive) mlStartSim(simRequested);
  if (simActive) {
    for (int i = 0; i < SIM_STEPS_PER_SAMPLE; ++i) {
      if (simStep >= WASP_REPLAY_STEPS) mlStartSim(true);
      waspReplayPoint(simStep++, waspRng, temp, hum, gas);
      waspMlPush(waspMl, temp, hum, static_cast<float>(gas));
    }
    dhtValid = true;
    gasMv = gas * 3100 / 4095;
    return;
  }
  if (millis() < ML_WARMUP_MS) return;
  if (dhtValid) {
    mlLastT = temp;
    mlLastH = hum;
  }
  if (isnan(mlLastT)) return;
  mlSumT += mlLastT;
  mlSumH += mlLastH;
  mlSumG += gas;
  if (++mlSamples >= ML_SAMPLES_PER_STEP) {
    waspMlPush(waspMl, mlSumT / mlSamples, mlSumH / mlSamples, mlSumG / mlSamples);
    mlSumT = mlSumH = mlSumG = 0.0f;
    mlSamples = 0;
  }
}

void printSample() {
  readDht();
  bool keepGoodReading = dhtOk || (hasGoodDhtReading && millis()-lastGoodDhtAt < DHT_KEEP_GOOD_MS);
  if (dhtOk) hasGoodDhtReading = true;
  if (!keepGoodReading) hasGoodDhtReading = false;
  gasLevel = static_cast<int>(gasSum / ADC_SAMPLE_COUNT);
  gasMillivolts = static_cast<int>(gasMvSum / ADC_SAMPLE_COUNT);
  const int motion = digitalRead(PIR_PIN);
  const int alert = alertActive ? 1 : 0;
  float temperature = lastTemperature;
  float humidity = lastHumidity;
  int gas = gasLevel;
  int gasMv = gasMillivolts;
  mlStep(temperature, humidity, keepGoodReading, gas, gasMv);

  ++seq;
  Sample sample;
  sample.boot_id = bootId;
  sample.seq = seq;
  sample.temperature = temperature;
  sample.humidity = humidity;
  sample.dht_ok = keepGoodReading;
  sample.gas_raw = gas;
  sample.gas_mv = gasMv;
  sample.motion = motion;
  sample.alert = alert;
  sample.uptime_s = millis()/1000;
  sample.age_ms = millis();
  sample.cloud_sent = false;
  sample.lan_sent = false;
  sample.sim = simActive;
  sample.ml_ready = waspMl.ready;
  sample.ml_flag = waspMl.flag;
  sample.ml_score = waspMl.score;
  sample.ml_hi5 = waspMl.hi5;
  sample.ml_gas5 = waspMl.gas5;
  sample.sim_t = WASP_REPLAY_START_S + simStep * 10;

  char out[320];
  if (keepGoodReading) {
    snprintf(out, sizeof(out),
      "{\"temperature\":%.1f,\"humidity\":%.1f,\"motion\":%d,\"gas_level\":%d,"
      "\"alert_status\":%d,\"ir\":0,\"sound\":0,\"air_quality\":%d,\"gas_mv\":%d,"
      "\"dht_ok\":%s,\"dht_type\":\"%s\",\"mq_warm\":%s,"
      "\"uptime_s\":%d,\"boot_id\":%lld,\"seq\":%lu,\"tier\":%d,\"rssi\":%d,\"buf\":%u}",
      temperature, humidity, motion, gas, alert, gas, gasMv,
      simActive || dhtOk ? "true" : "false", dhtType, millis() >= 120000UL ? "true" : "false",
      sample.uptime_s, (long long)bootId, seq, tier, WiFi.RSSI(), (unsigned)ringCount);
  } else {
    snprintf(out, sizeof(out),
      "{\"temperature\":null,\"humidity\":null,\"motion\":%d,\"gas_level\":%d,"
      "\"alert_status\":%d,\"ir\":0,\"sound\":0,\"air_quality\":%d,\"gas_mv\":%d,"
      "\"dht_ok\":false,\"dht_type\":\"%s\",\"mq_warm\":%s,"
      "\"uptime_s\":%d,\"boot_id\":%lld,\"seq\":%lu,\"tier\":%d,\"rssi\":%d,\"buf\":%u}",
      motion, gas, alert, gas, gasMv, dhtType,
      millis() >= 120000UL ? "true" : "false", sample.uptime_s,
      (long long)bootId, seq, tier, WiFi.RSSI(), (unsigned)ringCount);
  }
  String json(out);
  json.remove(json.length() - 1);
  json += ",";
  json += modeMetadataFields();
  json += mlFields(sample);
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
  netBegin();
  probeDhtAtBoot();
  char boot[180];
  snprintf(boot, sizeof(boot),
    "{\"status\":\"WASP Sensor Node Started\",\"board\":\"XIAO_ESP32S3\","
    "\"pins\":{\"dht\":2,\"mq2\":1,\"pir\":7,\"led\":21,\"buzzer\":-1},"
    "\"dht_type\":\"%s\",\"boot_id\":%lld,\"fw\":\"comm-2\"}",
    dhtType, (long long)bootId);
  Serial.println(boot);
  xTaskCreatePinnedToCore(sensorTask, "sensor", 12288, nullptr, 2, nullptr, 1);
  xTaskCreatePinnedToCore(uploaderTask, "uploader", 12288, nullptr, 1, &uploaderHandle, 0);
  xTaskCreatePinnedToCore(statusLedTask, "status_led", 2048, nullptr, 1, nullptr, 1);
}

void loop() {
  vTaskDelay(pdMS_TO_TICKS(1000));
}
