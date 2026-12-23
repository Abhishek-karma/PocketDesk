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

function setupMediaButtons() {
  for (const button of document.querySelectorAll("[data-media]")) {
    button.addEventListener("click", () => {
      if (!ready) return;
      client.send({ t: "media", a: button.dataset.media });
      haptic();
    });
  }
  for (const button of document.querySelectorAll("[data-present]")) {
    button.addEventListener("click", () => {
      if (!ready) return;
      const action = button.dataset.present;
      client.send({ t: "present", a: action });
      if (action === "start") {
        elements.presentStatus.textContent = "Presentation mode";
      } else if (action === "end") {
        elements.presentStatus.textContent = "";
      }
      haptic();
    });
  }
  for (const button of document.querySelectorAll("[data-system]")) {
    button.addEventListener("click", () => {
      if (!ready) return;
      client.send({ t: "system", a: button.dataset.system });
      haptic();
    });
  }
}

function setupMouseButtons() {
  for (const button of document.querySelectorAll("[data-button]")) {
    button.addEventListener("click", () => {
      if (!ready) return;
      client.send({ t: "click", b: button.dataset.button, n: 1 });
      haptic();
    });
  }
}

function setupSettings() {
  elements.sensitivity.addEventListener("input", () => {
    settings.sensitivity = Number(elements.sensitivity.value);
    updateSettingLabels();
    saveSetting("sensitivity");
  });
  elements.scrollSpeed.addEventListener("input", () => {
    settings.scrollSpeed = Number(elements.scrollSpeed.value);
    updateSettingLabels();
    saveSetting("scrollSpeed");
  });
  elements.naturalScroll.addEventListener("change", () => {
    settings.naturalScroll = elements.naturalScroll.checked;
    saveSetting("naturalScroll");
  });
  elements.haptics.addEventListener("change", () => {
    settings.haptics = elements.haptics.checked;
    saveSetting("haptics");
  });
  elements.scrollRailSpeed.addEventListener("input", () => {
    settings.scrollRailSpeed = Number(elements.scrollRailSpeed.value);
    updateSettingLabels();
    saveSetting("scrollRailSpeed");
  });
  elements.scrollRailInertia.addEventListener("change", () => {
    settings.scrollRailInertia = elements.scrollRailInertia.checked;
    saveSetting("scrollRailInertia");
  });
  elements.scrollRailVisible.addEventListener("change", () => {
    settings.scrollRailVisible = elements.scrollRailVisible.checked;
    elements.scrollRail.hidden = !settings.scrollRailVisible;
    saveSetting("scrollRailVisible");
  });
  elements.screenPrecisionLoupe.addEventListener("change", () => {
    updateScreenSetting("screenPrecisionLoupe", elements.screenPrecisionLoupe.checked);
  });
  elements.screenShowStats.addEventListener("change", () => {
    updateScreenSetting("screenShowStats", elements.screenShowStats.checked);
  });
  elements.screenFps.addEventListener("input", () => {
    updateScreenSetting("screenFps", Number(elements.screenFps.value));
    updateScreenSetting("screenPreset", "custom");
  });
  elements.screenQuality.addEventListener("input", () => {
    updateScreenSetting("screenQuality", Number(elements.screenQuality.value));
    updateScreenSetting("screenPreset", "custom");
  });
  elements.screenScale.addEventListener("input", () => {
    updateScreenSetting("screenScale", Number(elements.screenScale.value));
    updateScreenSetting("screenPreset", "custom");
  });
  elements.forgetButton.addEventListener("click", () => {
    if (client) client.stop();
    if (screenView) screenView.reset();
    client = null;
    setReady(false);
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(DEVICE_KEY);
    history.replaceState(null, "", location.pathname);
    showPairing("Forget this PC. Scan the QR code on the PC to pair again.");
    setStatus("not connected");
  });
}

function setupTouchpad() {
  new Touchpad(elements.touchpad, {
    send: (message) => Boolean(client && client.send(message)),
    getSettings: () => settings,
    haptic,
  });
  new ScrollRail(elements.scrollRail, {
    send: (message) => Boolean(client && client.send(message)),
    getSettings: () => settings,
    haptic,
  });
}

function init() {
  loadSettings();
  setupMouseButtons();
  setupMediaButtons();
  setupSettings();
  setupTouchpad();
  keyboard = initKeyboard({
    elements,
    send: (message) => Boolean(client && client.send(message)),
    isReady: () => ready,
    haptic,
  });
  screenView = new ScreenView({
    elements: {
      button: elements.screenButton,
      mode: elements.screenMode,
      monitor: elements.screenMonitor,
      preset: elements.screenPreset,
      loupeToggle: elements.screenLoupe,
      fullscreen: elements.screenFullscreen,
      reset: elements.screenReset,
      viewport: elements.screenViewport,
      canvas: elements.screenCanvas,
      loupeBox: elements.screenLoupeBox,
      loupeCanvas: elements.screenLoupeCanvas,
      status: elements.screenStatus,
      statsLine: elements.screenStats,
      toolbar: elements.screenToolbar,
    },
    send: (message) => Boolean(client && client.send(message)),
    isReady: () => ready,
    haptic,
    getSettings: () => settings,
    onSettingChange: updateScreenSetting,
    getRtt: () => lastRttMs,
  });
  screenView.setAvailable(false);
  fileUploader = new FileUploader({
    elements: {
      row: elements.fileRow,
      input: elements.fileInput,
      button: elements.fileButton,
      list: elements.fileList,
    },
    send: (message) => Boolean(client && client.send(message)),
    sendBinary: (data) => Boolean(client && client.sendBinary(data)),
    bufferedAmount: () => (client ? client.bufferedAmount : 0),
    isReady: () => ready,
  });
  fileUploader.setAvailable(false);
  elements.fingerprint.textContent = qrFingerprint || "not supplied";
  elements.verified.addEventListener("change", refreshPairButton);
  elements.pairButton.addEventListener("click", pair);

  const token = localStorage.getItem(TOKEN_KEY);
  const device = localStorage.getItem(DEVICE_KEY) || "This browser";
  if (qrCode) {
    showPairing("Compare the fingerprint, tick the box, then pair.");
  } else if (token) {
    showControls();
    startClient(token, device);
  } else {
    showPairing("Scan the QR code shown on the PC to pair.");
  }
  refreshPairButton();
}

window.addEventListener("beforeunload", () => {
  if (client) client.stop();
});

init();
