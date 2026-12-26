MultiWAN Turbo Downloader — Browser Extension (Chrome / Edge / Brave)
=====================================================================
1. Extract this ZIP archive to a folder (e.g., D:\projects\multiwan_browser_extension).
2. Open chrome://extensions (or edge://extensions) in your browser.
3. Enable "Developer mode" (top right).
4. Click "Load unpacked" and select the extracted folder.
5. Start the terminal app in browser-listener mode:
     python multiwan_downloader.py --listen
   (Or run `python multiwan_downloader.py` and select Option [3].)
6. Click any file download, .torrent link, or magnet:? link in your browser —
   it automatically hands off to MultiWAN Turbo Downloader and combines all
   connected internet sources!
