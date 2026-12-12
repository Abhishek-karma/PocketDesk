const params = new URLSearchParams(location.search);
const code = params.get("code") || "";
const fingerprint = params.get("fp") || "";

const fpEl = document.getElementById("fp");
const verifiedEl = document.getElementById("verified");
const deviceEl = document.getElementById("device");
const pairBtn = document.getElementById("pairBtn");
const statusEl = document.getElementById("status");
const connectedEl = document.getElementById("connected");
const connectionEl = document.getElementById("connection");
const rttEl = document.getElementById("rtt");

fpEl.textContent = fingerprint || "not supplied";

function refreshButton() {
  pairBtn.disabled = !verifiedEl.checked || !code;
}
verifiedEl.addEventListener("change", refreshButton);
refreshButton();

pairBtn.addEventListener("click", async () => {
  const device = deviceEl.value.trim() || "This browser";
  pairBtn.disabled = true;
  statusEl.textContent = "Pairing…";
  try {
    const response = await fetch("/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, device }),
    });
    const body = await response.json();
    if (!response.ok) {
      statusEl.textContent = body.msg || "Pairing failed";
      refreshButton();
      return;
    }
    localStorage.setItem("pocketdesk.token", body.token);
    localStorage.setItem("pocketdesk.device", device);
    history.replaceState(null, "", location.pathname);
    statusEl.textContent = "Paired";
    connect(body.token, device);
  } catch (error) {
    statusEl.textContent = "PC not reachable — are both devices on the same Wi-Fi?";
    refreshButton();
  }
});

function connect(token, device) {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${scheme}//${location.host}/ws`);

  socket.addEventListener("open", () => {
    socket.send(JSON.stringify({ t: "hello", v: 1, token, device }));
  });

  socket.addEventListener("message", (event) => {
    if (typeof event.data !== "string") return;
    const message = JSON.parse(event.data);
    if (message.t === "hello_ok") {
      connectedEl.hidden = false;
      connectionEl.textContent = `connected to ${message.server}`;
    } else if (message.t === "pong") {
      rttEl.textContent = String(Date.now() - message.n);
    } else if (message.t === "error") {
      connectionEl.textContent = `error: ${message.code}`;
    }
  });

  socket.addEventListener("close", () => {
    connectionEl.textContent = "disconnected";
  });

  setInterval(() => {
    if (socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ t: "ping", n: Date.now() }));
    }
  }, 5000);
}
