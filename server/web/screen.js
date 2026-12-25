"use strict";

/** Screen stream view with M8 control/view modes, drag, scroll, loupe and stats. */
const SCREEN_PRESETS = {
  smooth: { fps: 10, quality: 40, scale: 0.4 },
  balanced: { fps: 15, quality: 60, scale: 0.5 },
  sharp: { fps: 20, quality: 80, scale: 0.75 },
};

class ScreenView {
  constructor(options) {
    this.elements = options.elements;
    this.send = options.send;
    this.isReady = options.isReady;
    this.haptic = options.haptic;
    this.getSettings = options.getSettings;
    this.onSettingChange = options.onSettingChange;
    this.getRtt = options.getRtt || (() => null);

    this.active = false;
    this.busy = false;
    this.monitors = 0;
    this.requestedMonitor = 1;
    this.info = null;
    this.controlMode = true;
    this.zoom = 1;
    this.panX = 0;
    this.panY = 0;
    this.one = null;
    this.two = null;
    this.longTimer = null;
    this.lastTouch = 0;
    this.stickyMods = new Set();
    this.wakeLock = null;
    this.resumeAfterVisible = false;
    this.resumeAfterReconnect = false;
    this.recentFrames = [];
    this.lastFrameAt = 0;
    this.droppedFrames = 0;
    this.lastSequence = null;
    this.frameWidth = 0;
    this.frameHeight = 0;
    this.statsTimer = null;
    this.scrollRepeatTimers = new Map();

    const e = this.elements;
    e.button.addEventListener("click", () => this.toggle());
    e.mode.addEventListener("click", () => this.setMode(!this.controlMode));
    e.reset.addEventListener("click", () => this.resetZoom());
    e.monitor.addEventListener("change", () => {
      this.requestedMonitor = Number(e.monitor.value);
      if (this.active) {
        this.send({ t: "screen_update", monitor: this.requestedMonitor });
      }
    });
    e.preset.addEventListener("change", () => this._applyPreset());
    e.loupeToggle.addEventListener("click", () => {
      this._changeSetting(
        "screenPrecisionLoupe",
        !this.getSettings().screenPrecisionLoupe
      );
    });
    e.fullscreen.addEventListener("click", () => this._toggleFullscreen());
    e.stats.addEventListener("click", () => {
      this._changeSetting("screenShowStats", !this.getSettings().screenShowStats);
    });
    this._attachToolbar();
    this._attachGestures();
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (this.active) {
          this.resumeAfterVisible = true;
          this._releasePointer();
          this.send({ t: "screen_stop" });
          this._stopInternal();
        }
      } else if (this.resumeAfterVisible && this.isReady()) {
        this.resumeAfterVisible = false;
        this.start();
      }
    });
  }

  _changeSetting(key, value) {
    if (this.onSettingChange) this.onSettingChange(key, value);
    this.refresh();
  }

  refresh() {
    const settings = this.getSettings();
    const e = this.elements;
    e.loupeToggle.classList.toggle("active", Boolean(settings.screenPrecisionLoupe));
    e.stats.classList.toggle("active", Boolean(settings.screenShowStats));
    e.mode.textContent = this.controlMode ? "Control" : "View";
    e.preset.value = settings.screenPreset || "balanced";
    e.statsLine.hidden = !(this.active && settings.screenShowStats);
    e.loupeBox.hidden =
      !this.active ||
      !this.controlMode ||
      !settings.screenPrecisionLoupe ||
      !this.loupePoint;
    this._renderMonitors();
  }

  setAvailable(available) {
    this.elements.button.hidden = !available;
    if (!available) this.reset();
  }

  toggle() {
    if (this.active) this.stop();
    else this.start();
  }

  setMode(control) {
    if (this.controlMode === control) return;
    this._releasePointer();
    this.controlMode = control;
    this.one = null;
    this.two = null;
    this.refresh();
  }

  _streamConfig() {
    const settings = this.getSettings();
    const preset = SCREEN_PRESETS[settings.screenPreset];
    if (preset) return { ...preset };
    return {
      fps: Math.min(30, Math.max(1, Number(settings.screenFps) || 15)),
      quality: Math.min(100, Math.max(10, Number(settings.screenQuality) || 60)),
      scale: Math.min(1, Math.max(0.1, Number(settings.screenScale) || 0.5)),
    };
  }

  _showActiveChrome(visible) {
    const e = this.elements;
    e.mode.hidden = !visible;
    e.preset.hidden = !visible;
    e.loupeToggle.hidden = !visible;
    e.stats.hidden = !visible;
    e.fullscreen.hidden = !visible;
    e.reset.hidden = !visible;
    e.toolbar.hidden = !visible;
    if (!visible) {
      e.loupeBox.hidden = true;
      e.statsLine.hidden = true;
    }
  }

  start() {
    if (!this.isReady()) return;
    const config = this._streamConfig();
    this.active = true;
    this.resumeAfterVisible = false;
    this.resumeAfterReconnect = false;
    this.elements.viewport.hidden = false;
    this.elements.button.textContent = "Stop sharing";
    this.elements.status.textContent = "starting…";
    this.resetZoom();
    this.recentFrames = [];
    this.lastFrameAt = 0;
    this.droppedFrames = 0;
    this.lastSequence = null;
    this._requestWakeLock();
    this._startStats();
    this._showActiveChrome(true);
    this.refresh();
    const sent = this.send({
      t: "screen_start",
      ...config,
      monitor: this.requestedMonitor,
    });
    if (!sent) {
      this._stopInternal();
      this.elements.status.textContent = "";
    }
  }

  _stopInternal() {
    if (!this.active) return;
    this.active = false;
    this._clearLong();
    this._releasePointer();
    this.one = null;
    this.two = null;
    this._hideLoupe();
    this._releaseWakeLock();
    this._stopStats();
    this.elements.viewport.hidden = true;
    this.elements.button.textContent = "Share screen";
    this.elements.status.textContent = "";
    this._showActiveChrome(false);
  }

  stop() {
    if (!this.active) return;
    this.resumeAfterReconnect = false;
    this.resumeAfterVisible = false;
    this._releasePointer();
    this.send({ t: "screen_stop" });
    this._stopInternal();
  }

  disconnect() {
    if (this.active) {
      this.resumeAfterReconnect = true;
      this._releasePointer();
      this.send({ t: "screen_stop" });
      this._stopInternal();
    }
    this.busy = false;
    this._clearLong();
    this.one = null;
    this.two = null;
    this.refresh();
  }

  resumeAfterReconnectIfActive() {
    if (this.resumeAfterReconnect && this.isReady()) {
      this.resumeAfterReconnect = false;
      this.start();
    }
  }

  reset() {
    this.resumeAfterReconnect = false;
    this.resumeAfterVisible = false;
    this._stopInternal();
    this.busy = false;
    this._clearLong();
    this.one = null;
    this.two = null;
    this.elements.status.textContent = "";
    this._showActiveChrome(false);
    this.elements.monitor.hidden = true;
    this.resetZoom();
  }

  _releasePointer() {
    if (this.one && this.one.dragging) {
      const point = this._point(this.one.lastX, this.one.lastY);
      if (point) this.send({ t: "pointer_abs", a: "up", ...point, b: "left" });
    }
    if (this.one) this.one.dragging = false;
  }

  handleInfo(message) {
    // Ignore a late screen_info from a stream that was already stopped.
    if (!this.active) return;
    this.info = message;
    this.monitors = Number(message.monitors) || 1;
    if (this.requestedMonitor > this.monitors) this.requestedMonitor = 1;
    this._renderMonitors();
    const width = message.mw || message.w;
    const height = message.mh || message.h;
    this.elements.status.textContent = `${width}×${height}`;
    this.active = true;
    this.elements.viewport.hidden = false;
    this.elements.button.textContent = "Stop sharing";
    this._showActiveChrome(true);
    this.refresh();
  }

  handleError(message) {
    if (message.code === "not_available" || message.code === "internal") {
      this.resumeAfterReconnect = false;
      this.reset();
      this.elements.status.textContent = message.msg || "screen view unavailable";
    }
  }

  _renderMonitors() {
    const select = this.elements.monitor;
    if (this.monitors <= 1 || !this.active) {
      select.hidden = true;
      return;
    }
    select.hidden = false;
    if (select.options.length !== this.monitors) {
      select.replaceChildren();
      for (let index = 1; index <= this.monitors; index += 1) {
        const option = document.createElement("option");
        option.value = String(index);
        option.textContent = `M${index}`;
        select.append(option);
      }
    }
    select.value = String(this.requestedMonitor);
  }

  handleBinary(buffer) {
    if (!this.active || this.busy || buffer.byteLength < 9) return;
    const view = new DataView(buffer);
    if (view.getUint8(0) !== 0x01) return;
    const sequence = view.getUint32(1);
    const width = view.getUint16(5);
    const height = view.getUint16(7);
    if (width === 0 || height === 0) return;
    if (this.lastSequence !== null && sequence > this.lastSequence + 1) {
      this.droppedFrames += sequence - this.lastSequence - 1;
    }
    this.lastSequence = sequence;
    this.busy = true;
    const jpeg = new Blob([new Uint8Array(buffer, 9)], { type: "image/jpeg" });
    createImageBitmap(jpeg)
      .then((bitmap) => {
        if (!this.active) {
          bitmap.close();
          return;
        }
        const canvas = this.elements.canvas;
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        const context = canvas.getContext("2d");
        if (context) context.drawImage(bitmap, 0, 0, width, height);
        bitmap.close();
        this.lastFrameAt = performance.now();
        this.frameWidth = width;
        this.frameHeight = height;
        this.recentFrames.push({ at: this.lastFrameAt, bytes: buffer.byteLength });
        this.send({ t: "screen_ack", seq: sequence });
      })
      .catch(() => {
        this.droppedFrames += 1;
      })
      .finally(() => {
        this.busy = false;
      });
  }
}

window.ScreenView = ScreenView;
