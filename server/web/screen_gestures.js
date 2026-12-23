"use strict";

/** ScreenView loupe, pointer and touch gesture methods. */
Object.assign(window.ScreenView.prototype, {
  _loupeTarget(clientX, clientY, rect) {
    const y = Math.min(
      rect.bottom - 10,
      Math.max(rect.top + 10, clientY - 72)
    );
    const x = Math.min(rect.right - 10, Math.max(rect.left + 10, clientX));
    return { x, y };
  },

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
  },

  _tap(clientX, clientY, button) {
    const point = this._point(clientX, clientY);
    if (!point) return;
    this.send({ t: "tap_abs", ...point, b: button });
  },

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
  },

  _hideLoupe() {
    this.loupePoint = null;
    this.elements.loupeBox.hidden = true;
  },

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
  },

  _clearLong() {
    if (this.longTimer !== null) {
      clearTimeout(this.longTimer);
      this.longTimer = null;
    }
  },

  _applyZoom() {
    this.elements.canvas.style.transform =
      `translate(${this.panX}px, ${this.panY}px) scale(${this.zoom})`;
    this.elements.reset.hidden = this.zoom <= 1.01 && this.panX === 0 && this.panY === 0;
  },

  resetZoom() {
    this.zoom = 1;
    this.panX = 0;
    this.panY = 0;
    this._applyZoom();
  },
});
