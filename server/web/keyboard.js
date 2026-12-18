"use strict";

/** Special keys, shortcut presets and native-keyboard text forwarding. */
function initKeyboard(options) {
  const { elements, send, isReady, haptic } = options;
  let sticky = new Set();
  let textValue = "";
  let composing = false;
  let textTimer = null;
  const textQueue = [];

  function clearSticky() {
    sticky = new Set();
    for (const button of elements.keybar.querySelectorAll("[data-modifier]")) {
      button.classList.remove("active");
    }
  }

  function toggleSticky(key) {
    if (sticky.has(key)) {
      sticky.delete(key);
    } else if (sticky.size < 3) {
      sticky.add(key);
    }
    for (const button of elements.keybar.querySelectorAll("[data-modifier]")) {
      button.classList.toggle("active", sticky.has(button.dataset.modifier));
    }
    haptic(5);
  }

  function sendHotkey(keys) {
    if (!isReady()) return;
    enqueueInput({ t: "hotkey", keys });
    haptic();
  }

  function renderShortcuts() {
    const shortcuts = [
      { label: "Copy", keys: ["ctrl", "c"] },
      { label: "Paste", keys: ["ctrl", "v"] },
      { label: "Undo", keys: ["ctrl", "z"] },
      { label: "Alt+Tab", keys: ["alt", "tab"] },
      { label: "Win+D", keys: ["win", "d"] },
    ];
    for (const shortcut of shortcuts) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = shortcut.label;
      button.className = "chip";
      button.addEventListener("click", () => {
        clearSticky();
        sendHotkey(shortcut.keys);
      });
      elements.shortcuts.append(button);
    }
  }

  function renderKeybar() {
    const keys = [
      { key: "esc", label: "Esc" },
      { key: "tab", label: "Tab" },
      { key: "ctrl", label: "Ctrl", modifier: true },
      { key: "alt", label: "Alt", modifier: true },
      { key: "shift", label: "Shift", modifier: true },
      { key: "win", label: "Win", modifier: true },
      { key: "left", label: "←" },
      { key: "up", label: "↑" },
      { key: "down", label: "↓" },
      { key: "right", label: "→" },
      { key: "home", label: "Home" },
      { key: "end", label: "End" },
      { key: "pageup", label: "PgUp" },
      { key: "pagedown", label: "PgDn" },
      { key: "insert", label: "Ins" },
      { key: "delete", label: "Del" },
      { key: "printscreen", label: "PrtSc" },
      { key: "capslock", label: "Caps" },
    ];
    for (let number = 1; number <= 12; number += 1) {
      keys.push({ key: `f${number}`, label: `F${number}` });
    }

    for (const item of keys) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = item.label;
      button.className = "key";
      if (item.modifier) button.dataset.modifier = item.key;
      button.addEventListener("click", () => {
        if (item.modifier) {
          toggleSticky(item.key);
          return;
        }
        if (!isReady()) return;
        if (sticky.size > 0) {
          enqueueInput({ t: "hotkey", keys: [...sticky, item.key] });
          clearSticky();
          haptic();
        } else {
          enqueueInput({ t: "key", k: item.key, a: "press" });
          haptic();
        }
      });
      elements.keybar.append(button);
    }
  }

  function setupTextInput() {
    elements.textInput.addEventListener("compositionstart", () => {
      composing = true;
    });
    elements.textInput.addEventListener("compositionend", () => {
      composing = false;
      syncText();
    });
    elements.textInput.addEventListener("input", () => {
      if (!composing) syncText();
    });
    elements.textInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        if (isReady()) enqueueInput({ t: "key", k: "enter", a: "press" });
      } else if (
        event.key === "Backspace" &&
        elements.textInput.value === "" &&
        isReady()
      ) {
        event.preventDefault();
        enqueueInput({ t: "key", k: "backspace", a: "press" });
      }
    });
  }

  function syncText() {
    if (!isReady()) return;
    const next = elements.textInput.value;
    if (next === textValue) return;
    const previous = Array.from(textValue);
    const current = Array.from(next);
    let prefix = 0;
    while (
      prefix < previous.length &&
      prefix < current.length &&
      previous[prefix] === current[prefix]
    ) {
      prefix += 1;
    }
    textValue = next;
    for (let index = 0; index < previous.length - prefix; index += 1) {
      enqueueInput({ t: "key", k: "backspace", a: "press" });
    }
    const added = current.slice(prefix).join("");
    if (added) queueText(added);
  }

  function queueText(text) {
    const characters = Array.from(text);
    for (let index = 0; index < characters.length; index += 256) {
      enqueueInput({ t: "text", s: characters.slice(index, index + 256).join("") });
    }
  }

  function enqueueInput(action) {
    if (!isReady()) return;
    textQueue.push(action);
    pumpText();
  }

  function pumpText() {
    if (textTimer !== null) return;
    const action = textQueue.shift();
    if (!action) return;
    if (!send(action)) {
      // Discard the field and baseline too so a later reconnect cannot send
      // deltas assuming the PC received this text.
      clearText();
      return;
    }
    textTimer = setTimeout(() => {
      textTimer = null;
      pumpText();
    }, 55);
  }

  function clearText() {
    elements.textInput.value = "";
    textValue = "";
    textQueue.length = 0;
    if (textTimer !== null) {
      clearTimeout(textTimer);
      textTimer = null;
    }
  }

  renderShortcuts();
  renderKeybar();
  setupTextInput();

  return { clearText };
}

window.initKeyboard = initKeyboard;
