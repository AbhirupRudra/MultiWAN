<div align="center">

<img src="assets/logo.svg" alt="MultiWAN Logo" width="96" height="96" />

# MultiWAN

**Combine Ethernet, Wi-Fi, and phone USB tethering into one faster download — straight from your browser or terminal.**  
No VPN. No account. No Python required. No virtual network drivers.

[Quick Install](#-quick-install-no-python-needed) · [What You Can Do](#-what-you-can-do) · [Browser Extension](#-browser-extension-chrome--edge--brave) · [How to Use](#-how-to-use) · [Platforms](#-platform-support) · [Security](#-privacy--security)

[![Latest Release](https://img.shields.io/github/v/release/AbhirupRudra/MultiWAN?include_prereleases&style=flat-square&color=0ea5e9)](https://github.com/AbhirupRudra/MultiWAN/releases)
[![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-10b981?style=flat-square)](https://github.com/AbhirupRudra/MultiWAN/releases)
[![License](https://img.shields.io/github/license/AbhirupRudra/MultiWAN?style=flat-square&color=8b5cf6)](LICENSE)
[![Stars](https://img.shields.io/github/stars/AbhirupRudra/MultiWAN?style=flat-square&color=f59e0b)](https://github.com/AbhirupRudra/MultiWAN/stargazers)

</div>

<p align="center">
  <img src="assets/demo-preview.svg" alt="MultiWAN Live Multi-Adapter Download Dashboard" width="100%" />
</p>

## Why MultiWAN?

Most laptops sit connected to **two or more internet sources** — home or campus Wi-Fi, an Ethernet cable, and a phone over USB tethering — yet normal downloads only ever use **one** of them.

**MultiWAN** puts all your connected networks to work together on the same file or torrent, showing a live progress bar for each connection and the combined speed in real time. Even better: plug in a new internet source **halfway through a download** and MultiWAN detects it automatically to boost your speed without restarting.

## ✨ What You Can Do

| Everyday Situation | What MultiWAN Does |
| :--- | :--- |
| **Slow hostel, office, or home Wi-Fi** | Plug in your phone via USB tethering alongside Wi-Fi and combine both speeds on one download. |
| **Clicking downloads in Chrome, Edge, or Brave** | The companion browser extension catches file downloads, `.torrent` links, and `magnet:?` clicks automatically. |
| **Large game, ISO, or dataset downloads** | Splits the download across every active adapter and resumes right where you left off if interrupted. |
| **One network drops mid-download** | Remaining connections finish the file seamlessly without losing progress. |
| **Need extra speed halfway through** | Connect Ethernet or USB tethering mid-download — it joins automatically with a live `NEW` progress bar. |

## ⚡ Quick Install (No Python Needed)

Install the standalone app and browser extension with **one command**. No Python, Git, or coding tools required.

### Windows (PowerShell)
Open **PowerShell** (press `Win + X` → **Terminal**) and paste:
```powershell
irm https://raw.githubusercontent.com/AbhirupRudra/MultiWAN/main/setup.ps1 | iex
```
This installs `multiwan`, adds a **MultiWAN Downloader** shortcut to your Desktop & Start Menu, and saves the ready-to-load `browser_extension` folder automatically.

### Linux & macOS (Terminal)
```bash
curl -fsSL https://raw.githubusercontent.com/AbhirupRudra/MultiWAN/main/setup.sh | bash
```

### Prefer Clicking? (Zero Terminal Setup)
Download the ready-to-run file directly from [**GitHub Releases**](https://github.com/AbhirupRudra/MultiWAN/releases/latest):
- **Windows:** Download `multiwan-windows.exe` and double-click it.
- **Linux:** Download `multiwan-linux`, mark it executable, and run it.
- **macOS:** Download `multiwan-macos` and run it.
- **Browser Extension:** Download `multiwan-browser-extension.zip` and extract it.

> **Uninstall anytime:** Run `irm https://raw.githubusercontent.com/AbhirupRudra/MultiWAN/main/setup.ps1 | iex` with `-Uninstall` on Windows, or `curl -fsSL https://raw.githubusercontent.com/AbhirupRudra/MultiWAN/main/setup.sh | bash -s -- --uninstall` on Linux/macOS.

## 🧩 Browser Extension (Chrome · Edge · Brave)

Connect MultiWAN to your browser so every download or torrent click accelerates automatically:

1. Open **`chrome://extensions`** (Chrome), **`edge://extensions`** (Edge), or **`brave://extensions`** (Brave).
2. Turn on **Developer mode** (top-right switch).
3. Click **Load unpacked**.
4. Select the **`browser_extension`** folder:
   - Installed via Quick Install on Windows: `%LOCALAPPDATA%\MultiWAN\browser_extension`
   - Installed via Quick Install on Linux/macOS: `~/.local/share/multiwan/browser_extension`
   - Or extract `multiwan-browser-extension.zip` from [Releases](https://github.com/AbhirupRudra/MultiWAN/releases/latest).
5. Pin **MultiWAN** to your browser toolbar.

When the app is open, the extension badge shows **CONNECTED** and forwards downloads, `.torrent` links, `magnet:?` links, and right-click (**Download with MultiWAN**) links automatically. When the app is closed, your browser downloads normally.

## 🚀 How to Use

### 1. Interactive App (Easiest)
Double-click the **MultiWAN Downloader** shortcut on your Desktop, or run:
```bash
multiwan
```
Choose from the menu:
- **`[1]`** Paste a direct download link (`http://` or `https://`).
- **`[2]`** Paste a `.torrent` file path, `.torrent` URL, or `magnet:?` link.
- **`[3]`** Turn on **Browser Auto-Listener Mode** so clicks in Chrome/Edge/Brave start downloading automatically.
- **`[4]`** Turn individual network adapters ON or OFF.
- **`[5]`** Re-scan for newly connected internet sources.
- **`[6]`** Change your download folder or streams per adapter.

### 2. Browser Auto-Catch Mode
Launch directly into browser listener mode:
```bash
multiwan --listen
```
Leave the window open and click any download or torrent link in your browser — MultiWAN takes over immediately.

### 3. One-Command Download
```bash
multiwan "https://example.com/large-file.iso" -o downloads
multiwan "ubuntu.torrent" -o downloads
```

### Live Controls While Downloading
| Key | Action |
| :---: | :--- |
| **`p`** | Pause or resume the download |
| **`1` – `9`** | Toggle a specific network adapter ON or OFF mid-download |
| **`q`** | Save resume progress and exit cleanly |

## 💻 Platform Support

| Operating System | Standalone Binary | One-Line Installer | Browser Extension | Admin Rights Needed? |
| :--- | :---: | :---: | :---: | :---: |
| **Windows 10 / 11** | `multiwan-windows.exe` | PowerShell `irm ... \| iex` | Chrome, Edge, Brave | No |
| **Linux (x86_64)** | `multiwan-linux` | Bash `curl ... \| bash` | Chrome, Brave, Chromium | No |
| **macOS** | `multiwan-macos` | Bash `curl ... \| bash` | Chrome, Edge, Brave | No |

## 🔒 Privacy & Security

- **100% Local:** MultiWAN runs entirely on your own device. No accounts, no cloud relay, no analytics, and no tracking.
- **Local-Only Browser Bridge:** The browser extension talks exclusively to `127.0.0.1:47890` on your own machine.
- **Verified Downloads:** The one-line installers automatically verify official `SHA256SUMS.txt` checksums from [GitHub Releases](https://github.com/AbhirupRudra/MultiWAN/releases).
- **Windows SmartScreen Note:** Because this is a free, open-source app without a paid code-signing certificate, Windows may show *"Windows protected your PC"* on first launch. Click **More info → Run anyway**, or inspect the source code and build it yourself with `python build_executables.py`.

See [SECURITY.md](SECURITY.md) for reporting security issues.

## 🤝 Contributing & Support

Found a bug, have a feature idea, or want to help make MultiWAN faster?
- [Open a Bug Report](https://github.com/AbhirupRudra/MultiWAN/issues/new?template=bug_report.md)
- [Request a Feature](https://github.com/AbhirupRudra/MultiWAN/issues/new?template=feature_request.md)
- Read [CONTRIBUTING.md](CONTRIBUTING.md) for developer setup and build instructions.

If MultiWAN saved you time on slow internet, consider giving the repo a **⭐ Star** so others can discover it!

## 📄 License

MIT License — see [LICENSE](LICENSE) for full details.
