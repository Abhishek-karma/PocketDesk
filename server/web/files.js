"use strict";

/** Sequential file uploader with incremental SHA-256 and progress. */
class FileUploader {
  constructor(options) {
    this.elements = options.elements;
    this.send = options.send;
    this.sendBinary = options.sendBinary;
    this.bufferedAmount = options.bufferedAmount;
    this.isReady = options.isReady;

    this.counter = 0;
    this.pending = new Map();
    this.items = new Map();

    this.elements.input.addEventListener("change", () => this._refreshButton());
    this.elements.button.addEventListener("click", () => this._uploadSelected());
  }

  setAvailable(available) {
    this.elements.row.hidden = !available;
    if (!available) this.abortAll();
  }

  handleMessage(message) {
    if (message.t === "file_progress") {
      const item = this.items.get(message.id);
      if (item && item.size > 0) {
        item.progress.value = (message.bytes / item.size) * 100;
        item.state.textContent = `${Math.round(
          (message.bytes / item.size) * 100
        )}%`;
      }
      return;
    }
    if (message.t === "file_ok") {
      const pending = this.pending.get(message.id);
      const item = this.items.get(message.id);
      if (item) {
        item.progress.value = 100;
        item.state.textContent = "Saved";
        item.cancel.hidden = true;
      }
      if (pending) {
        this.pending.delete(message.id);
        pending.resolve();
      }
      return;
    }
    if (message.t === "error" && message.id) {
      const item = this.items.get(message.id);
      if (item) {
        item.cancel.hidden = true;
        if (!item.cancelled) {
          item.state.textContent = message.msg || message.code;
          if (message.code !== "cancelled") item.root.classList.add("failed");
        }
      }
      const pending = this.pending.get(message.id);
      if (pending) {
        this.pending.delete(message.id);
        pending.reject(message);
      }
    }
  }

  abortAll() {
    for (const [id, pending] of this.pending) {
      this.pending.delete(id);
      const item = this.items.get(id);
      if (item) {
        item.state.textContent = "Disconnected";
        item.cancel.hidden = true;
      }
      pending.reject({ code: "cancelled", msg: "disconnected" });
    }
  }

  refresh() {
    this._refreshButton();
  }

  _refreshButton() {
    this.elements.button.disabled =
      !this.isReady() || this.elements.input.files.length === 0;
  }

  async _uploadSelected() {
    const files = Array.from(this.elements.input.files);
    this.elements.input.value = "";
    this._refreshButton();
    for (const file of files) {
      if (!this.isReady()) break;
      await this._upload(file);
    }
  }

  _nextId() {
    let id;
    do {
      this.counter += 1;
      id = `u${Date.now().toString(36)}${this.counter.toString(36)}`;
    } while (id.length > 16);
    return id;
  }

  _item(file, id) {
    const root = document.createElement("div");
    root.className = "file-item";
    const name = document.createElement("div");
    name.className = "file-name";
    name.textContent = file.name;
    const progress = document.createElement("progress");
    progress.max = 100;
    progress.value = 0;
    const state = document.createElement("span");
    state.className = "file-state";
    state.textContent = "0%";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "chip";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", () => {
      item.cancelled = true;
      this.send({ t: "file_cancel", id });
      cancel.hidden = true;
      state.textContent = "Cancelled";
      root.classList.add("failed");
    });
    root.append(name, progress, state, cancel);
    this.elements.list.prepend(root);
    const item = { root, name, progress, state, cancel, size: file.size, id, cancelled: false };
    this.items.set(id, item);
    return item;
  }

  async _upload(file) {
    if (!this.isReady()) return;
    const id = this._nextId();
    const item = this._item(file, id);
    if (!this.send({ t: "file_begin", id, name: file.name, size: file.size })) {
      item.state.textContent = "Not connected";
      return;
    }

    const hasher = new Sha256();
    const response = new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
    });
    response.catch(() => {});
    const chunkSize = 32 * 1024;
    try {
      for (let offset = 0; offset < file.size; offset += chunkSize) {
        if (item.cancelled) throw { code: "cancelled", msg: "cancelled" };
        if (!this.isReady()) throw { code: "cancelled", msg: "disconnected" };
        const end = Math.min(file.size, offset + chunkSize);
        const bytes = new Uint8Array(await file.slice(offset, end).arrayBuffer());
        hasher.update(bytes);
        const frame = new Uint8Array(17 + bytes.length);
        frame[0] = 0x02;
        for (let index = 0; index < id.length; index += 1) {
          frame[index + 1] = id.charCodeAt(index);
        }
        frame.set(bytes, 17);
        if (!this.sendBinary(frame)) {
          throw { code: "cancelled", msg: "disconnected" };
        }
        item.progress.value = (end / file.size) * 100;
        item.state.textContent = `${Math.round((end / file.size) * 100)}%`;
        await this._drain();
        if (!this.pending.has(id)) {
          throw { code: "cancelled", msg: "cancelled" };
        }
      }
      this.send({ t: "file_end", id, sha256: hasher.hex() });
      await response;
    } catch (error) {
      if (this.pending.delete(id)) {
        if (!item.cancelled) {
          this.send({ t: "file_cancel", id });
          item.state.textContent = error.msg || "Upload failed";
        }
      }
    }
  }

  async _drain() {
    while (this.bufferedAmount() > 1_000_000) {
      if (!this.isReady()) return;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  }
}

window.FileUploader = FileUploader;
