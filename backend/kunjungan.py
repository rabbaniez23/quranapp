"""Pencatat kunjungan untuk dashboard HP Server Monitor (tab "Kunjungan").

Tiap halaman yang dibuka langsung dan tiap panggilan API ditulis sebagai satu baris JSON ke folder
titipan dashboard. Tidak ada koneksi jaringan: kalau folder itu tidak ada (dashboard tidak
terpasang, misalnya saat dijalankan di laptop), pencatat diam saja. Gagal menulis juga diabaikan,
jadi website tidak pernah ikut gagal.

Alamat IP tidak ditulis. IP + browser diubah jadi kode acak memakai garam yang hanya ada di memori
proses ini dan diganti tiap hari, cukup untuk menghitung pengunjung unik per hari.
"""
import hashlib
import json
import os
import re
import secrets
import time
from datetime import date
from urllib.parse import urlsplit

from starlette.requests import Request

DIR = os.getenv("HP_MONITOR_KUNJUNGAN_DIR") or os.path.expanduser("~/.local/share/hp-monitor/kunjungan")
FILE = os.path.join(DIR, "tahfidz.jsonl")


def _mode_file() -> int:
    """Izin file catatan. Default 600 (hanya pemilik). Kalau website dan dashboard jalan sebagai user Linux
    berbeda, folder bersamanya dibatasi untuk pemilik + grup (3770: grup boleh menulis, tapi file hanya
    bisa dihapus pemiliknya atau pemilik folder), dan file ini diberi HP_MONITOR_KUNJUNGAN_MODE=644
    supaya pemilik folder (dashboard) bisa membacanya."""
    try:
        return (int(os.getenv("HP_MONITOR_KUNJUNGAN_MODE") or "600", 8) & 0o664) | 0o600
    except ValueError:
        return 0o600


MODE_FILE = _mode_file()
MAX_FILE = 20 * 1024 * 1024  # pengaman kalau dashboard tidak mengambil file: berhenti menulis
LEWATI = {"/api/health", "/api/auth/config"}  # panggilan rutin, tidak perlu dicatat
BOT = re.compile(r"bot|crawl|spider|slurp|curl|wget|python-requests|httpx|go-http|headless|lighthouse|"
                 r"preview|facebookexternalhit|whatsapp|telegram|discord|semrush|ahrefs|scan", re.I)

_garam = {"hari": None, "nilai": ""}


def _garam_hari_ini() -> str:
    hari = date.today()
    if _garam["hari"] != hari:
        _garam["hari"], _garam["nilai"] = hari, secrets.token_hex(16)
    return _garam["nilai"]


def _perangkat(ua: str) -> str:
    if not ua or BOT.search(ua):
        return "bot"
    if re.search(r"ipad|tablet", ua, re.I) or (re.search(r"android", ua, re.I) and not re.search(r"mobi", ua, re.I)):
        return "tablet"
    if re.search(r"mobi|iphone|android", ua, re.I):
        return "hp"
    return "pc"


def _halaman(request: Request) -> bool:
    """Halaman dibuka langsung (bukan file aset atau panggilan data)."""
    if request.method != "GET":
        return False
    tujuan = request.headers.get("sec-fetch-dest")
    if tujuan:
        return tujuan == "document"
    return "text/html" in request.headers.get("accept", "")


def _asal(request: Request) -> str:
    ref = request.headers.get("referer", "")
    try:
        host = urlsplit(ref).netloc if ref else ""
    except ValueError:
        return ""
    return "" if host == request.headers.get("host", "") else host


def _tulis(baris: str):
    try:
        if not os.path.isdir(DIR):
            return
        try:
            if os.stat(FILE).st_size > MAX_FILE:
                return
        except FileNotFoundError:
            pass
        fd = os.open(FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, MODE_FILE)
        try:
            # os.open memotong izin dengan umask proses (mis. UMask=0027 di service): tegaskan lagi
            if MODE_FILE & 0o066 and os.fstat(fd).st_mode & 0o777 != MODE_FILE:
                try:
                    os.fchmod(fd, MODE_FILE)
                except OSError:
                    pass  # file milik user lain: tetap ditulis apa adanya
            os.write(fd, baris.encode())
        finally:
            os.close(fd)
    except OSError:
        pass  # folder dashboard tidak bisa ditulis: lewati saja


def catat(request: Request, status: int, ms: float, ip: str):
    """Catat satu permintaan. Dipanggil middleware setelah jawaban siap."""
    try:
        path = request.url.path
        if path.startswith("/api/"):
            if path in LEWATI:
                return
            # Pola rute (mis. /api/murojaah), bukan alamat lengkapnya.
            rute = getattr(request.scope.get("route"), "path", "")
            jenis, alamat = "api", rute if rute.startswith("/api/") else "/api/(tidak dikenal)"
        elif status < 400 and _halaman(request):
            jenis, alamat = "hal", path[:120]
        else:
            return
        ua = request.headers.get("user-agent", "")
        pengunjung = hashlib.sha256(f"{_garam_hari_ini()}|{ip}|{ua}".encode()).hexdigest()[:16]
        lokal = request.client is not None and request.client.host in ("127.0.0.1", "::1")
        baris = {
            "t": round(time.time(), 3),
            "k": jenis,
            "p": alamat,
            "m": request.method,
            "s": status,
            "ms": round(ms),
            "v": pengunjung,
            "d": _perangkat(ua),
            "r": _asal(request),
            # Negara dari Cloudflare; header hanya dipercaya kalau datang lewat cloudflared lokal.
            "c": request.headers.get("cf-ipcountry", "") if lokal else "",
            "u": getattr(request.state, "user_id", None),
        }
        _tulis(json.dumps(baris, separators=(",", ":")) + "\n")
    except Exception:
        pass  # pencatat tidak boleh membuat website error
