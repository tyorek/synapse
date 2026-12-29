// Runs on local pages. It only acts inside an embedded Synapse frame (the side
// panel iframe), never in a normal Synapse tab or app window.
(() => {
  if (window.top === window) return;
  if (!/^https?:$/.test(location.protocol)) return;
  const box = document.querySelector("textarea#t");
  if (!box || !document.querySelector("#send")) return; // not Synapse

  function insert(text) {
    const current = box.value;
    box.value = current && current.trim() ? current.replace(/\s+$/, "") + "\n\n" + text : text;
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
    const end = box.value.length;
    try { box.setSelectionRange(end, end); } catch (e) {}
  }

  // Content scripts here cannot read extension storage, and runtime messages
  // from extension pages do not reach content scripts, so use a port to the
  // service worker, which sends any pending capture. Nothing is submitted.
  let port = null;
  function connect() {
    try {
      port = chrome.runtime.connect({ name: "synapse-frame" });
    } catch (e) {
      port = null;
      return;
    }
    port.onMessage.addListener((msg) => {
      if (msg && msg.type === "insert" && typeof msg.text === "string") insert(msg.text);
    });
    port.onDisconnect.addListener(() => {
      port = null;
      setTimeout(connect, 1000);
    });
    port.postMessage({ type: "ready" });
  }
  connect();

  chrome.runtime.sendMessage({ type: "synapse-frame-ready" }).catch(() => {});
})();
