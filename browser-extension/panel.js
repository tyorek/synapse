(() => {
  const frame = document.getElementById("synapse");
  const down = document.getElementById("down");
  const downDetail = document.getElementById("down-detail");
  const status = document.getElementById("status");
  const settings = document.getElementById("settings");
  const baseInput = document.getElementById("base");
  let base = DEFAULT_BASE;
  let frameReady = false;
  let loadTimer = null;
  let statusTimer = null;
  let downPoll = null;

  function showStatus(text) {
    status.textContent = text;
    status.hidden = !text;
    clearTimeout(statusTimer);
    if (text) statusTimer = setTimeout(() => { status.hidden = true; }, 6000);
  }

  function showDown(detail) {
    clearTimeout(loadTimer);
    frame.hidden = true;
    frame.removeAttribute("src");
    down.hidden = false;
    downDetail.textContent = detail;
    if (!downPoll) downPoll = setInterval(async () => {
      const h = await checkHealth(base);
      if (h.ok) connect();
    }, 4000);
  }

  function showFrame() {
    down.hidden = true;
    frame.hidden = false;
    clearInterval(downPoll); downPoll = null;
  }

  async function connect() {
    base = await getBase();
    const h = await checkHealth(base);
    if (!h.ok) {
      showDown(h.reason === "unreachable"
        ? "Nothing answered at " + base + "."
        : base + " answered, but not as Synapse (" + h.reason + ").");
      return;
    }
    frameReady = false;
    showFrame();
    frame.src = base + "/";
    clearTimeout(loadTimer);
    loadTimer = setTimeout(() => {
      if (!frameReady) showDown("Synapse answered at " + base + ", but its page did not load in the panel.");
    }, 8000);
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg) return;
    if (msg.type === "synapse-frame-ready") {
      frameReady = true;
      clearTimeout(loadTimer);
      showFrame();
    } else if (msg.type === "capture-error") {
      showStatus(msg.error);
    }
  });

  async function capture(kind) {
    const r = await chrome.runtime.sendMessage({ type: "capture-active", kind });
    if (!r) return;
    if (!r.ok) showStatus(r.error);
    else showStatus("Added to the Synapse message box. Review it, then send.");
  }

  document.getElementById("btn-selection").addEventListener("click", () => capture("selection"));
  document.getElementById("btn-page").addEventListener("click", () => capture("page"));
  document.getElementById("btn-reload").addEventListener("click", connect);
  document.getElementById("btn-retry").addEventListener("click", connect);
  document.getElementById("btn-settings").addEventListener("click", async () => {
    settings.hidden = !settings.hidden;
    if (!settings.hidden) { baseInput.value = await getBase(); baseInput.focus(); }
  });
  document.getElementById("btn-save").addEventListener("click", async () => {
    const n = normalizeBase(baseInput.value);
    if (!n) { showStatus("Enter a local address such as http://127.0.0.1:8770."); return; }
    await chrome.storage.local.set({ synapseBase: n });
    baseInput.value = n;
    settings.hidden = true;
    // Give the service worker a moment to update the frame rule for the new address.
    setTimeout(connect, 300);
  });

  chrome.storage.session.get("captureError").then(({ captureError }) => {
    if (captureError && Date.now() - captureError.at < 15000) {
      showStatus(captureError.error);
      chrome.storage.session.remove("captureError");
    }
  });

  connect();
})();

(() => {
  const enabledBox = document.getElementById("bridge-enabled");
  const stateEl = document.getElementById("bridge-state");
  const tokenInput = document.getElementById("bridge-token");
  const pairButton = document.getElementById("bridge-save");
  const pairMessage = document.getElementById("bridge-pair-message");
  let pairing = false;
  let changingToken = false;

  function message(text, kind) {
    pairMessage.textContent = text;
    pairMessage.className = kind || "";
    pairMessage.hidden = !text;
  }
  function render(s) {
    if (!s) return;
    enabledBox.checked = !!s.enabled;
    let text;
    if (!s.paired) text = "Not paired";
    else if (!s.enabled) text = "Paired, control off";
    else if (s.driving) text = "Synapse is driving the browser";
    else if (s.connected) text = "Paired, control on";
    else text = s.error && s.error !== "browser control is off"
      ? "Not connected (" + s.error + ")" : "Connecting to Synapse...";
    stateEl.textContent = text;
    stateEl.classList.toggle("driving", !!s.driving);
    document.getElementById("bridge-pair").hidden = !!s.paired && !changingToken;
  }
  async function refresh() {
    try {
      const timeout = new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), 2000));
      const s = await Promise.race([chrome.runtime.sendMessage({ type: "bridge-status-get" }), timeout]);
      if (s) { render(s); return; }
      throw new Error("no status");
    } catch (e) {
      const s = await chrome.storage.local.get(["bridgeToken", "bridgeEnabled"]);
      enabledBox.checked = !!s.bridgeEnabled;
      stateEl.textContent = "Background not responding";
      document.getElementById("bridge-pair").hidden = !!s.bridgeToken && !changingToken;
      if (!pairing && pairMessage.hidden) message("Reload Synapse Side Panel at chrome://extensions or brave://extensions, then reopen this panel.", "error");
    }
  }
  enabledBox.addEventListener("change", async () => {
    const enabled = enabledBox.checked;
    if (!pairing) message("", "");
    await chrome.storage.local.set({ bridgeEnabled: enabled });
    setTimeout(refresh, 200);
  });
  async function pair() {
    if (pairing) return;
    const token = cleanBridgeToken(tokenInput.value);
    if (!token) { tokenInput.value = ""; message("Pairing failed. Paste the pairing token first.", "error"); return; }
    if (!/^[\x21-\x7E]+$/.test(token)) {
      message("Pairing failed. The token contains unexpected characters. Copy it again from the token file.", "error");
      return;
    }
    pairing = true;
    pairButton.disabled = true;
    tokenInput.disabled = true;
    message("Checking token with Synapse...", "");
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 8000);
    try {
      const base = await getBase();
      await applyFrameRule();
      // This authenticated endpoint replies immediately and does not enable
      // browser control or consume any browser commands.
      const r = await fetch(base + "/api/browser/result", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Synapse-Token": token },
        body: JSON.stringify({ id: "" }),
        cache: "no-store",
        signal: ctl.signal,
      });
      if (!r.ok) {
        if (r.status === 401) throw new Error("Synapse rejected this token. Copy the current token again.");
        if (r.status === 403) throw new Error("Synapse blocked the pairing request (403). Reload the extension and try again.");
        if (r.status === 404) throw new Error("This Synapse does not have browser control enabled.");
        throw new Error("Synapse returned HTTP " + r.status + ".");
      }
      const data = await r.json().catch(() => null);
      if (!data || data.ok !== true) throw new Error("The address did not answer as Synapse.");
      await chrome.storage.local.set({ bridgeToken: token });
      tokenInput.value = "";
      changingToken = false;
      const { bridgeEnabled } = await chrome.storage.local.get("bridgeEnabled");
      message(bridgeEnabled
        ? "Paired successfully. Synapse accepted the token."
        : "Paired successfully. Synapse accepted the token. Turn on Browser control to let Synapse drive tabs.", "success");
      await refresh();
    } catch (e) {
      const reason = e && e.name === "AbortError" ? "Synapse did not answer in time."
        : e instanceof TypeError ? "Could not reach Synapse. Check that it is running."
        : String(e && e.message || e);
      message("Pairing failed. " + reason, "error");
    } finally {
      clearTimeout(timer);
      pairing = false;
      pairButton.disabled = false;
      tokenInput.disabled = false;
    }
  }
  pairButton.addEventListener("click", pair);
  tokenInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); pair(); }
  });
  stateEl.addEventListener("dblclick", async () => {
    changingToken = true;
    document.getElementById("bridge-pair").hidden = false;
    message("Enter a new pairing token. The current pairing remains until the new token is accepted.", "");
    tokenInput.focus();
  });
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === "bridge-status") refresh();
  });
  refresh();
  setInterval(refresh, 3000);
})();
