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
      stats: elements.screenStatsButton,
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
