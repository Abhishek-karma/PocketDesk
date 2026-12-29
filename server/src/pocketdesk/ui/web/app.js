(function () {
  "use strict";

  const VIEW_TITLES = {
    home: "Home",
    devices: "Devices",
    settings: "Settings",
  };

  let activeView = "home";
  let lastState = null;

  const pageTitle = document.getElementById("page-title");
  const statusBadge = document.getElementById("status-badge");
  const statusLabel = document.getElementById("status-label");
  const hotkeyLabel = document.getElementById("hotkey-label");
  const stopAllBtn = document.getElementById("stop-all-btn");
  const errorBanner = document.getElementById("error-banner");
  const qrImg = document.getElementById("qr-img");
  const qrEmpty = document.getElementById("qr-empty");
  const manualCode = document.getElementById("manual-code");
  const connectedName = document.getElementById("connected-name");
  const connectedSub = document.getElementById("connected-sub");
  const homeDisconnectBtn = document.getElementById("home-disconnect-btn");
  const newCodeBtn = document.getElementById("new-code-btn");
  const pauseBtn = document.getElementById("pause-btn");
  const metaAddress = document.getElementById("meta-address");
  const metaCert = document.getElementById("meta-cert");
  const devicesSummary = document.getElementById("devices-summary");
  const revokeAllBtn = document.getElementById("revoke-all-btn");
  const deviceList = document.getElementById("device-list");
  const allowSystemToggle = document.getElementById("allow-system-toggle");
  const startupToggle = document.getElementById("startup-toggle");
  const startupHint = document.getElementById("startup-hint");
  const settingsList = document.getElementById("settings-list");
  const navButtons = Array.from(document.querySelectorAll(".nav-btn"));

  function api() {
    return window.pywebview && window.pywebview.api
      ? window.pywebview.api
      : null;
  }

  function showError(message) {
    if (!message) {
      errorBanner.textContent = "";
      errorBanner.classList.add("hidden");
      return;
    }
    errorBanner.textContent = message;
    errorBanner.classList.remove("hidden");
  }

  function formatCode(code) {
    if (!code || code.length !== 6) return code || "—";
    return code.slice(0, 3) + " " + code.slice(3);
  }

  function setView(view) {
    if (!VIEW_TITLES[view]) return;
    activeView = view;
    pageTitle.textContent = VIEW_TITLES[view];
    navButtons.forEach((btn) => {
      const current = btn.dataset.view === view;
      if (current) {
        btn.setAttribute("aria-current", "page");
      } else {
        btn.removeAttribute("aria-current");
      }
    });
    Object.keys(VIEW_TITLES).forEach((name) => {
      const el = document.getElementById("view-" + name);
      if (el) el.classList.toggle("hidden", name !== view);
    });
    if (view === "settings") {
      void loadSettings();
    }
  }

  function badgeClass(kind) {
    if (kind === "connected" || kind === "paired") return "status-badge ok";
    if (kind === "streaming" || kind === "presenting" || kind === "paused") {
      return "status-badge warn";
    }
    if (kind === "unavailable") return "status-badge danger";
    return "status-badge";
  }

  function renderDevices(devices) {
    deviceList.textContent = "";
    revokeAllBtn.disabled = devices.length === 0;
    devicesSummary.textContent =
      devices.length === 0
        ? "No paired phones yet."
        : devices.length + (devices.length === 1 ? " paired phone." : " paired phones.");

    if (devices.length === 0) {
      const empty = document.createElement("p");
      empty.className = "hint";
      empty.style.padding = "24px 0";
      empty.textContent = "Scan the QR code on Home to pair your phone.";
      deviceList.appendChild(empty);
      return;
    }

    devices.forEach((device) => {
      const row = document.createElement("div");
      row.className = "device-row";

      const head = document.createElement("div");
      head.className = "device-head";

      const info = document.createElement("div");
      const name = document.createElement("div");
      name.className = "device-name";
      name.textContent = device.name;
      const sub = document.createElement("div");
      sub.className = "hint";
      sub.textContent = device.status_text + " · Last seen " + device.last_seen;
      info.appendChild(name);
      info.appendChild(sub);

      const actions = document.createElement("div");
      actions.className = "action-row";

      if (device.connected) {
        const disc = document.createElement("button");
        disc.type = "button";
        disc.className = "btn";
        disc.textContent = "Disconnect";
        disc.addEventListener("click", () => callAction("disconnect", device.digest));
        actions.appendChild(disc);
      }

      const revoke = document.createElement("button");
      revoke.type = "button";
      revoke.className = "btn btn-danger-outline";
      revoke.textContent = "Revoke phone";
      revoke.addEventListener("click", () => {
        if (window.confirm("Revoke " + device.name + "? It will need to pair again.")) {
          void callAction("revoke", device.digest);
        }
      });
      actions.appendChild(revoke);

      head.appendChild(info);
      head.appendChild(actions);
      row.appendChild(head);

      const perms = document.createElement("div");
      perms.className = "perm-grid";
      device.permissions.forEach((perm) => {
        const label = document.createElement("label");
        label.className = "perm-toggle";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = Boolean(perm.enabled);
        box.addEventListener("change", () => {
          void callAction("set_permission", device.digest, perm.name, box.checked);
        });
        const text = document.createElement("span");
        text.textContent = perm.name;
        label.appendChild(box);
        label.appendChild(text);
        perms.appendChild(label);
      });
      row.appendChild(perms);
      deviceList.appendChild(row);
    });
  }

  function renderState(state) {
    lastState = state;
    showError("");
    statusBadge.className = badgeClass(state.status_kind);
    statusLabel.textContent = state.status_label;
    hotkeyLabel.textContent = state.panic_hotkey || "—";

    const hasConnected = state.connected && state.connected.length > 0;
    stopAllBtn.classList.toggle("hidden", !hasConnected);

    if (state.qr_data_uri) {
      if (qrImg.getAttribute("src") !== state.qr_data_uri) {
        qrImg.src = state.qr_data_uri;
      }
      qrImg.classList.remove("hidden");
      qrEmpty.classList.add("hidden");
    } else {
      qrImg.classList.add("hidden");
      qrEmpty.textContent = state.paused ? "Server is paused." : "QR code unavailable.";
      qrEmpty.classList.remove("hidden");
    }

    manualCode.textContent = formatCode(state.pairing_code);
    metaAddress.textContent = state.address || "—";
    metaCert.textContent = state.cert_fp_short || "—";
    pauseBtn.textContent = state.paused ? "Resume server" : "Pause server";
    allowSystemToggle.checked = Boolean(state.allow_system_actions);
    if (startupToggle) {
      startupToggle.checked = Boolean(state.start_with_windows);
      startupToggle.disabled = !state.start_with_windows_supported;
    }
    if (startupHint) {
      startupHint.textContent =
        state.start_with_windows_note ||
        "Starts PocketDesk in the system tray after you sign in.";
    }

    if (hasConnected) {
      const active = state.connected[0];
      connectedName.textContent = active.name;
      connectedSub.textContent = active.status_text;
      homeDisconnectBtn.classList.remove("hidden");
      homeDisconnectBtn.onclick = () => callAction("disconnect", active.digest);
    } else {
      connectedName.textContent = state.paused ? "Server paused" : "No phone connected";
      connectedSub.textContent = state.paused
        ? "Resume the server to allow connections."
        : "Scan the QR code with the PocketDesk app to pair.";
      homeDisconnectBtn.classList.add("hidden");
      homeDisconnectBtn.onclick = null;
    }

    renderDevices(state.devices || []);
  }

  function renderSettings(rows) {
    settingsList.textContent = "";
    rows.forEach((item) => {
      const row = document.createElement("div");
      row.className = "kv-row";
      const k = document.createElement("span");
      k.textContent = item.label;
      const v = document.createElement("span");
      v.textContent = item.value;
      row.appendChild(k);
      row.appendChild(v);
      settingsList.appendChild(row);
    });
  }

  async function callAction(method) {
    const bridge = api();
    if (!bridge || typeof bridge[method] !== "function") return;
    const args = Array.prototype.slice.call(arguments, 1);
    try {
      await bridge[method].apply(bridge, args);
      await refresh();
    } catch (_err) {
      showError("Action could not be completed. Try again or use the tray menu.");
    }
  }

  async function loadSettings() {
    const bridge = api();
    if (!bridge) return;
    try {
      const rows = await bridge.get_settings();
      renderSettings(rows || []);
    } catch (_err) {
      showError("Could not read settings.");
    }
  }

  async function refresh() {
    const bridge = api();
    if (!bridge) return;
    try {
      const state = await bridge.get_state();
      if (state) renderState(state);
    } catch (_err) {
      showError("Could not read server status. Check that PocketDesk is still running.");
    }
  }

  navButtons.forEach((btn, idx) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
    btn.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowRight") {
        event.preventDefault();
        navButtons[(idx + 1) % navButtons.length].focus();
      } else if (event.key === "ArrowUp" || event.key === "ArrowLeft") {
        event.preventDefault();
        navButtons[(idx - 1 + navButtons.length) % navButtons.length].focus();
      }
    });
  });

  stopAllBtn.addEventListener("click", () => callAction("stop_all"));
  newCodeBtn.addEventListener("click", () => callAction("new_pairing_code"));
  pauseBtn.addEventListener("click", () => callAction("toggle_pause"));
  revokeAllBtn.addEventListener("click", () => {
    if (!lastState || !lastState.devices || lastState.devices.length === 0) return;
    if (window.confirm("Revoke all paired phones? They will need to pair again.")) {
      void callAction("revoke_all");
    }
  });
  allowSystemToggle.addEventListener("change", () => {
    void callAction("set_allow_system", allowSystemToggle.checked);
  });
  if (startupToggle) {
    startupToggle.addEventListener("change", async () => {
      const bridge = api();
      if (!bridge || typeof bridge.set_start_with_windows !== "function") return;
      try {
        const ok = await bridge.set_start_with_windows(startupToggle.checked);
        await refresh();
        if (ok === false && lastState && lastState.start_with_windows_note) {
          showError(lastState.start_with_windows_note);
        }
      } catch (_err) {
        await refresh();
        showError("Could not update Start with Windows. Try again or use the installer.");
      }
    });
  }

  window.addEventListener("pywebviewready", () => {
    void refresh();
    void loadSettings();
  });

  window.setInterval(() => {
    if (!document.hidden && api()) {
      void refresh();
    }
  }, 1000);
})();
