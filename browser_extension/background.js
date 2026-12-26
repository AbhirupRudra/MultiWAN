const DEFAULT_BRIDGE = "http://127.0.0.1:47890";

async function getSettings() {
  const data = await chrome.storage.local.get({
    enabled: true,
    bridgeUrl: DEFAULT_BRIDGE,
    minSizeMB: 0,
    recent: []
  });
  return data;
}

async function getCookieHeader(url) {
  try {
    if (!url.startsWith("http://") && !url.startsWith("https://")) return "";
    const cookies = await chrome.cookies.getAll({ url });
    return cookies.map(c => `${c.name}=${c.value}`).join("; ");
  } catch {
    return "";
  }
}

async function sendToMultiWAN({ url, filename = "", referer = "", kind = "direct" }) {
  const settings = await getSettings();
  const cookies = await getCookieHeader(url);

  const resp = await fetch(`${settings.bridgeUrl}/download`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, filename, referer, cookies, kind })
  });
  if (!resp.ok) throw new Error(`Bridge HTTP ${resp.status}`);
  const result = await resp.json();

  const recent = [{ url, filename: filename || url.slice(0, 48), time: new Date().toLocaleTimeString(), kind }, ...settings.recent].slice(0, 8);
  await chrome.storage.local.set({ recent });

  chrome.notifications.create({
    type: "basic",
    iconUrl: "icons/icon128.png",
    title: "MultiWAN Turbo Downloader",
    message: `Sent to MultiWAN (${kind}): ${filename || url.slice(0, 60)}`
  });
  return result;
}

// Intercept standard browser downloads
chrome.downloads.onCreated.addListener(async (item) => {
  const settings = await getSettings();
  if (!settings.enabled) return;

  const url = item.finalUrl || item.url || "";
  if (!url.startsWith("http://") && !url.startsWith("https://")) return;

  const isTorrent = url.toLowerCase().includes(".torrent") || (item.filename || "").toLowerCase().endsWith(".torrent");
  const minBytes = (settings.minSizeMB || 0) * 1024 * 1024;
  if (!isTorrent && minBytes > 0 && item.fileSize > 0 && item.fileSize < minBytes) {
    return;
  }

  try {
    // Check bridge availability first before canceling browser download
    const ping = await fetch(`${settings.bridgeUrl}/status`, { method: "GET" });
    if (!ping.ok) return;

    const baseName = (item.filename || "").split(/[\\/]/).pop() || "";
    await sendToMultiWAN({
      url,
      filename: baseName,
      referer: item.referrer || "",
      kind: isTorrent ? "torrent" : "direct"
    });

    // Cancel browser's native single-adapter download
    chrome.downloads.cancel(item.id, () => {
      chrome.downloads.erase({ id: item.id });
    });
  } catch {
    // App not running — let browser download normally
  }
});

// Right-click context menu for any link
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "multiwan-download-link",
    title: "Download with MultiWAN Turbo",
    contexts: ["link"]
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "multiwan-download-link" && info.linkUrl) {
    try {
      const isTorrent = info.linkUrl.startsWith("magnet:") || info.linkUrl.toLowerCase().includes(".torrent");
      await sendToMultiWAN({
        url: info.linkUrl,
        referer: tab?.url || "",
        kind: isTorrent ? "torrent" : "direct"
      });
    } catch {
      chrome.notifications.create({
        type: "basic",
        iconUrl: "icons/icon128.png",
        title: "MultiWAN App Offline",
        message: "Start `python multiwan_downloader.py --listen` first."
      });
    }
  }
});

// Messages from content.js (magnet / .torrent clicks) or popup.js
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "INTERCEPT_LINK") {
    (async () => {
      const settings = await getSettings();
      if (!settings.enabled) {
        sendResponse({ handled: false });
        return;
      }
      try {
        await sendToMultiWAN({
          url: msg.url,
          referer: sender.tab?.url || "",
          kind: msg.kind || "torrent"
        });
        sendResponse({ handled: true });
      } catch {
        sendResponse({ handled: false });
      }
    })();
    return true;
  }
  if (msg.type === "MANUAL_SEND") {
    sendToMultiWAN({ url: msg.url, kind: msg.url.startsWith("magnet:") ? "torrent" : "direct" })
      .then(() => sendResponse({ ok: true }))
      .catch(err => sendResponse({ ok: false, error: err.message }));
    return true;
  }
});
