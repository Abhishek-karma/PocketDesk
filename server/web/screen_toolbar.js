"use strict";

/** ScreenView toolbar, preset, wake lock and stats methods. */
Object.assign(window.ScreenView.prototype, {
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
  },

  _renderMods() {
    for (const button of this.elements.toolbar.querySelectorAll(
      "[data-screen-mod]"
    )) {
      button.classList.toggle("active", this.stickyMods.has(button.dataset.screenMod));
    }
  },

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
  },

  _toggleFullscreen() {
    const viewport = this.elements.viewport;
    if (document.fullscreenElement) {
      document.exitFullscreen && document.exitFullscreen();
    } else if (viewport.requestFullscreen) {
      viewport.requestFullscreen().catch(() => {});
    }
  },

  async _requestWakeLock() {
    try {
      if (navigator.wakeLock && document.visibilityState === "visible") {
        this.wakeLock = await navigator.wakeLock.request("screen");
      }
    } catch (_) {
      this.wakeLock = null;
    }
  },

  _releaseWakeLock() {
    if (this.wakeLock) {
      this.wakeLock.release().catch(() => {});
      this.wakeLock = null;
    }
  },

  _startStats() {
    this._stopStats();
    this.statsTimer = setInterval(() => this._renderStats(), 500);
    this._renderStats();
  },

  _stopStats() {
    if (this.statsTimer !== null) {
      clearInterval(this.statsTimer);
      this.statsTimer = null;
    }
    this.elements.statsLine.hidden = true;
  },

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
  },
});
