(function () {
  "use strict";

  const VIEW_TITLES = { home: "Home", devices: "Devices", settings: "Settings" };
  let activeView = "home";
  let lastState = null;
  let editingDigest = "";
  let editingDraft = "";
  let errorHoldUntil = 0;

  const $ = (id) => document.getElementById(id);
  const pageTitle = $("page-title");
  const statusBadge = $("status-badge");
  const statusLabel = $("status-label");
  const hotkeyLabel = $("hotkey-label");
  const stopAllBtn = $("stop-all-btn");
  const errorBanner = $("error-banner");
  const pairingRequests = $("pairing-requests");
  const qrImg = $("qr-img");
  const qrEmpty = $("qr-empty");
  const manualCode = $("manual-code");
  const connectedEmpty = $("connected-empty");
  const connectedName = $("connected-name");
  const connectedSub = $("connected-sub");
  const connectedList = $("connected-list");
  const newCodeBtn = $("new-code-btn");
  const pauseBtn = $("pause-btn");
  const metaAddress = $("meta-address");
  const metaCert = $("meta-cert");
  const devicesSummary = $("devices-summary");
  const revokeAllBtn = $("revoke-all-btn");
  const deviceList = $("device-list");
  const allowSystemToggle = $("allow-system-toggle");
  const startupToggle = $("startup-toggle");
  const startupHint = $("startup-hint");
  const appVersion = $("app-version");
  const updateStatus = $("update-status");
  const checkUpdateBtn = $("check-update-btn");
  const downloadUpdateBtn = $("download-update-btn");
  const installUpdateBtn = $("install-update-btn");
  const settingsList = $("settings-list");
  const navButtons = Array.from(document.querySelectorAll(".nav-btn"));

  function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function showError(message, holdMs) {
    errorHoldUntil = message && holdMs ? Date.now() + holdMs : 0;
    errorBanner.textContent = message || "";
    errorBanner.classList.toggle("hidden", !message);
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
      if (btn.dataset.view === view) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    Object.keys(VIEW_TITLES).forEach((name) => {
      const el = $("view-" + name);
      if (el) el.classList.toggle("hidden", name !== view);
    });
    if (view === "settings") void loadSettings();
  }

  function badgeClass(kind) {
    if (kind === "connected" || kind === "paired") return "status-badge ok";
    if (kind === "streaming" || kind === "presenting" || kind === "paused") return "status-badge warn";
    if (kind === "unavailable") return "status-badge danger";
    return "status-badge";
  }

  function renderPairingRequests(pending) {
    pairingRequests.textContent = "";
    if (!pending || pending.length === 0) {
      pairingRequests.classList.add("hidden");
      return;
    }
    pairingRequests.classList.remove("hidden");
    pending.forEach((request) => {
      const row = document.createElement("div");
      row.className = "pairing-request";
      const copy = document.createElement("div");
      const title = document.createElement("div");
      title.className = "device-name";
      title.textContent = "Pairing request from " + request.device;
      const sub = document.createElement("div");
      sub.className = "hint";
      sub.textContent = "Allow this phone to pair with this PC?";
      copy.append(title, sub);
      const actions = document.createElement("div");
      actions.className = "action-row";
      const allow = document.createElement("button");
      allow.type = "button";
      allow.className = "btn btn-primary";
      allow.textContent = "Allow";
      allow.addEventListener("click", () => callAction("allow_pairing", request.id));
      const deny = document.createElement("button");
      deny.type = "button";
      deny.className = "btn btn-danger-outline";
      deny.textContent = "Deny";
      deny.addEventListener("click", () => callAction("deny_pairing", request.id));
      actions.append(allow, deny);
      row.append(copy, actions);
      pairingRequests.appendChild(row);
    });
  }

  function renderConnected(connected, paused) {
    connectedList.textContent = "";
    if (connected.length > 0) {
      connectedEmpty.classList.add("hidden");
      connectedList.classList.remove("hidden");
      connected.forEach((item) => {
        const row = document.createElement("div");
        row.className = "connected-item";
        const copy = document.createElement("div");
        const title = document.createElement("div");
        title.className = "device-name";
        title.textContent = item.name;
        const sub = document.createElement("div");
        sub.className = "hint";
        sub.textContent = item.status_text;
        copy.append(title, sub);
        const disc = document.createElement("button");
        disc.type = "button";
        disc.className = "btn";
        disc.textContent = "Disconnect";
        disc.addEventListener("click", () => callAction("disconnect", item.digest));
        row.append(copy, disc);
        connectedList.appendChild(row);
      });
      return;
    }
    connectedList.classList.add("hidden");
    connectedEmpty.classList.remove("hidden");
    connectedName.textContent = paused ? "Server paused" : "No phone connected";
    connectedSub.textContent = paused
      ? "Resume the server to allow connections."
      : "Scan the QR code with the PocketDesk app to pair.";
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

      if (editingDigest === device.digest) {
        const form = document.createElement("div");
        form.className = "action-row";
        const input = document.createElement("input");
        input.type = "text";
        input.className = "rename-input";
        input.maxLength = 64;
        input.value = editingDraft;
        input.setAttribute("aria-label", "New device name");
        input.addEventListener("input", () => { editingDraft = input.value; });
        const save = document.createElement("button");
        save.type = "button";
        save.className = "btn btn-primary";
        save.textContent = "Save";
        save.addEventListener("click", async () => {
          const next = editingDraft.trim();
          if (!next) { showError("Device name cannot be empty."); return; }
          editingDigest = "";
          await callAction("rename_device", device.digest, next);
        });
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "btn";
        cancel.textContent = "Cancel";
        cancel.addEventListener("click", () => {
          editingDigest = "";
          if (lastState) renderDevices(lastState.devices || []);
        });
        form.append(input, save, cancel);
        info.appendChild(form);
      } else {
        const name = document.createElement("div");
        name.className = "device-name";
        name.textContent = device.name;
        const sub = document.createElement("div");
        sub.className = "hint";
        sub.textContent = device.status_text + " · Last seen " + device.last_seen;
        info.append(name, sub);
      }

      const actions = document.createElement("div");
      actions.className = "action-row";
      if (editingDigest !== device.digest) {
        const rename = document.createElement("button");
        rename.type = "button";
        rename.className = "btn";
        rename.textContent = "Rename";
        rename.addEventListener("click", () => {
          editingDigest = device.digest;
          editingDraft = device.name;
          renderDevices(devices);
        });
        actions.appendChild(rename);
      }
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
      head.append(info, actions);
      row.appendChild(head);

      const perms = document.createElement("div");
      perms.className = "perm-grid";
      device.permissions.forEach((perm) => {
        const label = document.createElement("label");
        label.className = "perm-toggle";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.className = "toggle-input";
        box.setAttribute("role", "switch");
        box.checked = Boolean(perm.enabled);
        box.setAttribute("aria-checked", String(box.checked));
        box.addEventListener("change", () => {
          box.setAttribute("aria-checked", String(box.checked));
          void callAction("set_permission", device.digest, perm.name, box.checked);
        });
        const text = document.createElement("span");
        text.className = "perm-name";
        text.textContent = perm.name;
        label.append(text, box);
        perms.appendChild(label);
      });
      row.appendChild(perms);
      deviceList.appendChild(row);
    });
  }

  function renderState(state) {
    lastState = state;
    if (Date.now() >= errorHoldUntil) showError("");
    statusBadge.className = badgeClass(state.status_kind);
    statusLabel.textContent = state.status_label;
    hotkeyLabel.textContent = state.panic_hotkey || "—";
    if (appVersion && state.current_version) appVersion.textContent = state.current_version;

    const connected = state.connected || [];
    stopAllBtn.classList.toggle("hidden", connected.length === 0);

    if (state.qr_data_uri) {
      if (qrImg.getAttribute("src") !== state.qr_data_uri) qrImg.src = state.qr_data_uri;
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
    renderPairingRequests(state.pending_pairings || []);
    renderConnected(connected, Boolean(state.paused));
    if (!editingDigest) renderDevices(state.devices || []);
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
      row.append(k, v);
      settingsList.appendChild(row);
    });
  }

  async function callAction(method) {
    const bridge = api();
    if (!bridge || typeof bridge[method] !== "function") return;
    const args = Array.prototype.slice.call(arguments, 1);
    try {
      const result = await bridge[method].apply(bridge, args);
      await refresh();
      if (result === false) {
        showError("Could not update that setting. Try again or re-pair the device.", 5000);
      }
      return result;
    } catch (_err) {
      showError("Action could not be completed. Try again or use the tray menu.", 5000);
      return false;
    }
  }

  async function loadSettings() {
    const bridge = api();
    if (!bridge) return;
    try {
      renderSettings((await bridge.get_settings()) || []);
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

  async function onCheckUpdates() {
    const bridge = api();
    if (!bridge || typeof bridge.check_for_updates !== "function") return;
    checkUpdateBtn.disabled = true;
    downloadUpdateBtn.classList.add("hidden");
    installUpdateBtn.classList.add("hidden");
    updateStatus.textContent = "Checking GitHub Releases…";
    try {
      const result = await bridge.check_for_updates();
      updateStatus.textContent = result.message || "Update check finished.";
      if (result.status === "update_available" && result.has_checksum && result.asset_name) {
        downloadUpdateBtn.classList.remove("hidden");
      }
    } catch (_err) {
      updateStatus.textContent = "Could not check for updates. Try again later.";
    } finally {
      checkUpdateBtn.disabled = false;
    }
  }

  async function onDownloadUpdate() {
    const bridge = api();
    if (!bridge || typeof bridge.download_update !== "function") return;
    downloadUpdateBtn.disabled = true;
    updateStatus.textContent = "Downloading and verifying SHA-256…";
    try {
      const result = await bridge.download_update();
      updateStatus.textContent = result.message || "Download finished.";
      if (result.status === "ready") {
        downloadUpdateBtn.classList.add("hidden");
        installUpdateBtn.textContent = result.is_installer ? "Install update" : "Open folder";
        installUpdateBtn.classList.remove("hidden");
      }
    } catch (_err) {
      updateStatus.textContent = "Could not download the update. Try again later.";
    } finally {
      downloadUpdateBtn.disabled = false;
    }
  }

  async function onInstallUpdate() {
    const bridge = api();
    if (!bridge || typeof bridge.install_update !== "function") return;
    installUpdateBtn.disabled = true;
    try {
      const result = await bridge.install_update();
      updateStatus.textContent = result.message || "Launched.";
    } catch (_err) {
      updateStatus.textContent = "Could not launch the verified installer.";
    } finally {
      installUpdateBtn.disabled = false;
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
  checkUpdateBtn.addEventListener("click", () => void onCheckUpdates());
  downloadUpdateBtn.addEventListener("click", () => void onDownloadUpdate());
  installUpdateBtn.addEventListener("click", () => void onInstallUpdate());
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
    if (!document.hidden && api()) void refresh();
  }, 1000);
})();
