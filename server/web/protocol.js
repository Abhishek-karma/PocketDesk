"use strict";

/**
 * WebSocket client with hello auth, RTT pings and exponential reconnect.
 * The page is same-origin, so the token never leaves this server.
 */
class DeskSocket {
  constructor(handlers) {
    this.handlers = handlers;
    this.ws = null;
    this.token = "";
    this.device = "";
    this.attempt = 0;
    this.intentional = false;
    this.ready = false;
    this.pingTimer = null;
    this.reconnectTimer = null;
    this.generation = 0;
  }

  connect(token, device) {
    this.stop();
    this.token = token;
    this.device = device;
    this.intentional = false;
    this.attempt = 0;
    this._open();
  }

  _open() {
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this._stopPing();
    this.ready = false;
    const generation = ++this.generation;
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";

    let socket;
    try {
      socket = new WebSocket(`${scheme}//${location.host}/ws`);
    } catch (error) {
      this._schedule();
      return;
    }
    this.ws = socket;
    socket.binaryType = "arraybuffer";
    this.handlers.onStatus?.("connecting…");

    socket.addEventListener("open", () => {
      if (generation !== this.generation) return;
      socket.send(
        JSON.stringify({ t: "hello", v: 1, token: this.token, device: this.device })
      );
    });

    socket.addEventListener("message", (event) => {
      if (generation !== this.generation) return;
      if (event.data instanceof ArrayBuffer) {
        this.handlers.onBinary?.(event.data);
        return;
      }
      if (typeof event.data !== "string") return;
      let message;
      try {
        message = JSON.parse(event.data);
      } catch (error) {
        return;
      }

      if (message.t === "hello_ok") {
        this.ready = true;
        this.attempt = 0;
        this.handlers.onStatus?.("connected");
        this.handlers.onHello?.(message);
        this._startPing();
      } else if (message.t === "pong") {
        this.handlers.onRtt?.(Date.now() - message.n);
      } else if (message.t === "error") {
        if (message.code === "auth_failed") {
          this.intentional = true;
          this.ready = false;
          this._stopPing();
          this.handlers.onAuthFailed?.(message);
          socket.close();
        } else if (message.code === "unsupported") {
          this.intentional = true;
          this.ready = false;
          this._stopPing();
          this.handlers.onFatal?.(message);
          socket.close();
        } else {
          this.handlers.onError?.(message);
        }
      } else {
        this.handlers.onMessage?.(message);
      }
    });

    socket.addEventListener("close", () => {
      if (generation !== this.generation) return;
      this.ready = false;
      this._stopPing();
      this.ws = null;
      this.handlers.onDisconnect?.();
      if (this.intentional) return;
      this.handlers.onStatus?.("reconnecting…");
      this._schedule();
    });
  }

  _schedule() {
    if (this.reconnectTimer !== null || this.intentional) return;
    const steps = [1, 2, 4, 8, 10];
    const base = steps[Math.min(this.attempt, steps.length - 1)];
    const delay = base * (0.8 + Math.random() * 0.4);
    this.attempt += 1;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this._open();
    }, delay * 1000);
  }

  _startPing() {
    this._stopPing();
    const ping = () => this.send({ t: "ping", n: Date.now() });
    ping();
    this.pingTimer = setInterval(ping, 5000);
  }

  _stopPing() {
    if (this.pingTimer !== null) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  send(message) {
    if (!this.ready || !this.ws || this.ws.readyState !== WebSocket.OPEN) {
      return false;
    }
    this.ws.send(JSON.stringify(message));
    return true;
  }

  sendBinary(data) {
    if (!this.ready || !this.ws || this.ws.readyState !== WebSocket.OPEN) {
      return false;
    }
    this.ws.send(data);
    return true;
  }

  get bufferedAmount() {
    return this.ws ? this.ws.bufferedAmount : 0;
  }

  stop() {
    this.intentional = true;
    this.ready = false;
    this.generation += 1;
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this._stopPing();
    if (this.ws) {
      try {
        this.ws.close();
      } catch (error) {
        // already closed
      }
      this.ws = null;
    }
  }
}

window.DeskSocket = DeskSocket;
