"use strict";

const TOKEN_KEY = "pocketdesk.token";
const DEVICE_KEY = "pocketdesk.device";
const SETTINGS_KEYS = [
  "sensitivity",
  "scrollSpeed",
  "naturalScroll",
  "haptics",
  "scrollRailSpeed",
  "scrollRailInertia",
  "scrollRailVisible",
  "screenPreset",
  "screenFps",
  "screenQuality",
  "screenScale",
  "screenPrecisionLoupe",
  "screenShowStats",
];

const params = new URLSearchParams(location.search);
let qrCode = params.get("code") || "";
const qrFingerprint = params.get("fp") || "";

const elements = {
  connection: document.getElementById("connection"),
  rtt: document.getElementById("rtt"),
  pairSection: document.getElementById("pairSection"),
  pairHint: document.getElementById("pairHint"),
  fingerprint: document.getElementById("fingerprint"),
  verified: document.getElementById("verified"),
  device: document.getElementById("device"),
  pairButton: document.getElementById("pairButton"),
  pairStatus: document.getElementById("pairStatus"),
  connectedSection: document.getElementById("connectedSection"),
  touchpad: document.getElementById("touchpad"),
  textInput: document.getElementById("textInput"),
  shortcuts: document.getElementById("shortcuts"),
  keybar: document.getElementById("keybar"),
  sensitivity: document.getElementById("sensitivity"),
  sensitivityValue: document.getElementById("sensitivityValue"),
  scrollSpeed: document.getElementById("scrollSpeed"),
  scrollSpeedValue: document.getElementById("scrollSpeedValue"),
  naturalScroll: document.getElementById("naturalScroll"),
  haptics: document.getElementById("haptics"),
  scrollRailSpeed: document.getElementById("scrollRailSpeed"),
  scrollRailSpeedValue: document.getElementById("scrollRailSpeedValue"),
  scrollRailInertia: document.getElementById("scrollRailInertia"),
  scrollRailVisible: document.getElementById("scrollRailVisible"),
  scrollRail: document.getElementById("scrollRail"),
  screenPrecisionLoupe: document.getElementById("screenPrecisionLoupe"),
  screenShowStats: document.getElementById("screenShowStats"),
  screenFps: document.getElementById("screenFps"),
  screenFpsValue: document.getElementById("screenFpsValue"),
  screenQuality: document.getElementById("screenQuality"),
  screenQualityValue: document.getElementById("screenQualityValue"),
  screenScale: document.getElementById("screenScale"),
  screenScaleValue: document.getElementById("screenScaleValue"),
  screenMode: document.getElementById("screenMode"),
  screenPreset: document.getElementById("screenPreset"),
  screenLoupe: document.getElementById("screenLoupe"),
  screenStatsButton: document.getElementById("screenStatsButton"),
  screenFullscreen: document.getElementById("screenFullscreen"),
  screenLoupeBox: document.getElementById("screenLoupeBox"),
  screenLoupeCanvas: document.getElementById("screenLoupeCanvas"),
  screenStats: document.getElementById("screenStats"),
  screenToolbar: document.getElementById("screenToolbar"),
  forgetButton: document.getElementById("forgetButton"),
  screenButton: document.getElementById("screenButton"),
  screenMonitor: document.getElementById("screenMonitor"),
  screenReset: document.getElementById("screenReset"),
  screenViewport: document.getElementById("screenViewport"),
  screenCanvas: document.getElementById("screenCanvas"),
  screenStatus: document.getElementById("screenStatus"),
  mediaRow: document.getElementById("mediaRow"),
  presentRow: document.getElementById("presentRow"),
  presentStatus: document.getElementById("presentStatus"),
  systemRow: document.getElementById("systemRow"),
  fileRow: document.getElementById("fileRow"),
  fileInput: document.getElementById("fileInput"),
  fileButton: document.getElementById("fileButton"),
  fileList: document.getElementById("fileList"),
};

const defaults = {
  sensitivity: 1.0,
  scrollSpeed: 1.0,
  naturalScroll: true,
  haptics: true,
  scrollRailSpeed: 1.0,
  scrollRailInertia: true,
  scrollRailVisible: true,
  screenPreset: "balanced",
  screenFps: 15,
  screenQuality: 60,
  screenScale: 0.5,
  screenPrecisionLoupe: false,
  screenShowStats: false,
};
const settings = { ...defaults };
let lastRttMs = null;

let client = null;
let keyboard = null;
let screenView = null;
let fileUploader = null;
let ready = false;
let caps = [];
let connectedLabel = "connected";

function haptic(ms = 8) {
  if (settings.haptics && navigator.vibrate) navigator.vibrate(ms);
}

function setStatus(text) {
  elements.connection.textContent = text;
}

function setRtt(milliseconds) {
  lastRttMs = milliseconds;
  if (milliseconds === null || milliseconds === undefined) {
    elements.rtt.textContent = "— ms";
    elements.rtt.classList.remove("poor");
    return;
  }
  elements.rtt.textContent = `${milliseconds} ms`;
  elements.rtt.classList.toggle("poor", milliseconds > 300);
}

function setPairStatus(text) {
  elements.pairStatus.textContent = text;
}

function showPairing(hint) {
  elements.pairSection.hidden = false;
  elements.connectedSection.hidden = true;
  if (hint) elements.pairHint.textContent = hint;
  refreshPairButton();
}

function showControls() {
  elements.pairSection.hidden = true;
  elements.connectedSection.hidden = false;
}

function setReady(value) {
  ready = value;
  elements.connectedSection.classList.toggle("offline", !value);
  elements.textInput.disabled = !value;
  if (!value) {
    if (keyboard) keyboard.clearText();
    if (screenView) screenView.disconnect();
    if (fileUploader) fileUploader.abortAll();
    elements.presentStatus.textContent = "";
    setRtt(null);
  }
  if (fileUploader) fileUploader.refresh();
}

function setCaps(next) {
  caps = Array.isArray(next) ? next : [];
  const hasMedia = caps.includes("media");
  elements.mediaRow.hidden = !hasMedia;
  elements.presentRow.hidden = !hasMedia;
  elements.systemRow.hidden = !caps.includes("system");
  elements.fileRow.hidden = !caps.includes("files");
  if (!hasMedia) elements.presentStatus.textContent = "";
  if (fileUploader) fileUploader.setAvailable(caps.includes("files"));
  if (screenView) screenView.setAvailable(caps.includes("screen"));
}

function refreshPairButton() {
  elements.pairButton.disabled = !qrCode || !elements.verified.checked;
}

function loadSettings() {
  for (const key of SETTINGS_KEYS) {
    const stored = localStorage.getItem(`pocketdesk.${key}`);
    if (stored === null) continue;
    if (typeof defaults[key] === "boolean") {
      settings[key] = stored === "true";
    } else if (typeof defaults[key] === "number") {
      const number = Number(stored);
      if (Number.isFinite(number)) settings[key] = number;
    } else {
      settings[key] = stored;
    }
  }
  if (!["smooth", "balanced", "sharp", "custom"].includes(settings.screenPreset)) {
    settings.screenPreset = "balanced";
  }
  elements.sensitivity.value = String(settings.sensitivity);
  elements.scrollSpeed.value = String(settings.scrollSpeed);
  elements.naturalScroll.checked = settings.naturalScroll;
  elements.haptics.checked = settings.haptics;
  elements.scrollRailSpeed.value = String(settings.scrollRailSpeed);
  elements.scrollRailInertia.checked = settings.scrollRailInertia;
  elements.scrollRailVisible.checked = settings.scrollRailVisible;
  elements.screenPrecisionLoupe.checked = settings.screenPrecisionLoupe;
  elements.screenShowStats.checked = settings.screenShowStats;
  elements.screenFps.value = String(settings.screenFps);
  elements.screenQuality.value = String(settings.screenQuality);
  elements.screenScale.value = String(settings.screenScale);
  elements.scrollRail.hidden = !settings.scrollRailVisible;
  syncSettingControls();
}

function saveSetting(key) {
  localStorage.setItem(`pocketdesk.${key}`, String(settings[key]));
}

function updateSettingLabels() {
  elements.sensitivityValue.textContent = `${settings.sensitivity.toFixed(1)}×`;
  elements.scrollSpeedValue.textContent = `${settings.scrollSpeed.toFixed(1)}×`;
  elements.scrollRailSpeedValue.textContent = `${settings.scrollRailSpeed.toFixed(1)}×`;
  elements.screenFpsValue.textContent = String(settings.screenFps);
  elements.screenQualityValue.textContent = String(settings.screenQuality);
  elements.screenScaleValue.textContent = `${settings.screenScale.toFixed(2)}×`;
}

function syncSettingControls() {
  elements.scrollRailSpeed.value = String(settings.scrollRailSpeed);
  elements.scrollRailInertia.checked = settings.scrollRailInertia;
  elements.scrollRailVisible.checked = settings.scrollRailVisible;
  elements.scrollRail.hidden = !settings.scrollRailVisible;
  elements.screenPrecisionLoupe.checked = settings.screenPrecisionLoupe;
  elements.screenShowStats.checked = settings.screenShowStats;
  elements.screenFps.value = String(settings.screenFps);
  elements.screenQuality.value = String(settings.screenQuality);
  elements.screenScale.value = String(settings.screenScale);
  elements.screenPreset.value = settings.screenPreset;
  updateSettingLabels();
}

function updateScreenSetting(key, value) {
  settings[key] = value;
  saveSetting(key);
  syncSettingControls();
  if (screenView) screenView.refresh();
}

function startClient(token, device) {
  if (client) client.stop();
  setReady(false);
  setStatus("connecting…");
  setPairStatus("");
  client = new DeskSocket({
    onStatus: (text) => setStatus(text),
    onHello: (message) => {
      setReady(true);
      showControls();
      setCaps(message.caps || []);
      connectedLabel = `connected to ${message.server}`;
      setStatus(connectedLabel);
      if (screenView) screenView.resumeAfterReconnectIfActive();
    },
    onRtt: setRtt,
    onMessage: (message) => {
      if (message.t === "screen_info") screenView.handleInfo(message);
      else if (message.t === "caps") setCaps(message.caps);
      else if (message.t === "file_progress" || message.t === "file_ok") {
        fileUploader.handleMessage(message);
      }
    },
    onBinary: (buffer) => screenView.handleBinary(buffer),
    onDisconnect: () => {
      setReady(false);
      setStatus("disconnected");
    },
    onAuthFailed: () => {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(DEVICE_KEY);
      if (client) client.stop();
      if (screenView) screenView.reset();
      showPairing("Device revoked or not paired. Scan the QR code on the PC again.");
      setStatus("not connected");
    },
    onFatal: (message) => {
      if (client) client.stop();
      if (screenView) screenView.reset();
      showPairing(
        `Server rejected this client (${message.code}). Update and try again.`
      );
      setStatus("not connected");
    },
    onError: (message) => {
      if (message.id && fileUploader) {
        fileUploader.handleMessage(message);
        return;
      }
      if (screenView) screenView.handleError(message);
      if (message.code === "rate_limited") {
        setStatus("busy — messages throttled");
        setTimeout(() => {
          if (ready) setStatus(connectedLabel);
        }, 1500);
      } else {
        setStatus(`error: ${message.code}`);
      }
    },
  });
  client.connect(token, device);
}

function pair() {
  const device = elements.device.value.trim() || "This browser";
  elements.pairButton.disabled = true;
  setPairStatus("Pairing…");
  fetch("/pair", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: qrCode, device }),
  })
    .then(async (response) => {
      let body = {};
      try {
        body = await response.json();
      } catch (error) {
        body = {};
      }
      if (!response.ok) {
        setPairStatus(body.msg || "Pairing failed");
        return;
      }
      localStorage.setItem(TOKEN_KEY, body.token);
      localStorage.setItem(DEVICE_KEY, device);
      qrCode = "";
      history.replaceState(null, "", location.pathname);
      showControls();
      startClient(body.token, device);
    })
    .catch(() => {
      setPairStatus("PC not reachable — are both devices on the same Wi-Fi?");
    })
    .finally(() => refreshPairButton());
}

