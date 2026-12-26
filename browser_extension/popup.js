async function refresh() {
  const s = await chrome.storage.local.get({ enabled: true, bridgeUrl: "http://127.0.0.1:47890", minSizeMB: 0, recent: [] });
  document.getElementById("toggleEnabled").checked = s.enabled;
  document.getElementById("minSize").value = s.minSizeMB;

  const badge = document.getElementById("statusBadge");
  const info = document.getElementById("adapterInfo");
  try {
    const r = await fetch(`${s.bridgeUrl}/status`);
    if (!r.ok) throw new Error();
    const d = await r.json();
    badge.textContent = "CONNECTED";
    badge.className = "badge ok";
    const names = (d.adapters || []).map(a => a.name).join(", ") || "None";
    info.textContent = `Adapters (${(d.adapters || []).length}): ${names}`;
  } catch {
    badge.textContent = "OFFLINE";
    badge.className = "badge err";
    info.textContent = "Run: python multiwan_downloader.py --listen";
  }

  const list = document.getElementById("recentList");
  if (!s.recent.length) {
    list.textContent = "No downloads intercepted yet.";
  } else {
    list.innerHTML = s.recent.map(x => `<div class="item">[${x.time}] (${x.kind}) ${x.filename}</div>`).join("");
  }
}

document.getElementById("toggleEnabled").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ enabled: e.target.checked });
});

document.getElementById("minSize").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ minSizeMB: Math.max(0, Number(e.target.value) || 0) });
});

document.getElementById("sendBtn").addEventListener("click", () => {
  const input = document.getElementById("manualUrl");
  const url = input.value.trim();
  if (!url) return;
  chrome.runtime.sendMessage({ type: "MANUAL_SEND", url }, (res) => {
    if (res && res.ok) {
      input.value = "";
      refresh();
    } else {
      alert("MultiWAN app is offline. Start: python multiwan_downloader.py --listen");
    }
  });
});

refresh();
