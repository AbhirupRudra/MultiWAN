document.addEventListener("click", (ev) => {
  const anchor = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
  if (!anchor) return;
  const href = anchor.href || "";
  const lower = href.toLowerCase();
  if (lower.startsWith("magnet:") || lower.endsWith(".torrent") || lower.includes(".torrent?")) {
    ev.preventDefault();
    ev.stopPropagation();
    chrome.runtime.sendMessage({ type: "INTERCEPT_LINK", url: href, kind: "torrent" }, (res) => {
      if (chrome.runtime.lastError || !res || !res.handled) {
        // Fallback if MultiWAN app is not running or disabled
        window.location.href = href;
      }
    });
  }
}, true);
