"use strict";

/** Touchpad gestures: move, tap, hold-drag, two-finger scroll and pinch. */
class Touchpad {
  constructor(element, options) {
    this.element = element;
    this.send = options.send;
    this.getSettings = options.getSettings;
    this.haptic = options.haptic;

    this.mode = "idle";
    this.one = null;
    this.two = null;

    element.addEventListener("touchstart", (event) => this._start(event), {
      passive: false,
    });
    element.addEventListener("touchmove", (event) => this._move(event), {
      passive: false,
    });
    element.addEventListener("touchend", (event) => this._end(event), {
      passive: false,
    });
    element.addEventListener("touchcancel", (event) => this._cancel(event), {
      passive: false,
    });
  }

  _now() {
    return performance.now();
  }

  _buzz(ms = 8) {
    if (this.haptic) this.haptic(ms);
  }

  _find(touches, id) {
    for (const touch of touches) {
      if (touch.identifier === id) return touch;
    }
    return null;
  }

  _midpoint(a, b) {
    return { x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
  }

  _distance(a, b) {
    return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
  }

  _sendMove(dx, dy) {
    if (!this.one) return;
    const settings = this.getSettings();
    const sensitivity = Number(settings.sensitivity) || 1;
    this.one.accX += dx * sensitivity;
    this.one.accY += dy * sensitivity;
    const mx = Math.trunc(this.one.accX);
    const my = Math.trunc(this.one.accY);
    if (mx !== 0 || my !== 0) {
      this.send({ t: "move", dx: mx, dy: my });
      this.one.accX -= mx;
      this.one.accY -= my;
    }
  }

  _start(event) {
    event.preventDefault();
    if (event.touches.length === 1) {
      if (this.mode === "two") this._finishTwo(false);
      if (this.mode === "one") this._finishOne(false);
      this._beginOne(event.touches[0]);
    } else if (event.touches.length === 2) {
      if (this.mode === "one") this._finishOne(false);
      this._beginTwo(event.touches[0], event.touches[1]);
    }
  }

  _beginOne(touch) {
    this.mode = "one";
    this.one = {
      id: touch.identifier,
      startX: touch.clientX,
      startY: touch.clientY,
      lastX: touch.clientX,
      lastY: touch.clientY,
      startTime: this._now(),
      moved: false,
      down: false,
      accX: 0,
      accY: 0,
      holdTimer: null,
    };
    this.one.holdTimer = setTimeout(() => this._hold(), 350);
  }

  _hold() {
    if (this.mode !== "one" || !this.one || this.one.moved || this.one.down) return;
    this.one.down = true;
    this.send({ t: "down", b: "left" });
    this._buzz();
  }

  _finishOne(allowTap) {
    const one = this.one;
    if (!one) return;
    clearTimeout(one.holdTimer);
    if (one.down) {
      this.send({ t: "up", b: "left" });
    } else if (
      allowTap &&
      !one.moved &&
      this._now() - one.startTime < 300
    ) {
      this.send({ t: "click", b: "left", n: 1 });
      this._buzz();
    }
    this.one = null;
    this.mode = "idle";
  }

  _beginTwo(first, second) {
    this.mode = "two";
    const mid = this._midpoint(first, second);
    this.two = {
      ids: [first.identifier, second.identifier],
      lastMid: mid,
      lastDist: this._distance(first, second),
      startTime: this._now(),
      moved: false,
      zoomAcc: 0,
    };
  }

  _finishTwo(allowTap) {
    const two = this.two;
    if (!two) return;
    if (allowTap && !two.moved && this._now() - two.startTime < 300) {
      this.send({ t: "click", b: "right", n: 1 });
      this._buzz();
    }
    this.two = null;
    this.mode = "idle";
  }

  _move(event) {
    event.preventDefault();
    if (this.mode === "one" && event.touches.length === 1 && this.one) {
      const touch = this._find(event.touches, this.one.id);
      if (!touch) return;
      const dx = touch.clientX - this.one.lastX;
      const dy = touch.clientY - this.one.lastY;
      this.one.lastX = touch.clientX;
      this.one.lastY = touch.clientY;

      const travelled = Math.hypot(
        touch.clientX - this.one.startX,
        touch.clientY - this.one.startY
      );
      if (!this.one.moved && travelled > 6) {
        this.one.moved = true;
        clearTimeout(this.one.holdTimer);
      }
      if (this.one.moved || this.one.down) this._sendMove(dx, dy);
      return;
    }

    if (this.mode === "two" && event.touches.length >= 2 && this.two) {
      const first = this._find(event.touches, this.two.ids[0]);
      const second = this._find(event.touches, this.two.ids[1]);
      if (!first || !second) return;

      const mid = this._midpoint(first, second);
      const distance = this._distance(first, second);
      const dx = mid.x - this.two.lastMid.x;
      const dy = mid.y - this.two.lastMid.y;
      const previousDistance = Math.max(1, this.two.lastDist);
      const distanceDelta = distance - previousDistance;
      this.two.lastMid = mid;
      this.two.lastDist = distance;

      const settings = this.getSettings();
      if (
        Math.abs(distanceDelta) >= 8 &&
        Math.abs(distanceDelta) >= Math.abs(dy)
      ) {
        this.two.moved = true;
        this.two.zoomAcc += Math.log(distance / previousDistance);
        if (Math.abs(this.two.zoomAcc) >= 0.12) {
          let steps = Math.trunc(this.two.zoomAcc / 0.12);
          steps = Math.max(-10, Math.min(10, steps));
          if (steps !== 0) {
            this.send({ t: "zoom", d: steps });
            this.two.zoomAcc -= steps * 0.12;
            this._buzz(4);
          }
        }
        return;
      }

      if (Math.abs(dx) >= 1 || Math.abs(dy) >= 1) {
        const speed = Number(settings.scrollSpeed) || 1;
        const natural = settings.naturalScroll !== false;
        const sx = Math.round(dx * speed);
        const sy = Math.round((natural ? -dy : dy) * speed);
        if (sx !== 0 || sy !== 0) {
          this.send({ t: "scroll", dx: sx, dy: sy });
          this.two.moved = true;
        }
      }
    }
  }

  _end(event) {
    event.preventDefault();
    if (this.mode === "one" && event.touches.length === 0) {
      this._finishOne(true);
    } else if (this.mode === "two") {
      if (event.touches.length === 0) {
        this._finishTwo(true);
      } else if (
        this.two &&
        !this.two.moved &&
        this._now() - this.two.startTime < 300
      ) {
        // Two-finger taps rarely lift both fingers in the same event.
        this._finishTwo(true);
      } else {
        this._finishTwo(false);
      }
    }
  }

  _cancel(event) {
    event.preventDefault();
    if (this.mode === "one") this._finishOne(false);
    if (this.mode === "two") this._finishTwo(false);
  }
}

window.Touchpad = Touchpad;
