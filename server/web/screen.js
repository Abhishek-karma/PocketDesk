"use strict";

/** Screen stream view: JPEG frames, tap-to-click, long-press, local pinch. */
class ScreenView {
  constructor(options) {
    this.elements = options.elements;
    this.send = options.send;
    this.isReady = options.isReady;
    this.haptic = options.haptic;

    this.active = false;
    this.busy = false;
    this.monitors = 0;
    this.requestedMonitor = 1;
    this.info = null;
    this.zoom = 1;
    this.one = null;
    this.pinch = null;
    this.longTimer = null;
    this.lastTouch = 0;

    this.elements.button.addEventListener("click", () => this.toggle());
    this.elements.reset.addEventListener("click", () => this.resetZoom());
    this.elements.monitor.addEventListener("change", () => {
      this.requestedMonitor = Number(this.elements.monitor.value);
      if (this.active) {
        this.send({ t: "screen_update", monitor: this.requestedMonitor });
      }
    });
    this._attachGestures();
  }

  setAvailable(available) {
    this.elements.button.hidden = !available;
    if (!available) this.reset();
  }

  toggle() {
    if (this.active) this.stop();
    else this.start();
  }

  start() {
    if (!this.isReady()) return;
    this.active = true;
    this.elements.viewport.hidden = false;
    this.elements.button.textContent = "Stop sharing";
    this.elements.status.textContent = "starting…";
    this.resetZoom();
    this.send({
      t: "screen_start",
      fps: 15,
      quality: 60,
      scale: 0.5,
      monitor: this.requestedMonitor,
    });
  }

  stop() {
    if (!this.active) return;
    this.active = false;
    this.send({ t: "screen_stop" });
    this._hide();
  }

  reset() {
    this.active = false;
    this.busy = false;
    this._hide();
    this._clearLong();
    this.one = null;
    this.pinch = null;
    this.resetZoom();
  }

  _hide() {
    this.elements.viewport.hidden = true;
    this.elements.button.textContent = "Share screen";
    this.elements.status.textContent = "";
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
  }

  handleError(message) {
    if (message.code === "not_available" || message.code === "internal") {
      this.reset();
      this.elements.status.textContent = message.msg || "screen view unavailable";
    }
  }

  _renderMonitors() {
    const select = this.elements.monitor;
    if (this.monitors <= 1) {
      select.hidden = true;
      return;
    }
    select.hidden = false;
    if (select.options.length !== this.monitors) {
      select.replaceChildren();
      for (let index = 1; index <= this.monitors; index += 1) {
        const option = document.createElement("option");
        option.value = String(index);
        option.textContent = `Monitor ${index}`;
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
        this.send({ t: "screen_ack", seq: sequence });
      })
      .catch(() => {
        // Corrupt frame: skip and let ack lag lower the quality.
      })
      .finally(() => {
        this.busy = false;
      });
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
          this.pinch = null;
          const touch = event.touches[0];
          this.one = {
            x: touch.clientX,
            y: touch.clientY,
            moved: false,
            longFired: false,
          };
          this.longTimer = setTimeout(() => {
            if (!this.one || this.one.moved || this.one.longFired) return;
            this.one.longFired = true;
            this._tap(this.one.x, this.one.y, "right");
            this.haptic(12);
          }, 500);
        } else if (event.touches.length === 2) {
          this._clearLong();
          this.one = null;
          const [first, second] = event.touches;
          this.pinch = {
            distance: Math.hypot(
              first.clientX - second.clientX,
              first.clientY - second.clientY
            ),
            zoom: this.zoom,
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
          if (
            Math.hypot(touch.clientX - this.one.x, touch.clientY - this.one.y) >
            10
          ) {
            this.one.moved = true;
            this._clearLong();
          }
        } else if (event.touches.length >= 2 && this.pinch) {
          const [first, second] = event.touches;
          const distance = Math.hypot(
            first.clientX - second.clientX,
            first.clientY - second.clientY
          );
          if (this.pinch.distance > 0) {
            this.zoom = Math.min(
              4,
              Math.max(1, this.pinch.zoom * (distance / this.pinch.distance))
            );
            this._applyZoom();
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
        if (this.pinch) {
          if (event.touches.length < 2) {
            this.pinch = null;
            this.one = null;
          }
          return;
        }
        if (this.one && event.touches.length === 0) {
          this._clearLong();
          if (!this.one.moved && !this.one.longFired) {
            const touch = event.changedTouches[0];
            this._tap(touch.clientX, touch.clientY, "left");
            this.haptic();
          }
          this.one = null;
        }
      },
      { passive: false }
    );

    viewport.addEventListener(
      "touchcancel",
      (event) => {
        event.preventDefault();
        this._clearLong();
        this.one = null;
        this.pinch = null;
      },
      { passive: false }
    );

    viewport.addEventListener("click", (event) => {
      if (!this.active || Date.now() - this.lastTouch < 800) return;
      this._tap(event.clientX, event.clientY, "left");
      this.haptic();
    });
  }

  _tap(clientX, clientY, button) {
    const rect = this.elements.canvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    const x = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (clientY - rect.top) / rect.height));
    this.send({ t: "tap_abs", x, y, b: button });
  }

  _clearLong() {
    if (this.longTimer !== null) {
      clearTimeout(this.longTimer);
      this.longTimer = null;
    }
  }

  _applyZoom() {
    this.elements.canvas.style.transform = `scale(${this.zoom})`;
    this.elements.reset.hidden = this.zoom <= 1.01;
  }

  resetZoom() {
    this.zoom = 1;
    this._applyZoom();
  }
}

window.ScreenView = ScreenView;
