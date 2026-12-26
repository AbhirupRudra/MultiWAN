#!/usr/bin/env python3
"""
MultiWAN Turbo Downloader — Standalone + Browser-Integrated Multi-Source Downloader
===================================================================================
Combines ALL active internet sources on your laptop (Ethernet, USB Tethering,
multiple Wi-Fi adapters) simultaneously for direct HTTP/HTTPS downloads and
BitTorrent (.torrent / magnet:?) downloads — with NO virtual network adapter needed.

Features:
  - Dual Mode: Use standalone in terminal OR automatically receive downloads &
    torrent/magnet clicks from the MultiWAN Turbo Browser Extension via local
    bridge API (http://127.0.0.1:47890).
  - Live Hot-Plug Auto-Detection: Plug in USB tethering, Ethernet, or another
    Wi-Fi adapter mid-download and it is automatically detected, probed, and
    added to the active worker swarm on the fly.
  - Flicker-Free Interactive Dashboard: Complete file status bar, color-coded
    ChunkMap, individual live progress bars for every adapter, and hotkeys
    ([p] pause/resume, [1-9] toggle adapter, [q] save & quit).
  - Authenticated Browser Downloads: Preserves Referer & Cookie headers forwarded
    by the browser extension.

Zero required third-party dependencies (Python 3.9+ standard library only).

Usage:
  Standalone + Browser Bridge TUI:
    python multiwan_downloader.py
  Dedicated Browser Listener Mode (auto-starts every browser download):
    python multiwan_downloader.py --listen
  Direct CLI Download:
    python multiwan_downloader.py "https://example.com/file.iso" -o downloads/
"""

from __future__ import annotations

import argparse
import ctypes
import dataclasses
import enum
import hashlib
import http.client
import http.server
import json
import os
import platform
import queue
import random
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Constants & Styling
# ---------------------------------------------------------------------------

WIN_IP_UNICAST_IF = 31  # Winsock IP_UNICAST_IF (4-byte network-order ifIndex)
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 47890


class Ansi:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"


def enable_windows_ansi() -> None:
    if platform.system() != "Windows":
        return
    try:
        k32 = ctypes.windll.kernel32
        h = k32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def fmt_size(num_bytes: float) -> str:
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0:
            return f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{val:.2f} PB"


def fmt_speed(bps: float) -> str:
    mb_s = bps / (1024.0 * 1024.0)
    mbps = (bps * 8.0) / 1_000_000.0
    if mb_s >= 1.0:
        return f"{mb_s:6.2f} MB/s ({mbps:5.1f} Mbps)"
    kb_s = bps / 1024.0
    return f"{kb_s:6.1f} KB/s ({mbps:5.2f} Mbps)"


def fmt_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 86400 * 7:
        return "--:--"
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def poll_key_nonblocking() -> Optional[str]:
    """Read a single keypress without blocking (Windows msvcrt / Linux select)."""
    if platform.system() == "Windows":
        try:
            import msvcrt
            if msvcrt.kbhit():
                return msvcrt.getwch().lower()
        except Exception:
            return None
    else:
        try:
            import select
            if sys.stdin.isatty() and select.select([sys.stdin], [], [], 0)[0]:
                return sys.stdin.read(1).lower()
        except Exception:
            return None
    return None


def make_bar(pct: float, width: int = 28, color: str = Ansi.GREEN) -> str:
    pct = max(0.0, min(100.0, pct))
    filled = int(round(width * pct / 100.0))
    return f"{color}{'█' * filled}{Ansi.DIM}{'░' * (width - filled)}{Ansi.RESET}"


# ---------------------------------------------------------------------------
# Network Adapter Discovery & Interface-Bound Sockets
# ---------------------------------------------------------------------------

class AdapterType(enum.Enum):
    ETHERNET = "ETHERNET"
    USB_TETHER = "USB-TETHER"
    WIFI = "WI-FI"
    OTHER = "OTHER"


@dataclasses.dataclass
class NetAdapter:
    name: str
    description: str
    adapter_type: AdapterType
    ipv4: str
    gateway: str = ""
    if_index: int = 0
    latency_ms: Optional[float] = None
    online: bool = False
    enabled: bool = True
    hot_added: bool = False
    # Live download stats
    bytes_downloaded: int = 0
    live_bps: float = 0.0
    active_workers: int = 0
    errors: int = 0


@dataclasses.dataclass
class DownloadRequest:
    url: str
    filename: str = ""
    referer: str = ""
    cookies: str = ""
    source: str = "standalone"  # standalone | browser


def tune_socket(sock: socket.socket) -> None:
    for level, opt, val in (
        (socket.IPPROTO_TCP, socket.TCP_NODELAY, 1),
        (socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024 * 1024),
        (socket.SOL_SOCKET, socket.SO_SNDBUF, 512 * 1024),
    ):
        try:
            sock.setsockopt(level, opt, val)
        except OSError:
            pass


def create_bound_tcp_socket(
    adapter: NetAdapter,
    host: str,
    port: int,
    timeout: float = 10.0,
) -> socket.socket:
    """Create and connect an IPv4 TCP socket bound explicitly to a specific physical adapter."""
    infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    dst_ip = infos[0][4][0]

    last_exc: Optional[Exception] = None
    for use_uif in (True, False):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        tune_socket(sock)
        try:
            if use_uif:
                if platform.system() == "Windows" and adapter.if_index > 0:
                    try:
                        sock.setsockopt(socket.IPPROTO_IP, WIN_IP_UNICAST_IF, struct.pack("!I", adapter.if_index))
                    except OSError:
                        pass
                elif platform.system() != "Windows" and adapter.name:
                    try:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, adapter.name.encode() + b"\x00")
                    except OSError:
                        pass
            if adapter.ipv4:
                sock.bind((adapter.ipv4, 0))
            sock.connect((dst_ip, port))
            return sock
        except OSError as exc:
            last_exc = exc
            try:
                sock.close()
            except OSError:
                pass
    raise last_exc or OSError(f"Failed to connect to {host}:{port} via {adapter.name}")


def _classify_adapter(name: str, desc: str) -> AdapterType:
    c = f"{name} {desc}".lower()
    if any(k in c for k in ("rndis", "usb ethernet", "android", "apple mobile", "tether", "usb network", "usb0", "enx")):
        return AdapterType.USB_TETHER
    if any(k in c for k in ("wi-fi", "wifi", "wireless", "wlan", "802.11", "wlp")):
        return AdapterType.WIFI
    if any(k in c for k in ("ethernet", "gigabit", "realtek pcie", "intel(r) ethernet", "eth", "enp", "eno")):
        return AdapterType.ETHERNET
    return AdapterType.OTHER


def discover_adapters() -> List[NetAdapter]:
    """Discover all UP physical IPv4 network adapters on Windows or Linux."""
    adapters: List[NetAdapter] = []

    if platform.system() == "Windows":
        ignore = (
            "Loopback|WAN Miniport|Bluetooth|Hyper-V|WSL|vEthernet|Teredo|6to4|"
            "IP-HTTPS|Kernel Debugger|ISATAP|Wi-Fi Direct|Hosted Network|Wintun|NetLink|Local Area Connection\\*"
        )
        ps = f"""
        $ads = Get-NetAdapter | Where-Object {{
            $_.Status -eq 'Up' -and $_.InterfaceDescription -notmatch '{ignore}' -and $_.Name -notmatch '{ignore}'
        }}
        $out = foreach ($a in $ads) {{
            $ip = Get-NetIPConfiguration -InterfaceIndex $a.ifIndex -ErrorAction SilentlyContinue
            [PSCustomObject]@{{
                Name = $a.Name
                Desc = $a.InterfaceDescription
                IfIndex = [int]$a.ifIndex
                IPv4 = if ($ip.IPv4Address) {{ $ip.IPv4Address[0].IPAddress }} else {{ "" }}
                Gateway = if ($ip.IPv4DefaultGateway) {{ $ip.IPv4DefaultGateway[0].NextHop }} else {{ "" }}
            }}
        }}
        $out | ConvertTo-Json -Compress
        """
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                raw = json.loads(proc.stdout)
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw:
                    ip = str(item.get("IPv4", "") or "")
                    if not ip or ip.startswith("169.254.") or ip.startswith("127."):
                        continue
                    name = str(item.get("Name", "")).strip()
                    desc = str(item.get("Desc", "")).strip()
                    adapters.append(
                        NetAdapter(
                            name=name,
                            description=desc,
                            adapter_type=_classify_adapter(name, desc),
                            ipv4=ip,
                            gateway=str(item.get("Gateway", "") or ""),
                            if_index=int(item.get("IfIndex", 0) or 0),
                        )
                    )
            except json.JSONDecodeError:
                pass
    else:
        proc = subprocess.run(["ip", "-j", "addr", "show"], capture_output=True, text=True, timeout=10)
        routes: Dict[str, str] = {}
        rproc = subprocess.run(["ip", "-j", "route", "show", "default"], capture_output=True, text=True, timeout=10)
        if rproc.returncode == 0 and rproc.stdout.strip():
            try:
                for entry in json.loads(rproc.stdout):
                    if entry.get("dev") and entry.get("gateway"):
                        routes[entry["dev"]] = entry["gateway"]
            except json.JSONDecodeError:
                pass
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                for item in json.loads(proc.stdout):
                    name = item.get("ifname", "")
                    if not name or name == "lo" or name.startswith(("docker", "br-", "veth", "virbr", "tun", "wg")):
                        continue
                    if str(item.get("operstate", "")).upper() not in ("UP", "UNKNOWN"):
                        continue
                    ip = ""
                    for a in item.get("addr_info", []):
                        if a.get("family") == "inet":
                            ip = a.get("local", "")
                            break
                    if not ip or ip.startswith("169.254.") or ip.startswith("127."):
                        continue
                    adapters.append(
                        NetAdapter(
                            name=name,
                            description=_classify_adapter(name, "").value,
                            adapter_type=_classify_adapter(name, ""),
                            ipv4=ip,
                            gateway=routes.get(name, ""),
                            if_index=int(item.get("ifindex", 0) or 0),
                        )
                    )
            except json.JSONDecodeError:
                pass

    return adapters


def probe_single_adapter(ad: NetAdapter) -> bool:
    """Verify internet reachability on a single adapter quickly."""
    probe_targets = [("142.250.190.14", 443), ("1.1.1.1", 443), ("8.8.8.8", 53)]
    for host, port in probe_targets:
        t0 = time.perf_counter()
        try:
            s = create_bound_tcp_socket(ad, host, port, timeout=1.8)
            ad.latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            ad.online = True
            s.close()
            return True
        except OSError:
            continue
    ad.online = bool(ad.gateway)
    ad.latency_ms = None
    return ad.online


def probe_adapters(adapters: List[NetAdapter]) -> None:
    threads = [threading.Thread(target=probe_single_adapter, args=(a,), daemon=True) for a in adapters]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.5)


# ---------------------------------------------------------------------------
# Bound HTTP / HTTPS Connections
# ---------------------------------------------------------------------------

class BoundHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: Optional[int], adapter: NetAdapter, timeout: float = 15.0) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self._adapter = adapter

    def connect(self) -> None:
        self.sock = create_bound_tcp_socket(self._adapter, self.host, self.port, timeout=self.timeout)


class BoundHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: Optional[int], adapter: NetAdapter, timeout: float = 15.0, context: Optional[ssl.SSLContext] = None) -> None:
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._adapter = adapter

    def connect(self) -> None:
        raw_sock = create_bound_tcp_socket(self._adapter, self.host, self.port, timeout=self.timeout)
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self.host)


def open_bound_http(url: str, adapter: NetAdapter, timeout: float = 15.0) -> Tuple[http.client.HTTPConnection, str]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query

    if scheme == "https":
        ctx = ssl.create_default_context()
        conn: http.client.HTTPConnection = BoundHTTPSConnection(host, port, adapter, timeout=timeout, context=ctx)
    else:
        conn = BoundHTTPConnection(host, port, adapter, timeout=timeout)
    return conn, path


# ---------------------------------------------------------------------------
# Direct HTTP/HTTPS Multi-WAN Work-Stealing Downloader (with Live Hot-Plug!)
# ---------------------------------------------------------------------------

class DirectMultiWANDownloader:
    """
    Splits any Range-capable HTTP/HTTPS download into dynamic work-stealing chunks
    across ALL active network adapters, and automatically hot-plugs newly connected
    internet sources (USB tethering, Ethernet, Wi-Fi) mid-download.
    """

    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MultiWAN-Turbo/2.1"

    def __init__(
        self,
        req: DownloadRequest,
        output_dir: Path,
        adapters: List[NetAdapter],
        workers_per_adapter: int = 4,
        chunk_mb: int = 2,
        enable_hotplug: bool = True,
    ) -> None:
        self.req = req
        self.url = req.url
        self.output_dir = output_dir
        self.adapters: List[NetAdapter] = [a for a in adapters if a.enabled]
        self.workers_per_adapter = max(1, workers_per_adapter)
        self.chunk_size = max(256 * 1024, chunk_mb * 1024 * 1024)
        self.enable_hotplug = enable_hotplug

        self._file_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._paused = False
        self._completed_chunks: set[int] = set()
        self._chunk_owner: Dict[int, AdapterType] = {}
        self._total_bytes = 0
        self._downloaded_bytes = 0
        self._peak_bps = 0.0
        self._total_chunks = 0
        self._hotplug_notice = ""

    def _base_headers(self) -> Dict[str, str]:
        hdrs = {"User-Agent": self.USER_AGENT, "Connection": "close"}
        if self.req.referer:
            hdrs["Referer"] = self.req.referer
        if self.req.cookies:
            hdrs["Cookie"] = self.req.cookies
        return hdrs

    def _resolve_metadata(self, adapter: NetAdapter) -> Tuple[str, int, bool, str]:
        current_url = self.url
        for _ in range(10):
            conn, path = open_bound_http(current_url, adapter, timeout=15.0)
            try:
                hdrs = self._base_headers()
                hdrs["Range"] = "bytes=0-0"
                conn.request("GET", path, headers=hdrs)
                resp = conn.getresponse()
                status = resp.status
                headers = {k.lower(): v for k, v in resp.getheaders()}
                resp.read(16)
            finally:
                conn.close()

            if status in (301, 302, 303, 307, 308) and "location" in headers:
                current_url = urllib.parse.urljoin(current_url, headers["location"])
                continue

            accept_ranges = False
            total_size = 0
            if status == 206 and "content-range" in headers:
                m = re.search(r"/(\d+)$", headers["content-range"])
                if m:
                    total_size = int(m.group(1))
                    accept_ranges = True
            elif "content-length" in headers:
                total_size = int(headers["content-length"])
                accept_ranges = headers.get("accept-ranges", "").lower() == "bytes"

            fname = self.req.filename.strip()
            if not fname:
                cd = headers.get("content-disposition", "")
                m_fn = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', cd, re.IGNORECASE)
                if m_fn:
                    fname = urllib.parse.unquote(m_fn.group(1).strip())
            if not fname:
                fname = urllib.parse.unquote(Path(urllib.parse.urlsplit(current_url).path).name)
            if not fname:
                fname = f"download_{int(time.time())}.bin"
            fname = re.sub(r'[<>:"/\\|?*]', "_", fname)
            return current_url, total_size, accept_ranges, fname

        raise RuntimeError("Too many HTTP redirects.")

    def download(self) -> Path:
        if not self.adapters:
            raise RuntimeError("No active network adapters selected.")

        print(f"\n{Ansi.CYAN}Probing target URL across {len(self.adapters)} adapter(s)...{Ansi.RESET}")
        final_url, total_size, supports_ranges, filename = self._resolve_metadata(self.adapters[0])
        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.output_dir / filename
        meta_path = self.output_dir / f".{filename}.mwmeta"

        if not supports_ranges or total_size == 0:
            return self._download_single_stream(final_url, out_path, total_size, self.adapters[0])

        if total_size >= 250 * 1024 * 1024 and self.chunk_size < 4 * 1024 * 1024:
            self.chunk_size = 4 * 1024 * 1024

        self._total_bytes = total_size
        chunks: List[Tuple[int, int, int]] = []
        cid = 0
        pos = 0
        while pos < total_size:
            end = min(total_size - 1, pos + self.chunk_size - 1)
            chunks.append((cid, pos, end))
            cid += 1
            pos = end + 1

        if out_path.exists() and out_path.stat().st_size == total_size and meta_path.exists():
            try:
                saved = json.loads(meta_path.read_text(encoding="utf-8"))
                if saved.get("size") == total_size and saved.get("chunk_size") == self.chunk_size:
                    self._completed_chunks = set(saved.get("done", []))
                    for c_id, s, e in chunks:
                        if c_id in self._completed_chunks:
                            self._downloaded_bytes += (e - s + 1)
            except Exception:
                self._completed_chunks.clear()
                self._downloaded_bytes = 0

        if not out_path.exists() or out_path.stat().st_size != total_size:
            with open(out_path, "wb") as f:
                f.seek(total_size - 1)
                f.write(b"\x00")

        self._total_chunks = len(chunks)
        work_q: queue.Queue[Tuple[int, int, int]] = queue.Queue()
        for c in chunks:
            if c[0] not in self._completed_chunks:
                work_q.put(c)

        for ad in self.adapters:
            ad.bytes_downloaded = 0
            ad.live_bps = 0.0
            ad.active_workers = 0
            ad.errors = 0

        fh = open(out_path, "r+b")
        workers: List[threading.Thread] = []
        prev_per_ad: Dict[str, int] = {a.name: 0 for a in self.adapters}

        def _worker(adapter: NetAdapter) -> None:
            while not self._stop_event.is_set():
                if self._paused or not adapter.enabled:
                    time.sleep(0.15)
                    continue
                try:
                    chunk_id, start, end = work_q.get_nowait()
                except queue.Empty:
                    return

                with self._stats_lock:
                    adapter.active_workers += 1

                cur = start
                retries = 0
                success = False
                while cur <= end and retries < 4 and not self._stop_event.is_set():
                    conn = None
                    try:
                        conn, path = open_bound_http(final_url, adapter, timeout=15.0)
                        hdrs = self._base_headers()
                        hdrs["Range"] = f"bytes={cur}-{end}"
                        hdrs["Accept-Encoding"] = "identity"
                        conn.request("GET", path, headers=hdrs)
                        resp = conn.getresponse()
                        if resp.status not in (200, 206):
                            raise OSError(f"HTTP {resp.status}")

                        while cur <= end and not self._stop_event.is_set():
                            data = resp.read(262144)
                            if not data:
                                break
                            max_take = (end - cur) + 1
                            if len(data) > max_take:
                                data = data[:max_take]
                            with self._file_lock:
                                fh.seek(cur)
                                fh.write(data)
                            n = len(data)
                            cur += n
                            with self._stats_lock:
                                adapter.bytes_downloaded += n
                                self._downloaded_bytes += n

                        if cur > end:
                            success = True
                            break
                    except Exception:
                        retries += 1
                        with self._stats_lock:
                            adapter.errors += 1
                        time.sleep(0.35 * retries)
                    finally:
                        if conn is not None:
                            try:
                                conn.close()
                            except Exception:
                                pass

                with self._stats_lock:
                    adapter.active_workers = max(0, adapter.active_workers - 1)
                    if success:
                        self._completed_chunks.add(chunk_id)
                        self._chunk_owner[chunk_id] = adapter.adapter_type

                if not success and not self._stop_event.is_set():
                    work_q.put((chunk_id, cur, end))
                    time.sleep(0.5)
                work_q.task_done()

        def _spawn_for_adapter(ad: NetAdapter) -> None:
            for _ in range(self.workers_per_adapter):
                t = threading.Thread(target=_worker, args=(ad,), daemon=True)
                t.start()
                workers.append(t)

        # Spawn initial workers
        for ad in self.adapters:
            _spawn_for_adapter(ad)

        # Hot-plug watcher thread: automatically discovers & adds newly connected adapters mid-download!
        def _hotplug_watcher() -> None:
            while not self._stop_event.wait(4.0):
                if work_q.empty():
                    return
                try:
                    scanned = discover_adapters()
                except Exception:
                    continue
                with self._stats_lock:
                    known_ips = {a.ipv4 for a in self.adapters}
                    known_names = {a.name for a in self.adapters}
                for cand in scanned:
                    if cand.ipv4 in known_ips or cand.name in known_names:
                        continue
                    if probe_single_adapter(cand):
                        cand.hot_added = True
                        cand.enabled = True
                        with self._stats_lock:
                            self.adapters.append(cand)
                            prev_per_ad[cand.name] = 0
                            self._hotplug_notice = f"Hot-plugged NEW source: {cand.name} ({cand.adapter_type.value} | {cand.ipv4})!"
                        _spawn_for_adapter(cand)

        if self.enable_hotplug:
            threading.Thread(target=_hotplug_watcher, daemon=True).start()

        # Live interactive flicker-free progress dashboard loop
        start_ts = time.perf_counter()
        prev_ts = start_ts
        prev_total = self._downloaded_bytes
        last_meta_ts = start_ts
        os.system("cls" if platform.system() == "Windows" else "clear")
        sys.stdout.write("\033[?25l")

        try:
            while any(t.is_alive() for t in workers):
                time.sleep(0.25)
                key = poll_key_nonblocking()
                if key == "p":
                    self._paused = not self._paused
                elif key == "q":
                    self._stop_event.set()
                    break
                elif key and key.isdigit():
                    idx = int(key) - 1
                    with self._stats_lock:
                        if 0 <= idx < len(self.adapters):
                            self.adapters[idx].enabled = not self.adapters[idx].enabled

                now = time.perf_counter()
                dt = max(0.1, now - prev_ts)
                with self._stats_lock:
                    cur_total = self._downloaded_bytes
                    total_bps = (cur_total - prev_total) / dt
                    if total_bps > self._peak_bps:
                        self._peak_bps = total_bps
                    for a in self.adapters:
                        prev_b = prev_per_ad.get(a.name, 0)
                        a.live_bps = (a.bytes_downloaded - prev_b) / dt
                        prev_per_ad[a.name] = a.bytes_downloaded
                    prev_total = cur_total
                    prev_ts = now
                    if now - last_meta_ts >= 1.5:
                        last_meta_ts = now
                        try:
                            meta_path.write_text(
                                json.dumps({"size": total_size, "chunk_size": self.chunk_size, "done": list(self._completed_chunks)}),
                                encoding="utf-8",
                            )
                        except OSError:
                            pass
                self._print_live_progress(filename, cur_total, total_size, total_bps, now - start_ts)
        except KeyboardInterrupt:
            self._stop_event.set()
            print(f"\n{Ansi.YELLOW}Paused by user. Re-run the same URL to resume.{Ansi.RESET}")
        finally:
            self._stop_event.set()
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()
            for t in workers:
                t.join(timeout=2.0)
            fh.flush()
            fh.close()

        elapsed = max(0.01, time.perf_counter() - start_ts)
        if len(self._completed_chunks) == len(chunks):
            if meta_path.exists():
                try:
                    meta_path.unlink()
                except OSError:
                    pass
            avg_bps = self._downloaded_bytes / elapsed
            self._print_live_progress(filename, total_size, total_size, avg_bps, elapsed, completed=True)
            print(f"\n{Ansi.GREEN}{Ansi.BOLD}Download complete!{Ansi.RESET} Saved to: {out_path}")
            print(f"Average Combined Speed: {Ansi.GREEN}{fmt_speed(avg_bps)}{Ansi.RESET}  |  Peak: {Ansi.CYAN}{fmt_speed(self._peak_bps)}{Ansi.RESET}  |  Time: {elapsed:.1f}s\n")
        return out_path

    def _download_single_stream(self, url: str, out_path: Path, total_size: int, adapter: NetAdapter) -> Path:
        conn, path = open_bound_http(url, adapter, timeout=20.0)
        start_ts = time.perf_counter()
        done = 0
        try:
            conn.request("GET", path, headers=self._base_headers())
            resp = conn.getresponse()
            with open(out_path, "wb") as f:
                while True:
                    buf = resp.read(262144)
                    if not buf:
                        break
                    f.write(buf)
                    done += len(buf)
                    bps = done / max(0.1, time.perf_counter() - start_ts)
                    sys.stdout.write(f"\r  Downloading via {adapter.name}: {fmt_size(done)} | {fmt_speed(bps)}   ")
                    sys.stdout.flush()
        finally:
            conn.close()
        print(f"\n{Ansi.GREEN}Download complete:{Ansi.RESET} {out_path}\n")
        return out_path

    def _print_live_progress(
        self,
        filename: str,
        done: int,
        total: int,
        total_bps: float,
        elapsed: float = 0.0,
        completed: bool = False,
    ) -> None:
        pct = (done / total * 100.0) if total else 0.0
        eta = (total - done) / total_bps if (total_bps > 100 and not completed) else 0.0
        state_badge = (
            f"{Ansi.GREEN}{Ansi.BOLD}COMPLETED{Ansi.RESET}"
            if completed
            else (f"{Ansi.YELLOW}{Ansi.BOLD}PAUSED{Ansi.RESET}" if self._paused else f"{Ansi.GREEN}{Ansi.BOLD}DOWNLOADING{Ansi.RESET}")
        )
        src_badge = f"{Ansi.MAGENTA}BROWSER{Ansi.RESET}" if self.req.source == "browser" else f"{Ansi.CYAN}STANDALONE{Ansi.RESET}"
        ad_colors = {
            AdapterType.ETHERNET: Ansi.BLUE,
            AdapterType.USB_TETHER: Ansi.MAGENTA,
            AdapterType.WIFI: Ansi.CYAN,
            AdapterType.OTHER: Ansi.WHITE,
        }

        map_cells = 48
        chunk_map_parts = []
        if self._total_chunks > 0:
            for cell in range(map_cells):
                c_idx = min(self._total_chunks - 1, int(cell * self._total_chunks / map_cells))
                if c_idx in self._completed_chunks:
                    c_col = ad_colors.get(self._chunk_owner.get(c_idx, AdapterType.OTHER), Ansi.GREEN)
                    chunk_map_parts.append(f"{c_col}▪{Ansi.RESET}")
                else:
                    chunk_map_parts.append(f"{Ansi.DIM}·{Ansi.RESET}")
        chunk_map = "".join(chunk_map_parts)

        with self._stats_lock:
            ads_snap = list(self.adapters)
            hp_note = self._hotplug_notice

        lines = [
            f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}",
            f"{Ansi.CYAN}{Ansi.BOLD}  MULTIWAN TURBO DOWNLOADER  |  Complete File Status & Per-Adapter Live Progress{Ansi.RESET}",
            f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}",
            f"  File     : {Ansi.WHITE}{Ansi.BOLD}{filename[:56]}{Ansi.RESET}  [{state_badge}] [{src_badge}]",
            f"  Overall  : [{make_bar(pct, 42, Ansi.GREEN)}] {Ansi.BOLD}{pct:5.1f}%{Ansi.RESET}",
            f"  Volume   : {Ansi.WHITE}{fmt_size(done)}{Ansi.RESET} / {fmt_size(total)}  |  Chunks: {len(self._completed_chunks)}/{self._total_chunks}  |  Elapsed: {fmt_eta(elapsed)}  |  ETA: {Ansi.YELLOW}{fmt_eta(eta)}{Ansi.RESET}",
            f"  Combined : {Ansi.GREEN}{Ansi.BOLD}{fmt_speed(total_bps)}{Ansi.RESET}   |   Peak: {Ansi.CYAN}{fmt_speed(self._peak_bps)}{Ansi.RESET}",
            f"  ChunkMap : [{chunk_map}]",
        ]
        if hp_note:
            lines.append(f"  Hot-Plug : {Ansi.YELLOW}{Ansi.BOLD}{hp_note}{Ansi.RESET}")
        lines.extend([
            f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}",
            f"  {'#':<2} {'Adapter':<17} {'Progress (Share of File)':<31} {'Live Speed':<25} {'Downloaded / Wrk'}",
            f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}",
        ])

        total_ad_bytes = max(1, sum(a.bytes_downloaded for a in ads_snap))
        for idx, a in enumerate(ads_snap, 1):
            col = ad_colors.get(a.adapter_type, Ansi.GREEN)
            share_pct = (a.bytes_downloaded / total_ad_bytes) * 100.0
            ad_bar = make_bar(share_pct, 20, col if a.enabled else Ansi.DIM)
            tag = f"{Ansi.YELLOW}NEW {Ansi.RESET}" if a.hot_added else ("" if a.enabled else f"{Ansi.RED}OFF {Ansi.RESET}")
            lines.append(
                f"  {idx:<2} {col}{a.name[:16]:<17}{Ansi.RESET} [{ad_bar}] {share_pct:5.1f}%  "
                f"{tag}{Ansi.GREEN if a.enabled else Ansi.DIM}{fmt_speed(a.live_bps):<24}{Ansi.RESET} "
                f"{fmt_size(a.bytes_downloaded):>9} ({a.active_workers}w)"
            )

        lines.extend([
            f"{Ansi.DIM}==========================================================================================={Ansi.RESET}",
            f"  Controls: {Ansi.BOLD}[p]{Ansi.RESET} Pause/Resume   {Ansi.BOLD}[1-{len(ads_snap)}]{Ansi.RESET} Toggle Adapter   {Ansi.BOLD}[q]{Ansi.RESET} Save & Quit   |  Auto Hot-Plug: {Ansi.GREEN}ON{Ansi.RESET}",
        ])

        frame = "\033[H" + "\n".join(f"{ln}\033[K" for ln in lines) + "\n\033[J"
        sys.stdout.write(frame)
        sys.stdout.flush()


# ---------------------------------------------------------------------------
# Pure-Python Bencode + Built-In Multi-WAN BitTorrent Client (with Hot-Plug!)
# ---------------------------------------------------------------------------

def bdecode(data: bytes, idx: int = 0) -> Tuple[Any, int]:
    ch = data[idx : idx + 1]
    if ch == b"i":
        end = data.index(b"e", idx + 1)
        return int(data[idx + 1 : end]), end + 1
    if ch == b"l":
        idx += 1
        out = []
        while data[idx : idx + 1] != b"e":
            val, idx = bdecode(data, idx)
            out.append(val)
        return out, idx + 1
    if ch == b"d":
        idx += 1
        out_d: Dict[bytes, Any] = {}
        while data[idx : idx + 1] != b"e":
            k, idx = bdecode(data, idx)
            v, idx = bdecode(data, idx)
            out_d[k] = v
        return out_d, idx + 1
    colon = data.index(b":", idx)
    length = int(data[idx:colon])
    start = colon + 1
    return data[start : start + length], start + length


def bencode(obj: Any) -> bytes:
    if isinstance(obj, int):
        return b"i" + str(obj).encode() + b"e"
    if isinstance(obj, bytes):
        return str(len(obj)).encode() + b":" + obj
    if isinstance(obj, str):
        b = obj.encode("utf-8")
        return str(len(b)).encode() + b":" + b
    if isinstance(obj, list):
        return b"l" + b"".join(bencode(x) for x in obj) + b"e"
    if isinstance(obj, dict):
        items = sorted((k if isinstance(k, bytes) else k.encode(), v) for k, v in obj.items())
        return b"d" + b"".join(bencode(k) + bencode(v) for k, v in items) + b"e"
    raise TypeError(f"Unsupported bencode type: {type(obj)}")


class TorrentMultiWANDownloader:
    def __init__(self, req: DownloadRequest, output_dir: Path, adapters: List[NetAdapter]) -> None:
        self.req = req
        self.target = req.url.strip()
        self.output_dir = output_dir
        self.adapters = [a for a in adapters if a.enabled]

    def download(self) -> None:
        if not self.adapters:
            raise RuntimeError("No active network adapters selected.")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        try:
            import libtorrent as lt  # type: ignore
            self._download_with_libtorrent(lt)
            return
        except ImportError:
            pass

        if self.target.lower().startswith("magnet:"):
            print(f"\n{Ansi.YELLOW}Magnet links require DHT metadata exchange (`libtorrent`).{Ansi.RESET}")
            print("Install once with:  pip install libtorrent")
            print("Or pass a `.torrent` file / `.torrent` URL to use the built-in zero-dependency client.\n")
            return

        if self.target.lower().startswith(("http://", "https://")):
            dl = DirectMultiWANDownloader(self.req, self.output_dir, self.adapters, workers_per_adapter=1, enable_hotplug=False)
            torrent_path = dl.download()
            raw = torrent_path.read_bytes()
        else:
            raw = Path(self.target).read_bytes()

        self._download_builtin_bep3(raw)

    def _download_with_libtorrent(self, lt: Any) -> None:
        iface_ips = ",".join(a.ipv4 for a in self.adapters)
        settings = {
            "outgoing_interfaces": iface_ips,
            "listen_interfaces": ",".join(f"{a.ipv4}:6881" for a in self.adapters),
            "connections_limit": 200 * len(self.adapters),
            "enable_dht": True,
            "enable_lsd": True,
            "enable_upnp": True,
            "enable_natpmp": True,
        }
        ses = lt.session(settings)
        params: Dict[str, Any] = {"save_path": str(self.output_dir)}

        if self.target.lower().startswith("magnet:"):
            handle = lt.add_magnet_uri(ses, self.target, params)
            print(f"{Ansi.CYAN}Fetching magnet metadata across [{iface_ips}]...{Ansi.RESET}")
            while not handle.has_metadata():
                time.sleep(0.5)
        else:
            if self.target.lower().startswith(("http://", "https://")):
                dl = DirectMultiWANDownloader(self.req, self.output_dir, self.adapters, workers_per_adapter=1, enable_hotplug=False)
                tpath = str(dl.download())
            else:
                tpath = self.target
            params["ti"] = lt.torrent_info(tpath)
            handle = ses.add_torrent(params)

        known_ips = {a.ipv4 for a in self.adapters}
        last_scan = time.perf_counter()
        os.system("cls" if platform.system() == "Windows" else "clear")
        sys.stdout.write("\033[?25l")
        try:
            while not handle.is_seed():
                if poll_key_nonblocking() == "q":
                    break
                # Hot-plug new adapters directly into libtorrent's outgoing_interfaces!
                if time.perf_counter() - last_scan >= 6.0:
                    last_scan = time.perf_counter()
                    for cand in discover_adapters():
                        if cand.ipv4 not in known_ips and probe_single_adapter(cand):
                            cand.hot_added = True
                            self.adapters.append(cand)
                            known_ips.add(cand.ipv4)
                            new_ips = ",".join(a.ipv4 for a in self.adapters)
                            ses.apply_settings({"outgoing_interfaces": new_ips, "connections_limit": 200 * len(self.adapters)})

                s = handle.status()
                pct = s.progress * 100.0
                eta = (s.total_wanted - s.total_wanted_done) / s.download_rate if s.download_rate > 100 else 0.0
                lines = [
                    f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}",
                    f"{Ansi.CYAN}{Ansi.BOLD}  MULTIWAN BITTORRENT (libtorrent)  |  Active Adapters: {len(self.adapters)} (Auto Hot-Plug ON){Ansi.RESET}",
                    f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}",
                    f"  Torrent  : {Ansi.WHITE}{Ansi.BOLD}{s.name[:64]}{Ansi.RESET}",
                    f"  Overall  : [{make_bar(pct, 42, Ansi.GREEN)}] {Ansi.BOLD}{pct:5.1f}%{Ansi.RESET}",
                    f"  Combined : {Ansi.GREEN}{Ansi.BOLD}{fmt_speed(s.download_rate)}{Ansi.RESET}  |  Peers: {s.num_peers}  |  ETA: {Ansi.YELLOW}{fmt_eta(eta)}{Ansi.RESET}",
                    f"  Adapters : {', '.join(f'{a.name} ({a.ipv4})' for a in self.adapters)}",
                    f"{Ansi.DIM}==========================================================================================={Ansi.RESET}",
                    "  Press [q] or Ctrl+C to stop.",
                ]
                sys.stdout.write("\033[H" + "\n".join(f"{ln}\033[K" for ln in lines) + "\n\033[J")
                sys.stdout.flush()
                time.sleep(0.35)
            print(f"\n{Ansi.GREEN}{Ansi.BOLD}Torrent complete!{Ansi.RESET} Saved in {self.output_dir}\n")
        except KeyboardInterrupt:
            print(f"\n{Ansi.YELLOW}Torrent stopped by user.{Ansi.RESET}\n")
        finally:
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()

    def _query_http_tracker(self, url: str, info_hash: bytes, peer_id: bytes, left: int, adapter: NetAdapter) -> List[Tuple[str, int]]:
        sep = "&" if "?" in url else "?"
        q = (
            f"info_hash={urllib.parse.quote_from_bytes(info_hash)}"
            f"&peer_id={urllib.parse.quote_from_bytes(peer_id)}"
            f"&port=6881&uploaded=0&downloaded=0&left={left}&compact=1&event=started"
        )
        conn, path = open_bound_http(url + sep + q, adapter, timeout=8.0)
        try:
            conn.request("GET", path, headers={"User-Agent": "MultiWAN-BT/1.0"})
            body = conn.getresponse().read()
        finally:
            conn.close()
        parsed, _ = bdecode(body)
        peers_raw = parsed.get(b"peers", b"")
        peers: List[Tuple[str, int]] = []
        if isinstance(peers_raw, bytes):
            for i in range(0, len(peers_raw) - 5, 6):
                ip = socket.inet_ntoa(peers_raw[i : i + 4])
                port = struct.unpack("!H", peers_raw[i + 4 : i + 6])[0]
                if port > 0:
                    peers.append((ip, port))
        elif isinstance(peers_raw, list):
            for p in peers_raw:
                peers.append((p[b"ip"].decode(), int(p[b"port"])))
        return peers

    def _download_builtin_bep3(self, raw_torrent: bytes) -> None:
        meta, _ = bdecode(raw_torrent)
        info = meta[b"info"]
        info_hash = hashlib.sha1(bencode(info)).digest()
        peer_id = b"-MW2100-" + "".join(str(random.randint(0, 9)) for _ in range(12)).encode()

        piece_len = int(info[b"piece length"])
        pieces_blob: bytes = info[b"pieces"]
        num_pieces = len(pieces_blob) // 20
        piece_hashes = [pieces_blob[i * 20 : (i + 1) * 20] for i in range(num_pieces)]
        name = info[b"name"].decode("utf-8", errors="replace")

        files_spec: List[Tuple[Path, int]] = []
        if b"files" in info:
            base = self.output_dir / name
            for f in info[b"files"]:
                rel = Path(*[seg.decode("utf-8", errors="replace") for seg in f[b"path"]])
                files_spec.append((base / rel, int(f[b"length"])))
            total_size = sum(sz for _, sz in files_spec)
        else:
            total_size = int(info[b"length"])
            files_spec.append((self.output_dir / name, total_size))

        trackers: List[str] = []
        if b"announce" in meta:
            trackers.append(meta[b"announce"].decode("utf-8", errors="ignore"))
        for tier in meta.get(b"announce-list", []):
            for u in tier:
                s = u.decode("utf-8", errors="ignore")
                if s not in trackers:
                    trackers.append(s)

        peers_set: set[Tuple[str, int]] = set()
        for turl in trackers:
            if turl.startswith(("http://", "https://")):
                try:
                    peers_set.update(self._query_http_tracker(turl, info_hash, peer_id, total_size, self.adapters[0]))
                except Exception:
                    continue

        if not peers_set:
            print(f"{Ansi.YELLOW}No HTTP tracker peers returned (tracker may be UDP/DHT-only).{Ansi.RESET}")
            print("Install `pip install libtorrent` for full UDP tracker + DHT + magnet support.\n")
            return

        for fpath, flen in files_spec:
            fpath.parent.mkdir(parents=True, exist_ok=True)
            if not fpath.exists() or fpath.stat().st_size != flen:
                with open(fpath, "wb") as f:
                    if flen > 0:
                        f.seek(flen - 1)
                        f.write(b"\x00")

        piece_q: queue.Queue[int] = queue.Queue()
        for idx in range(num_pieces):
            piece_q.put(idx)

        file_lock = threading.Lock()
        stats_lock = threading.Lock()
        done_pieces = 0
        done_bytes = 0
        stop_ev = threading.Event()

        def _write_piece(p_idx: int, payload: bytes) -> None:
            g_off = p_idx * piece_len
            rem = payload
            cur_f_start = 0
            with file_lock:
                for fpath, flen in files_spec:
                    cur_f_end = cur_f_start + flen
                    if g_off < cur_f_end and rem:
                        local_off = max(0, g_off - cur_f_start)
                        take = min(len(rem), flen - local_off)
                        with open(fpath, "r+b") as fh:
                            fh.seek(local_off)
                            fh.write(rem[:take])
                        rem = rem[take:]
                        g_off += take
                    cur_f_start = cur_f_end

        def _recv_exact(sock: socket.socket, n: int) -> bytes:
            buf = bytearray()
            while len(buf) < n:
                chunk = sock.recv(n - len(buf))
                if not chunk:
                    raise EOFError("Peer closed")
                buf.extend(chunk)
            return bytes(buf)

        def _peer_worker(peer: Tuple[str, int], adapter: NetAdapter) -> None:
            nonlocal done_pieces, done_bytes
            try:
                sock = create_bound_tcp_socket(adapter, peer[0], peer[1], timeout=6.0)
                sock.settimeout(12.0)
                sock.sendall(b"\x13BitTorrent protocol" + (b"\x00" * 8) + info_hash + peer_id)
                resp = _recv_exact(sock, 68)
                if resp[28:48] != info_hash:
                    sock.close()
                    return
                sock.sendall(struct.pack("!IB", 1, 2))
                unchoked = False

                while not stop_ev.is_set():
                    if not unchoked:
                        ln = struct.unpack("!I", _recv_exact(sock, 4))[0]
                        if ln == 0:
                            continue
                        msg = _recv_exact(sock, ln)
                        if msg[0] == 1:
                            unchoked = True
                        continue
                    try:
                        p_idx = piece_q.get_nowait()
                    except queue.Empty:
                        break

                    this_len = piece_len if p_idx < num_pieces - 1 else (total_size - p_idx * piece_len)
                    block_sz = 16384
                    buf = bytearray(this_len)
                    got = 0
                    for off in range(0, this_len, block_sz):
                        sock.sendall(struct.pack("!IBIII", 13, 6, p_idx, off, min(block_sz, this_len - off)))

                    while got < this_len and not stop_ev.is_set():
                        ln = struct.unpack("!I", _recv_exact(sock, 4))[0]
                        if ln == 0:
                            continue
                        msg = _recv_exact(sock, ln)
                        if msg[0] == 7:
                            rp_idx, r_off = struct.unpack("!II", msg[1:9])
                            block = msg[9:]
                            if rp_idx == p_idx:
                                buf[r_off : r_off + len(block)] = block
                                got += len(block)
                                with stats_lock:
                                    adapter.bytes_downloaded += len(block)
                                    done_bytes += len(block)
                        elif msg[0] == 0:
                            unchoked = False
                            break

                    if got == this_len and hashlib.sha1(buf).digest() == piece_hashes[p_idx]:
                        _write_piece(p_idx, bytes(buf))
                        with stats_lock:
                            done_pieces += 1
                    else:
                        piece_q.put(p_idx)
                sock.close()
            except Exception:
                pass

        peers_list = list(peers_set)
        threads: List[threading.Thread] = []
        for idx, peer in enumerate(peers_list[: 12 * len(self.adapters)]):
            ad = self.adapters[idx % len(self.adapters)]
            t = threading.Thread(target=_peer_worker, args=(peer, ad), daemon=True)
            t.start()
            threads.append(t)

        t0 = time.perf_counter()
        prev_t = t0
        prev_b = 0
        prev_ad_b = {a.name: 0 for a in self.adapters}
        os.system("cls" if platform.system() == "Windows" else "clear")
        sys.stdout.write("\033[?25l")
        try:
            while any(t.is_alive() for t in threads) and done_pieces < num_pieces:
                time.sleep(0.3)
                if poll_key_nonblocking() == "q":
                    stop_ev.set()
                    break
                now = time.perf_counter()
                dt = max(0.1, now - prev_t)
                bps = (done_bytes - prev_b) / dt
                prev_b = done_bytes
                prev_t = now
                pct = (done_pieces / max(1, num_pieces)) * 100.0
                eta = (total_size - done_bytes) / bps if bps > 100 else 0.0
                tot_ad = max(1, sum(a.bytes_downloaded for a in self.adapters))

                bt_lines = [
                    f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}",
                    f"{Ansi.CYAN}{Ansi.BOLD}  MULTIWAN BITTORRENT SWARM  |  Complete Torrent Status & Per-Adapter Live Progress{Ansi.RESET}",
                    f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}",
                    f"  Torrent  : {Ansi.WHITE}{Ansi.BOLD}{name[:64]}{Ansi.RESET}",
                    f"  Overall  : [{make_bar(pct, 42, Ansi.GREEN)}] {Ansi.BOLD}{pct:5.1f}%{Ansi.RESET}  ({done_pieces}/{num_pieces} pieces)",
                    f"  Combined : {Ansi.GREEN}{Ansi.BOLD}{fmt_speed(bps)}{Ansi.RESET}  |  {fmt_size(done_bytes)} / {fmt_size(total_size)}  |  ETA: {Ansi.YELLOW}{fmt_eta(eta)}{Ansi.RESET}",
                    f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}",
                ]
                for idx, a in enumerate(self.adapters, 1):
                    a_bps = (a.bytes_downloaded - prev_ad_b.get(a.name, 0)) / dt
                    prev_ad_b[a.name] = a.bytes_downloaded
                    sh = (a.bytes_downloaded / tot_ad) * 100.0
                    bt_lines.append(
                        f"  {idx:<2} {a.name[:16]:<17} [{make_bar(sh, 20, Ansi.CYAN)}] {sh:5.1f}%  "
                        f"{Ansi.GREEN}{fmt_speed(a_bps):<24}{Ansi.RESET} {fmt_size(a.bytes_downloaded):>9}"
                    )
                bt_lines.append(f"{Ansi.DIM}==========================================================================================={Ansi.RESET}")
                bt_lines.append("  Press [q] or Ctrl+C to stop.")
                sys.stdout.write("\033[H" + "\n".join(f"{ln}\033[K" for ln in bt_lines) + "\n\033[J")
                sys.stdout.flush()
        except KeyboardInterrupt:
            stop_ev.set()
        finally:
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()
        for t in threads:
            t.join(timeout=1.5)
        print(f"\n{Ansi.GREEN}Finished {done_pieces}/{num_pieces} verified pieces in {self.output_dir}{Ansi.RESET}\n")


# ---------------------------------------------------------------------------
# Local Browser Bridge HTTP Server (127.0.0.1:47890)
# ---------------------------------------------------------------------------

class BrowserBridgeServer:
    """
    Lightweight local HTTP JSON API on 127.0.0.1:47890 that receives intercepted
    downloads, .torrent links, and magnet:? clicks from the MultiWAN Turbo
    Browser Extension.
    """

    def __init__(self, req_queue: "queue.Queue[DownloadRequest]", adapters_ref: List[NetAdapter], port: int = BRIDGE_PORT) -> None:
        self.req_queue = req_queue
        self.adapters_ref = adapters_ref
        self.port = port
        self.active_job: str = ""
        self._server: Optional[http.server.ThreadingHTTPServer] = None
        self.running = False

    def start(self) -> bool:
        bridge = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self) -> None:
                self._send_json(200, {"ok": True})

            def do_GET(self) -> None:
                if self.path.startswith("/status"):
                    self._send_json(
                        200,
                        {
                            "status": "ok",
                            "app": "MultiWAN Turbo Downloader",
                            "adapters": [
                                {"name": a.name, "type": a.adapter_type.value, "ipv4": a.ipv4, "online": a.online, "enabled": a.enabled}
                                for a in bridge.adapters_ref
                            ],
                            "queue_size": bridge.req_queue.qsize(),
                            "active_job": bridge.active_job,
                        },
                    )
                else:
                    self._send_json(404, {"error": "Not found"})

            def do_POST(self) -> None:
                if self.path.startswith("/download"):
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    body = self.rfile.read(length)
                    try:
                        data = json.loads(body.decode("utf-8"))
                    except Exception:
                        self._send_json(400, {"error": "Invalid JSON"})
                        return
                    url = str(data.get("url", "")).strip()
                    if not url:
                        self._send_json(400, {"error": "Missing url"})
                        return
                    req = DownloadRequest(
                        url=url,
                        filename=str(data.get("filename", "") or ""),
                        referer=str(data.get("referer", "") or ""),
                        cookies=str(data.get("cookies", "") or ""),
                        source="browser",
                    )
                    bridge.req_queue.put(req)
                    self._send_json(200, {"queued": True, "url": url, "queue_size": bridge.req_queue.qsize()})
                else:
                    self._send_json(404, {"error": "Not found"})

        try:
            self._server = http.server.ThreadingHTTPServer((BRIDGE_HOST, self.port), _Handler)
            self.running = True
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
            return True
        except OSError:
            self.running = False
            return False

    def stop(self) -> None:
        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
        self.running = False


# ---------------------------------------------------------------------------
# Unified Execution & Interactive Terminal UI
# ---------------------------------------------------------------------------

def execute_request(
    req: DownloadRequest,
    output_dir: Path,
    adapters: List[NetAdapter],
    workers_per_adapter: int,
    chunk_mb: int,
    bridge: Optional[BrowserBridgeServer] = None,
) -> None:
    active = [a for a in adapters if a.enabled and a.online] or [a for a in adapters if a.enabled]
    if not active:
        raise RuntimeError("No active network adapters available.")
    if bridge:
        bridge.active_job = req.filename or req.url[:60]
    try:
        t = req.url.strip()
        if t.lower().startswith("magnet:") or t.lower().endswith(".torrent") or (Path(t).exists() and Path(t).is_file()):
            TorrentMultiWANDownloader(req, output_dir, active).download()
        else:
            DirectMultiWANDownloader(req, output_dir, active, workers_per_adapter=workers_per_adapter, chunk_mb=chunk_mb).download()
    finally:
        if bridge:
            bridge.active_job = ""


def run_browser_listener_mode(
    output_dir: Path,
    workers_per_adapter: int,
    chunk_mb: int,
    adapters: List[NetAdapter],
    req_queue: "queue.Queue[DownloadRequest]",
    bridge: BrowserBridgeServer,
) -> None:
    """Dedicated listener screen that immediately starts every download sent by the browser extension."""
    os.system("cls" if platform.system() == "Windows" else "clear")
    print(f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}")
    print(f"{Ansi.CYAN}{Ansi.BOLD}  MULTIWAN BROWSER LISTENER MODE  |  Waiting for Chrome / Edge Extension Downloads{Ansi.RESET}")
    print(f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}")
    print(f"  Bridge API    : {Ansi.GREEN}http://{BRIDGE_HOST}:{bridge.port}{Ansi.RESET}")
    print(f"  Output Folder : {output_dir.resolve()}")
    print(f"  Active Pool   : {', '.join(f'{a.name} ({a.ipv4})' for a in adapters if a.enabled)}")
    print(f"  Auto Hot-Plug : {Ansi.GREEN}ON{Ansi.RESET} (plug in USB tethering / Ethernet / Wi-Fi anytime)")
    print(f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}")
    print("  Click any download or torrent/magnet link in your browser — it will start automatically.")
    print("  Press [q] or Ctrl+C to return to menu.\n")

    try:
        while True:
            if poll_key_nonblocking() == "q":
                return
            try:
                req = req_queue.get(timeout=0.35)
            except queue.Empty:
                continue
            # Refresh adapters right before starting a new browser download
            fresh = discover_adapters()
            probe_adapters(fresh)
            if fresh:
                adapters[:] = fresh
            try:
                execute_request(req, output_dir, adapters, workers_per_adapter, chunk_mb, bridge)
            except Exception as exc:
                print(f"{Ansi.RED}Browser download error: {exc}{Ansi.RESET}")
            print(f"{Ansi.CYAN}Waiting for next browser download... (press [q] to return){Ansi.RESET}")
    except KeyboardInterrupt:
        return


def run_interactive(output_dir: Path, workers_per_adapter: int, chunk_mb: int, port: int) -> None:
    adapters = discover_adapters()
    probe_adapters(adapters)
    req_queue: "queue.Queue[DownloadRequest]" = queue.Queue()
    bridge = BrowserBridgeServer(req_queue, adapters, port=port)
    bridge_ok = bridge.start()

    try:
        while True:
            os.system("cls" if platform.system() == "Windows" else "clear")
            b_status = f"{Ansi.GREEN}LISTENING on http://{BRIDGE_HOST}:{port}{Ansi.RESET}" if bridge_ok else f"{Ansi.RED}PORT {port} IN USE{Ansi.RESET}"
            q_cnt = req_queue.qsize()
            q_badge = f"{Ansi.YELLOW}{Ansi.BOLD}{q_cnt} PENDING FROM BROWSER!{Ansi.RESET}" if q_cnt else f"{Ansi.DIM}0 pending{Ansi.RESET}"

            print(f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}")
            print(f"{Ansi.CYAN}{Ansi.BOLD}  MULTIWAN TURBO DOWNLOADER  |  Standalone + Browser Extension Multi-Source Combiner{Ansi.RESET}")
            print(f"{Ansi.CYAN}{Ansi.BOLD}==========================================================================================={Ansi.RESET}")
            print(f"  Browser Bridge : {b_status}   |   Queue: {q_badge}")
            print(f"  Output Folder  : {Ansi.WHITE}{output_dir.resolve()}{Ansi.RESET}  |  Streams/Adapter: {workers_per_adapter}  |  Auto Hot-Plug: {Ansi.GREEN}ON{Ansi.RESET}")
            print(f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}")
            print(f"  {'#':<3} {'Use':<5} {'Adapter':<22} {'Type':<12} {'IPv4':<16} {'Status'}")
            print(f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}")
            if not adapters:
                print(f"  {Ansi.RED}No active network adapters detected.{Ansi.RESET}")
            else:
                for idx, a in enumerate(adapters, 1):
                    chk = f"{Ansi.GREEN}[ON]{Ansi.RESET} " if a.enabled else f"{Ansi.DIM}[OFF]{Ansi.RESET}"
                    st = (
                        f"{Ansi.GREEN}ONLINE ({a.latency_ms}ms){Ansi.RESET}"
                        if a.online and a.latency_ms is not None
                        else (f"{Ansi.YELLOW}READY (gateway){Ansi.RESET}" if a.online else f"{Ansi.RED}OFFLINE{Ansi.RESET}")
                    )
                    print(f"  {idx:<3} {chk} {a.name[:21]:<22} {a.adapter_type.value:<12} {a.ipv4:<16} {st}")
            print(f"{Ansi.DIM}-------------------------------------------------------------------------------------------{Ansi.RESET}")
            print(
                f"  {Ansi.BOLD}[1]{Ansi.RESET} Download Direct Link (HTTP / HTTPS)\n"
                f"  {Ansi.BOLD}[2]{Ansi.RESET} Download Torrent (.torrent file, .torrent URL, or magnet:?)\n"
                f"  {Ansi.BOLD}[3]{Ansi.RESET} Browser Auto-Listener Mode (auto-downloads Chrome/Edge requests)\n"
                f"  {Ansi.BOLD}[4]{Ansi.RESET} Toggle Adapter ON / OFF\n"
                f"  {Ansi.BOLD}[5]{Ansi.RESET} Refresh & Re-Probe Network Adapters\n"
                f"  {Ansi.BOLD}[6]{Ansi.RESET} Change Output Folder / Streams per Adapter\n"
                f"  {Ansi.BOLD}[0]{Ansi.RESET} Exit"
            )
            print(f"{Ansi.DIM}==========================================================================================={Ansi.RESET}")

            try:
                choice = input(f"{Ansi.BOLD}Select option [0-6]: {Ansi.RESET}").strip()
            except (KeyboardInterrupt, EOFError):
                break

            if choice == "1":
                url = input("\nPaste Direct Download URL (http/https): ").strip()
                if url:
                    try:
                        execute_request(DownloadRequest(url=url, source="standalone"), output_dir, adapters, workers_per_adapter, chunk_mb, bridge)
                    except Exception as exc:
                        print(f"{Ansi.RED}Download error: {exc}{Ansi.RESET}")
                    input("Press Enter to continue...")
            elif choice == "2":
                target = input("\nPaste .torrent file path, .torrent URL, or magnet:? link: ").strip().strip('"')
                if target:
                    try:
                        execute_request(DownloadRequest(url=target, source="standalone"), output_dir, adapters, workers_per_adapter, chunk_mb, bridge)
                    except Exception as exc:
                        print(f"{Ansi.RED}Torrent error: {exc}{Ansi.RESET}")
                    input("Press Enter to continue...")
            elif choice == "3":
                run_browser_listener_mode(output_dir, workers_per_adapter, chunk_mb, adapters, req_queue, bridge)
            elif choice == "4":
                raw = input("Enter adapter # to toggle: ").strip()
                if raw.isdigit() and 1 <= int(raw) <= len(adapters):
                    adapters[int(raw) - 1].enabled = not adapters[int(raw) - 1].enabled
            elif choice == "5":
                print("Scanning adapters...")
                adapters[:] = discover_adapters()
                probe_adapters(adapters)
            elif choice == "6":
                new_dir = input(f"Output folder [{output_dir}]: ").strip()
                if new_dir:
                    output_dir = Path(new_dir)
                new_w = input(f"Streams per adapter [{workers_per_adapter}]: ").strip()
                if new_w.isdigit() and int(new_w) >= 1:
                    workers_per_adapter = int(new_w)
            elif choice == "0":
                break
    finally:
        bridge.stop()


def main() -> None:
    enable_windows_ansi()
    parser = argparse.ArgumentParser(description="MultiWAN Turbo Downloader — Standalone + Browser Extension Multi-Source Downloader.")
    parser.add_argument("target", nargs="?", default="", help="Direct HTTP/HTTPS URL, .torrent path/URL, or magnet:? link.")
    parser.add_argument("-o", "--output", default="downloads", help="Output directory (default: ./downloads).")
    parser.add_argument("-w", "--workers", type=int, default=4, help="Parallel streams per network adapter (default: 4).")
    parser.add_argument("-c", "--chunk-mb", type=int, default=2, help="Work-stealing chunk size in MB (default: 2).")
    parser.add_argument("--listen", action="store_true", help="Launch directly into Browser Auto-Listener mode.")
    parser.add_argument("--port", type=int, default=BRIDGE_PORT, help=f"Local browser bridge port (default: {BRIDGE_PORT}).")
    args = parser.parse_args()

    out_dir = Path(args.output)
    if args.listen:
        adapters = discover_adapters()
        probe_adapters(adapters)
        req_queue: "queue.Queue[DownloadRequest]" = queue.Queue()
        bridge = BrowserBridgeServer(req_queue, adapters, port=args.port)
        if not bridge.start():
            print(f"{Ansi.RED}Could not bind browser bridge on port {args.port}.{Ansi.RESET}")
            sys.exit(1)
        try:
            run_browser_listener_mode(out_dir, args.workers, args.chunk_mb, adapters, req_queue, bridge)
        finally:
            bridge.stop()
        return

    if not args.target:
        run_interactive(out_dir, args.workers, args.chunk_mb, args.port)
        return

    adapters = discover_adapters()
    probe_adapters(adapters)
    execute_request(DownloadRequest(url=args.target, source="standalone"), out_dir, adapters, args.workers, args.chunk_mb)


if __name__ == "__main__":
    main()