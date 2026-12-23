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
    this._requestWakeLock();
    this._startStats();
    this._showActiveChrome(true);
    this.refresh();
    this.send({
      t: "screen_start",
      ...config,
      monitor: this.requestedMonitor,
    });
  }

  _stopInternal() {
    if (!this.active) return;
    this.active = false;
    this._releasePointer();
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
    this.send({ t: "screen_stop" });
    this._stopInternal();
  }

  disconnect() {
    if (this.active) {
      this.resumeAfterReconnect = true;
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

  _attachToolbar() {
    const toolbar = this.elements.toolbar;
    for (const button of toolbar.querySelectorAll("[data-screen-click]")) {
      button.addEventListener("click", () => {
        if (!this.active) return;
        this.send({ t: "click", b: button.dataset.screenClick, n: 1 });
        this.haptic();
      });
    }
    for (const button of toolbar.querySelectorAll("[data-screen-scroll]")) {
      const steps = Number(button.dataset.screenScroll);
      const repeat = () => {
        if (!this.active) return;
        this.send({ t: "scroll", dx: 0, dy: steps });
      };
      button.addEventListener("pointerdown", (event) => {
        event.preventDefault();
        repeat();
        this.scrollRepeatTimers.set(
          button,
          setInterval(repeat, 120)
        );
      });
      const stop = () => {
        const timer = this.scrollRepeatTimers.get(button);
        if (timer) clearInterval(timer);
        this.scrollRepeatTimers.delete(button);
      };
      button.addEventListener("pointerup", stop);
      button.addEventListener("pointerleave", stop);
      button.addEventListener("pointercancel", stop);
    }
    for (const button of toolbar.querySelectorAll("[data-screen-key]")) {
      button.addEventListener("click", () => {
        if (!this.active) return;
        const key = button.dataset.screenKey;
        if (this.stickyMods.size > 0) {
          const keys = [...this.stickyMods, key];
          if (keys.length <= 4) {
            this.send({ t: "hotkey", keys });
            this.stickyMods.clear();
            this._renderMods();
            return;
          }
        }
        this.send({ t: "key", k: key, a: "press" });
        this.haptic();
      });
    }
    for (const button of toolbar.querySelectorAll("[data-screen-mod]")) {
      button.addEventListener("click", () => {
        const key = button.dataset.screenMod;
        if (this.stickyMods.has(key)) this.stickyMods.delete(key);
        else if (this.stickyMods.size < 3) this.stickyMods.add(key);
        this._renderMods();
      });
    }
  }

  _renderMods() {
    for (const button of this.elements.toolbar.querySelectorAll(
      "[data-screen-mod]"
    )) {
      button.classList.toggle("active", this.stickyMods.has(button.dataset.screenMod));
    }
  }

  _applyPreset() {
    const name = this.elements.preset.value;
    this.onSettingChange && this.onSettingChange("screenPreset", name);
    let config = this._streamConfig();
    const preset = SCREEN_PRESETS[name];
    if (preset) {
      for (const [key, value] of Object.entries(preset)) {
        this.onSettingChange &&
          this.onSettingChange(
            key === "fps" ? "screenFps" : key === "quality" ? "screenQuality" : "screenScale",
            value
          );
      }
      config = preset;
    }
    if (this.active) {
      this.send({ t: "screen_update", ...config, monitor: this.requestedMonitor });
    }
    this.refresh();
  }

  _toggleFullscreen() {
    const viewport = this.elements.viewport;
    if (document.fullscreenElement) {
      document.exitFullscreen && document.exitFullscreen();
    } else if (viewport.requestFullscreen) {
      viewport.requestFullscreen().catch(() => {});
    }
  }

  async _requestWakeLock() {
    try {
      if (navigator.wakeLock && document.visibilityState === "visible") {
        this.wakeLock = await navigator.wakeLock.request("screen");
      }
    } catch (_) {
      this.wakeLock = null;
    }
  }

  _releaseWakeLock() {
    if (this.wakeLock) {
      this.wakeLock.release().catch(() => {});
      this.wakeLock = null;
    }
  }

  _startStats() {
    this._stopStats();
    this.statsTimer = setInterval(() => this._renderStats(), 500);
    this._renderStats();
  }

  _stopStats() {
    if (this.statsTimer !== null) {
      clearInterval(this.statsTimer);
      this.statsTimer = null;
    }
    this.elements.statsLine.hidden = true;
  }

  _renderStats() {
    const settings = this.getSettings();
    this.elements.statsLine.hidden = !(this.active && settings.screenShowStats);
    if (!this.active || !settings.screenShowStats) return;
    const now = performance.now();
    this.recentFrames = this.recentFrames.filter((f) => now - f.at <= 1000);
    const info = this.info || {};
    const width = this.frameWidth || info.sw || 0;
    const height = this.frameHeight || info.sh || 0;
    const rtt = this.getRtt();
    const rttText = rtt === null || rtt === undefined ? "—" : `${rtt} ms`;
    if (now - this.lastFrameAt > 1000) {
      this.elements.statsLine.textContent =
        `idle · ${width}×${height} · RTT ${rttText} · dropped ${this.droppedFrames}`;
      return;
    }
    const bytes = this.recentFrames.reduce((sum, f) => sum + f.bytes, 0);
    const kbps = Math.round((bytes * 8) / 1000);
    this.elements.statsLine.textContent =
      `${this.recentFrames.length} fps · ${kbps} kbps · ${width}×${height}` +
      ` · RTT ${rttText} · dropped ${this.droppedFrames}`;
  }

  _loupeTarget(clientX, clientY, rect) {
    const y = Math.min(
      rect.bottom - 10,
      Math.max(rect.top + 10, clientY - 72)
    );
    const x = Math.min(rect.right - 10, Math.max(rect.left + 10, clientX));
    return { x, y };
  }

  _point(clientX, clientY) {
    const rect = this.elements.canvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return null;
    let x = clientX;
    let y = clientY;
    if (this.controlMode && this.getSettings().screenPrecisionLoupe) {
      const target = this._loupeTarget(clientX, clientY, rect);
      x = target.x;
      y = target.y;
    }
    x = Math.min(rect.right, Math.max(rect.left, x));
    y = Math.min(rect.bottom, Math.max(rect.top, y));
    return {
      x: (x - rect.left) / rect.width,
      y: (y - rect.top) / rect.height,
    };
  }

  _tap(clientX, clientY, button) {
    const point = this._point(clientX, clientY);
    if (!point) return;
    this.send({ t: "tap_abs", ...point, b: button });
  }

  _updateLoupe(clientX, clientY) {
    const settings = this.getSettings();
    if (!this.controlMode || !settings.screenPrecisionLoupe) {
      this._hideLoupe();
      return;
    }
    const canvasRect = this.elements.canvas.getBoundingClientRect();
    const viewportRect = this.elements.viewport.getBoundingClientRect();
    if (canvasRect.width === 0 || canvasRect.height === 0) return;
    const target = this._loupeTarget(clientX, clientY, canvasRect);
    const box = this.elements.loupeBox;
    box.hidden = false;
    box.style.left = `${target.x - viewportRect.left - 60}px`;
    box.style.top = `${target.y - viewportRect.top - 60}px`;
    const canvas = this.elements.canvas;
    const loupe = this.elements.loupeCanvas;
    const context = loupe.getContext("2d");
    if (!context || canvas.width === 0) return;
    const pixelScale = canvas.width / canvasRect.width;
    const sourceSize = Math.max(8, 60 * pixelScale);
    const cx = ((target.x - canvasRect.left) / canvasRect.width) * canvas.width;
    const cy = ((target.y - canvasRect.top) / canvasRect.height) * canvas.height;
    const sx = Math.min(
      canvas.width - sourceSize,
      Math.max(0, cx - sourceSize / 2)
    );
    const sy = Math.min(
      canvas.height - sourceSize,
      Math.max(0, cy - sourceSize / 2)
    );
    context.clearRect(0, 0, 120, 120);
    context.drawImage(canvas, sx, sy, sourceSize, sourceSize, 0, 0, 120, 120);
  }

  _hideLoupe() {
    this.loupePoint = null;
    this.elements.loupeBox.hidden = true;
  }

  _attachGestures() {
    const viewport = this.elements.viewport;
    viewport.addEventListener(
      "touchstart",
      (event) => {
        event.preventDefault();
        if (!this.active) return;
        this.lastTouch = Date.now();
        if (event.touches.length === 1) {
          this._clearLong();
          this.two = null;
          const touch = event.touches[0];
          this.one = {
            startX: touch.clientX,
            startY: touch.clientY,
            lastX: touch.clientX,
            lastY: touch.clientY,
            startTime: performance.now(),
            moved: false,
            dragging: false,
            longFired: false,
            startPanX: this.panX,
            startPanY: this.panY,
          };
          if (this.getSettings().screenPrecisionLoupe) {
            this.loupePoint = { x: touch.clientX, y: touch.clientY };
            this._updateLoupe(touch.clientX, touch.clientY);
          }
          this.longTimer = setTimeout(() => {
            if (!this.one || this.one.moved || this.one.longFired) return;
            if (!this.controlMode) return;
            this.one.longFired = true;
            this._tap(this.one.lastX, this.one.lastY, "right");
            this.haptic(12);
          }, 500);
        } else if (event.touches.length === 2) {
          this._clearLong();
          this._releasePointer();
          this.one = null;
          const [first, second] = event.touches;
          this.two = {
            lastMid: {
              x: (first.clientX + second.clientX) / 2,
              y: (first.clientY + second.clientY) / 2,
            },
            lastDist: Math.hypot(
              first.clientX - second.clientX,
              first.clientY - second.clientY
            ),
            startTime: performance.now(),
            moved: false,
            zoom: this.zoom,
            pinching: false,
          };
        }
      },
      { passive: false }
    );

    viewport.addEventListener(
      "touchmove",
      (event) => {
        event.preventDefault();
        if (!this.active) return;
        if (event.touches.length === 1 && this.one) {
          const touch = event.touches[0];
          const dx = touch.clientX - this.one.lastX;
          const dy = touch.clientY - this.one.lastY;
          this.one.lastX = touch.clientX;
          this.one.lastY = touch.clientY;
          const moved = Math.hypot(
            touch.clientX - this.one.startX,
            touch.clientY - this.one.startY
          );
          if (this.getSettings().screenPrecisionLoupe) {
            this.loupePoint = { x: touch.clientX, y: touch.clientY };
            this._updateLoupe(touch.clientX, touch.clientY);
          }
          if (!this.one.moved && moved > 8) {
            this.one.moved = true;
            this._clearLong();
            if (this.controlMode) {
              this.one.dragging = true;
              const start = this._point(
                this.one.startX,
                this.one.startY
              );
              if (start) {
                this.send({
                  t: "pointer_abs",
                  a: "down",
                  ...start,
                  b: "left",
                });
              }
            }
          }
          if (!this.controlMode) {
            if (this.one.moved) {
              this.panX = this.one.startPanX + (touch.clientX - this.one.startX);
              this.panY = this.one.startPanY + (touch.clientY - this.one.startY);
              this._applyZoom();
            }
          } else if (this.one.dragging) {
            const point = this._point(touch.clientX, touch.clientY);
            if (point) {
              this.send({ t: "pointer_abs", a: "move", ...point });
            }
          }
          return;
        }
        if (event.touches.length >= 2 && this.two) {
          const [first, second] = event.touches;
          const mid = {
            x: (first.clientX + second.clientX) / 2,
            y: (first.clientY + second.clientY) / 2,
          };
          const distance = Math.hypot(
            first.clientX - second.clientX,
            first.clientY - second.clientY
          );
          const dx = mid.x - this.two.lastMid.x;
          const dy = mid.y - this.two.lastMid.y;
          const previousDistance = Math.max(1, this.two.lastDist);
          const distanceDelta = distance - previousDistance;
          this.two.lastMid = mid;
          this.two.lastDist = distance;
          if (
            this.two.pinching ||
            (Math.abs(distanceDelta) >= 8 &&
              Math.abs(distanceDelta) >= Math.abs(dy))
          ) {
            this.two.pinching = true;
            this.two.moved = true;
            if (previousDistance > 0) {
              this.zoom = Math.min(
                4,
                Math.max(1, this.two.zoom * (distance / previousDistance))
              );
              this._applyZoom();
            }
            return;
          }
          if (Math.abs(dx) >= 1 || Math.abs(dy) >= 1) {
            this.two.moved = true;
            if (this.controlMode) {
              const settings = this.getSettings();
              const speed = Number(settings.scrollSpeed) || 1;
              const natural = settings.naturalScroll !== false;
              const sx = Math.round(dx * speed);
              const sy = Math.round((natural ? -dy : dy) * speed);
              if (sx !== 0 || sy !== 0) {
                this.send({ t: "scroll", dx: sx, dy: sy });
              }
            } else {
              this.panX += dx;
              this.panY += dy;
              this._applyZoom();
            }
          }
        }
      },
      { passive: false }
    );

    viewport.addEventListener(
      "touchend",
      (event) => {
        event.preventDefault();
        if (!this.active) return;
        if (this.two) {
          if (event.touches.length === 0) {
            if (
              this.controlMode &&
              !this.two.moved &&
              performance.now() - this.two.startTime < 300
            ) {
              const touch = event.changedTouches[0];
              this._tap(touch.clientX, touch.clientY, "right");
              this.haptic();
            }
            this.two = null;
          }
          return;
        }
        if (this.one && event.touches.length === 0) {
          this._clearLong();
          if (!this.controlMode) {
            this.one = null;
            this._hideLoupe();
            return;
          }
          if (this.one.dragging) {
            const touch = event.changedTouches[0];
            const point = this._point(touch.clientX, touch.clientY);
            if (point) {
              this.send({ t: "pointer_abs", a: "up", ...point, b: "left" });
            }
          } else if (!this.one.moved && !this.one.longFired) {
            const touch = event.changedTouches[0];
            this._tap(touch.clientX, touch.clientY, "left");
            this.haptic();
          }
          this.one = null;
          if (!this.getSettings().screenPrecisionLoupe) this._hideLoupe();
        }
      },
      { passive: false }
    );

    viewport.addEventListener(
      "touchcancel",
      (event) => {
        event.preventDefault();
        this._clearLong();
        this._releasePointer();
        this.one = null;
        this.two = null;
        this._hideLoupe();
      },
      { passive: false }
    );

    viewport.addEventListener("click", (event) => {
      if (!this.active || Date.now() - this.lastTouch < 800) return;
      if (!this.controlMode) return;
      this._tap(event.clientX, event.clientY, "left");
      this.haptic();
    });
  }

  _clearLong() {
    if (this.longTimer !== null) {
      clearTimeout(this.longTimer);
      this.longTimer = null;
    }
  }

  _applyZoom() {
    this.elements.canvas.style.transform =
      `translate(${this.panX}px, ${this.panY}px) scale(${this.zoom})`;
    this.elements.reset.hidden = this.zoom <= 1.01 && this.panX === 0 && this.panY === 0;
  }

  resetZoom() {
    this.zoom = 1;
    this.panX = 0;
    this.panY = 0;
    this._applyZoom();
  }
}

window.ScreenView = ScreenView;
